// Fetch only the safetensors header (via HTTP Range) to inspect tensor keys without downloading weights.
import fs from 'node:fs';
import path from 'node:path';

const ALLOWED_HOSTS = new Set(['huggingface.co', 'hf-mirror.com', 'www.modelscope.cn', 'modelscope.cn', 'api.github.com', 'github.com']);
const LOGS_DIR = path.resolve(process.env.AOMAN_LOGS_DIR || 'logs');
const manifest = process.argv[2];
if (!manifest) {
  console.error('usage: node peek.mjs <manifest.json> [outDir]');
  process.exit(2);
}
const outDir = path.resolve(process.argv[3] || LOGS_DIR);
if (outDir !== LOGS_DIR && !outDir.startsWith(LOGS_DIR + path.sep)) throw new Error('outDir must stay inside ' + LOGS_DIR);
fs.mkdirSync(outDir, { recursive: true });
const urls = JSON.parse(fs.readFileSync(manifest, 'utf8'));
if (!Array.isArray(urls)) throw new Error('manifest must be an array');

function checkUrl(raw) {
  let parsed;
  try { parsed = new URL(raw); } catch { throw new Error('invalid url'); }
  if (parsed.protocol !== 'https:' || !ALLOWED_HOSTS.has(parsed.hostname)) throw new Error('host not allowed: ' + parsed.hostname);
}

async function fetchRange(url, range, cap, timeoutMs) {
  const res = await fetch(url, { headers: { Range: range }, redirect: 'follow', signal: AbortSignal.timeout(timeoutMs) });
  let finalUrl;
  try { finalUrl = new URL(res.url); } catch { throw new Error('invalid redirect url'); }
  if (finalUrl.protocol !== 'https:' || !ALLOWED_HOSTS.has(finalUrl.hostname)) throw new Error('redirect host not allowed: ' + finalUrl.hostname);
  if (res.status !== 206 && res.status !== 200) throw new Error('status ' + res.status);
  const buf = Buffer.from(await res.arrayBuffer());
  if (buf.length > cap) throw new Error('response too large');
  return buf;
}

for (const item of urls) {
  try {
    const name = String(item.name || '');
    if (!/^[A-Za-z0-9._-]+$/.test(name) || name === '.' || name === '..') throw new Error('invalid name');
    checkUrl(item.url);
    const b = await fetchRange(item.url, 'bytes=0-7', 64, 60000);
    if (b.length < 8) throw new Error('short first range ' + b.length);
    const len = Number(b.readBigUInt64LE(0));
    if (!len || len > 200 * 1024 * 1024) throw new Error('implausible header length ' + len);
    console.log(name, 'headerLen', len);
    const hb = await fetchRange(item.url, `bytes=8-${8 + len - 1}`, 200 * 1024 * 1024, 120000);
    const header = JSON.parse(hb.toString('utf8'));
    if (!header || typeof header !== 'object' || Array.isArray(header)) throw new Error('invalid header json');
    delete header.__metadata__;
    const keys = Object.keys(header);
    const out = path.join(outDir, `${name}.header.json`);
    fs.writeFileSync(out, JSON.stringify(header));
    console.log(name, 'keys', keys.length);
    const prefixes = {};
    for (const k of keys) { const p = k.split('.')[0] + (k.split('.')[1] ? '.' + k.split('.')[1] : ''); prefixes[p] = (prefixes[p] || 0) + 1; }
    console.log(name, 'prefixes', JSON.stringify(prefixes).slice(0, 1200));
    const hits = {};
    for (const pat of ['ref', 'block', 'blocks.25', 'blocks.49', 'blocks.50', 'lora', 'adaln', 'embed', 'video', 'audio', 'patch']) {
      hits[pat] = keys.filter(k => k.toLowerCase().includes(pat)).length;
    }
    console.log(name, 'hits', JSON.stringify(hits));
    console.log(name, 'sample', keys.slice(0, 15).join(' | '));
    console.log(name, 'tail', keys.slice(-10).join(' | '));
  } catch (e) { console.log(item.name, 'ERROR', e.message); }
}
