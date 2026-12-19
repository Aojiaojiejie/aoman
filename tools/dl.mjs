// Parallel, resumable range downloader with progress, speed, stall watchdog and retry.
// Usage: node dl.mjs <manifest.json> <destDir> [connections] [segmentMB]
// Manifest: { "parallel": 1, "files": [{ "dest": "...", "urls": ["..."], "size": N, "sha256": "...", "conns": 16 }] }
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';

const manifestPath = process.argv[2];
const destDir = process.argv[3];
const CONNS = parseInt(process.argv[4] || '16', 10);
const SEG_MB = parseInt(process.argv[5] || '32', 10);
if (!manifestPath || !destDir) { console.error('usage: node dl.mjs <manifest.json> <destDir> [connections] [segmentMB]'); process.exit(1); }
const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8').replace(/^\uFEFF/, ''));
const files = manifest.files || manifest;
const parallel = Math.max(1, parseInt(manifest.parallel || '1', 10));
const logDir = path.resolve(destDir, 'logs');
fs.mkdirSync(destDir, { recursive: true });
fs.mkdirSync(logDir, { recursive: true });
const logFile = path.join(logDir, path.basename(manifestPath, '.json') + '.log');
const out = (s) => { console.log(s); try { fs.appendFileSync(logFile, s + '\n'); } catch {} };
const log = (msg) => out(`[${new Date().toISOString()}] ${msg}`);
const fmt = (b) => b >= 1073741824 ? (b / 1073741824).toFixed(2) + 'GiB' : (b / 1048576).toFixed(1) + 'MiB';
const mib = (b) => (b / 1048576).toFixed(2);
const sleep = (ms) => new Promise(r => setTimeout(r, ms));

function assertHttps(url) {
  let parsed;
  try { parsed = new URL(String(url)); } catch { throw new Error('invalid URL: ' + url); }
  if (parsed.protocol !== 'https:') throw new Error('only https URLs are allowed: ' + url);
  return parsed;
}

function safeDest(baseDir, rel) {
  const text = String(rel || '').replace(/\\/g, '/');
  if (!text || text.startsWith('/') || text.includes(':') || text.includes('\0')) throw new Error('unsafe dest: ' + rel);
  const parts = text.split('/');
  if (parts.some(p => !p || p === '.' || p === '..')) throw new Error('unsafe dest: ' + rel);
  const base = path.resolve(baseDir);
  const dest = path.resolve(base, text);
  if (!dest.startsWith(base + path.sep)) throw new Error('dest escapes destination dir: ' + rel);
  return dest;
}

async function ensureRealInside(baseDir, dest) {
  const base = await fsp.realpath(baseDir);
  const parent = await fsp.realpath(path.dirname(dest));
  if (parent !== base && !parent.startsWith(base + path.sep)) throw new Error('dest parent escapes destination dir: ' + dest);
  const existing = await fsp.lstat(dest).catch(() => null);
  if (existing && existing.isSymbolicLink()) throw new Error('refusing symlink destination: ' + dest);
}

async function fileSize(url) {
  assertHttps(url);
  try {
    const r = await fetch(url, { method: 'HEAD', redirect: 'follow', signal: AbortSignal.timeout(30000) });
    assertHttps(r.url);
    if (r.ok) { const n = parseInt(r.headers.get('content-length') || '0', 10); if (n > 0) return n; }
  } catch {}
  try {
    const r = await fetch(url, { headers: { Range: 'bytes=0-0' }, redirect: 'follow', signal: AbortSignal.timeout(30000) });
    assertHttps(r.url);
    const cr = r.headers.get('content-range');
    if (cr) { const m = cr.match(/\/(\d+)$/); if (m) return parseInt(m[1], 10); }
    if (r.status === 206) return parseInt(r.headers.get('content-length') || '0', 10);
  } catch {}
  return 0;
}

