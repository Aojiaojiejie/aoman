// Fetch safetensors header and save full JSON including __metadata__, print selected info.
import fs from 'node:fs';
import path from 'node:path';

const ALLOWED_HOSTS = new Set(['huggingface.co', 'hf-mirror.com', 'www.modelscope.cn', 'modelscope.cn', 'api.github.com', 'github.com']);
const LOGS_DIR = path.resolve(process.env.AOMAN_LOGS_DIR || 'logs');
const [rawUrl, rawName, ...patterns] = process.argv.slice(2);
if (!rawUrl || !rawName) {
  console.error('usage: node inspect_header.mjs <https url> <name> [patterns...]');
  process.exit(2);
}
if (!/^[A-Za-z0-9._-]+$/.test(rawName) || rawName === '.' || rawName === '..') throw new Error('invalid name');
let initial;
try { initial = new URL(rawUrl); } catch { throw new Error('invalid url'); }
if (initial.protocol !== 'https:' || !ALLOWED_HOSTS.has(initial.hostname)) throw new Error('host not allowed: ' + initial.hostname);

async function fetchRange(url, range, cap) {
  const res = await fetch(url, { headers: { Range: range }, redirect: 'follow', signal: AbortSignal.timeout(120000) });
  let finalUrl;
  try { finalUrl = new URL(res.url); } catch { throw new Error('invalid redirect url'); }
  if (finalUrl.protocol !== 'https:' || !ALLOWED_HOSTS.has(finalUrl.hostname)) throw new Error('redirect host not allowed: ' + finalUrl.hostname);
  if (res.status !== 200 && res.status !== 206) throw new Error('status ' + res.status);
  const buf = Buffer.from(await res.arrayBuffer());
  if (buf.length > cap) throw new Error('response too large');
  return buf;
}

const b = await fetchRange(rawUrl, 'bytes=0-7', 64);
if (b.length < 8) throw new Error('short first range');
const len = Number(b.readBigUInt64LE(0));
if (!len || len > 200 * 1024 * 1024) throw new Error('implausible header length');
const hb = await fetchRange(rawUrl, `bytes=8-${8 + len - 1}`, 200 * 1024 * 1024);
const header = JSON.parse(hb.toString('utf8'));
if (!header || typeof header !== 'object' || Array.isArray(header)) throw new Error('invalid header json');
fs.mkdirSync(LOGS_DIR, { recursive: true });
const out = path.join(LOGS_DIR, `${rawName}.full.header.json`);
fs.writeFileSync(out, JSON.stringify(header));
const meta = header.__metadata__ || {};
console.log(rawName, 'metaKeys', Object.keys(meta).length, 'meta', JSON.stringify(meta).slice(0, 2000));
const keys = Object.keys(header).filter(k => k !== '__metadata__');
console.log('total keys', keys.length);
const pats = patterns.length ? patterns : ['blocks.0.', 'blocks.25.', 'blocks.49.', 'final_layer', 'condition_proj', 'token_refiner', 'ref', 'adaln'];
for (const p of pats) {
  const ks = keys.filter(k => k.includes(p)).slice(0, 30);
  console.log('--', p, 'count', keys.filter(k => k.includes(p)).length);
  for (const k of ks) console.log('  ', k, header[k].dtype, JSON.stringify(header[k].shape), JSON.stringify(header[k]).slice(0, 140));
}
