/* 傲慢 AOMAN · 前端交互 */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const API_TOKEN = (() => {
  const match = location.hash.match(/(?:^#|&)token=([^&]+)/);
  if (!match) return '';
  try { return decodeURIComponent(match[1]); } catch (e) { return ''; }
})();

function authHeaders(extra) {
  const headers = Object.assign({}, extra || {});
  if (API_TOKEN) headers['X-Aoman-Token'] = API_TOKEN;
  return headers;
}

function mediaUrl(url, extraQuery) {
  if (!url) return url;
  const raw = String(url);
  // 只给站内媒体接口附加会话令牌，避免把令牌拼到外部或异常地址上。
  if (!raw.startsWith('/api/media/') || raw.startsWith('//')) return raw;
  const parts = [];
  if (extraQuery) parts.push(String(extraQuery).replace(/^\?/, ''));
  if (API_TOKEN) parts.push('token=' + encodeURIComponent(API_TOKEN));
  if (!parts.length) return raw;
  return raw + (raw.includes('?') ? '&' : '?') + parts.join('&');
}

const state = {
  page: 'overview',
  overview: null,
  engine: null,
  models: null,
  downloads: null,
  settings: null,
  settingsLoaded: false,
  jobs: [],
  library: [],
  currentJobId: null,
  librarySelected: null,
  refs: [],
  firstFrame: null,
  lastFrame: null,
  frameUploading: { first: false, last: false },
  uploading: 0,
  submitting: false,
  logsBusy: false,
  lastLogsAt: 0,
  offline: false,
  jobStatusCache: {},
  currentJobSeq: 0,
  initDone: false,
  modelsSig: '',
  worksSig: '',
  taskSig: '',
  librarySig: '',
  aiBusy: false,
  lastPromptSwap: null,
  engineDetailSig: '',
  engineSig: '',
  overviewStatsSig: '',
  studioNoteSig: '',
  logsSig: '',
  downloadSig: '',
  lastOverviewAt: 0,
  overviewModelsSig: '',
  overviewHwSig: '',
};

const PAGE_META = {
  overview: { title: '总览', eyebrow: 'AOMAN PRIVATE STUDIO' },
  studio: { title: '创作台', eyebrow: 'CREATE · MINIMAX H3' },
  library: { title: '片库', eyebrow: 'AOMAN ARCHIVE' },
  models: { title: '模型', eyebrow: 'MODEL PACK · LOW-VRAM' },
  settings: { title: '设置', eyebrow: 'SYSTEM CONFIG' },
};

const ENGINE_TEXT = { stopped: '引擎未启动', starting: '引擎启动中', loading: '模型加载中', running: '引擎就绪', error: '引擎异常' };
const ENGINE_DOT = { stopped: 'idle', starting: 'warn', loading: 'warn', running: 'ok', error: 'bad' };
const ENGINE_PILL = { stopped: 'idle', starting: 'warn', loading: 'warn', running: 'ok', error: 'bad' };
const JOB_TEXT = { preparing: '准备中', queued: '排队中', running: '生成中', completed: '已完成', failed: '失败' };
const JOB_PILL = { preparing: 'warn', queued: 'warn', running: 'warn', completed: 'ok', failed: 'bad' };

const TEMPLATES = {
  ref: `[Shot 1] 建立场景：镜头缓慢推近，主体站在画面中央，暖金色侧光勾出轮廓，背景轻微虚化，空气中有细微浮尘。
[Shot 2] At 00:02.500, 镜头切到近景，主体抬眼看镜头，嘴角微扬，动作自然连贯，保持统一的面部特征与服装质感。
(S1) says: <d>[Chinese] 这里写人物台词，可自由替换。</d>

overall_soundscape: 轻柔的室内环境声与稳定的空间混响。
non_diegetic_music: N/A`,
  t2v: `电影感镜头：清晨薄雾笼罩的山谷，镜头从低处缓慢抬升，掠过湿润的松林与远山，暖金色阳光穿透云层洒下光束。画面层次分明，空气透视自然，35mm 胶片质感，浅景深，镜头运动平稳。

overall_soundscape: 山风穿过树林的声音，远处隐约的鸟鸣。
non_diegetic_music: N/A`,
  flf: `镜头从起始画面平滑推进到结束画面：主体在画面中完成连续、自然的动作，构图与光线保持统一，运动节奏流畅。前景与背景的景深过渡自然，细节清晰稳定。

overall_soundscape: 与画面环境一致的自然环境音。
non_diegetic_music: N/A`,
  travel: `电影感旅拍镜头：清晨的云海在山脊之间缓慢流动，镜头沿木栈道低空跟拍，掠过被露水打湿的草坡与远方的雪山，暖金色晨光逐渐铺满山谷。广角与长焦交替，空气透视通透，35mm 胶片质感，色彩克制而浓郁。

overall_soundscape: 山风掠过草甸的沙沙声，远处溪流与零星鸟鸣。
non_diegetic_music: 轻柔的钢琴与弦乐渐入，节奏舒缓。`,
  cyber: `雨夜的赛博都市街口，霓虹灯牌在积水中拉出长长的倒影，镜头从水洼倒影缓慢上摇到撑伞行人的侧脸，雨滴在伞沿碎裂飞溅，远处全息广告牌流光闪烁。冷青色与品红色对比，浅景深，变形宽银幕质感，镜头轻微手持晃动。

overall_soundscape: 持续的城市雨声、远处车流与霓虹电流嗡鸣。
non_diegetic_music: 低沉的合成器脉冲，带复古电子律动。`,
  product: `棚拍产品广告：一瓶香水静置于黑色镜面台座中央，聚光灯从侧上方打下，光束中细微粉尘缓慢漂浮。镜头以 360 度缓慢环绕，液面折射出琥珀色光泽，背景渐暗，字幕空间留白。高级商业摄影质感，微距细节锐利，运镜平稳庄重。

overall_soundscape: 安静棚内的轻微空气声。
non_diegetic_music: 极简电子氛围音，低频沉稳。`,
  portrait: `人物情绪特写：年轻人站在老式窗边，午后斜阳透过纱帘落在脸上，睫毛与发丝边缘泛起金色轮廓光。镜头从手部动作缓慢上移到眼睛，眼神由沉思转为轻笑，背景书架与窗外树影虚化成柔和光斑。85mm 人像镜头质感，肤色自然，浅景深。

overall_soundscape: 窗外隐约的街道声与树叶摩擦声。
non_diegetic_music: 温暖的木吉他分解和弦。`,
  guofeng: `东方美学意境：雨后竹林雾气氤氲，一袭青衣的女子执伞立于石桥，水面泛起细密涟漪。镜头沿桥栏平移至人物背影，再缓缓抬升俯瞰整片竹林与远山，水墨般的留白与层次。自然光，低饱和青绿色调，画面工整克制。

overall_soundscape: 雨滴落在竹叶与水面上的清脆声响，远处古寺钟声一响。
non_diegetic_music: 古筝与箫的悠远旋律。`,
  long15: `[Shot 1] 建立场景：清晨薄雾笼罩的高山湖泊，镜头从湖面低处缓慢抬升，远山轮廓在金色晨光中逐渐清晰。 || [Shot 2] At 00:03.100, 镜头沿湖岸低空平移，掠过湿润的松林与栈道，水面泛起细碎金光。 || [Shot 3] At 00:07.100, 一只小船从画面左侧缓缓划入，船桨拨开晨雾与倒影，人物轮廓保持统一。 || [Shot 4] At 00:11.100, 镜头升向高空俯瞰全景，小船驶向湖心，群山与云海在晨光中铺开，光影自然延续。

overall_soundscape: 清晨湖面的微风、桨声与远处鸟鸣。
non_diegetic_music: 舒缓的弦乐渐强。`,
};

const UPLOAD_EXTS = {
  image: ['png', 'jpg', 'jpeg', 'webp', 'bmp'],
  video: ['mp4', 'mov', 'webm', 'mkv'],
  audio: ['wav', 'mp3', 'flac', 'm4a', 'ogg'],
};

const KIND_LABEL = { image: '图片', video: '视频', audio: '音频' };
const KIND_ICON = { image: '▧', video: '▶', audio: '♫' };
const REF_KINDS = ['image', 'video', 'audio'];
const KIND_UI = {
  image: { list: '#refListImage', count: '#refCountImage', zone: '#refZoneImage', add: '#refAddImage', input: '#refInputImage' },
  video: { list: '#refListVideo', count: '#refCountVideo', zone: '#refZoneVideo', add: '#refAddVideo', input: '#refInputVideo' },
  audio: { list: '#refListAudio', count: '#refCountAudio', zone: '#refZoneAudio', add: '#refAddAudio', input: '#refInputAudio' },
};

/* ---------- 工具函数 ---------- */
async function api(path, opts = {}) {
  const res = await fetch(path, { ...opts, headers: authHeaders(opts.headers) });
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  if (res.status === 401) throw new Error('身份验证失败，请重新打开傲慢桌面应用');
  if (!res.ok || (data && data.ok === false)) {
    throw new Error((data && data.error) || `请求失败（${res.status}）`);
  }
  return data || {};
}

function postJSON(path, body) {
  return api(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
}

function toast(msg, type = '') {
  const box = $('#toasts');
  if (!box) return;
  while (box.children.length >= 5) box.removeChild(box.firstChild);
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 200); }, 3600);
}