async function downloadSegment(job, segIdx) {
  const start = segIdx * job.segBytes;
  const end = Math.min(job.size - 1, start + job.segBytes - 1);
  const want = end - start + 1;
  const segPath = `${job.partial}.seg${String(segIdx).padStart(5, '0')}`;
  try { const st = await fsp.stat(segPath); if (st.size === want) return { skipped: true, bytes: 0 }; await fsp.rm(segPath, { force: true }); } catch {}
  let lastErr = '';
  for (let attempt = 0; attempt < 12; attempt++) {
    if (job.aborted) throw new Error('aborted');
    const url = job.urls[attempt % job.urls.length];
    let wrote = 0;
    const ac = new AbortController();
    let stallTimer = setTimeout(() => ac.abort(), 75000);
    const resetStall = () => { clearTimeout(stallTimer); stallTimer = setTimeout(() => ac.abort(), 75000); };
    try {
      const r = await fetch(url, { headers: { Range: `bytes=${start}-${end}` }, redirect: 'follow', signal: ac.signal });
      resetStall();
      assertHttps(r.url);
      if (r.status !== 206) throw new Error(`HTTP ${r.status} (expected 206) Range=${start}-${end}`);
      const cr = r.headers.get('content-range') || '';
      if (!cr.startsWith(`bytes ${start}-${end}/`)) throw new Error(`bad content-range ${cr}`);
      const fh = await fsp.open(segPath, 'w');
      const reader = r.body.getReader();
      try {
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          resetStall();
          if (wrote + value.length > want) throw new Error('segment overflow');
          await fh.write(Buffer.from(value), 0, value.length);
          wrote += value.length;
          job.fileDone += value.length; state.globalDone += value.length; state.lastDataAt = Date.now();
        }
      } finally {
        await fh.close().catch(() => {});
      }
      if (wrote !== want) throw new Error(`short segment ${wrote}/${want}`);
      return { skipped: false, bytes: wrote };
    } catch (e) {
      lastErr = e?.name === 'AbortError' ? 'stall/timeout' : (e?.message || String(e));
      await fsp.rm(segPath, { force: true }).catch(() => {});
      job.fileDone = Math.max(0, job.fileDone - wrote); state.globalDone = Math.max(0, state.globalDone - wrote);
      state.lastDataAt = Date.now();
      if (attempt < 11) await sleep(Math.min(30000, 1500 * Math.pow(1.6, attempt)));
    } finally { clearTimeout(stallTimer); }
  }
  throw new Error(`segment ${segIdx} failed after retries: ${lastErr}`);
}

async function mergeSegments(job) {
  const out = await fsp.open(job.finalTmp, 'w');
  try {
    for (let i = 0; i < job.segCount; i++) {
      const segPath = `${job.partial}.seg${String(i).padStart(5, '0')}`;
      const data = await fsp.readFile(segPath);
      await out.write(data, 0, data.length);
    }
  } finally { await out.close().catch(() => {}); }
  const st = await fsp.stat(job.finalTmp);
  if (job.size && st.size !== job.size) throw new Error(`merged size ${st.size} != ${job.size}`);
  await fsp.rename(job.finalTmp, job.dest);
  for (let i = 0; i < job.segCount; i++) await fsp.rm(`${job.partial}.seg${String(i).padStart(5, '0')}`, { force: true }).catch(() => {});
}

async function sha256File(file) {
  const h = crypto.createHash('sha256');
  await new Promise((res, rej) => {
    const rs = fs.createReadStream(file);
    rs.on('error', rej); rs.on('data', c => h.update(c)); rs.on('end', res);
  });
  return h.digest('hex');
}

const state = { globalDone: 0, globalTotal: 0, lastDataAt: Date.now(), completedFiles: 0, totalFiles: files.length, start: null, lastReportAt: Date.now(), lastReportDone: 0, active: 0, initialDone: null };
const activeJobs = new Map();

async function processFile(spec) {
  const dest = safeDest(destDir, spec.dest);
  await fsp.mkdir(path.dirname(dest), { recursive: true });
  await ensureRealInside(destDir, dest);
  let size = spec.size || await fileSize(spec.urls[0]);
  if (!size) throw new Error(`cannot determine size for ${spec.dest}`);
  const existing = await fsp.stat(dest).catch(() => null);
  if (existing && existing.size === size) {
    const h = await sha256File(dest);
    if (h !== spec.sha256) { await fsp.rm(dest, { force: true }).catch(() => {}); throw new Error(`existing ${spec.dest} sha256 mismatch ${h}`); }
    state.globalDone += size; state.globalTotal += size; state.completedFiles++;
    log(`[SKIP] ${spec.dest} already complete (${fmt(size)})`);
    return;
  }
  const partial = dest + '.part';
  const finalTmp = dest + '.merge';
  const segBytes = SEG_MB * 1048576;
  const segCount = Math.ceil(size / segBytes);
  let already = 0;
  for (let i = 0; i < segCount; i++) {
    const p = `${partial}.seg${String(i).padStart(5, '0')}`;
    try { const st = await fsp.stat(p); if (st.size === Math.min(segBytes, size - i * segBytes)) already += st.size; } catch {}
  }
  const job = {
    dest, partial, finalTmp, size, segBytes, segCount, urls: spec.urls, conns: spec.conns || CONNS,
    fileDone: already, lastDataAt: Date.now(), aborted: false, doneSegs: 0, name: path.basename(dest),
  };
  activeJobs.set(dest, job);
  state.globalTotal += size;
  state.globalDone += already;
  log(`[START] ${spec.dest} size=${fmt(size)} segs=${segCount} resume=${fmt(already)} conns=${job.conns}`);
  const queue = [];
  for (let i = 0; i < segCount; i++) {
    const p = `${partial}.seg${String(i).padStart(5, '0')}`;
    let ok = false;
    try { const st = await fsp.stat(p); const want = Math.min(segBytes, size - i * segBytes); if (st.size === want) { ok = true; job.doneSegs++; } } catch {}
    if (!ok) queue.push(i);
  }
  let idx = 0; let failed = null;
  const worker = async () => {
    for (;;) {
      if (failed) return;
      const my = idx++;
      if (my >= queue.length) return;
      state.active++;
      try { await downloadSegment(job, queue[my]); job.doneSegs++; } catch (e) { failed = failed || e; return; } finally { state.active--; }
    }
  };
  const workers = Array.from({ length: Math.min(job.conns, queue.length || 1) }, () => worker());
  await Promise.all(workers);
  activeJobs.delete(dest);
  if (failed) throw failed;
  log(`[MERGE] ${spec.dest} merging ${segCount} segments...`);
  await mergeSegments(job);
  log(`[HASH] ${spec.dest} verifying sha256...`);
  const h = await sha256File(dest);
  if (h !== spec.sha256) { await fsp.rm(dest, { force: true }).catch(() => {}); throw new Error(`sha256 mismatch for ${spec.dest}: got ${h}, want ${spec.sha256}`); }
  state.completedFiles++;
  log(`[DONE] ${spec.dest} (${fmt(size)})`);
}

