// e2e screenshot + console check for AOMAN web UI
import { spawn, spawnSync } from 'node:child_process';
import { writeFileSync, mkdirSync, mkdtempSync, rmSync, existsSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import path from 'node:path';

const EDGE = process.env.AOMAN_EDGE || 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const OUT = process.env.AOMAN_SHOTS_DIR || path.resolve('build', 'shots');
const TASK_KILL = path.join(path.parse(process.execPath).root, 'Windows', 'System32', 'taskkill.exe');
const rawUrl = process.argv[2] || 'http://127.0.0.1:17900';
const token = process.env.AOMAN_TOKEN || '';
const TARGET_URL = token && !rawUrl.includes('#') ? `${rawUrl}/#token=${encodeURIComponent(token)}` : rawUrl;
mkdirSync(OUT, { recursive: true });

async function freePort() {
  return await new Promise((resolve, reject) => {
    const srv = createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const port = srv.address().port;
      srv.close(() => resolve(port));
    });
  });
}

const PORT = await freePort();
const PROFILE = mkdtempSync(path.join(tmpdir(), 'aoman-edge-'));
const allowOrigin = `http://127.0.0.1:${PORT}`;
if (!existsSync(EDGE)) throw new Error('Microsoft Edge not found: ' + EDGE);

const edge = spawn(EDGE, [
  '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run', '--no-default-browser-check',
  '--autoplay-policy=no-user-gesture-required',
  `--remote-debugging-port=${PORT}`, '--remote-debugging-address=127.0.0.1',
  `--remote-allow-origins=${allowOrigin}`,
  `--user-data-dir=${PROFILE}`,
  '--window-size=1440,900', '--force-device-scale-factor=1', 'about:blank',
], { stdio: 'ignore' });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function getTarget() {
  let lastError = null;
  for (let i = 0; i < 60; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json();
      const p = list.find((t) => t.type === 'page');
      if (p) {
        const wsUrl = new URL(p.webSocketDebuggerUrl);
        if (wsUrl.hostname !== '127.0.0.1' || Number(wsUrl.port) !== PORT) throw new Error('unexpected CDP target');
        return p;
      }
      lastError = new Error('CDP target list has no page');
    } catch (e) { lastError = e; }
    await sleep(250);
  }
  throw new Error('no page target: ' + (lastError && lastError.message ? lastError.message : String(lastError)));
}

let ws;
const pending = new Map();
let seq = 1;
const events = [];
function send(method, params = {}) {
  const id = seq++;
  ws.send(JSON.stringify({ id, method, params }));
  return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
}