let confirmResolver = null;
function confirmDialog(opts = {}) {
  if (confirmResolver) closeConfirm(false);
  const modal = $('#confirmModal');
  $('#confirmTitle').textContent = opts.title || '确认操作';
  $('#confirmMessage').textContent = opts.message || '';
  $('#confirmIcon').textContent = opts.icon || '?';
  const ok = $('#confirmOk');
  ok.textContent = opts.okText || '确定';
  ok.className = `btn small ${opts.danger ? 'ghost danger' : 'primary'}`;
  $('#confirmCancel').textContent = opts.cancelText || '取消';
  modal.classList.remove('hidden');
  return new Promise((resolve) => { confirmResolver = resolve; });
}

function closeConfirm(result) {
  const modal = $('#confirmModal');
  if (!modal || modal.classList.contains('hidden')) return;
  modal.classList.add('hidden');
  const resolve = confirmResolver;
  confirmResolver = null;
  if (resolve) resolve(result);
}

function fmtSize(n) {
  n = Number(n) || 0;
  if (n >= 1024 ** 4) return (n / 1024 ** 4).toFixed(2) + ' TB';
  if (n >= 1024 ** 3) return (n / 1024 ** 3).toFixed(2) + ' GB';
  if (n >= 1024 ** 2) return (n / 1024 ** 2).toFixed(1) + ' MB';
  if (n >= 1024) return Math.round(n / 1024) + ' KB';
  return Math.round(n) + ' B';
}

function fmtDuration(sec) {
  const total = Math.max(0, Math.round(Number(sec) || 0));
  if (total < 60) return `${total} 秒`;
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return s ? `${h} 小时 ${m} 分 ${s} 秒` : `${h} 小时 ${m} 分`;
  return s ? `${m} 分 ${s} 秒` : `${m} 分`;
}

function dateOf(iso) {
  const t = new Date(iso).getTime();
  return Number.isFinite(t) ? t : 0;
}

function elapsedOf(iso) {
  const t = dateOf(iso);
  if (!t) return 0;
  return Math.max(0, Math.floor((Date.now() - t) / 1000));
}