const reporter = setInterval(() => {
  const now = Date.now();
  if (state.start === null && state.globalDone > 0) { state.start = now; state.initialDone = state.globalDone; state.lastReportDone = state.globalDone; }
  const elapsed = state.start ? Math.max((now - state.start) / 1000, 0.001) : 0;
  const avgSpeed = state.start ? (state.globalDone - state.initialDone) / elapsed : 0;
  const windowSpeed = (state.globalDone - state.lastReportDone) / Math.max((now - state.lastReportAt) / 1000, 0.001);
  state.lastReportAt = now; state.lastReportDone = state.globalDone;
  const pct = state.globalTotal ? state.globalDone / state.globalTotal * 100 : 0;
  const remaining = Math.max(0, state.globalTotal - state.globalDone);
  const eta = windowSpeed > 0 ? remaining / windowSpeed : 0;
  const parts = [];
  for (const j of activeJobs.values()) {
    const jp = j.fileDone / j.size * 100;
    parts.push(`${j.name} ${jp.toFixed(1)}% ${fmt(j.fileDone)}/${fmt(j.size)} segs=${j.doneSegs}/${j.segCount}`);
  }
  out(`[PROGRESS ${state.completedFiles}/${state.totalFiles}] ${pct.toFixed(1)}% ${fmt(state.globalDone)}/${fmt(state.globalTotal)} avg=${mib(avgSpeed)}MiB/s now=${mib(windowSpeed)}MiB/s ETA=${(eta/60).toFixed(1)}min active=${state.active}` + (parts.length ? ' | ' + parts.join(' | ') : ''));
  if (now - state.lastDataAt > 180000) { log('WATCHDOG: no data for 180s, aborting all jobs'); for (const j of activeJobs.values()) j.aborted = true; process.exit(2); }
}, 4000);

try {
  for (const spec of files) {
    spec.urls = spec.urls || (spec.url ? [spec.url] : []);
    if (!spec.urls.length) throw new Error('no url for ' + spec.dest);
    if (!/^[0-9a-fA-F]{64}$/.test(String(spec.sha256 || ''))) throw new Error('sha256 is required for ' + spec.dest);
    for (const url of spec.urls) assertHttps(url);
    const expectedSize = Number(spec.size);
    if (!Number.isSafeInteger(expectedSize) || expectedSize <= 0) throw new Error('valid size is required for ' + spec.dest);
    safeDest(destDir, spec.dest);
  }
  let next = 0;
  const runner = async () => {
    for (;;) {
      const i = next++;
      if (i >= files.length) return;
      await processFile(files[i]);
    }
  };
  const results = await Promise.allSettled(Array.from({ length: Math.min(parallel, files.length) }, () => runner()));
  const failed = results.find(r => r.status === 'rejected');
  if (failed) throw failed.reason;
  clearInterval(reporter);
  log(`[ALL DONE] ${state.completedFiles}/${state.totalFiles} files, ${fmt(state.globalDone)}`);
} catch (e) {
  clearInterval(reporter);
  log(`[FAILED] ${e?.stack || e}`);
  process.exitCode = 1;
}