async function main() {
  const target = await getTarget();
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      const { resolve, reject } = pending.get(m.id);
      pending.delete(m.id);
      if (m.error) reject(new Error(JSON.stringify(m.error))); else resolve(m.result);
    } else if (m.method === 'Runtime.exceptionThrown') {
      events.push('EXCEPTION: ' + JSON.stringify(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text));
    } else if (m.method === 'Runtime.consoleAPICalled' && (m.params.type === 'error' || m.params.type === 'warning')) {
      events.push(`CONSOLE-${m.params.type}: ` + m.params.args.map((a) => a.value ?? a.description ?? '').join(' '));
    } else if (m.method === 'Log.entryAdded' && m.params.entry.level === 'error') {
      events.push('LOG-ERROR: ' + m.params.entry.text);
    }
  };
  await send('Page.enable');
  await send('Runtime.enable');
  await send('Log.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  await send('Page.navigate', { url: TARGET_URL });
  await sleep(3500);
  const results = {};
  const pages = ['overview', 'studio', 'library', 'models', 'settings'];
  for (const p of pages) {
    await send('Runtime.evaluate', { expression: `document.querySelector('.nav-item[data-page="${p}"]').click()`, awaitPromise: true });
    await sleep(p === 'settings' ? 1600 : 900);
    const shot = await send('Page.captureScreenshot', { format: 'png' });
    writeFileSync(`${OUT}\\ui-${p}.png`, Buffer.from(shot.data, 'base64'));
    const info = await send('Runtime.evaluate', {
      expression: `JSON.stringify({
        title: document.querySelector('#pageTitle')?.textContent,
        activePage: [...document.querySelectorAll('.page')].find(x=>!x.classList.contains('hidden'))?.id,
        engine: document.querySelector('#sideEngineTitle')?.textContent,
        chip: document.querySelector('#engineChipText')?.textContent,
        pageH: document.querySelector('.page:not(.hidden)')?.scrollHeight,
        modelRows: document.querySelectorAll('#modelList .model-row').length,
        libItems: document.querySelectorAll('#libraryList .playlist-item').length,
        libVideoCount: document.querySelectorAll('#page-library video').length,
        playerHasSrc: !!document.querySelector('#libraryPlayer')?.getAttribute('data-src'),
        playerTitle: document.querySelector('#playerTitle')?.textContent,
        refZones: document.querySelectorAll('.ref-kind').length,
        aiBtn: !!document.querySelector('#aiOptimizeBtn'),
        confirmHidden: document.querySelector('#confirmModal')?.classList.contains('hidden'),
        toasts: [...document.querySelectorAll('.toast')].map(t=>t.textContent),
      })`,
      returnByValue: true,
    });
    results[p] = JSON.parse(info.result.value);
  }
  // library player interaction: click the second playlist item and verify single player switches
  await send('Runtime.evaluate', { expression: `document.querySelector('.nav-item[data-page="library"]').click()` });
  await sleep(700);
  const libClick = await send('Runtime.evaluate', {
    expression: `(() => {
      const items = [...document.querySelectorAll('#libraryList .playlist-item')];
      if (items.length > 1) items[1].click();
      const v = document.querySelector('#libraryPlayer');
      return JSON.stringify({items: items.length, selected: document.querySelectorAll('.playlist-item.active').length, title: document.querySelector('#playerTitle').textContent, srcTail: (v.getAttribute('data-src')||'').slice(-24), paused: v.paused, videoCount: document.querySelectorAll('#page-library video').length});
    })()`,
    returnByValue: true,
  });
  results.libraryPlayer = JSON.parse(libClick.result.value);
  await sleep(1500);
  const playCheck = await send('Runtime.evaluate', {
    expression: `(() => {
      const v = document.querySelector('#libraryPlayer');
      return JSON.stringify({currentTime: Number(v.currentTime.toFixed(2)), paused: v.paused, readyState: v.readyState, error: v.error ? v.error.code : null, duration: Number.isFinite(v.duration) ? Number(v.duration.toFixed(2)) : null, currentSrcTail: (v.currentSrc||'').slice(-26)});
    })()`,
    returnByValue: true,
  });
  results.libraryPlayback = JSON.parse(playCheck.result.value);
  const shotLib = await send('Page.captureScreenshot', { format: 'png' });
  writeFileSync(`${OUT}\\ui-library-player.png`, Buffer.from(shotLib.data, 'base64'));

  // template + custom confirm + undo checks on studio
  await send('Runtime.evaluate', { expression: `document.querySelector('.nav-item[data-page="studio"]').click()` });
  await sleep(500);
  await send('Runtime.evaluate', { expression: `document.querySelector('[data-template="ref"]').click()` });
  await sleep(400);
  const refLen = await send('Runtime.evaluate', { expression: `document.querySelector('#prompt').value.length`, returnByValue: true });
  await send('Runtime.evaluate', { expression: `document.querySelector('[data-template="long15"]').click()` });
  await sleep(350);
  const confirmState = await send('Runtime.evaluate', {
    expression: `JSON.stringify({visible: !document.querySelector('#confirmModal').classList.contains('hidden'), title: document.querySelector('#confirmTitle').textContent, message: document.querySelector('#confirmMessage').textContent, promptStillRef: document.querySelector('#prompt').value.length === ${refLen.result.value}})`,
    returnByValue: true,
  });
  results.confirm = JSON.parse(confirmState.result.value);
  const shotConfirm = await send('Page.captureScreenshot', { format: 'png' });
  writeFileSync(`${OUT}\\ui-confirm-dialog.png`, Buffer.from(shotConfirm.data, 'base64'));
  await send('Runtime.evaluate', { expression: `document.querySelector('#confirmOk').click()` });
  await sleep(450);
  const extraCheck = await send('Runtime.evaluate', {
    expression: `(() => {
      const tpls = [...document.querySelectorAll('[data-template]')].map(b => b.dataset.template);
      const p = document.querySelector('#prompt').value;
      const fFrames = document.querySelector('#fFrames');
      const has362 = [...fFrames.options].some(o => o.value === '362');
      fFrames.value = '362';
      fFrames.dispatchEvent(new Event('change'));
      const longNote = document.querySelector('#createNote').textContent;
      const longDisabled = document.querySelector('#generateBtn').disabled;
      return JSON.stringify({tpls, long15Len: p.length, long15Start: p.slice(0, 18), long15Beats: p.split('||').length, has362, longNote, longDisabled, sub: document.querySelector('#createSub').textContent, undoVisible: !document.querySelector('#undoPromptBtn').classList.contains('hidden'), confirmHiddenAfter: document.querySelector('#confirmModal').classList.contains('hidden')});
    })()`,
    returnByValue: true,
  });
  results.long15 = JSON.parse(extraCheck.result.value);
  const shot3 = await send('Page.captureScreenshot', { format: 'png' });
  writeFileSync(`${OUT}\\ui-studio-long15.png`, Buffer.from(shot3.data, 'base64'));
  await send('Runtime.evaluate', { expression: `document.querySelector('#undoPromptBtn').click()` });
  await sleep(250);
  const undoCheck = await send('Runtime.evaluate', {
    expression: `JSON.stringify({restoredLen: document.querySelector('#prompt').value.length, refLen: ${refLen.result.value}, undoHidden: document.querySelector('#undoPromptBtn').classList.contains('hidden'), refZones: document.querySelectorAll('.ref-kind').length, zoneIds: [...document.querySelectorAll('.ref-kind')].map(z=>z.dataset.kind)})`,
    returnByValue: true,
  });
  results.undo = JSON.parse(undoCheck.result.value);
  const shot2 = await send('Page.captureScreenshot', { format: 'png' });
  writeFileSync(`${OUT}\\ui-studio-template.png`, Buffer.from(shot2.data, 'base64'));
  console.log(JSON.stringify({ results, events }, null, 2));
}

try {
  await main();
} catch (e) {
  console.error('SHOT-ERROR', e);
  process.exitCode = 1;
} finally {
  try { ws && ws.close(); } catch (e) { /* ignore */ }
  await sleep(200);
  try { spawnSync(TASK_KILL, ['/PID', String(edge.pid), '/T', '/F'], { stdio: 'ignore' }); } catch (e) { /* ignore */ }
  await sleep(400);
  try { rmSync(PROFILE, { recursive: true, force: true }); } catch (e) { /* ignore */ }
}
process.exit(process.exitCode || 0);