function fmtDateTime(iso) {
  const t = dateOf(iso);
  if (!t) return '—';
  const d = new Date(t);
  const p = (x) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function durationLabel(frames, textOnly = true) {
  frames = Number(frames) || 0;
  const secs = frames / 24;
  if (textOnly) {
    if (Math.abs(secs - 3) < 0.6) return '约 3 秒';
    if (Math.abs(secs - 5) < 0.6) return '约 5 秒';
    if (Math.abs(secs - 209 / 24) < 0.4) return '约 9 秒';
    if (Math.abs(secs - 362 / 24) < 0.4) return '约 15 秒';
    return `约 ${secs.toFixed(1)} 秒`;
  }
  return `${durationLabel(frames, true)} · ${frames} 帧`;
}

function sizeLabel(size) {
  return String(size || '').replace('x', ' × ');
}

function shortGpu(name) {
  return String(name || '').replace(/^NVIDIA\s+/i, '').replace(/\s+GPU$/i, '');
}

function findJob(id) {
  return state.jobs.find((j) => j.id === id) || null;
}

function pickTaskJob() {
  if (state.currentJobId) {
    const j = findJob(state.currentJobId);
    if (j) return j;
  }
  return state.jobs[0] || null;
}

function kindFromFile(file) {
  const type = String(file.type || '').toLowerCase();
  if (type.startsWith('image/')) return 'image';
  if (type.startsWith('video/')) return 'video';
  if (type.startsWith('audio/')) return 'audio';
  const ext = (String(file.name || '').split('.').pop() || '').toLowerCase();
  for (const [kind, exts] of Object.entries(UPLOAD_EXTS)) if (exts.includes(ext)) return kind;
  return null;
}

function jobMetaTags(p) {
  const tags = [];
  if (p.size) tags.push(sizeLabel(p.size));
  if (p.frames) tags.push(`${p.frames} 帧`);
  if (p.steps) tags.push(`${p.steps} 步`);
  if (p.audio) tags.push(p.audio === 'generate' ? '有声' : '无声');
  if (p.seed !== undefined && p.seed !== null) tags.push(`种子 ${p.seed}`);
  return tags;
}

/* ---------- 导航 ---------- */
function go(page, opts = {}) {
  if (!PAGE_META[page]) page = 'overview';
  state.page = page;
  $$('.nav-item').forEach((b) => b.classList.toggle('active', b.dataset.page === page));
  $$('.page').forEach((p) => p.classList.toggle('hidden', p.id !== `page-${page}`));
  const meta = PAGE_META[page];
  $('#pageTitle').textContent = meta.title;
  $('#pageEyebrow').textContent = meta.eyebrow;
  const content = $('.content');
  if (content && !opts.keepScroll) content.scrollTop = 0;
  if (page === 'library' && !opts.skipLoad) loadLibrary();
  if (page === 'models') refreshModels();
  if (page === 'settings') loadLogs(true);
  if (page === 'studio') refreshJobsSoon();
}

/* ---------- 引擎 ---------- */
function applyEngine(engine, forceToast = false) {
  if (!engine) return;
  const prev = state.engine ? state.engine.state : null;
  state.engine = engine;
  const st = engine.state || 'stopped';
  const dotClass = ENGINE_DOT[st] || 'idle';
  const txt = ENGINE_TEXT[st] || '未知状态';
  const health = engine.health || {};

  let subText = `TELA · :${engine.port || 8765}`;
  if (st === 'running' && health && Number.isFinite(Number(health.vram_free_mb))) {
    subText += ` · 显存 ${(Number(health.vram_free_mb) / 1024).toFixed(1)} GB 可用`;
  }
  const chipText = st === 'running' ? `引擎就绪 · :${engine.port}` : txt;
  let btnText = '引擎已就绪';
  if (st === 'stopped' || st === 'error') btnText = '启动引擎';
  else if (st === 'starting' || st === 'loading') btnText = '加载中 · 查看';
  const badgeClass = `pill ${ENGINE_PILL[st] || 'idle'}`;
  const infoText = engine.pid ? `PID ${engine.pid} · :${engine.port}` : `:${engine.port} · ${txt}`;
  const rows = [
    ['状态', txt],
    ['进程', engine.pid ? `PID ${engine.pid}` : (engine.external ? '外部 tela 进程' : '—')],
    ['端口', `127.0.0.1:${engine.port || '—'}`],
    ['显存预算', engine.vramBudget ? String(engine.vramBudget) : '自动'],
    ['内存预算', engine.ramBudget ? String(engine.ramBudget) : '自动'],
    ['显存占用', Number.isFinite(Number(health.vram_free_mb)) && Number.isFinite(Number(health.vram_total_mb))
      ? `空闲 ${(health.vram_free_mb / 1024).toFixed(2)} / 总 ${(health.vram_total_mb / 1024).toFixed(2)} GB` : '—'],
    ['引擎路径', engine.exe || '—'],
    ['日志文件', engine.logPath || '—'],
  ];
  const detailSig = rows.map(([k, v]) => `${k}:${v}`).join('|');
  const sig = JSON.stringify([st, dotClass, txt, subText, chipText, btnText, badgeClass, infoText, detailSig]);
  if (sig !== state.engineSig) {
    state.engineSig = sig;
    const sideDot = $('#sideDot');
    if (sideDot) sideDot.className = `dot ${dotClass}`;
    const titleEl = $('#sideEngineTitle');
    if (titleEl) titleEl.textContent = txt;
    const subEl = $('#sideEngineSub');
    if (subEl) subEl.textContent = subText;
    const chipDot = $('#engineChip .dot');
    if (chipDot) chipDot.className = `dot ${dotClass}`;
    const chipTextEl = $('#engineChipText');
    if (chipTextEl) chipTextEl.textContent = chipText;
    const btn = $('#quickStartBtn');
    if (btn) {
      btn.disabled = false;
      btn.textContent = btnText;
    }
    const badge = $('#settingsEngineBadge');
    if (badge) {
      badge.className = badgeClass;
      badge.textContent = txt;
    }
    const info = $('#settingsEngineInfo');
    if (info) info.textContent = infoText;
    const detail = $('#settingsEngineDetail');
    if (detail && detailSig !== state.engineDetailSig) {
      state.engineDetailSig = detailSig;
      detail.innerHTML = rows.map(([k, v]) => `<div class="kv-row"><span class="k">${esc(k)}</span><span class="v" title="${esc(v)}">${esc(v)}</span></div>`).join('');
    }
  }

  if (st === 'error' && prev !== 'error') toast(`引擎异常：${engine.error || '请查看设置页日志'}`, 'bad');
  if (st === 'running' && prev && prev !== 'running') toast('模型加载完成，引擎已就绪', 'ok');
  if (forceToast) toast(st === 'error' ? (engine.error || '引擎启动失败') : '引擎状态已发送', st === 'error' ? 'bad' : 'ok');
}

async function startEngine() {
  try {
    const r = await postJSON('/api/engine/start', {});
    if (r.engine) applyEngine(r.engine);
    const st = r.engine && r.engine.state;
    if (st === 'error') toast(r.engine.error || '引擎启动失败', 'bad');
    else toast('正在启动 tela 引擎…');
  } catch (e) {
    toast(e.message, 'bad');
  }
}

async function stopEngine() {
  const ok = await confirmDialog({ title: '停止 tela 引擎？', message: '正在生成的任务会被中断，需要重新启动引擎才能继续创作。', okText: '停止引擎', cancelText: '继续运行', danger: true, icon: '■' });
  if (!ok) return;
  try {
    const r = await postJSON('/api/engine/stop', {});
    state.engine = r.engine || null;
    if (r.engine) applyEngine(r.engine);
    toast('引擎已停止');
  } catch (e) {
    toast(e.message, 'bad');
  }
}

async function restartEngine() {
  try {
    toast('正在重启引擎…');
    const r = await postJSON('/api/engine/restart', {});
    if (r.engine) applyEngine(r.engine);
  } catch (e) {
    toast(e.message, 'bad');
  }
}

async function freeVram() {
  try {
    await postJSON('/api/engine/free', {});
    toast('已向引擎发送释放缓存请求', 'ok');
  } catch (e) {
    toast(e.message, 'bad');
  }
}

/* ---------- 总览 ---------- */
function renderOverview(ov) {
  if (!ov) return;
  const gpu = (ov.hardware && ov.hardware.gpu) || null;
  const ram = (ov.hardware && ov.hardware.ram) || null;
  const disk = (ov.hardware && ov.hardware.disk) || {};
  const models = ov.models || {};
  const engine = ov.engine || {};
  const health = engine.health || {};

  const gpuName = gpu ? shortGpu(gpu.name) : '未检测到';
  const gpuTitle = gpu ? gpu.name : '';
  const gpuSub = gpu
    ? `${(gpu.totalMb / 1024).toFixed(1)} GB 显存${gpu.driver ? ` · 驱动 ${gpu.driver}` : ''}`
    : 'nvidia-smi 不可用';

  const budget = ov.settingsSummary && ov.settingsSummary.vramBudget;
  const vramText = budget ? `${String(budget).replace('gb', '')} GB 预算` : '自动';
  const vramSub = (engine.state === 'running' && Number.isFinite(Number(health.vram_free_mb)) && Number.isFinite(Number(health.vram_total_mb)))
    ? `引擎空闲 ${(health.vram_free_mb / 1024).toFixed(1)} / ${(health.vram_total_mb / 1024).toFixed(1)} GB`
    : '流式加载 · 低显存优化';

  const present = Number(models.present) || 0;
  const total = Number(models.total) || 0;
  const modelsText = total ? `${present}/${total}` : '—';
  const modelsSub = total
    ? (present === total ? `全部就绪 · 共 ${fmtSize(models.bytesTotal)}` : `缺失 ${total - present} 项 · 共 ${fmtSize(models.bytesTotal)}`)
    : '读取中…';

  const libText = String(ov.libraryCount ?? 0);
  const libSub = ov.activeCount > 0 ? `${ov.activeCount} 个任务进行中` : '本地输出 · 随时回看';

  const statsSig = JSON.stringify([gpuName, gpuTitle, gpuSub, vramText, vramSub, modelsText, modelsSub, libText, libSub]);
  if (statsSig !== state.overviewStatsSig) {
    state.overviewStatsSig = statsSig;
    const setText = (sel, val) => { const el = $(sel); if (el) el.textContent = val; };
    setText('#statGpu', gpuName);
    const gpuEl = $('#statGpu');
    if (gpuEl) gpuEl.title = gpuTitle;
    setText('#statGpuSub', gpuSub);
    setText('#statVram', vramText);
    setText('#statVramSub', vramSub);
    setText('#statModels', modelsText);
    setText('#statModelsSub', modelsSub);
    setText('#statLibrary', libText);
    setText('#statLibrarySub', libSub);
  }

  const modelBox = $('#overviewModels');
  if (modelBox && models.rows) {
    const modelSig = models.rows.map((r) => `${r.key}:${r.status}:${r.actual}:${r.expected}`).join('|');
    if (state.overviewModelsSig !== modelSig) {
      state.overviewModelsSig = modelSig;
      if (!models.rows.length) {
        modelBox.innerHTML = '<div class="muted">尚未读取到模型清单。</div>';
      } else {
        modelBox.innerHTML = models.rows.map((r) => {
          const ok = r.status === 'ok';
          const badge = ok ? '<span class="badge ok">就绪</span>' : (r.status === 'mismatch' ? '<span class="badge warn">大小不符</span>' : '<span class="badge bad">未找到</span>');
          return `<div class="model-mini">
            <span class="dot ${ok ? 'ok' : 'bad'}"></span>
            <span class="name" title="${esc(r.path || r.label)}">${esc(r.label)}</span>
            <span class="meta">${fmtSize(r.expected || 0)}</span>
            ${badge}
          </div>`;
        }).join('');
      }
    }
  }

  const hwBox = $('#overviewHardware');
  if (hwBox) {
    const st = engine.state || 'stopped';
    const rows = [
      ['引擎状态', `<span class="dot ${esc(ENGINE_DOT[st] || 'idle')} dot-gap"></span>${esc(ENGINE_TEXT[st] || st)}`, true],
      ['显卡', gpu ? shortGpu(gpu.name) : '未检测到'],
      ['显存', Number.isFinite(Number(health.vram_free_mb)) && Number.isFinite(Number(health.vram_total_mb))
        ? `空闲 ${(health.vram_free_mb / 1024).toFixed(1)} / ${(health.vram_total_mb / 1024).toFixed(1)} GB` : '—'],
      ['主机内存', ram ? `${((ram.totalMb - ram.usedMb) / 1024).toFixed(1)} GB 可用 / 共 ${(ram.totalMb / 1024).toFixed(1)} GB` : '—'],
      ['磁盘', disk.freeGb !== undefined ? `${disk.freeGb} GB 可用 / 共 ${disk.totalGb} GB` : '—'],
    ];
    const settings = state.settings || {};
    rows.push(['模型目录', settings.modelsDir || '—']);
    rows.push(['引擎端口', `:${engine.port || settings.telaPort || 8765}`]);
    if (engine.error) rows.push(['异常信息', engine.error]);
    const hwSig = rows.map(([k, v]) => `${k}:${v}`).join('|');
    if (hwSig !== state.overviewHwSig) {
      state.overviewHwSig = hwSig;
      hwBox.innerHTML = rows.map(([k, v, isHtml]) => `<div class="kv-row"><span class="k">${esc(k)}</span><span class="v" title="${esc(String(v).replace(/<[^>]+>/g, ''))}">${isHtml ? v : esc(v)}</span></div>`).join('');
    }
  }

  const works = $('#overviewWorks');
  if (works) {
    const items = ov.library || [];
    const sig = items.map((i) => `${i.id}:${i.title || ''}`).join('|');
    if (state.worksSig !== sig) {
      state.worksSig = sig;
      if (!items.length) {
        works.innerHTML = '<div class="muted">还没有作品。第一帧，等你落下。</div>';
      } else {
        works.innerHTML = items.slice(0, 6).map((it) => `
          <div class="recent-thumb" data-play-work="${esc(it.id)}" title="${esc(it.title || '')}">
            <span class="recent-play">▶</span>
            <span class="recent-name">${esc(it.title || '未命名作品')}</span>
          </div>`).join('');
      }
    }
  }
}

/* ---------- 创作台 ---------- */
function applyDefaultsToStudio() {
  if (!state.settings) return;
  const s = state.settings;
  const setVal = (sel, v) => { const el = $(sel); if (el && Array.from(el.options || []).some((o) => o.value === String(v))) el.value = String(v); };
  setVal('#fSize', s.defaultSize);
  setVal('#fFrames', s.defaultFrames);
  setVal('#fSteps', s.defaultSteps);
  setVal('#fAudio', s.defaultAudio);
}

function currentStudioParams() {
  return {
    size: $('#fSize').value,
    frames: Number($('#fFrames').value),
    steps: Number($('#fSteps').value),
    audio: $('#fAudio').value,
  };
}

function updateStudioNote() {
  const p = currentStudioParams();
  const subText = `${p.steps} 步 · ${sizeLabel(p.size)} · ${durationLabel(p.frames, true)} · ${p.audio === 'generate' ? '有声' : '无声'}`;
  const prompt = $('#prompt').value || '';
  const countText = `${prompt.length} / 20000`;
  const over = prompt.length > 20000;

  const engine = state.engine || { state: 'stopped' };
  const models = state.models || { present: 0, total: 0 };
  const missing = models.total - models.present;
  let text = '';
  let tone = '';
  let dotClass = 'ok';
  let disabled = false;
  if (!state.offline && engine.state === 'error') {
    text = `引擎异常：${engine.error || '请到设置页查看日志'}`; tone = 'bad'; dotClass = 'bad'; disabled = true;
  } else if (missing > 0) {
    text = `模型包不完整，缺少 ${missing} 个文件，请先到「模型」页补齐。`; tone = 'bad'; dotClass = 'bad'; disabled = true;
  } else if (engine.state === 'stopped' || state.offline) {
    text = '引擎尚未启动，请点击右上角「启动引擎」或到设置页启动。'; tone = 'warn'; dotClass = 'idle'; disabled = true;
  } else if (engine.state === 'starting' || engine.state === 'loading') {
    text = '引擎正在加载模型，可以先提交任务，后端会等待加载完成后自动开始。'; tone = 'warn'; dotClass = 'warn';
  } else {
    text = `引擎已就绪 · 本地 ${sizeLabel(p.size)} · 首次生成约需数分钟，请耐心等待。`; dotClass = 'ok';
  }
  if (state.uploading > 0) {
    text = '素材上传中，请稍候…'; tone = 'warn'; dotClass = 'warn'; disabled = true;
  }
  const vramBudget = String((state.settings && state.settings.vramBudget) || (state.overview && state.overview.settingsSummary && state.overview.settingsSummary.vramBudget) || '');
  const engineBusy = engine.state === 'running' || engine.state === 'starting' || engine.state === 'loading';
  if (p.frames === 362 && engineBusy && state.uploading === 0) {
    if (vramBudget !== '8gb') {
      text = '15 秒长视频需要 8 GB 显存预算：请到设置页把显存预算改为 8 GB 并重启引擎。'; tone = 'bad'; dotClass = 'bad'; disabled = true;
    } else {
      text = '15 秒长视频 · 124 帧窗口 × 4 分窗渲染，约需 7–10 分钟，请耐心等待。'; tone = 'warn'; dotClass = 'ok'; disabled = false;
    }
  }
  if (!prompt.trim()) {
    disabled = true;
    if (tone === '') { text = '写下一段创意描述，就可以开始了。'; dotClass = 'idle'; }
  }
  if (state.submitting) disabled = true;

  const noteClass = `create-note ${tone}`;
  const dotClassOut = `dot ${dotClass}`;
  const sig = JSON.stringify([subText, countText, over, text, noteClass, dotClassOut, disabled]);
  if (sig === state.studioNoteSig) return;
  state.studioNoteSig = sig;

  const sub = $('#createSub');
  if (sub) sub.textContent = subText;
  const count = $('#promptCount');
  if (count) {
    count.textContent = countText;
    count.classList.toggle('over', over);
  }
  const note = $('#createNote');
  if (note) {
    note.textContent = text;
    note.className = noteClass;
  }
  const dot = $('#createDot');
  if (dot) dot.className = dotClassOut;
  const btn = $('#generateBtn');
  if (btn) btn.disabled = disabled;
}

function renderRefs() {
  for (const kind of REF_KINDS) {
    const ui = KIND_UI[kind];
    const box = $(ui.list);
    const countEl = $(ui.count);
    const items = state.refs.filter((r) => r.kind === kind);
    if (countEl) {
      countEl.textContent = `${items.length} / 3`;
      countEl.classList.toggle('full', items.length >= 3);
    }
    if (!box) continue;
    box.innerHTML = items.map((r) => {
      const thumb = (kind === 'image' && r.url && !r.uploading)
        ? `<img src="${esc(mediaUrl(r.url))}" alt="">`
        : esc(KIND_ICON[kind] || '◇');
      const status = r.uploading ? '上传中…' : fmtSize(r.size);
      return `<div class="ref-item ${r.uploading ? 'uploading' : ''}">
        <div class="ref-thumb">${thumb}</div>
        <div class="ref-info">
          <div class="rn" title="${esc(r.name)}">${esc(r.name)}</div>
          <div class="rs">${esc(KIND_LABEL[kind])} · ${esc(status)}</div>
        </div>
        <button class="rm" data-ref-rm="${esc(r.localId)}" title="移除" type="button">✕</button>
      </div>`;
    }).join('');
  }
}

function renderFrameSlot(which) {
  const slot = $(which === 'first' ? '#firstFrameSlot' : '#lastFrameSlot');
  const item = which === 'first' ? state.firstFrame : state.lastFrame;
  if (!slot) return;
  const uploading = state.frameUploading[which];
  if (uploading) {
    slot.className = 'frame-slot';
    slot.innerHTML = '<span class="hint">正在上传…</span>';
    return;
  }
  if (item) {
    slot.className = 'frame-slot has-img';
    slot.innerHTML = `<img src="${esc(mediaUrl(item.url))}" alt="${esc(item.name)}">
      <button class="frame-rm" data-frame-rm="${which}" title="移除" type="button">✕</button>`;
    return;
  }
  slot.className = 'frame-slot';
  slot.innerHTML = `<button class="frame-add" type="button" data-frame-add="${which}">＋ 添加${which === 'first' ? '首' : '尾'}帧图片</button>`;
}

async function uploadFile(file, kind) {
  const url = `/api/upload?kind=${encodeURIComponent(kind)}&name=${encodeURIComponent(file.name)}`;
  const res = await fetch(url, {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/octet-stream' }),
    body: file,
  });
  if (res.status === 401) throw new Error('身份验证失败，请重新打开傲慢桌面应用');
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  if (!res.ok || !data || data.ok === false) {
    throw new Error((data && data.error) || `上传失败（${res.status}）`);
  }
  return data;
}

async function handleRefFiles(fileList, onlyKind) {
  const files = Array.from(fileList || []);
  for (const file of files) {
    const kind = kindFromFile(file);
    if (onlyKind && kind !== onlyKind) {
      toast(`这里只能添加${KIND_LABEL[onlyKind]}素材：${file.name}`, 'bad');
      continue;
    }
    if (!kind) { toast(`不支持的文件类型：${file.name}`, 'bad'); continue; }
    const counts = { image: 0, video: 0, audio: 0 };
    state.refs.forEach((r) => { counts[r.kind] = (counts[r.kind] || 0) + 1; });
    if (counts[kind] >= 3) { toast(`${KIND_LABEL[kind]}参考素材最多 3 个`, 'bad'); continue; }
    if (state.refs.length >= 9) { toast('参考素材总数最多 9 个', 'bad'); continue; }
    const localId = `r${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const entry = { localId, kind, name: file.name, size: file.size, uploading: true };
    state.refs.push(entry);
    state.uploading += 1;
    renderRefs();
    updateStudioNote();
    try {
      const data = await uploadFile(file, kind);
      Object.assign(entry, { stored: data.stored, name: data.name || file.name, size: data.size, url: data.url, uploading: false });
    } catch (e) {
      state.refs = state.refs.filter((r) => r !== entry);
      toast(`「${file.name}」上传失败：${e.message}`, 'bad');
    } finally {
      state.uploading = Math.max(0, state.uploading - 1);
      renderRefs();
      updateStudioNote();
    }
  }
}

async function handleFrameFile(which, file) {
  if (!file) return;
  if (kindFromFile(file) !== 'image') { toast('首尾帧仅支持图片', 'bad'); return; }
  state.frameUploading[which] = true;
  renderFrameSlot(which);
  try {
    const data = await uploadFile(file, 'image');
    const item = { stored: data.stored, name: data.name || file.name, size: data.size, url: data.url };
    if (which === 'first') state.firstFrame = item; else state.lastFrame = item;
  } catch (e) {
    toast(`上传失败：${e.message}`, 'bad');
  } finally {
    state.frameUploading[which] = false;
    renderFrameSlot(which);
  }
}

/* ---------- AI 提示词优化 ---------- */
async function aiOptimize() {
  if (state.aiBusy) return;
  const box = $('#prompt');
  const before = box.value || '';
  if (!before.trim()) { toast('先在创意描述里写几句想法，再让 AI 优化', 'bad'); return; }
  if (state.settings && state.settings.aiConfigured === false) {
    toast('请先到「设置 → AI 提示词优化」配置 DeepSeek API Key', 'warn');
    return;
  }
  const p = currentStudioParams();
  const btn = $('#aiOptimizeBtn');
  state.aiBusy = true;
  btn.disabled = true;
  btn.textContent = '✦ AI 优化中…';
  try {
    const r = await postJSON('/api/prompt/optimize', { prompt: before, size: p.size, frames: p.frames, steps: p.steps, audio: p.audio });
    const text = String(r.prompt || '').trim();
    if (!text) throw new Error('AI 未返回有效提示词');
    if ((box.value || '') !== before) {
      toast('AI 返回时你已修改输入，未覆盖新内容；请重新点击优化', 'warn');
      return;
    }
    state.lastPromptSwap = { before, after: text };
    $('#undoPromptBtn').classList.remove('hidden');
    box.value = text;
    updateStudioNote();
    toast(`提示词已由 ${r.model || 'deepseek-flash'} 优化，可点击「撤销上一次修改」恢复`, 'ok');
  } catch (e) {
    toast(e.message, 'bad');
  } finally {
    state.aiBusy = false;
    btn.disabled = false;
    btn.textContent = '✦ AI 优化提示词';
  }
}

function undoPromptSwap() {
  if (!state.lastPromptSwap) return;
  $('#prompt').value = state.lastPromptSwap.before;
  state.lastPromptSwap = null;
  $('#undoPromptBtn').classList.add('hidden');
  updateStudioNote();
  toast('已恢复优化前的提示词');
}

/* ---------- 任务 ---------- */
function renderTask() {
  const body = $('#taskBody');
  const badge = $('#taskBadge');
  if (!body || !badge) return;
  const job = pickTaskJob();
  if (!job) {
    badge.className = 'pill';
    badge.textContent = '空闲';
    const sig = 'empty';
    if (state.taskSig !== sig) {
      state.taskSig = sig;
      body.className = 'task-empty';
      body.innerHTML = '还没有任务。写下创意，点击「开始创作」。';
    }
    return;
  }
  const p = job.params || {};
  const st = job.status || 'preparing';
  let sig = `${job.id}:${st}:${job.error || ''}:${job.url || ''}`;
  if (st === 'running' || st === 'queued' || st === 'preparing') {
    sig += `:${Math.round(Number(job.progress) || 0)}:${Math.floor(elapsedOf(job.createdAt) / 5)}`;
  }
  if (state.taskSig === sig) return;
  state.taskSig = sig;

  badge.className = `pill ${JOB_PILL[st] || 'idle'}`;
  badge.textContent = JOB_TEXT[st] || st;
  body.className = '';

  const metaLine = jobMetaTags(p).map((c) => `<span class="tag">${esc(c)}</span>`).join('');

  if (st === 'completed' && job.url) {
    body.innerHTML = `
      <div class="task-head">
        <div>
          <div class="task-title">${esc(job.title || '未命名作品')}</div>
          <div class="task-sub">${esc(fmtDateTime(job.finishedAt || job.createdAt))}${job.durationS ? ` · 用时 ${esc(fmtDuration(job.durationS))}` : ''}</div>
        </div>
      </div>
      <video class="task-video" controls playsinline preload="metadata" src="${esc(mediaUrl(job.url))}"></video>
      <div class="lib-meta task-meta-gap">${metaLine}</div>
      <div class="task-actions">
        <button class="btn ghost small" type="button" data-play-work="${esc(job.id)}">在片库播放</button>
        <span class="hint">成片已保存到本地 data\outputs，无需下载</span>
      </div>`;
    return;
  }

  if (st === 'completed') {
    body.innerHTML = `
      <div class="task-head">
        <div>
          <div class="task-title">${esc(job.title || '未命名作品')}</div>
          <div class="task-sub">${esc(fmtDateTime(job.finishedAt || job.createdAt))}</div>
        </div>
      </div>
      <div class="task-error">任务已完成，但输出文件不可用，请重新创作。</div>`;
    return;
  }

  if (st === 'failed') {
    body.innerHTML = `
      <div class="task-head">
        <div>
          <div class="task-title">${esc(job.title || '未命名作品')}</div>
          <div class="task-sub">${esc(fmtDateTime(job.createdAt))} · ${esc(fmtDuration(elapsedOf(job.createdAt)))}</div>
        </div>
      </div>
      <div class="task-error">${esc(job.error || '生成失败，请稍后重试。')}</div>
      <div class="task-actions">
        <button class="btn ghost small" type="button" data-retry-job="1">重新提交当前参数</button>
      </div>`;
    return;
  }

  const progress = Math.max(0, Math.min(100, Number(job.progress) || 0));
  const barWidth = st === 'running' ? Math.max(2, progress) : 4;
  const elapsed = elapsedOf(job.createdAt);
  let statusLine = '正在准备任务…';
  if (st === 'queued') statusLine = '已提交至 tela 引擎，等待开始渲染…';
  if (st === 'running') statusLine = `视频渲染中 · ${Math.round(progress)}% · 已用 ${fmtDuration(elapsed)}`;
  if (st === 'preparing') statusLine = '等待引擎加载就绪（首次加载可能较久，请耐心等待）…';
  body.innerHTML = `
    <div class="task-head">
      <div>
        <div class="task-title">${esc(job.title || '未命名作品')}</div>
        <div class="task-sub">${esc(fmtDateTime(job.createdAt))}${p.refs && p.refs.length ? ` · ${p.refs.length} 个参考素材` : ''}</div>
      </div>
    </div>
    <div class="lib-meta">${metaLine}</div>
    <progress class="progress" max="100" value="${barWidth}"></progress>
    <div class="task-meta"><span>${esc(statusLine)}</span><span>${st === 'running' ? `${Math.round(progress)}%` : ''}</span></div>
    <div class="task-actions">
      <span class="hint">${st === 'preparing' ? '引擎加载期间可继续浏览，任务会自动推进。' : '关闭页面不会中断生成；完成后作品会出现在片库。'}</span>
    </div>`;
}

async function submitGeneration() {
  if (state.submitting) return;
  const prompt = ($('#prompt').value || '').trim();
  if (!prompt) { toast('请先写下创意描述', 'bad'); return; }
  if (prompt.length > 20000) { toast('提示词过长（上限 20000 字）', 'bad'); return; }
  if (state.uploading > 0) { toast('素材还在上传，请稍候', 'warn'); return; }
  if (state.offline) { toast('本地服务离线，正在重连，请稍候', 'bad'); return; }
  const models = state.models || {};
  if (!models.rows || !models.rows.length) { toast('模型信息尚未加载完成，请稍候', 'warn'); return; }
  if (models.rows.some((r) => r.status !== 'ok')) { toast('模型包不完整，请先到「模型」页补齐或校验', 'bad'); go('models'); return; }
  const engine = state.engine || {};
  if (engine.state === 'stopped') { toast('请先启动 tela 引擎', 'bad'); return; }
  if (engine.state === 'error') { toast(`引擎异常：${engine.error || '请查看设置页日志'}`, 'bad'); return; }

  const p = currentStudioParams();
  if (p.frames === 362) {
    const vram = String((state.settings && state.settings.vramBudget) || '');
    if (vram !== '8gb') {
      toast('15 秒长视频需要 8 GB 显存预算：请到设置页把显存预算改为 8 GB 并重启引擎', 'bad');
      return;
    }
  }
  const seedRaw = $('#fSeed').value;
  const seed = seedRaw === '' ? -1 : Number(seedRaw);
  if (!Number.isInteger(seed) || (seed !== -1 && (seed < 0 || seed > 2147483647))) {
    toast('种子必须是 -1 或 0–2147483647 的整数', 'bad');
    return;
  }
  const refs = state.refs
    .filter((r) => !r.uploading && r.stored)
    .slice()
    .sort((a, b) => ({ image: 0, video: 1, audio: 2 }[a.kind] - { image: 0, video: 1, audio: 2 }[b.kind]))
    .map((r) => ({ kind: r.kind, stored: r.stored, name: r.name }));
  const payload = { prompt, size: p.size, frames: p.frames, steps: p.steps, seed, audio: p.audio, refs };
  if (state.firstFrame && !state.frameUploading.first) payload.first_frame = { stored: state.firstFrame.stored, name: state.firstFrame.name };
  if (state.lastFrame && !state.frameUploading.last) payload.last_frame = { stored: state.lastFrame.stored, name: state.lastFrame.name };

  state.submitting = true;
  const btn = $('#generateBtn');
  btn.disabled = true;
  btn.textContent = '正在提交…';
  updateStudioNote();
  try {
    const r = await postJSON('/api/generate', payload);
    if (r.job) {
      state.currentJobId = r.job.id;
      state.jobs = [r.job, ...state.jobs.filter((j) => j.id !== r.job.id)];
      state.jobStatusCache[r.job.id] = r.job.status;
      state.taskSig = '';
      renderTask();
      toast('任务已提交，正在等待引擎开始渲染', 'ok');
    }
  } catch (e) {
    toast(e.message, 'bad');
  } finally {
    state.submitting = false;
    btn.textContent = '开始创作';
    updateStudioNote();
  }
}

function refreshJobsSoon() {
  setTimeout(() => { pollTick(); }, 50);
}

function applyJobs(jobs) {
  const prevCache = state.jobStatusCache || {};
  const nextCache = {};
  let completedNow = null;
  const wasBusy = (state.jobs || []).some((j) => j.status === 'preparing' || j.status === 'queued' || j.status === 'running');
  for (const j of jobs || []) {
    nextCache[j.id] = j.status;
    if (prevCache[j.id] && prevCache[j.id] !== 'completed' && j.status === 'completed') completedNow = j;
  }
  state.jobStatusCache = nextCache;
  state.jobs = jobs || [];
  const stillBusy = state.jobs.some((j) => j.status === 'preparing' || j.status === 'queued' || j.status === 'running');
  if (wasBusy && !stillBusy) state.lastOverviewAt = 0;
  if (completedNow) {
    toast('作品创作完成，已收入片库', 'ok');
    state.lastOverviewAt = 0;
    if (state.page === 'library') loadLibrary();
    else state.librarySig = '';
  }
  renderTask();
}

/* ---------- 片库播放器 ---------- */
async function loadLibrary() {
  try {
    const r = await api('/api/library');
    state.library = r.items || [];
    renderLibrary();
  } catch (e) {
    // 轮询会处理离线提示
  }
}

function updatePlayerInfo(item) {
  const p = item.params || {};
  $('#playerTitle').textContent = item.title || '未命名作品';
  const tags = jobMetaTags(p);
  tags.push(fmtSize(item.fileSize || 0));
  tags.push(fmtDateTime(item.finishedAt || item.createdAt));
  if (item.durationS) tags.push(`耗时 ${fmtDuration(item.durationS)}`);
  $('#playerMeta').innerHTML = tags.map((t) => `<span class="tag">${esc(t)}</span>`).join('');
  const promptEl = $('#playerPrompt');
  const promptText = String(item.prompt || '');
  promptEl.textContent = promptText;
  promptEl.classList.toggle('hidden', !promptText);
  $('#playerTime').textContent = '';
}

function resetLibraryPlayer() {
  state.librarySelected = null;
  const v = $('#libraryPlayer');
  if (v) {
    try { v.pause(); } catch (e) { /* ignore */ }
    v.removeAttribute('src');
    v.removeAttribute('data-src');
    try { v.load(); } catch (e) { /* ignore */ }
    v.classList.add('hidden');
  }
  const empty = $('#playerEmpty');
  if (empty) empty.classList.remove('hidden');
  const title = $('#playerTitle');
  if (title) title.textContent = '未选择作品';
  const time = $('#playerTime');
  if (time) time.textContent = '';
  const meta = $('#playerMeta');
  if (meta) meta.innerHTML = '';
  const promptEl = $('#playerPrompt');
  if (promptEl) { promptEl.textContent = ''; promptEl.classList.add('hidden'); }
}

function markPlaylistActive() {
  $$('.playlist-item').forEach((el) => el.classList.toggle('active', el.dataset.playWork === state.librarySelected));
}

function selectLibraryItem(id, autoplay) {
  const item = (state.library || []).find((x) => x.id === id);
  if (!item || !item.url) return;
  state.librarySelected = id;
  const v = $('#libraryPlayer');
  const empty = $('#playerEmpty');
  if (!v) return;
  if (empty) empty.classList.add('hidden');
  v.classList.remove('hidden');
  const src = mediaUrl(item.url);
  if (v.getAttribute('data-src') !== src) {
    v.setAttribute('data-src', src);
    v.src = src;
    v.load();
  } else if (autoplay) {
    try { v.currentTime = 0; } catch (e) { /* ignore */ }
  }
  if (autoplay) {
    const pr = v.play();
    if (pr && pr.catch) pr.catch(() => {});
  }
  updatePlayerInfo(item);
  markPlaylistActive();
}

function renderLibrary(force = false) {
  const items = state.library || [];
  const countLabel = $('#libraryCountLabel');
  if (countLabel) countLabel.textContent = items.length ? `共 ${items.length} 部本地作品` : '';
  const countBadge = $('#playlistCount');
  if (countBadge) countBadge.textContent = String(items.length);
  const sig = items.map((it) => `${it.id}:${it.title || ''}:${it.fileSize || ''}:${it.finishedAt || ''}`).join('|') + `#${items.length}`;
  if (!force && state.librarySig === sig) return;
  state.librarySig = sig;

  if (state.librarySelected && !items.some((x) => x.id === state.librarySelected)) {
    resetLibraryPlayer();
  } else if (!state.librarySelected) {
    resetLibraryPlayer();
  }

  const list = $('#libraryList');
  if (!list) return;
  if (!items.length) {
    list.innerHTML = '<div class="playlist-empty">片库还空着。<br>你的第一段影像，会出现在这里。</div>';
    const empty = $('#playerEmpty');
    if (empty) empty.textContent = '片库还没有作品，先去创作台生成一段视频吧';
    return;
  }
  list.innerHTML = items.map((it, idx) => {
    const p = it.params || {};
    const dur = Number(p.frames) ? `${(Number(p.frames) / 24).toFixed(1)} 秒` : '';
    const metaLine = [dur, fmtSize(it.fileSize || 0), fmtDateTime(it.finishedAt || it.createdAt)].filter(Boolean).join(' · ');
    return `<div class="playlist-item ${it.id === state.librarySelected ? 'active' : ''}" data-play-work="${esc(it.id)}" role="button" tabindex="0">
      <span class="pl-idx">${String(idx + 1).padStart(2, '0')}</span>
      <div class="pl-main">
        <div class="pl-title">${esc(it.title || '未命名作品')}</div>
        <div class="pl-meta">${esc(metaLine)}</div>
      </div>
      <button class="pl-del" type="button" data-del="${esc(it.id)}" title="删除作品">✕</button>
    </div>`;
  }).join('');

  if (!state.librarySelected) selectLibraryItem(items[0].id, false);
  else {
    markPlaylistActive();
    const cur = items.find((x) => x.id === state.librarySelected);
    if (cur) updatePlayerInfo(cur);
  }
}

async function playLibraryWork(id) {
  if (!id) return;
  if (state.page === 'library') {
    await loadLibrary();
  } else {
    go('library', { skipLoad: true });
    await loadLibrary();
  }
  if ((state.library || []).some((x) => x.id === id)) selectLibraryItem(id, true);
}

async function deleteWork(id) {
  const item = (state.library || []).find((x) => x.id === id) || (state.overview && (state.overview.library || []).find((x) => x.id === id));
  const ok = await confirmDialog({
    title: '删除这部作品？',
    message: `《${(item && item.title) || id}》及其本地视频文件会被永久移除，无法恢复。`,
    okText: '删除', cancelText: '保留', danger: true, icon: '✕',
  });
  if (!ok) return;
  let releasedPlayer = false;
  if (state.librarySelected === id) {
    // Windows 上播放器会占用 mp4 句柄：先停止并释放文件，再让后端删除。
    const v = $('#libraryPlayer');
    if (v) {
      try { v.pause(); } catch (e) { /* ignore */ }
      v.removeAttribute('src');
      v.removeAttribute('data-src');
      try { v.load(); } catch (e) { /* ignore */ }
    }
    releasedPlayer = true;
  }
  const curJob = pickTaskJob();
  const taskVideo = $('#taskBody video.task-video');
  if (taskVideo && curJob && curJob.id === id) {
    try { taskVideo.pause(); } catch (e) { /* ignore */ }
    taskVideo.removeAttribute('src');
    try { taskVideo.load(); } catch (e) { /* ignore */ }
  }
  try {
    await api(`/api/library/${encodeURIComponent(id)}`, { method: 'DELETE' });
    state.library = state.library.filter((x) => x.id !== id);
    if (state.librarySelected === id) state.librarySelected = null;
    if (state.currentJobId === id) state.currentJobId = null;
    state.jobs = (state.jobs || []).filter((j) => j.id !== id);
    state.worksSig = '';
    state.librarySig = '';
    state.taskSig = '';
    renderLibrary(true);
    if (state.overview && Array.isArray(state.overview.library)) {
      state.overview.library = state.overview.library.filter((x) => x.id !== id);
      renderOverview(state.overview);
    }
    renderTask();
    toast('作品已删除');
  } catch (e) {
    if (releasedPlayer && state.librarySelected) selectLibraryItem(state.librarySelected, false);
    toast(e.message, 'bad');
  }
}

/* ---------- 模型 ---------- */
function renderModelsOverview() {
  const models = state.models;
  if (!models) return;
  const total = Number(models.total) || 0;
  const present = Number(models.present) || 0;
  const ring = $('#modelRing');
  if (ring) {
    const pct = total > 0 ? Math.round((present / total) * 100) : 0;
    ring.dataset.p = String(Math.round(pct / 20) * 20);
    $('#modelRingText').textContent = `${present}/${total}`;
  }
  const list = $('#modelList');
  const sig = JSON.stringify((models.rows || []).map((r) => [r.key, r.status, r.hashStatus, r.actual, r.expected, r.path]));
  if (list && state.modelsSig !== sig) {
    state.modelsSig = sig;
    if (!models.rows || !models.rows.length) {
      list.innerHTML = '<div class="muted">未找到模型清单。</div>';
    } else {
      list.innerHTML = models.rows.map((r) => {
        const badge = r.status === 'ok' ? '<span class="badge ok">就绪</span>'
          : r.status === 'mismatch' ? `<span class="badge warn">${r.hashStatus === 'mismatch' ? '哈希不符' : '大小不符'}</span>`
            : '<span class="badge bad">未找到</span>';
        const iconCls = r.status === 'ok' ? 'ok' : (r.status === 'mismatch' ? '' : 'bad');
        const icon = r.status === 'ok' ? '✓' : (r.status === 'mismatch' ? '!' : '…');
        const sizeMain = r.status === 'ok' ? fmtSize(r.actual || r.expected) : fmtSize(r.expected);
        const sizeSub = r.status === 'ok' ? (r.hashStatus === 'ok' ? 'SHA-256 通过' : '大小通过') : (r.hashStatus === 'mismatch' ? '哈希不符' : '期望大小');
        return `<div class="model-row">
          <div class="micon ${iconCls}">${icon}</div>
          <div class="minfo">
            <div class="mtitle">${esc(r.label || r.key)} ${badge}</div>
            <div class="mnote">${esc(r.note || '')}</div>
            <div class="mpath" title="${esc(r.path || '')}">${esc(r.path || '')}</div>
          </div>
          <div class="msize">${esc(sizeMain)}<small>${esc(sizeSub)}</small></div>
        </div>`;
      }).join('');
    }
  }
  renderDownloadBox();
}

async function refreshModels() {
  try {
    const r = await api('/api/models');
    const rows = r.rows || [];
    const ok = rows.filter((x) => x.status === 'ok');
    state.models = {
      rows,
      present: ok.length,
      total: rows.length,
      bytesPresent: ok.reduce((s, x) => s + (x.actual || 0), 0),
      bytesTotal: rows.reduce((s, x) => s + (x.expected || 0), 0),
    };
    renderModelsOverview();
  } catch (e) {
    // 轮询处理
  }
}

async function verifyModels() {
  const btn = $('#verifyModelsBtn');
  if (btn) { btn.disabled = true; btn.textContent = '校验中…'; }
  try {
    const r = await postJSON('/api/models/verify', {});
    const rows = r.rows || [];
    const ok = rows.filter((x) => x.status === 'ok');
    state.models = {
      rows,
      present: ok.length,
      total: rows.length,
      bytesPresent: ok.reduce((s, x) => s + (x.actual || 0), 0),
      bytesTotal: rows.reduce((s, x) => s + (x.expected || 0), 0),
    };
    state.modelsSig = '';
    renderModelsOverview();
    toast(ok.length === rows.length ? '校验完成，模型全部就绪' : `校验完成，仍有 ${rows.length - ok.length} 个文件需要处理`, ok.length === rows.length ? 'ok' : 'warn');
  } catch (e) {
    toast(e.message, 'bad');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '重新校验'; }
  }
}

function renderDownloadBox() {
  const box = $('#downloadBox');
  if (!box) return;
  const d = state.downloads;
  const visible = d && (d.active || d.finished || d.error || d.startedAt);
  box.classList.toggle('hidden', !visible);
  if (!visible) return;
  const total = Number(d.totalBytes) || 0;
  const done = Number(d.totalDone) || 0;
  let pct = total > 0 ? (done / total) * 100 : 0;
  if (d.finished && !d.error) pct = 100;
  pct = Math.max(0, Math.min(100, pct));
  const label = d.error ? `下载失败：${d.error}` : (d.message || (d.active ? '正在补齐模型…' : '模型下载'));
  const pctText = `${pct.toFixed(1)}%`;
  const sizeText = total > 0 ? `${fmtSize(done)} / ${fmtSize(total)}` : '—';
  const speedText = d.active ? `${fmtSize(d.speed || 0)}/s` : '—';
  const sig = JSON.stringify([pctText, label, sizeText, speedText, !!d.error, !!d.active]);
  if (sig !== state.downloadSig) {
    state.downloadSig = sig;
    const labelEl = $('#dlLabel');
    labelEl.textContent = label;
    labelEl.classList.toggle('dl-error', !!d.error);
    $('#dlPercent').textContent = pctText;
    const fill = $('#dlFill');
    if (fill) fill.value = pct;
    $('#dlSize').textContent = sizeText;
    $('#dlSpeed').textContent = speedText;
    $('#dlCancelBtn').classList.toggle('hidden', !d.active);
  }
}

async function startDownloads() {
  try {
    const r = await postJSON('/api/downloads/start', {});
    const { ok, ...snap } = r;
    state.downloads = snap;
    renderDownloadBox();
    if (!snap.active && snap.message) toast(snap.message, snap.finished ? 'ok' : '');
  } catch (e) {
    toast(e.message, 'bad');
  }
}

async function cancelDownloads() {
  try {
    const r = await postJSON('/api/downloads/cancel', {});
    toast('已请求取消下载');
    if (r.active !== undefined) {
      const { ok, ...snap } = r;
      state.downloads = snap;
      renderDownloadBox();
    }
  } catch (e) {
    toast(e.message, 'bad');
  }
}

/* ---------- 设置 ---------- */
function updateAiBadge(configured) {
  const badge = $('#aiKeyBadge');
  if (!badge) return;
  badge.textContent = configured ? '已配置' : '未配置';
  badge.className = `pill ${configured ? 'ok' : 'idle'}`;
}

function fillSettingsForm(s) {
  if (!s) return;
  const set = (sel, val) => { const el = $(sel); if (el) el.value = val ?? ''; };
  const setSelect = (sel, val) => {
    const el = $(sel);
    if (!el) return;
    const v = val ?? '';
    if (Array.from(el.options).some((o) => o.value === String(v))) el.value = String(v);
    else el.selectedIndex = 0;
  };
  set('#setTelaExe', s.telaExe);
  set('#setModelsDir', s.modelsDir);
  set('#setPort', s.telaPort);
  setSelect('#setVram', s.vramBudget);
  setSelect('#setRam', s.ramBudget);
  set('#setLoraStrength', s.loraStrength);
  const attn = $('#setAttnFp4');
  if (attn) attn.checked = s.attnFp4 !== false;
  setSelect('#setDefaultSize', s.defaultSize);
  setSelect('#setDefaultFrames', s.defaultFrames);
  setSelect('#setDefaultSteps', s.defaultSteps);
  setSelect('#setDefaultAudio', s.defaultAudio);
  const auto = $('#setAutoStart');
  if (auto) auto.checked = !!s.autoStartEngine;
  updateAiBadge(!!s.aiConfigured);
}

let settingsInFlight = null;
async function loadSettings() {
  if (settingsInFlight) return settingsInFlight;
  settingsInFlight = (async () => {
    try {
      const r = await api('/api/settings');
      state.settings = r.settings;
      state.settingsLoaded = true;
      fillSettingsForm(r.settings);
      applyDefaultsToStudio();
      if (r.engineStatus) applyEngine(r.engineStatus);
    } catch (e) {
      // 轮询重试
    } finally {
      settingsInFlight = null;
    }
  })();
  return settingsInFlight;
}

async function saveSettings() {
  const port = Number($('#setPort').value);
  if (!Number.isInteger(port) || port < 1024 || port > 65535) {
    toast('引擎端口需为 1024–65535 的整数', 'bad');
    return;
  }
  const strength = Number($('#setLoraStrength').value);
  if (!Number.isFinite(strength) || strength < 0.1 || strength > 2) {
    toast('LoRA 强度需在 0.1–2.0 之间', 'bad');
    return;
  }
  const body = {
    telaPort: port,
    vramBudget: $('#setVram').value,
    ramBudget: $('#setRam').value,
    loraStrength: strength,
    attnFp4: $('#setAttnFp4').checked,
    defaultSize: $('#setDefaultSize').value,
    defaultFrames: Number($('#setDefaultFrames').value),
    defaultSteps: Number($('#setDefaultSteps').value),
    defaultAudio: $('#setDefaultAudio').value,
    autoStartEngine: $('#setAutoStart').checked,
  };
  try {
    const r = await postJSON('/api/settings', body);
    state.settings = r.settings;
    state.lastOverviewAt = 0;
    fillSettingsForm(r.settings);
    applyDefaultsToStudio();
    toast(r.restartRequired ? '设置已保存，重启引擎后生效' : '设置已保存', r.restartRequired ? 'warn' : 'ok');
    updateStudioNote();
  } catch (e) {
    toast(e.message, 'bad');
  }
}

async function saveAiKey() {
  const input = $('#aiApiKeyInput');
  const key = (input.value || '').trim();
  if (!key) { toast('请先输入 DeepSeek API Key', 'bad'); return; }
  const btn = $('#saveAiKeyBtn');
  btn.disabled = true;
  btn.textContent = '保存中…';
  try {
    const r = await postJSON('/api/settings', { aiApiKey: key });
    const configured = !!(r.settings && r.settings.aiConfigured);
    if (state.settings) state.settings.aiConfigured = configured;
    input.value = '';
    updateAiBadge(configured);
    toast('API Key 已加密保存到本机', 'ok');
  } catch (e) {
    toast(e.message, 'bad');
  } finally {
    btn.disabled = false;
    btn.textContent = '保存 Key';
  }
}

async function clearAiKey() {
  const ok = await confirmDialog({ title: '清除 API Key？', message: '清除后 AI 提示词优化将不可用，直到重新配置。', okText: '清除', cancelText: '取消', danger: true, icon: '✕' });
  if (!ok) return;
  try {
    const r = await postJSON('/api/settings', { clearAiKey: true });
    const configured = !!(r.settings && r.settings.aiConfigured);
    if (state.settings) state.settings.aiConfigured = configured;
    updateAiBadge(configured);
    toast(configured ? 'API Key 未清除，请重试' : 'API Key 已清除');
  } catch (e) {
    toast(e.message, 'bad');
  }
}

async function loadLogs(force = false) {
  if (state.logsBusy) return;
  if (!force && Date.now() - state.lastLogsAt < 2500) return;
  if (state.page !== 'settings' && !force) return;
  state.logsBusy = true;
  state.lastLogsAt = Date.now();
  try {
    const r = await api('/api/engine/logs?lines=160');
    const box = $('#engineLogBox');
    if (box) {
      const lines = r.lines || [];
      const text = lines.length ? lines.join('\n') : '暂无日志';
      if (text !== state.logsSig) {
        state.logsSig = text;
        const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 32;
        const prevTop = box.scrollTop;
        box.textContent = text;
        box.scrollTop = nearBottom ? box.scrollHeight : prevTop;
      }
    }
  } catch (e) {
    const box = $('#engineLogBox');
    if (box && !box.textContent) box.textContent = `日志读取失败：${e.message}`;
  } finally {
    state.logsBusy = false;
  }
}

async function openFolder(which) {
  try {
    await postJSON('/api/open-folder', { which });
  } catch (e) {
    toast(e.message, 'bad');
  }
}

/* ---------- 轮询 ---------- */
let pollRunning = false;
let pollTimer = null;

async function pollTick() {
  if (pollRunning) return;
  pollRunning = true;
  try {
    if (document.hidden) return;
    // 任务状态需要跟手（2.6s）；硬件/模型/库概览变化慢，降到约 9s，减少同步采集与重绘。
    const now = Date.now();
    const engineBusy = !!(state.engine && (state.engine.state === 'starting' || state.engine.state === 'loading'));
    const jobsBusy = (state.jobs || []).some((j) => j.status === 'preparing' || j.status === 'queued' || j.status === 'running');
    const dlActive = !!(state.downloads && state.downloads.active);
    const needOverview = !state.overview || now - state.lastOverviewAt >= 9000 || engineBusy || jobsBusy || dlActive;
    const [ov, jobsResp] = await Promise.all([
      needOverview ? api('/api/overview') : Promise.resolve(null),
      api('/api/jobs'),
    ]);
    if (state.offline) { state.offline = false; toast('本地服务已恢复', 'ok'); }

    if (ov) {
      state.lastOverviewAt = now;
      state.overview = ov;
      state.models = ov.models || state.models;
      state.downloads = ov.downloads || state.downloads;

      if (ov.settingsSummary && state.settings) {
        state.settings.telaPort = ov.settingsSummary.telaPort ?? state.settings.telaPort;
        state.settings.defaultSize = ov.settingsSummary.defaultSize ?? state.settings.defaultSize;
        state.settings.defaultFrames = ov.settingsSummary.defaultFrames ?? state.settings.defaultFrames;
        state.settings.defaultSteps = ov.settingsSummary.defaultSteps ?? state.settings.defaultSteps;
        state.settings.vramBudget = ov.settingsSummary.vramBudget ?? state.settings.vramBudget;
      }
      applyEngine(ov.engine);
      if (!state.settingsLoaded) loadSettings();
      renderOverview(ov);
      renderModelsOverview();
    }
    applyJobs(jobsResp.jobs || []);
    updateStudioNote();
    if (state.page === 'settings') loadLogs();
  } catch (e) {
    if (!state.offline) {
      state.offline = true;
      toast('无法连接本地服务，正在重试…', 'bad');
      updateStudioNote();
    }
  } finally {
    pollRunning = false;
    clearTimeout(pollTimer);
    pollTimer = setTimeout(pollTick, document.hidden ? 6000 : 2600);
  }
}

/* ---------- 事件绑定 ---------- */
function bindEvents() {
  $$('.nav-item').forEach((btn) => btn.addEventListener('click', () => go(btn.dataset.page)));

  document.addEventListener('click', (e) => {
    const t = e.target instanceof Element ? e.target : null;
    if (!t) return;
    const goto = t.closest('[data-goto]');
    if (goto) { go(goto.dataset.goto); return; }
    const frameAdd = t.closest('[data-frame-add]');
    if (frameAdd) {
      const which = frameAdd.dataset.frameAdd;
      $(which === 'first' ? '#firstFrameInput' : '#lastFrameInput').click();
      return;
    }
    const frameRm = t.closest('[data-frame-rm]');
    if (frameRm) {
      e.stopPropagation();
      if (frameRm.dataset.frameRm === 'first') state.firstFrame = null; else state.lastFrame = null;
      renderFrameSlot(frameRm.dataset.frameRm);
      return;
    }
    const refRm = t.closest('[data-ref-rm]');
    if (refRm) {
      state.refs = state.refs.filter((r) => r.localId !== refRm.dataset.refRm);
      renderRefs();
      updateStudioNote();
      return;
    }
    const del = t.closest('[data-del]');
    if (del) { e.stopPropagation(); deleteWork(del.dataset.del); return; }
    const play = t.closest('[data-play-work]');
    if (play) { playLibraryWork(play.dataset.playWork); return; }
    if (t.closest('[data-retry-job]')) {
      submitGeneration();
      return;
    }
    if (t.closest('[data-confirm]')) {
      closeConfirm(t.dataset.confirm === '1');
    }
  });

  const chip = $('#engineChip');
  if (chip) chip.addEventListener('click', () => {
    const st = state.engine && state.engine.state;
    if (st === 'stopped' || st === 'error' || !st) startEngine(); else go('settings');
  });
  const quick = $('#quickStartBtn');
  if (quick) quick.addEventListener('click', () => {
    const st = state.engine && state.engine.state;
    if (st === 'stopped' || st === 'error') startEngine(); else go('settings');
  });

  // 创作台
  const prompt = $('#prompt');
  prompt.addEventListener('input', updateStudioNote);
  $$('[data-template]').forEach((btn) => btn.addEventListener('click', async () => {
    const key = btn.dataset.template;
    const promptEl = $('#prompt');
    if (key === 'clear') {
      promptEl.value = '';
      state.lastPromptSwap = null;
      $('#undoPromptBtn').classList.add('hidden');
      promptEl.focus();
      updateStudioNote();
      return;
    }
    const tpl = TEMPLATES[key];
    if (!tpl) return;
    if (promptEl.value.trim() && promptEl.value.trim() !== tpl.trim()) {
      const ok = await confirmDialog({
        title: '替换当前提示词？',
        message: '当前创意描述会被所选模板覆盖；替换后可以点「撤销上一次修改」恢复原文。',
        okText: '替换模板', cancelText: '保留原文', icon: '✎',
      });
      if (!ok) return;
      state.lastPromptSwap = { before: promptEl.value, after: tpl };
      $('#undoPromptBtn').classList.remove('hidden');
    } else {
      state.lastPromptSwap = null;
      $('#undoPromptBtn').classList.add('hidden');
    }
    promptEl.value = tpl;
    promptEl.focus();
    updateStudioNote();
  }));
  ['#fSize', '#fFrames', '#fSteps', '#fAudio'].forEach((sel) => $(sel).addEventListener('change', updateStudioNote));
  $('#seedRandom').addEventListener('click', () => {
    $('#fSeed').value = String(Math.floor(Math.random() * 2147483647));
  });
  $('#generateBtn').addEventListener('click', submitGeneration);
  $('#aiOptimizeBtn').addEventListener('click', aiOptimize);
  $('#undoPromptBtn').addEventListener('click', undoPromptSwap);

  for (const kind of REF_KINDS) {
    const ui = KIND_UI[kind];
    const zone = $(ui.zone);
    const addBtn = $(ui.add);
    const input = $(ui.input);
    if (addBtn && input) addBtn.addEventListener('click', () => input.click());
    if (input) input.addEventListener('change', async (e) => {
      await handleRefFiles(e.target.files, kind);
      e.target.value = '';
    });
    if (zone) {
      ['dragenter', 'dragover'].forEach((ev) => zone.addEventListener(ev, (e) => {
        e.preventDefault(); e.stopPropagation(); zone.classList.add('dragover');
      }));
      ['dragleave', 'dragend'].forEach((ev) => zone.addEventListener(ev, (e) => {
        e.preventDefault(); zone.classList.remove('dragover');
      }));
      zone.addEventListener('drop', async (e) => {
        e.preventDefault(); e.stopPropagation(); zone.classList.remove('dragover');
        await handleRefFiles(e.dataTransfer.files, kind);
      });
    }
  }

  $('#firstFrameSlot').addEventListener('click', (e) => {
    const t = e.target instanceof Element ? e.target : null;
    if (t && (t.closest('[data-frame-rm]') || t.closest('[data-frame-add]'))) return;
    if (!state.firstFrame && !state.frameUploading.first) $('#firstFrameInput').click();
  });
  $('#lastFrameSlot').addEventListener('click', (e) => {
    const t = e.target instanceof Element ? e.target : null;
    if (t && (t.closest('[data-frame-rm]') || t.closest('[data-frame-add]'))) return;
    if (!state.lastFrame && !state.frameUploading.last) $('#lastFrameInput').click();
  });
  $('#firstFrameInput').addEventListener('change', async (e) => {
    await handleFrameFile('first', e.target.files[0]);
    e.target.value = '';
  });
  $('#lastFrameInput').addEventListener('change', async (e) => {
    await handleFrameFile('last', e.target.files[0]);
    e.target.value = '';
  });

  // 片库
  $('#openOutputsBtn').addEventListener('click', () => openFolder('outputs'));
  $('#libraryList').addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const t = e.target instanceof Element ? e.target : null;
    if (t && t.closest('[data-del]')) return;
    const item = t ? t.closest('[data-play-work]') : null;
    if (item) { e.preventDefault(); playLibraryWork(item.dataset.playWork); }
  });

  // 确认弹窗
  $('#confirmOk').addEventListener('click', () => closeConfirm(true));
  $('#confirmCancel').addEventListener('click', () => closeConfirm(false));
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && confirmResolver) closeConfirm(false);
  });

  // 模型
  $('#verifyModelsBtn').addEventListener('click', verifyModels);
  $('#downloadModelsBtn').addEventListener('click', startDownloads);
  $('#dlCancelBtn').addEventListener('click', cancelDownloads);

  // 设置
  $('#saveSettingsBtn').addEventListener('click', saveSettings);
  $('#restartEngineBtn').addEventListener('click', restartEngine);
  $('#stopEngineBtn').addEventListener('click', stopEngine);
  $('#freeVramBtn').addEventListener('click', freeVram);
  $('#openDataBtn').addEventListener('click', () => openFolder('data'));
  $('#openModelsBtn2').addEventListener('click', () => openFolder('models'));
  $('#refreshLogsBtn').addEventListener('click', () => loadLogs(true));
  $('#saveAiKeyBtn').addEventListener('click', saveAiKey);
  $('#clearAiKeyBtn').addEventListener('click', clearAiKey);

  window.addEventListener('beforeunload', () => { clearTimeout(pollTimer); });
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && state.initDone) refreshJobsSoon();
  });
}

/* ---------- 启动 ---------- */
async function init() {
  bindEvents();
  renderFrameSlot('first');
  renderFrameSlot('last');
  renderRefs();
  go('overview');
  updateStudioNote();
  await Promise.allSettled([loadSettings(), loadLibrary()]);
  state.initDone = true;
  pollTick();
}

document.addEventListener('DOMContentLoaded', init);
