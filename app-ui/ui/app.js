/* ==========================================================================
   天平校验视频识别 —— 界面逻辑（新建校验）
   --------------------------------------------------------------------------
   功能：导入本地视频 → 实时进度 / 日志 / OCR 文字流 → 完整结果表格
   ========================================================================== */

'use strict';

/* ── 元素引用 ─────────────────────────────────────────────────────────── */

const $ = (id) => document.getElementById(id);

const el = {
  // 侧边栏 / 顶栏
  nav:         $('nav'),
  userLabel:   $('user-label'),
  userRole:    $('user-role'),
  sideEnv:     $('side-env'),
  btnLogout:   $('btn-logout'),
  btnSample:   $('btn-sample'),
  btnCancel:   $('btn-cancel'),
  crumbCurrent:$('crumb-current'),

  // 视图
  viewNew:     $('view-new'),
  viewHolder:  $('view-placeholder'),
  phTitle:     $('ph-title'),
  phDesc:      $('ph-desc'),
  phMeta:      $('ph-meta'),
  defaultPwdWarning: $('default-pwd-warning'),

  // 阶段与徽标
  videoBadge:  $('video-badge'),
  dropzone:    $('dropzone'),
  videoPreview: $('video-preview'),
  videoPreviewError: $('video-preview-error'),
  videoPreviewDownload: $('video-preview-download'),
  dzEmpty:     $('dz-empty'),
  dzFilled:    $('dz-filled'),
  dzFile:      $('dz-file'),
  videoName:   $('video-name'),
  videoSize:   $('video-size'),
  videoMeta:   $('video-meta'),
  videoEta:    $('video-eta'),
  btnPick:     $('btn-pick'),
  btnRun:      $('btn-run'),
  btnStop:     $('btn-stop'),
  notice:      $('notice'),
  taskError:   $('task-error'),

  // 进度
  statusText:  $('status-text'),
  percent:     $('percent'),
  bar:         $('bar'),
  statVideo:   $('stat-video'),
  statElapsed: $('stat-elapsed'),
  statRemain:  $('stat-remain'),
  statSegments:$('stat-segments'),

  // 校验信息卡
  infoBadge:   $('info-badge'),
  balanceCard: $('balance-card'),
  balanceId:   $('balance-id'),
  balanceSub:  $('balance-sub'),
  balanceMeta: $('balance-meta'),
  balanceState:$('balance-state'),
  fOperator:   $('f-operator'),
  fDepartment: $('f-department'),
  fBalance:    $('f-balance'),
  fWeights:    $('f-weights'),
  fDate:       $('f-date'),
  fTime:       $('f-time'),
  srcOperator: $('src-operator'),
  srcBalance:  $('src-balance'),
  configBar:   $('config-bar'),
  btnDraft:    $('btn-draft'),
  btnNext:     $('btn-next'),

  // 文字流 / 日志
  stream:      $('stream'),
  streamCount: $('stream-count'),
  log:         $('log'),
  logCount:    $('log-count'),

  // 结果
  resultCard:  $('result-card'),
  resultBadge: $('result-badge'),
  resultSummary:$('result-summary'),
  resultRows:  $('result-rows'),
  resultGroups:$('result-groups'),
  btnSubmitRecord: $('btn-submit-record'),
  recordHint:  $('record-hint'),
  recordRemark: $('record-remark'),

  footPath:    $('foot-path'),
};

const STATE = {
  video: null,          // /api/pick 返回的对象
  sampleMode: false,
  running: false,
  phase: 'idle',        // idle | ready | running | done | failed | stopped
  eventIndex: 0,
  streamIndex: 0,
  pollTimer: null,
  pollFailures: 0,
  failedPopupTask: null,
  lastProgress: null,
  result: null,
  recordSubmitted: false,
  recordReady: false,
  taskId: null,
  taskRecordId: null,
  taskRecordNo: null,
  taskStartedAt: null,
  taskMessage: null,
};

const POLL_INTERVAL_MS = 1000;
const POLL_MAX_FAILURES = 5;
const DRAFT_KEY = 'balance-jiaoyan-draft';
const TASK_KEY = 'balance-jiaoyan-task';
const ACTIVE_ACCOUNT_KEY = 'balance-jiaoyan-active-account';

function accountStorageKey(key) {
  return `${key}:${SESSION.user.id}`;
}
const RECORD_STATUS_LABEL = {
  draft: '草稿', pending_review: '待复核', confirmed: '已确认', returned: '已退回',
};
const STAGE_LABEL = {
  queued: '排队中', preprocessing: '预处理', recognizing: '识别中',
  evaluating: '判定', saving: '保存记录', completed: '完成', failed: '失败',
};

const TASK_ERROR_LABEL = {
  RECOGNITION_FAILED: '识别失败',
  RECOGNITION_TIMEOUT: '识别超时',
  RECORD_CREATE_FAILED: '记录生成失败',
  RECORD_READ_FAILED: '记录读取失败',
  VIDEO_NOT_FOUND: '视频文件不存在',
  SERVICE_RESTARTED: '服务重启导致任务中断',
  TASK_START_FAILED: '无法启动识别',
  TASK_ERROR: '任务异常',
  POLL_LOST: '无法获取任务进度',
  OPERATOR_MISMATCH: '人员编号不一致',
};
/** 页脚：识别引擎位置由服务端告知（/api/health），不在前端写死。
 *
 *  ★ 原来写死 'E:\\balancejiasu'，打包发给别人后会显示一个对方机器上
 *    根本不存在的路径 —— 纯误导。 */
function renderEngineLabel(enginePath) {
  if (!el.footPath) return;
  el.footPath.textContent = enginePath ? `识别引擎 ${enginePath}` : '识别引擎已就绪';
}

/** 顺带显示当前使用的解释器，出问题时便于判断是不是环境不对。 */
async function loadHealthInfo() {
  try {
    const resp = await apiFetch('/api/health', { cache: 'no-store' });
    const data = await resp.json();
    renderEngineLabel(data.engine || '');
  } catch {
    renderEngineLabel('');
  }
}

const EMPTY_PROGRESS = {
  status: 'idle', percent: 0, videoSeconds: 0, videoTotal: 0,
  elapsed: 0, remaining: null, segments: 0,
};

/* ══════════════════════════════════════════════════════════════════════
   会话与权限（P1）
   ══════════════════════════════════════════════════════════════════════ */

/** 当前会话，由 /api/session 填入。 */
const SESSION = { user: null, role: null, roleLabel: '', menu: [], permissions: [] };

/**
 * 已经实现了页面的目录项。没实现的条目照常可点，落到占位视图说明排期。
 */
const IMPLEMENTED_PAGES = new Set([
  'workbench.overview', 'workbench.new', 'workbench.mine',
  'config.users', 'config.audit', 'config.backup',
  'config.balance', 'config.tasks', 'config.templates',
  'review.pending', 'review.corrections', 'review.all', 'review.trend',
]);

/**
 * 不在左侧目录里的页面（例如记录详情）。
 * ★ 单独一个集合：``IMPLEMENTED_PAGES`` 只放目录项，测试会拿它和
 *   服务端菜单 key 比对；详情页塞进去会被判成"多出来的菜单项"。
 */
const EXTRA_PAGES = new Set(['review.record']);

/**
 * 每个目录项的标题与说明。标题与菜单一致，说明用于占位视图。
 * ``phase`` 是计划在哪一期实现 —— 让人知道这块不是漏了，是排期在后面。
 */
const ROUTE_INFO = {
  'workbench.overview': { title: '工作台概览', desc: '汇总本人待处理的校验任务与最近的校验记录。', phase: null },
  'workbench.new':      { title: '新建校验',   desc: '导入完整视频，由识别结果自动填入天平、砝码与科室，再进入数据核对。', phase: null },
  'workbench.mine':     { title: '我的记录',   desc: '查看本人创建或授权范围内的校验记录。', phase: null },
  'review.pending':     { title: '待复核记录', desc: '复核确认人员查看记录明细与判定依据，执行确认或退回。', phase: null },
  'review.corrections': { title: '更正审批', desc: '审批检测人员对已确认记录发起的受控更正申请。', phase: null },
  'review.all':         { title: '全部记录',   desc: '按天平、日期范围、人员、结论、状态组合查询。', phase: null },
  'review.trend':       { title: '记录趋势', desc: '选择一条已确认记录，按三个砝码分别查看三次测量点。', phase: null },
  'review.record':      { title: '校验记录',   desc: '记录详情、九次明细、配置快照与版本痕迹。', phase: null },
  'config.balance':     { title: '天平清单',   desc: '维护天平及其量程、分度值、砝码组合与允许限值。', phase: null },
  'config.templates':   { title: '记录模板',   desc: '设计校验记录字段、名称和打印标题。', phase: null },
  'config.tasks':       { title: '任务队列',   desc: '查看手机/网页识别任务的状态、阶段与失败原因。', phase: null },
  // ★ 人员与权限、审计日志、备份与恢复三页已实现（管理员）。
  'config.users':       { title: '人员与权限', desc: '按角色限制入口和操作。停用账户后，历史记录仍保留人员信息。', phase: null },
  'config.audit':       { title: '审计日志',   desc: '登录、导入、修正、提交、复核、配置变更、导出等关键行为的留痕。', phase: null },
  'config.backup':      { title: '备份与恢复', desc: '备份数据库并核对备份文件；恢复按受控步骤在停机窗口内执行。', phase: null },
};

/** 统一的请求入口：遇到 401 就把人送回登录页。 */
async function apiFetch(path, options) {
  const response = await fetch(path, options);
  if (response.status === 401) {
    const next = encodeURIComponent(location.pathname + location.search);
    location.replace(`/login.html?next=${next}&reason=expired`);
    throw new Error('会话已失效');
  }
  return response;
}

/** 把 ``#/config/users`` 这样的路由换成目录项的 key。 */
function keyFromRoute(route) {
  for (const group of SESSION.menu) {
    for (const item of group.items) {
      if (item.route === route) return item.key;
    }
  }
  return null;
}

/** 解析地址栏 hash：记录详情支持工作台/复核两种入口。 */
function parseHash() {
  const hash = location.hash || '';
  const [path, query] = hash.split('?');
  const params = new URLSearchParams(query);
  const detail = path.match(/^#\/(?:review|workbench)\/records\/([^/?#]+)/);
  if (detail) {
    return { key: 'review.record', param: decodeURIComponent(detail[1]), correct: params.get('correct') === '1' };
  }
  const key = keyFromRoute(path);
  const param = key === 'workbench.mine' && params.get('status') === 'rejected' ? 'rejected' : null;
  return key ? { key, param } : null;
}

/** 当前地址栏 hash 对应的页面 key。 */
function keyFromHash() {
  const route = parseHash();
  return route ? route.key : null;
}

/** 视图容器：页面 key → index.html 里的容器 id。 */
const VIEW_IDS = {
  'workbench.overview': 'view-overview',
  'workbench.new': 'view-new',
  'workbench.mine': 'view-mine',
  'config.users': 'view-users',
  'config.audit': 'view-audit',
  'config.backup': 'view-backup',
  'config.balance': 'view-balance',
  'config.templates': 'view-templates',
  'config.tasks': 'view-tasks',
  'review.pending': 'view-pending',
  'review.corrections': 'view-corrections',
  'review.all': 'view-records',
  'review.trend': 'view-trend',
  'review.record': 'view-record-detail',
};

/** 当前挂载的页面 key，用于切换时给上一页收尾。 */
let currentPageKey = null;
let pageEnterTimer = null;

/** 页面进入动效：只给当前视图加类，挂载一次，不随数据刷新重播。 */
function markPageEntering(node) {
  if (!node) return;
  node.classList.remove('is-page-entering');
  void node.offsetWidth;
  node.classList.add('is-page-entering');
  if (pageEnterTimer) clearTimeout(pageEnterTimer);
  pageEnterTimer = setTimeout(() => {
    node.classList.remove('is-page-entering');
    pageEnterTimer = null;
  }, 460);
}

function prefersReducedMotion() {
  return Boolean(window.matchMedia
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
}

/** 页面脚本注册表（ui/pages/*.js 在加载时写入 window.BalancePages）。 */
function pageRegistry() {
  return window.BalancePages || {};
}

/** 切页/退出时停掉仍在播放的视频和音频，避免隐藏的 <video> 继续出声。 */
function stopMediaPlayback() {
  document.querySelectorAll('video, audio').forEach((media) => {
    try {
      media.pause();
      if (media === el.videoPreview) return;
      media.removeAttribute('src');
      media.load();
    } catch (err) { /* 已卸载的媒体元素忽略 */ }
  });
}

/** 切换视图。 */
function navigate(key, param = null, { correct = false } = {}) {
  stopMediaPlayback();
  const info = ROUTE_INFO[key] || { title: key, desc: '', phase: null };
  const implemented = (IMPLEMENTED_PAGES.has(key) || EXTRA_PAGES.has(key))
    && Boolean(VIEW_IDS[key]);
  const registry = pageRegistry();

  Object.entries(VIEW_IDS).forEach(([pageKey, id]) => {
    const node = document.getElementById(id);
    if (node) node.hidden = pageKey !== key;
  });
  if (el.viewHolder) el.viewHolder.hidden = implemented;

  if (!implemented) {
    if (el.phTitle) el.phTitle.textContent = info.title;
    if (el.phDesc) el.phDesc.textContent = info.desc || '该功能将在后续阶段实现。';
    if (el.phMeta) {
      el.phMeta.textContent = info.phase ? `计划在 ${info.phase} 阶段实现` : '';
    }
  }

  // 离开上一页时给它收尾的机会（定时器、全局监听器等）
  if (currentPageKey && currentPageKey !== key) {
    const previous = registry[currentPageKey];
    if (previous && typeof previous.unmount === 'function') {
      try { previous.unmount(); } catch (err) { console.error(err); }
    }
  }
  currentPageKey = key;

  if (implemented) {
    const page = registry[key];
    const root = document.getElementById(VIEW_IDS[key]);
    if (page && typeof page.mount === 'function' && root) {
      try {
        page.mount(root, { param, correct });
      } catch (err) {
        clear(root);
        const box = document.createElement('p');
        box.className = 'notice is-error';
        box.textContent = `页面加载失败：${err.message}`;
        root.appendChild(box);
      }
    }
  }

  markPageEntering(
    implemented ? document.getElementById(VIEW_IDS[key]) : el.viewHolder,
  );

  if (el.crumbCurrent) el.crumbCurrent.textContent = info.title;
  document.title = `${info.title} · 电子天平日常校验`;

  // 详情页不在目录里：检测人员归到「我的记录」，复核人员归到「全部记录」
  const navKey = key === 'review.record'
    ? (SESSION.role === 'operator' ? 'workbench.mine' : 'review.all')
    : key;
  document.querySelectorAll('.nav-item').forEach((node) => {
    const on = node.dataset.key === navKey;
    node.classList.toggle('is-active', on);
    if (on) node.setAttribute('aria-current', 'page');
    else node.removeAttribute('aria-current');
  });

  window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? 'auto' : 'smooth' });

  // 识别过程中切走再回来时，视图可能被重新显示为初始状态。
  // 用最近一次进度立即重绘，并主动补一次轮询，避免进度停/回 0。
  if (key === 'workbench.new' && STATE.taskId && STATE.running) {
    renderProgress(STATE.lastProgress || { ...EMPTY_PROGRESS, status: 'running' });
    if (STATE.pollTimer || STATE.taskId) pollOnce();
  }
}

/** 跳到某个目录项：优先改地址栏（会触发 hashchange），否则直接切。 */
function goTo(key) {
  if (key === 'workbench.new' && !IMPLEMENTED_PAGES.has('workbench.new')) return;
  const link = el.nav ? el.nav.querySelector(`.nav-item[data-key="${key}"]`) : null;
  const hash = link ? link.getAttribute('href') : '';
  if (hash && hash !== '#' && location.hash !== hash) {
    location.hash = hash;              // 触发 hashchange → navigate
  } else {
    navigate(key);
  }
}

/** 打开某条记录详情：检测人员走工作台路径，复核人员走复核路径。 */
function openRecord(recordId, { correct = false, returnToList = false } = {}) {
  if (!recordId) return;
  const base = SESSION.role === 'operator'
    ? '#/workbench/records/'
    : '#/review/records/';
  const route = base + encodeURIComponent(recordId);
  const target = correct ? `${route}?correct=1` : route;
  if (returnToList && currentPageKey === 'review.all') {
    history.pushState({ returnToAllRecords: SESSION.user?.id }, '', target);
    navigate('review.record', recordId, { correct });
  } else {
    location.hash = target;
  }
}

let returnedRequest = 0;
let returnedReminderPending = false;

async function refreshReturnedRecords({ showReminder = false } = {}) {
  if (SESSION.role !== 'operator' || !SESSION.user?.id) return;
  returnedReminderPending ||= showReminder;
  const userId = SESSION.user.id;
  const request = ++returnedRequest;
  let data;
  try {
    data = await UI.api('/api/records?status=rejected&mine=1&limit=5');
  } catch (err) {
    return;
  }
  if (request !== returnedRequest || SESSION.user?.id !== userId) return;
  const link = el.nav.querySelector('.nav-item[data-key="workbench.mine"]');
  const count = Number(data.total) || 0;
  const dot = link?.querySelector('.nav-return-dot');
  if (dot) {
    dot.hidden = count === 0;
    if (count) link.setAttribute('aria-label', `我的记录，${count} 条退回待处理`);
    else link.removeAttribute('aria-label');
  }
  const rows = (data.rows || []).filter(row => row.operatorId === userId && row.status === 'rejected');
  if (!returnedReminderPending) return;
  returnedReminderPending = false;
  if (!rows.length) return;
  const content = UI.el('ul', 'returned-records');
  rows.forEach(row => {
    const item = UI.el('li');
    item.append(UI.el('b', null, row.recordNo),
      UI.el('p', null, row.rejectReason || '未填写退回原因'));
    content.append(item);
  });
  const options = rows.map(row => ({ value: row.id, label: row.recordNo }));
  if (count > rows.length) options.push({ value: 'all', label: '查看全部退回记录' });
  const picked = await UI.modal({
    title: '有校验记录被退回',
    hint: count > rows.length ? `你有 ${count} 条记录待修正，以下显示 ${rows.length} 条。`
      : `你有 ${count} 条记录待修正。`,
    width: 'min(520px, 100%)',
    content,
    fields: options.length > 1 ? [
      { name: 'recordId', label: '要处理的记录', type: 'select', options, value: rows[0].id, required: true },
    ] : [],
    submitText: '去修正',
    cancelText: '稍后处理',
    onSubmit: values => values.recordId || rows[0].id,
  });
  if (!picked || SESSION.user?.id !== userId) return;
  if (picked === 'all') location.hash = '#/workbench/mine?status=rejected';
  else openRecord(picked, { correct: true });
}

/**
 * 把服务端返回的目录渲染成侧边栏。
 *
 * ★ FR-AUTH-02 的硬要求：三个角色看到的**条目完全相同**，
 *   无权限的**保留原位并置灰标注「不可用」**，绝不隐藏。
 */
function renderNav(session) {
  const nav = el.nav;
  if (!nav) return;
  clear(nav);

  (session.menu || []).forEach((group) => {
    const box = document.createElement('div');
    box.className = 'nav-group';

    const title = document.createElement('h3');
    title.textContent = group.label;
    box.appendChild(title);

    group.items.forEach((item) => {
      const link = document.createElement('a');
      link.className = 'nav-item';
      link.href = item.route || '#';
      link.dataset.key = item.key;
      link.textContent = item.label;
      if (item.key === 'workbench.mine' && item.enabled && session.role === 'operator') {
        const dot = document.createElement('span');
        dot.className = 'nav-return-dot';
        dot.hidden = true;
        dot.setAttribute('aria-hidden', 'true');
        link.appendChild(dot);
      }

      if (!item.enabled) {
        // 无权限：保留在固定位置，置灰 + 标注，并且点不动
        link.classList.add('is-disabled');
        link.setAttribute('aria-disabled', 'true');
        link.title = '当前角色没有该项权限';
        const tag = document.createElement('span');
        tag.className = 'nav-lock';
        tag.textContent = '不可用';
        link.appendChild(tag);
      }

      box.appendChild(link);
    });

    nav.appendChild(box);
  });

  // 事件委托：一处处理所有点击
  nav.addEventListener('click', (event) => {
    const link = event.target.closest('.nav-item');
    if (!link) return;
    event.preventDefault();

    const key = link.dataset.key;
    if (link.classList.contains('is-disabled')) {
      showNotice(`「${(ROUTE_INFO[key] || {}).title || link.textContent}」`
                 + `对当前角色（${SESSION.roleLabel}）不可用。`, 'info');
      return;
    }
    if (key === 'workbench.mine') refreshReturnedRecords();
    goTo(key);
  });
}

/** 取回会话；未登录则跳转到登录页。 */
async function requireSession() {
  let session;
  try {
    const response = await fetch('/api/session', { cache: 'no-store' });
    session = await response.json();
  } catch (err) {
    document.body.innerHTML =
      '<p style="padding:40px;font-family:sans-serif">无法连接服务，请确认后端已启动。</p>';
    throw err;
  }

  if (session.setupRequired) {
    location.replace('/login.html');
    throw new Error('尚未初始化');
  }
  if (!session.authenticated) {
    const next = encodeURIComponent(location.pathname + location.search);
    location.replace(`/login.html?next=${next}`);
    throw new Error('未登录');
  }

  SESSION.user = session.user || {};
  SESSION.role = session.role || (SESSION.user || {}).role;
  SESSION.roleLabel = session.roleLabel || '';
  SESSION.menu = session.menu || [];
  SESSION.permissions = session.permissions || [];

  if (el.defaultPwdWarning) {
    el.defaultPwdWarning.classList.toggle('is-hidden', !session.usingDefaultPassword);
  }

  el.userLabel.textContent = SESSION.user.display_name || SESSION.user.login_name || '—';
  el.userRole.textContent = SESSION.roleLabel || '—';
  if (el.sideEnv) el.sideEnv.textContent = SESSION.roleLabel || '';
  document.title = `${document.title.split(' · ')[0]} · ${SESSION.roleLabel}`;

  renderNav(session);
  return session;
}

/** 退出登录。 */
async function logout() {
  if (STATE.running) {
    showNotice('识别正在进行中。请先点「中止」，再退出登录。');
    return;
  }
  const ok = window.confirm('确定退出登录吗？');
  if (!ok) return;
  stopPolling();
  STATE.video = null;
  clearAll();
  try { localStorage.removeItem(ACTIVE_ACCOUNT_KEY); } catch (err) { /* ignore */ }
  try {
    await fetch('/api/logout', { method: 'POST' });
  } catch (err) {
    /* 服务端不可达也要让前端回到登录页 */
  }
  stopMediaPlayback();
  location.replace('/login.html');
}


/* ── 工具 ─────────────────────────────────────────────────────────────── */

function formatDuration(seconds) {
  if (seconds == null || !isFinite(seconds)) return '—';
  const total = Math.max(0, Math.round(seconds));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return m ? `${m} 分 ${String(s).padStart(2, '0')} 秒` : `${s} 秒`;
}

function formatMinutes(seconds) {
  if (seconds == null || !isFinite(seconds)) return '—';
  return `约 ${(seconds / 60).toFixed(1)} 分钟`;
}

function formatSize(bytes) {
  if (!bytes) return '—';
  const mb = bytes / 1024 / 1024;
  return mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${mb.toFixed(1)} MB`;
}

function dash(value) {
  return (value === null || value === undefined || value === '') ? '—' : String(value);
}

function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

/** 写值。表单元素必须写 .value——写 textContent 在 <input> 上是无效的。 */
function setText(node, text, missing) {
  const value = dash(text);
  if (node.tagName === 'INPUT' || node.tagName === 'TEXTAREA') {
    node.value = value;
  } else {
    node.textContent = value;
  }
  node.classList.toggle('is-missing', !!missing || text == null || text === '');
}

/** 往滚动列表里追加一行，并保持贴底 */
function appendLine(list, node, keep = 400) {
  const atBottom = list.scrollTop + list.clientHeight >= list.scrollHeight - 24;
  list.appendChild(node);
  while (list.children.length > keep) list.removeChild(list.firstChild);
  if (atBottom) list.scrollTop = list.scrollHeight;
}

/* ── 提示条 ───────────────────────────────────────────────────────────── */

function showNotice(message, kind) {
  el.notice.textContent = message;
  el.notice.className = `notice${kind === 'info' ? ' is-info' : ''}`;
}

function clearNotice() {
  el.notice.textContent = '';
  el.notice.className = 'notice is-hidden';
}

function clearTaskError() {
  if (!el.taskError) return;
  el.taskError.textContent = '';
  el.taskError.classList.add('is-hidden');
}

function showTaskError(code, message, taskId) {
  if (!el.taskError) return;
  const title = document.createElement('b');
  title.textContent = `识别未完成：${TASK_ERROR_LABEL[code] || '任务失败'}`;
  const body = document.createElement('div');
  body.textContent = message || '任务处理失败，请检查视频和台账后重试。';
  const hint = document.createElement('div');
  hint.textContent = '可检查视频和台账后，重新选择视频并点击「开始识别」重试。';
  el.taskError.replaceChildren(title, body, hint);
  if (taskId) {
    const meta = document.createElement('div');
    meta.className = 'task-error-meta';
    meta.textContent = `任务号：${taskId} · 错误码：${code || 'TASK_FAILED'}`;
    el.taskError.append(meta);
  }
  el.taskError.classList.remove('is-hidden');
}

function showTaskFailure(code, taskId, message) {
  if (taskId && STATE.failedPopupTask === taskId) return;
  if (taskId) STATE.failedPopupTask = taskId;
  const title = TASK_ERROR_LABEL[code] || '识别未完成';
  const reason = message || '未能完成任务。请检查视频后重试。';
  showTaskError(code, reason, taskId);

  const content = document.createElement('div');
  content.className = 'task-failure-dialog';
  const main = document.createElement('p');
  main.textContent = reason;
  const hint = document.createElement('p');
  hint.className = 'card-note';
  hint.textContent = code === 'OPERATOR_MISMATCH'
    ? '请确认登录人员和视频中的人员编号，重新选择视频后再开始识别。'
    : code === 'RECORD_CREATE_FAILED'
      ? '请按上述原因核对录像或请复核人员检查台账，处理后再建档。'
      : '请按上述原因处理。若问题持续，可将任务号告知管理员。';
  content.append(main, hint);
  if (taskId) {
    const note = document.createElement('p');
    note.className = 'task-failure-note';
    note.textContent = `任务号：${taskId}`;
    content.append(note);
  }
  try {
    if (window.UI && typeof window.UI.dialog === 'function') {
      const popup = window.UI.dialog({ title, content });
      if (popup && typeof popup.catch === 'function') {
        popup.catch(() => window.alert(`${title}\n\n${main.textContent}\n${hint.textContent}`));
      }
    } else {
      window.alert(`${title}\n\n${main.textContent}\n${hint.textContent}`);
    }
  } catch (error) {
    window.alert(`${title}\n\n${main.textContent}\n${hint.textContent}`);
  }
}

/* ── 阶段与徽标 ───────────────────────────────────────────────────────── */

function setPhase(phase) {
  STATE.phase = phase;

  const badges = {
    idle:    ['待导入', ''],
    ready:   ['已就绪', 'badge-blue'],
    queued:  ['排队中', 'badge-amber'],
    running: ['识别中', 'badge-blue'],
    done:    ['已完成', 'badge-ok'],
    failed:  ['失败', 'badge-red'],
    stopped: ['已中止', 'badge-amber'],
  };
  const [text, cls] = badges[phase] || badges.idle;
  el.videoBadge.textContent = text;
  el.videoBadge.className = `badge ${cls}`;

  const infoBadges = {
    idle:    ['待识别', ''],
    ready:   ['待识别', ''],
    queued:  ['排队中', 'badge-amber'],
    running: ['识别中', 'badge-blue'],
    done:    ['已识别', 'badge-ok'],
    failed:  ['未完成', 'badge-red'],
    stopped: ['未完成', 'badge-amber'],
  };
  const [itext, icls] = infoBadges[phase] || infoBadges.idle;
  el.infoBadge.textContent = itext;
  el.infoBadge.className = `badge ${icls}`;
}

/* ══════════════════════════════════════════════════════════════════════
   渲染：视频信息
   ══════════════════════════════════════════════════════════════════════ */

function renderVideo(video) {
  const progressPanel = document.getElementById('video-progress');
  if (progressPanel) progressPanel.hidden = !video;
  if (!video) {
    el.videoPreview.pause();
    el.videoPreview.removeAttribute('src');
    el.videoPreview.load();
    el.videoPreviewError.classList.add('is-hidden');
    el.videoPreviewDownload.removeAttribute('href');
    el.dzEmpty.classList.remove('is-hidden');
    el.dzFilled.classList.add('is-hidden');
    el.dropzone.classList.remove('has-file');
    setText(el.videoName, null);
    setText(el.videoSize, null);
    el.videoMeta.textContent = '选择一段天平校验录像（MP4）';
    el.videoEta.textContent = '—';
    el.btnRun.disabled = true;
    setPhase('idle');
    return;
  }

  el.dzEmpty.classList.add('is-hidden');
  el.dzFilled.classList.remove('is-hidden');
  el.dropzone.classList.add('has-file');
  updateVideoPreview(video.preview_url || video.task_video_url);
  el.dzFile.textContent = dash(video.name || video.path);
  setText(el.videoName, video.name || video.path);
  setText(el.videoSize, formatSize(video.size_bytes));

  const meta = [];
  if (video.duration) meta.push(`${video.duration.toFixed(1)} 秒`);
  if (video.width && video.height) meta.push(`${video.width}×${video.height}`);
  if (video.has_audio === false) meta.push('无音轨');
  el.videoMeta.textContent = meta.join(' · ') || '—';

  el.videoEta.textContent = video.eta_seconds == null
    ? '预计耗时 —'
    : `预计耗时 ${formatMinutes(video.eta_seconds)}${video.eta_calibrated === false ? '（未校准）' : ''}`;

  el.btnRun.disabled = false;
  setPhase(STATE.phase === 'done' ? 'done' : 'ready');
}

/** 相同视频不重新 load，避免轮询、识别状态刷新或取消选择打断播放。 */
function updateVideoPreview(url) {
  if (!url || el.videoPreview.getAttribute('src') === url) return;
  el.videoPreviewError.classList.add('is-hidden');
  el.videoPreview.src = url;
  el.videoPreviewDownload.href = `${url}?download=1`;
  el.videoPreview.load();
}

/* ══════════════════════════════════════════════════════════════════════
   渲染：进度
   ══════════════════════════════════════════════════════════════════════ */

const STATUS_DOT = { idle: 'dot-idle', running: 'dot-running', done: 'dot-done', failed: 'dot-failed', stopped: 'dot-idle' };
const STATUS_TEXT = { idle: '空闲', queued: '排队中，等待开始识别', running: '正在识别', done: '已完成', failed: '失败', stopped: '已中止' };

function renderProgress(p) {
  STATE.lastProgress = p;
  const pct = p.percent == null ? 0 : Math.max(0, Math.min(100, p.percent));
  el.bar.style.width = `${pct}%`;
  el.percent.textContent = `${pct.toFixed(1)}%`;

  clear(el.statusText);
  const dot = document.createElement('span');
  dot.className = `dot ${STATUS_DOT[p.status] || 'dot-idle'}`;
  el.statusText.appendChild(dot);
  el.statusText.appendChild(document.createTextNode(STATUS_TEXT[p.status] || p.status));

  el.statVideo.textContent = p.videoTotal
    ? `${p.videoSeconds.toFixed(1)} / ${p.videoTotal.toFixed(1)} 秒`
    : '—';
  el.statElapsed.textContent = p.elapsed ? formatDuration(p.elapsed) : '—';
  el.statRemain.textContent = p.remaining == null ? '—' : formatMinutes(p.remaining);
  el.statSegments.textContent = String(p.segments ?? 0);
}

/* ══════════════════════════════════════════════════════════════════════
   渲染：文字流 / 日志
   ══════════════════════════════════════════════════════════════════════ */

function streamRow(entry) {
  const li = document.createElement('li');
  const t = document.createElement('span'); t.className = 't'; t.textContent = `${entry.timestamp.toFixed(1)}s`;
  const v = document.createElement('span'); v.className = 'v'; v.textContent = entry.displayValue || '—';
  const u = document.createElement('span'); u.className = 'u'; u.textContent = entry.unit || '';
  const raw = document.createElement('span'); raw.className = 'raw';
  raw.textContent = (entry.raw && entry.raw !== entry.displayValue) ? `原文 ${entry.raw}` : '';
  li.append(t, v, u, raw);
  return li;
}

function logRow(text) {
  const li = document.createElement('li');
  if (/^\[\d+:\d+:\d+\]\s*\[\d\/5/.test(text)) li.className = 'is-stage';
  li.textContent = text;
  return li;
}

function renderStream(entries) {
  clear(el.stream);
  entries.forEach((e) => el.stream.appendChild(streamRow(e)));
  el.stream.scrollTop = el.stream.scrollHeight;
  el.streamCount.textContent = `${entries.length} 行`;
}

function renderLog(lines) {
  clear(el.log);
  lines.forEach((line) => el.log.appendChild(logRow(line)));
  el.log.scrollTop = el.log.scrollHeight;
  el.logCount.textContent = `${lines.length} 行`;
}

/* ══════════════════════════════════════════════════════════════════════
   渲染：校验信息（从引擎输出尽力映射）
   ══════════════════════════════════════════════════════════════════════ */

const SOURCE_LABEL = {
  vision_ocr: '画面识别',
  asr_unverified: '语音（未核验）',
  asr_fallback: '语音兜底',
};

const TIME_STATUS_LABEL = {
  complete: '完整时间',
  date_only: '仅日期',
  missing: '未识别',
  conflict: '来源冲突',
};

function renderIdentity(result) {
  const infoCard = document.getElementById('info-card');
  if (infoCard) infoCard.dataset.ready = String(Boolean(result));
  const balanceId = result && result.balanceId;
  const operatorId = result && result.operatorId;
  const sources = (result && result.identitySources) || {};
  const origin = (result && result.timeOrigin) || {};

  // 天平卡
  const cardState = balanceId ? 'is-ok' : 'is-empty';
  el.balanceCard.className = `balance-card ${cardState}`;
  setText(el.balanceId, balanceId, !balanceId);
  el.balanceSub.textContent = balanceId ? '天平编号' : '天平编号';
  el.balanceMeta.textContent = balanceId
    ? `来源：${SOURCE_LABEL[sources.balance_id] || '—'}　型号与科室未提供`
    : '识别完成后自动填入';
  el.balanceState.textContent = balanceId ? '已确认配置' : '待识别';
  el.balanceState.className = `badge ${balanceId ? 'badge-ok' : ''}`;

  // 表单
  setText(el.fOperator, operatorId, !operatorId);
  setText(el.fBalance, balanceId, !balanceId);
  setText(el.fDepartment, result && result.department, !(result && result.department));
  setText(el.fWeights, result && result.weightSet, !(result && result.weightSet));
  setText(el.fDate, origin.calendar_date, !origin.calendar_date);
  setText(el.fTime, origin.video_start, !origin.video_start);

  // 来源
  el.srcOperator.textContent = SOURCE_LABEL[sources.operator_id] || '未识别';
  el.srcBalance.textContent = SOURCE_LABEL[sources.balance_id] || '未识别';

  // 时间提示
  if (origin.status && origin.status !== 'complete') {
    el.fTime.title = `状态：${TIME_STATUS_LABEL[origin.status] || origin.status}`
      + (origin.source ? `　来源：${origin.source}` : '')
      + '　（视频未记录钟表时间，无法还原绝对拍摄时刻）';
    el.fDate.title = el.fTime.title;
  } else {
    el.fTime.removeAttribute('title');
    el.fDate.removeAttribute('title');
  }

  // 配置条
  const groups = (result && result.groups) || [];
  if (!groups.length) {
    el.configBar.textContent = '尚无识别结果。识别完成后这里会列出本次确认的标准重量组与次数。';
    el.configBar.className = 'config-bar';
  } else {
    const list = groups.map((g) => `${g.standard} g`).join(' / ');
    const totalCount = groups.reduce((sum, g) => sum + g.count, 0);
    const per = groups.length ? Math.round(totalCount / groups.length) : 0;
    clear(el.configBar);
    const b = document.createElement('b');
    b.textContent = `${dash(balanceId)} 已确认配置`;
    el.configBar.append(b, document.createTextNode(`　${list}`));
    const sep = document.createElement('span'); sep.className = 'sep'; sep.textContent = '|';
    el.configBar.append(sep, document.createTextNode(`每组连续测量 ${per} 次，共 ${totalCount} 次`));
    el.configBar.className = 'config-bar';
  }
}

/* ══════════════════════════════════════════════════════════════════════
   渲染：完整结果
   ══════════════════════════════════════════════════════════════════════ */

function renderCandidateEvidence(result) {
  const box = $('result-candidates');
  clear(box);
  const candidates = result?.visualCandidates || [];
  box.classList.toggle('is-hidden', !candidates.length || result.matched === result.total);
  if (!candidates.length || result.matched === result.total) return;
  box.append(UI.el('p', 'notice is-warn',
    `已识别 ${candidates.length} 个视觉稳定候选，请在记录详情中核对砝码组和称量次序。`));
  const labels = {
    first_visible_candidate: '首个可见候选，次序待核对',
    observed_unload: '与上一候选之间观察到回零',
    independence_not_proven: '独立称量次数待核对',
  };
  const { wrap, tbody } = UI.table([
    { label: '视频位置' }, { label: '候选示值' },
    { label: '换算值 g' }, { label: '次数证据' },
  ]);
  candidates.forEach((candidate) => {
    const row = UI.el('tr');
    const time = candidate.display_reading_timestamp ?? candidate.start;
    const position = UI.el('td');
    if (Number.isFinite(time)) {
      position.append(UI.button(`${time.toFixed(1)} s`, {
        onClick: () => { el.videoPreview.currentTime = time; },
      }));
    } else {
      position.textContent = '—';
    }
    row.append(position,
      UI.el('td', 'mono', `${candidate.display_value} ${candidate.display_unit || ''}`),
      UI.el('td', 'mono', dash(candidate.measured_value)),
      UI.el('td', null, labels[candidate.separation_evidence] || '称量次序待核对'));
    tbody.append(row);
  });
  box.append(wrap);
}

function renderResult(result) {
  STATE.result = result || null;
  renderCandidateEvidence(result);

  if (!result) {
    el.resultCard.classList.add('is-muted');
    el.resultBadge.classList.add('is-hidden');
    clear(el.resultSummary);
    clear(el.resultRows);
    clear(el.resultGroups);
    if (el.recordRemark) el.recordRemark.value = '无';
    el.btnNext.disabled = true;
    updateSubmitAvailability();
    return;
  }

  el.resultCard.classList.remove('is-muted');
  el.resultBadge.classList.remove('is-hidden');
  const prefilled = (result.measurements || []).filter(item => item.prefilled).length;
  const visualReview = result.recognitionMode === 'visual_candidates'
    && (result.matched < result.total || result.measurements.some(item => item.needsReview));
  el.resultBadge.className = `badge ${result.matched === result.total && !visualReview ? 'badge-ok' : 'badge-amber'}`;
  el.resultBadge.textContent = prefilled ? `已预填 ${prefilled} 次 · 待人工核对` : visualReview
    ? `待核对 · ${(result.visualCandidates || []).length} 个视觉候选`
    : result.matched === result.total ? '全部匹配' : `部分匹配 ${result.matched}/${result.total}`;
  el.btnNext.disabled = false;

  // 概要
  clear(el.resultSummary);
  [
    ['天平编号', result.balanceId || '未识别'],
    ['人员编号', result.operatorId || '未识别'],
    [visualReview ? '测量已有读数' : '称量匹配', `${result.matched} / ${result.total}`],
    ['处理耗时', formatDuration(result.seconds)],
    ['时间状态', TIME_STATUS_LABEL[result.timeStatus] || dash(result.timeStatus)],
  ].forEach(([k, v]) => {
    const box = document.createElement('div');
    box.className = 'item';
    const kk = document.createElement('span'); kk.className = 'k'; kk.textContent = k;
    const vv = document.createElement('span'); vv.className = 'v mono'; vv.textContent = v;
    box.append(kk, vv);
    el.resultSummary.appendChild(box);
  });

  if (result.warnings && result.warnings.length) {
    const previousWarn = el.resultSummary.parentNode.querySelector('.warn-list');
    if (previousWarn) previousWarn.remove();
    const wrap = document.createElement('div');
    wrap.className = 'warn-list';
    result.warnings.forEach((w) => {
      const b = document.createElement('span');
      b.className = 'badge badge-amber';
      b.textContent = w;
      wrap.appendChild(b);
    });
    el.resultSummary.after(wrap);
  }

  // 表格
  clear(el.resultRows);
  (result.measurements || []).forEach((m, i) => {
    const tr = document.createElement('tr');
    tr.style.animationDelay = `${Math.min(i * 40, 320)}ms`;

    [
      { text: dash(m.index), cls: 'num' },
      { text: m.standard == null ? '—' : m.standard.toFixed(1), cls: 'num' },
      { text: dash(m.display), cls: 'num strong' },
      { text: dash(m.unit), cls: '' },
      { text: dash(m.measuredDisplay ?? m.measured), cls: 'num strong' },
      { text: m.deviationMg == null
          ? '—'
          : (m.deviationMg >= 0 ? '+' : '') + m.deviationMg.toFixed(4), cls: 'num' },
    ].forEach(({ text, cls }) => {
      const td = document.createElement('td');
      td.className = cls;
      td.textContent = text;
      tr.appendChild(td);
    });

    const tdStatus = document.createElement('td');
    const badge = document.createElement('span');
    const ok = m.status === 'matched';
    badge.className = `badge ${m.needsReview ? 'badge-amber' : ok ? 'badge-ok' : 'badge-red'}`;
    badge.textContent = m.needsReview ? '待人工核对' : ok ? 'matched' : 'unmatched';
    tdStatus.appendChild(badge);
    tr.appendChild(tdStatus);

    const tdRel = document.createElement('td');
    tdRel.className = 'subtle';
    tdRel.textContent = m.relation || '—';
    tr.appendChild(tdRel);

    const tdWhy = document.createElement('td');
    tdWhy.className = 'subtle';
    tdWhy.textContent = m.reason || '—';
    tr.appendChild(tdWhy);

    el.resultRows.appendChild(tr);
  });

  // 分组统计
  clear(el.resultGroups);
  (result.groups || []).forEach((g) => {
    const box = document.createElement('div');
    box.className = 'group';
    const title = document.createElement('div');
    title.className = 'g-title';
    title.textContent = g.expectedCount === undefined
      ? `标准 ${g.standard.toFixed(1)} g · ${g.count} 次`
      : `标准 ${g.standard.toFixed(1)} g · ${g.count}/${g.expectedCount} 次有读数`;
    box.appendChild(title);
    [['组内极差', Number.isFinite(g.spreadMg) ? `${g.spreadMg.toFixed(4)} mg` : '待补齐'],
     ['平均偏差', Number.isFinite(g.meanMg)
       ? `${g.meanMg >= 0 ? '+' : ''}${g.meanMg.toFixed(4)} mg` : '待补齐']].forEach(([k, v]) => {
      const row = document.createElement('div');
      row.className = 'g-row';
      const kk = document.createElement('span'); kk.textContent = k;
      const vv = document.createElement('span'); vv.className = 'mono'; vv.textContent = v;
      row.append(kk, vv);
      box.appendChild(row);
    });
    el.resultGroups.appendChild(box);
  });

  updateSubmitAvailability();
}

/** 「提交复核」只有任务已生成记录、且本次还没提交过时才可用。 */
function updateSubmitAvailability() {
  if (!el.btnSubmitRecord) return;
  const ready = Boolean(STATE.taskRecordId)
    && STATE.recordReady
    && !STATE.sampleMode
    && !STATE.recordSubmitted;
  el.btnSubmitRecord.disabled = !ready;
  el.btnSubmitRecord.title = ready
    ? ''
    : STATE.recordSubmitted
      ? '这条记录已经提交过复核'
      : !STATE.recordReady
        ? '识别不完整或未判定，需人工核对后才能提交'
        : '识别完成后会自动生成记录，然后才能提交复核';
}

/* ══════════════════════════════════════════════════════════════════════
   导入视频（步骤 1）
   ══════════════════════════════════════════════════════════════════════ */

function setBusy(button, busy, label) {
  if (busy) {
    if (!button.dataset.originalHtml) button.dataset.originalHtml = button.innerHTML;
    button.disabled = true;
    if (label) button.textContent = label;
  } else {
    if (button.dataset.originalHtml) button.innerHTML = button.dataset.originalHtml;
    delete button.dataset.originalHtml;
    button.disabled = false;
  }
}

async function pickVideo() {
  clearNotice();
  setBusy(el.btnPick, true, '等待选择…');
  const previousMeta = el.videoMeta.textContent;
  el.videoMeta.textContent = '已打开系统文件窗口，请在其中选择 MP4';

  try {
    const resp = await apiFetch('/api/pick', { cache: 'no-store' });
    const data = await resp.json().catch(() => ({}));

    if (data.cancelled) {
      renderVideo(STATE.video);                 // 取消：恢复原显示
      return;
    }
    if (!resp.ok || data.error) {
      renderVideo(STATE.video);
      showNotice(data.message || `选择视频失败（HTTP ${resp.status}）`);
      return;
    }
    resetForNewVideo();
    STATE.video = data;
    renderVideo(data);
    renderProgress({ ...EMPTY_PROGRESS, videoTotal: data.duration || 0 });
    appendLine(el.log, logRow('[视频] 已选择新视频，请点击「开始识别」'));
  } catch (err) {
    renderVideo(STATE.video);
    showNotice(`无法连接本地服务：${err.message}`);
  } finally {
    setBusy(el.btnPick, false);
    if (STATE.video) renderVideo(STATE.video);
    else el.videoMeta.textContent = previousMeta;
  }
}

/** 选择新视频后清理上一次识别的任务、结果、日志和错误，避免显示“已完成”。 */
function resetForNewVideo() {
  stopPolling();
  clearTaskState();
  clearTaskError();
  STATE.eventIndex = 0;
  STATE.streamIndex = 0;
  STATE.pollFailures = 0;
  STATE.failedPopupTask = null;
  STATE.phase = 'ready';
  STATE.recordSubmitted = false;
  STATE.recordReady = false;
  STATE.taskId = null;
  STATE.taskRecordId = null;
  STATE.taskRecordNo = null;
  STATE.taskStartedAt = null;
  STATE.taskMessage = null;
  if (el.recordHint) el.recordHint.textContent = '';
  renderResult(null);
  renderIdentity(null);
  renderStream([]);
  renderLog([]);
  renderProgress(EMPTY_PROGRESS);
  clearNotice();
}

/* ══════════════════════════════════════════════════════════════════════
   运行识别 + 实时轮询
   ══════════════════════════════════════════════════════════════════════ */

/** 手机/网页共用的任务流的网页端：本地文件入队 → 轮询任务 → 取记录。 */

function newClientRequestId() {
  if (window.crypto && typeof window.crypto.randomUUID === 'function') {
    return window.crypto.randomUUID();
  }
  return `web-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

function pad2(value) {
  return String(value).padStart(2, '0');
}

function nowLocalInput() {
  const now = new Date();
  return `${now.getFullYear()}-${pad2(now.getMonth() + 1)}-${pad2(now.getDate())}`
    + `T${pad2(now.getHours())}:${pad2(now.getMinutes())}`;
}

/** datetime-local → 带时区的 ISO 8601（协议要求）。 */
function toIsoWithOffset(value) {
  const moment = new Date(value);
  if (Number.isNaN(moment.getTime())) {
    throw new Error('视频拍摄开始时间格式不正确');
  }
  const offset = -moment.getTimezoneOffset();
  const sign = offset >= 0 ? '+' : '-';
  const abs = Math.abs(offset);
  return `${moment.getFullYear()}-${pad2(moment.getMonth() + 1)}-`
    + `${pad2(moment.getDate())}T${pad2(moment.getHours())}:`
    + `${pad2(moment.getMinutes())}:${pad2(moment.getSeconds())}`
    + `${sign}${pad2(Math.floor(abs / 60))}:${pad2(abs % 60)}`;
}

function saveTaskState() {
  try {
    localStorage.setItem(accountStorageKey(TASK_KEY), JSON.stringify({
      userId: SESSION.user.id,
      id: STATE.taskId,
      startedAt: STATE.taskStartedAt,
      video: STATE.video,
    }));
    localStorage.removeItem(TASK_KEY);
  } catch (err) { /* 本地存储不可用不影响任务 */ }
}

function readTaskState() {
  try {
    const scoped = localStorage.getItem(accountStorageKey(TASK_KEY));
    if (scoped) {
      const saved = JSON.parse(scoped);
      return saved.userId === SESSION.user.id ? saved : null;
    }
    const raw = localStorage.getItem(TASK_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch (err) {
    return null;
  }
}

function clearTaskState() {
  try {
    localStorage.removeItem(accountStorageKey(TASK_KEY));
    localStorage.removeItem(TASK_KEY);
  } catch (err) { /* ignore */ }
}

function taskErrorMessage(data, fallback) {
  return (data && data.error && data.error.message)
    || (data && data.message) || fallback;
}

/** 确认视频拍摄开始时间。天平/砝码/科室由识别结果自动填入。 */
async function askTaskConfig() {
  try {
    const resp = await apiFetch('/api/record-options', { cache: 'no-store' });
    const options = await resp.json().catch(() => ({}));
    if (!resp.ok || !options.ok) {
      throw new Error(options.message || `读取台账失败（HTTP ${resp.status}）`);
    }
    if (!(options.balances || []).length || !(options.weightSets || []).length) {
      throw new Error('天平清单或砝码套装为空，请先由复核确认人员维护。');
    }

    const first = options.balances[0];
    const defaultSet = (options.weightSets || []).find(
      (item) => item.id === first.defaultWeightSetId) || options.weightSets[0];

    const suggested = STATE.video && STATE.video.suggested_start_time;
    if (suggested) {
      return {
        balanceId: first.id,
        weightSetId: defaultSet.id,
        department: first.department || '',
        videoStartTime: suggested,
      };
    }

    // 元数据和文件名都没有时间：先识别，完成后再让检验人员补填。
    return {
      balanceId: first.id,
      weightSetId: defaultSet.id,
      department: first.department || '',
      videoStartTime: null,
    };
  } catch (err) {
    showTaskFailure('TASK_START_FAILED', null, err.message);
    return null;
  }
}

/** 把 v1 记录详情转成现有结果表格能吃的形状。 */
function adaptRecord(detail) {
  const measurements = (detail.measurements || []).map((item) => ({
    index: item.measurement_seq,
    standard: item.nominal_value_g === null ? null : Number(item.nominal_value_g),
    display: item.raw_value,
    unit: item.raw_unit,
    decimals: null,
    measuredDisplay: item.normalized_value_g_display ?? item.normalized_value_g,
    measured: item.normalized_value_g === null
      ? null : Number(item.normalized_value_g_display ?? item.normalized_value_g),
    deviationMg: (item.normalized_value_g !== null && item.nominal_value_g !== null)
      ? (Number(item.normalized_value_g_display ?? item.normalized_value_g) - Number(item.nominal_value_g)) * 1000
      : null,
    status: item.raw_value === null ? 'unmatched' : 'matched',
    relation: item.measurement_time || '',
    reason: item.prefilled ? '视觉候选预填，待人工核对' : (item.anomalies || []).join(' / '),
    prefilled: Boolean(item.prefilled),
    needsReview: Boolean(item.needs_review),
  }));

  const groups = new Map();
  measurements.forEach((item) => {
    if (item.standard === null) return;
    if (!groups.has(item.standard)) groups.set(item.standard, []);
    groups.get(item.standard).push(item);
  });
  const groupRows = [...groups.entries()].map(([standard, items]) => {
    const deviations = items
      .filter((item) => item.measured !== null)
      .map((item) => (item.measured - standard) * 1000);
    return {
      standard,
      count: deviations.length,
      expectedCount: items.length,
      spreadMg: deviations.length && deviations.length === items.length
        ? Math.max(...deviations) - Math.min(...deviations) : null,
      meanMg: deviations.length && deviations.length === items.length
        ? deviations.reduce((sum, value) => sum + value, 0) / deviations.length : null,
    };
  });

  const warnings = [];
  if ((detail.measurements || []).some((item) => item.prefilled)) {
    warnings.push('视觉候选已预填，请核对砝码组、次数和示值后保存');
  } else if ((detail.measurements || []).some((item) => item.needs_review)) {
    warnings.push('存在缺测或待人工核对项');
  }

  return {
    balanceId: (detail.balance || {}).name || null,
    operatorId: (detail.operator || {}).name || null,
    department: detail.department || null,
    weightSet: (detail.weight_set || {}).name || null,
    identitySources: {},
    timeOrigin: {
      status: detail.time_status || 'missing',
      calendar_date: detail.verified_on,
      video_start: detail.video_started_at,
    },
    timeStatus: detail.time_status || 'missing',
    matched: measurements.filter((item) => item.status === 'matched').length,
    total: measurements.length,
    seconds: STATE.lastProgress?.elapsed ?? 0,
    recognitionMode: detail.recognition_evidence?.recognition_mode
      || (measurements.some(item => item.prefilled) ? 'visual_candidates' : null),
    visualCandidates: detail.visual_candidates || [],
    warnings,
    measurements,
    groups: groupRows,
  };
}

async function syncTaskRecord(recordId) {
  const userId = SESSION.user?.id;
  const resp = await apiFetch(`/api/v1/records/${encodeURIComponent(recordId)}`);
  const detail = await resp.json().catch(() => ({}));
  if (SESSION.user?.id !== userId) return;
  if (!resp.ok) {
    throw new Error(taskErrorMessage(detail, `读取记录失败（HTTP ${resp.status}）`));
  }
  const adapted = adaptRecord(detail);
  renderResult(adapted);
  renderIdentity(adapted);
  STATE.taskRecordId = detail.record_id;
  STATE.taskRecordNo = detail.record_no;
  if (el.recordRemark) {
    el.recordRemark.value = (detail.remark || '').trim() || '无';
  }
  const measurementsReady = detail.overall_result !== null
    && adapted.matched === adapted.total
    && !(detail.measurements || []).some(item => item.needs_review);
  STATE.recordReady = measurementsReady && !detail.operator_verification_required;
  STATE.recordSubmitted = detail.record_status !== 'draft';
  if (el.recordHint) {
    el.recordHint.textContent = `记录 ${detail.record_no}`
      + ` · ${RECORD_STATUS_LABEL[detail.record_status] || detail.record_status}`
      + (measurementsReady ? '' : ' · 测量待补齐或核对')
      + (detail.operator_verification_required ? ' · 请先人工核验人员' : '');
    const open = document.createElement('button'); open.type = 'button'; open.className = 'btn btn-ghost';
    open.textContent = detail.operator_verification_required
      ? '打开详情核验人员' : '核对测量 / 填写使用前条件';
    open.addEventListener('click', () => openRecord(detail.record_id));
    el.recordHint.append(document.createTextNode('　'), open);
  }
  updateSubmitAvailability();
  return {
    ok: true,
    recordNo: detail.record_no,
    count: adapted.matched,
    status: detail.record_status,
  };
}

function lockForRun() {
  STATE.running = true;
  el.btnRun.disabled = true;
  el.btnPick.disabled = true;
  el.btnSample.disabled = true;
  el.btnStop.classList.remove('is-hidden');
  el.btnStop.disabled = !STATE.taskId;
  el.btnStop.textContent = '中止';
}

function unlockAfterRun() {
  STATE.running = false;
  el.btnStop.classList.add('is-hidden');
  el.btnPick.disabled = false;
  el.btnSample.disabled = false;
  el.btnRun.disabled = !STATE.video;
}

async function startRun() {
  if (!STATE.video || STATE.running) return;

  const config = await askTaskConfig();
  if (!config) return;

  clearNotice();
  clearTaskError();
  STATE.eventIndex = 0;
  STATE.streamIndex = 0;
  STATE.pollFailures = 0;
  STATE.recordSubmitted = false;
  STATE.recordReady = false;
  STATE.taskId = null;
  STATE.taskRecordId = null;
  STATE.taskRecordNo = null;
  STATE.taskMessage = null;
  if (el.recordHint) el.recordHint.textContent = '';
  renderStream([]);
  renderLog([]);
  renderResult(null);
  renderIdentity(null);
  renderProgress({
    ...EMPTY_PROGRESS,
    status: 'queued',
    videoTotal: STATE.video.duration,
  });
  lockForRun();
  setPhase('queued');

  try {
    const resp = await apiFetch('/api/v1/tasks/local', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        client_request_id: newClientRequestId(),
        balance_id: config.balanceId,
        weight_set_id: config.weightSetId,
        department: config.department,
        video_start_time: config.videoStartTime,
        video_path: STATE.video.path,
      }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(taskErrorMessage(data, `启动失败（HTTP ${resp.status}）`));
    }

    STATE.taskId = data.task_id;
    el.btnStop.disabled = false;
    STATE.video.task_video_url = data.video_url;
    STATE.taskStartedAt = Date.now();
    saveTaskState();
    appendLine(el.log, logRow(`[任务] 已创建 ${data.task_id}，等待处理`));
    startPolling();
  } catch (err) {
    unlockAfterRun();
    setPhase(STATE.video ? 'ready' : 'idle');
    showTaskFailure('TASK_START_FAILED', null, err.message);
  }
}

function startPolling() {
  stopPolling();
  STATE.pollTimer = setInterval(pollOnce, POLL_INTERVAL_MS);
  pollOnce();
}

function stopPolling() {
  if (STATE.pollTimer) {
    clearInterval(STATE.pollTimer);
    STATE.pollTimer = null;
  }
}

async function pollOnce() {
  if (!STATE.taskId) return;
  const taskId = STATE.taskId;
  try {
    const resp = await apiFetch(
      `/api/v1/tasks/${encodeURIComponent(taskId)}`, { cache: 'no-store' });
    const data = await resp.json().catch(() => ({}));
    if (STATE.taskId !== taskId) return;
    if (resp.status === 403 || resp.status === 404) {
      clearTaskState();
      STATE.video = null;
      clearAll();
      unlockAfterRun();
      showNotice('任务已失效或无权访问，请重新选择视频。', 'info');
      return;
    }
    if (!resp.ok) {
      throw new Error(taskErrorMessage(data, `HTTP ${resp.status}`));
    }
    STATE.pollFailures = 0;
    applyTask(data);
  } catch (err) {
    if (STATE.taskId !== taskId) return;
    STATE.pollFailures += 1;
    if (STATE.pollFailures >= POLL_MAX_FAILURES) {
      stopPolling();
      unlockAfterRun();
      setPhase('failed');
      showTaskFailure('POLL_LOST', STATE.taskId,
        `连续 ${STATE.pollFailures} 次未能读取任务进度：${err.message}。连接恢复后请查看任务状态。`);
    }
  }
}

function applyTask(task) {
  if (task.cancel_requested) {
    el.btnStop.textContent = '正在中止…';
  }
  if (STATE.video && task.video_url) {
    STATE.video.task_video_url = task.video_url;
    if (!el.videoPreview.getAttribute('src') || el.videoPreview.error) updateVideoPreview(task.video_url);
  }
  const stage = task.stage || '';
  if (task.message && task.message !== STATE.taskMessage) {
    STATE.taskMessage = task.message;
    appendLine(el.log, logRow(
      `[${STAGE_LABEL[stage] || stage || '任务'}] ${task.message}`));
  }

  const percent = task.progress_percent === null
    || task.progress_percent === undefined ? 0 : task.progress_percent;
  const duration = (STATE.video && STATE.video.duration) || 0;
  const phase = { queued: 'queued', processing: 'running', completed: 'done', failed: 'failed' }[task.status];
  const started = Date.parse(task.started_at);
  const finished = Date.parse(task.finished_at);
  const elapsed = phase !== 'queued' && Number.isFinite(started)
    ? Math.max(0, ((Number.isFinite(finished) ? finished : Date.now()) - started) / 1000)
    : 0;
  setPhase(phase);
  renderProgress({
    status: phase,
    percent,
    videoSeconds: duration * percent / 100,
    videoTotal: duration,
    elapsed,
    remaining: null,
    segments: 0,
    frames: 0,
    stage: STAGE_LABEL[stage] || stage,
  });

  if (Array.isArray(task.stream)) {
    renderStream(task.stream);
  }

  if (task.status === 'completed' || task.status === 'failed') {
    finishTask(task);
  }
}

async function promptTaskStartTime(task) {
  const taskId = task.task_id || task.id;
  const recordId = await window.UI.modal({
    title: '填写视频拍摄开始时间',
    hint: '视频元数据和文件名都没有提供拍摄时间，请按录制设备的实际开始时间填写。',
    submitText: '生成记录',
    fields: [
      {
        name: 'videoStart', label: '视频拍摄开始时间',
        type: 'datetime-local', required: true, value: nowLocalInput(),
        hint: '默认当前时间，请按实际拍摄开始时间修改。',
      },
    ],
    onSubmit: async (fields) => {
      const resp = await apiFetch(`/api/v1/tasks/${encodeURIComponent(taskId)}/start-time`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          video_start_time: toIsoWithOffset(fields.videoStart),
        }),
      });
      const payload = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(taskErrorMessage(payload, `生成记录失败（HTTP ${resp.status}）`));
      if (!payload.record?.id) throw new Error('服务端没有返回记录');
      return payload.record.id;
    },
  });
  if (!recordId) {
    showNotice('识别已完成，填写拍摄时间后才会生成记录。', 'info');
    return;
  }
  try {
    await syncTaskRecord(recordId);
    setPhase('done');
    saveTaskState();
  } catch (err) {
    showTaskFailure('RECORD_READ_FAILED', taskId, `记录已生成，但读取失败：${err.message}`);
  }
}

async function finishTask(task) {
  const taskId = task.task_id || task.id;
  stopPolling();
  unlockAfterRun();

  if (task.status === 'failed') {
    if (task.error?.code === 'TASK_CANCELLED') {
      clearTaskState();
      clearTaskError();
      setPhase('stopped');
      renderProgress({ ...STATE.lastProgress, status: 'stopped' });
      showNotice('识别任务已中止，可重新选择视频。', 'info');
      return;
    }
    setPhase('failed');
    const err = task.error || {};
    showTaskFailure(err.code || 'TASK_FAILED', taskId, err.message);
    return;
  }

  clearTaskError();
  setPhase('done');
  if (!task.record_id) {
    if (task.status === 'completed' && task.needs_start_time) {
      await promptTaskStartTime(task);
      return;
    }
    showTaskFailure('RECORD_CREATE_FAILED', taskId, '识别已完成，但服务没有返回关联记录。');
    return;
  }
  try {
    await syncTaskRecord(task.record_id);
    // 成功状态直接由识别结果卡片展示，不再额外弹一条长提示。
  } catch (err) {
    showTaskFailure('RECORD_READ_FAILED', taskId, `记录已生成，但读取失败：${err.message}`);
  }
}

async function stopRun() {
  if (!STATE.taskId || !STATE.running) return;
  const taskId = STATE.taskId;
  const userId = SESSION.user?.id;
  el.btnStop.disabled = true;
  try {
    const response = await apiFetch(`/api/v1/tasks/${encodeURIComponent(taskId)}/cancel`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
    });
    const task = await response.json().catch(() => ({}));
    if (STATE.taskId !== taskId || SESSION.user?.id !== userId) return;
    if (!response.ok) throw new Error(taskErrorMessage(task, '中止失败'));
    applyTask(task);
  } catch (err) {
    if (STATE.taskId === taskId && SESSION.user?.id === userId) showNotice(`中止失败：${err.message}`);
  } finally {
    el.btnStop.disabled = false;
  }
}

/* ── 提交复核（记录由任务自动生成）────────────────────────────────── */

async function submitRecord() {
  if (STATE.sampleMode) {
    showNotice('当前显示的是示例数据，不能提交复核。', 'info');
    return;
  }
  if (!STATE.taskRecordId) {
    showNotice('还没有生成记录。请先选择视频并完成一次识别。');
    return;
  }
  if (STATE.recordSubmitted) {
    showNotice(`记录 ${STATE.taskRecordNo || ''} 已经提交过复核。`, 'info');
    return;
  }
  if (!STATE.recordReady) {
    await window.UI.dialog({
      title: '无法提交复核',
      hint: '识别不完整或未判定，请先核对测量明细。',
    });
    return;
  }

  const button = el.btnSubmitRecord;
  button.disabled = true;
  button.textContent = '提交中…';
  try {
    const remark = (el.recordRemark && el.recordRemark.value || '').trim() || '无';
    const remarkResp = await apiFetch(
      `/api/records/${encodeURIComponent(STATE.taskRecordId)}/remark`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ remark }),
      });
    const remarkData = await remarkResp.json().catch(() => ({}));
    if (!remarkResp.ok || !remarkData.ok) {
      throw new Error(remarkData.message || `备注保存失败（HTTP ${remarkResp.status}）`);
    }

    const resp = await apiFetch(
      `/api/records/${encodeURIComponent(STATE.taskRecordId)}/submit`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
      });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || !data.ok) {
      throw new Error(data.message || `提交失败（HTTP ${resp.status}）`);
    }

    STATE.recordSubmitted = true;
    const recordNo = (data.record || {}).recordNo || STATE.taskRecordNo;
    el.recordHint.textContent = `已提交 ${recordNo}`;
    toast(`记录 ${recordNo} 已提交复核`, 'info');
    showNotice(`记录 ${recordNo} 已提交复核，可在复核中心的「待复核记录」中查看。`, 'info');
  } catch (err) {
    await window.UI.dialog({ title: '提交复核失败', hint: err.message });
  } finally {
    button.textContent = '提交复核';
    updateSubmitAvailability();
  }
}

/** 刷新页面后接管仍在后台队列里的任务 */
async function restoreOnBoot() {
  if (!SESSION.permissions.includes('verification.create')) return;

  const saved = readTaskState();
  if (!saved || !saved.id) return;
  const userId = SESSION.user.id;
  try {
    const response = await apiFetch(`/api/v1/tasks/${encodeURIComponent(saved.id)}`, { cache: 'no-store' });
    const task = await response.json().catch(() => ({}));
    if (SESSION.user?.id !== userId) return;
    if (response.status === 403 || response.status === 404 || (response.ok && task.user_id !== userId)) {
      clearTaskState();
      return;
    }
    if (!response.ok) throw new Error('任务恢复失败');
  } catch (err) {
    if (SESSION.user?.id === userId) showNotice('暂时无法恢复识别任务，请稍后刷新。', 'info');
    return;
  }

  if (saved.video && !STATE.video) {
    STATE.video = { ...saved.video, preview_url: saved.video.task_video_url || saved.video.preview_url };
    renderVideo(STATE.video);
  }
  STATE.taskId = saved.id;
  STATE.taskStartedAt = saved.startedAt || Date.now();
  STATE.taskMessage = null;
  saveTaskState();
  lockForRun();
  setPhase('queued');
  appendLine(el.log, logRow(`[任务] 继续跟进 ${saved.id}`));
  startPolling();
}

/* ══════════════════════════════════════════════════════════════════════
   草稿 / 退出
   ══════════════════════════════════════════════════════════════════════ */

function saveDraft() {
  if (!STATE.video && !STATE.result) {
    showNotice('还没有可保存的内容——先选择视频或完成一次识别。');
    return;
  }
  const draft = {
    userId: SESSION.user.id,
    savedAt: new Date().toISOString(),
    videoName: STATE.video ? (STATE.video.name || STATE.video.path) : null,
    videoPath: STATE.video ? STATE.video.path : null,
    balanceId: STATE.result ? STATE.result.balanceId : null,
    operatorId: STATE.result ? STATE.result.operatorId : null,
    matched: STATE.result ? `${STATE.result.matched}/${STATE.result.total}` : null,
  };
  try {
    localStorage.setItem(accountStorageKey(DRAFT_KEY), JSON.stringify(draft));
    localStorage.removeItem(DRAFT_KEY);
  } catch (err) {
    showNotice(`草稿保存失败（浏览器拒绝写入本地存储）：${err.message}`);
    return;
  }
  const when = new Date(draft.savedAt).toLocaleString('zh-CN', { hour12: false });
  showNotice(`草稿已保存到本机浏览器（${when}）。内容：${draft.videoName || '无视频'}`
             + (draft.balanceId ? ` · ${draft.balanceId}` : ''), 'info');
}

function readDraft() {
  try {
    localStorage.removeItem(DRAFT_KEY);
    const raw = localStorage.getItem(accountStorageKey(DRAFT_KEY));
    const draft = raw ? JSON.parse(raw) : null;
    return draft?.userId === SESSION.user.id ? draft : null;
  } catch {
    return null;
  }
}

function exitSession() {
  if (STATE.running) {
    const ok = window.confirm(
      '识别任务已在后台队列中，退出页面不会停止任务。\n确定退出本次校验吗？');
    if (!ok) return;
  } else {
    const ok = window.confirm(
      '退出后本页的识别结果与运行日志将清空（磁盘上的输出目录不受影响）。\n确定退出本次校验吗？');
    if (!ok) return;
  }
  stopPolling();
  clearTaskState();
  STATE.video = null;
  STATE.sampleMode = false;
  clearAll();
  clearNotice();
  el.btnSample.textContent = '载入示例数据';
}

/* ══════════════════════════════════════════════════════════════════════
   示例数据（取自 13d9 视频的真实运行结果）——仅供评估布局
   ══════════════════════════════════════════════════════════════════════ */

const MOCK_VIDEO = {
  path: 'E:\\balancejiasu\\raw\\13d9ccc8268f3f6c7d1dfd33e9716159.mp4',
  name: '13d9ccc8268f3f6c7d1dfd33e9716159.mp4',
  size_bytes: 35762406,
  duration: 393.621167,
  width: 544, height: 960, has_audio: true,
  eta_seconds: 447.6, eta_calibrated: true,
};

const MOCK_PROGRESS = {
  status: 'running', percent: 35.2, videoSeconds: 138.5, videoTotal: 393.6,
  elapsed: 156, remaining: 290, segments: 3,
};

const MOCK_STREAM = [
  { timestamp: 128.0, displayValue: '0.0000',   unit: 'g', raw: '0.0000' },
  { timestamp: 130.4, displayValue: '0.0000',   unit: 'g', raw: '0.0000' },
  { timestamp: 132.7, displayValue: '00000',    unit: 'g', raw: '00000' },
  { timestamp: 135.3, displayValue: '0.0000',   unit: 'mg', raw: '0.0' },
  { timestamp: 137.7, displayValue: '0.0001',   unit: 'g', raw: '0.0001' },
  { timestamp: 138.0, displayValue: '0.0000',   unit: 'g', raw: '0.0000' },
  { timestamp: 138.5, displayValue: '100.0003', unit: 'g', raw: '1OO.0003' },
  { timestamp: 139.0, displayValue: '24.9415',  unit: 'g', raw: '24.9415' },
  { timestamp: 139.3, displayValue: '94.5399',  unit: 'g', raw: '94.5399' },
  { timestamp: 140.0, displayValue: '100.7734', unit: 'g', raw: '100.7734' },
  { timestamp: 140.3, displayValue: '100.0004', unit: 'g', raw: 'l00.0004' },
  { timestamp: 140.7, displayValue: '1000003',  unit: 'g', raw: '1000003' },
  { timestamp: 141.0, displayValue: '100.0003', unit: 'g', raw: '100.0003' },
];

const MOCK_LOG = [
  '[22:32:15] 开始处理：13d9ccc8268f3f6c7d1dfd33e9716159.mp4；设备：cpu。正在加载识别依赖……',
  '[22:32:20] [1/5] 读取视频信息……',
  '[22:32:20] 视频全长 393.6 秒；本次处理 393.6 秒；音轨：有。',
  '[22:32:20] [2/5] 加载全图 OCR 模型，首次初始化可能较慢……',
  '[22:32:23] [2/5] 加载局部读数 OCR 模型……',
  '[22:32:23] [3/5] 开始逐帧 OCR 和稳定示值检测；百分比仅表示视频画面处理进度。',
  '[22:32:51] [3/5 OCR] 7.7% | 视频 30.3/393.6 秒 | 已耗时 28 秒 | 采样 92 帧 | 稳定区间 0 | 示值 0.0000 g',
  '[22:32:56] [3/5 OCR] 8.9% | 视频 35.0/393.6 秒 | 已耗时 33 秒 | 采样 106 帧 | 稳定区间 1 | 示值 0.0000 g',
  '[22:33:07] [3/5 OCR] 11.0% | 视频 43.3/393.6 秒 | 已耗时 44 秒 | 采样 131 帧 | 稳定区间 1 | 示值 100.0004 None',
  '[22:33:18] [3/5 OCR] 13.3% | 视频 52.3/393.6 秒 | 已耗时 55 秒 | 采样 158 帧 | 稳定区间 2 | 示值 100.0003 g',
  '[22:35:44] [3/5 OCR] 40.0% | 视频 157.3/393.6 秒 | 已耗时 201 秒 | 采样 473 帧 | 稳定区间 5 | 示值 20000.1 None',
];

const MOCK_RESULT = {
  balanceId: 'F002',
  operatorId: 'JY001',
  identitySources: { balance_id: 'vision_ocr', operator_id: 'vision_ocr' },
  timeOrigin: { status: 'date_only', calendar_date: '2026-09-10', video_start: null,
                source: 'opening_speech' },
  timeStatus: 'date_only',
  matched: 9, total: 9, seconds: 446.1,
  warnings: ['recording_clock_missing', 'opening_time_asr_low_confidence'],
  measurements: [
    { index: 1, standard: 100.0, display: '100.0003', unit: 'g',  measured: 100.0003, deviationMg: +0.3000, status: 'matched', relation: 'after_speech' },
    { index: 2, standard: 100.0, display: '100.0004', unit: 'g',  measured: 100.0004, deviationMg: +0.4000, status: 'matched', relation: 'after_speech' },
    { index: 3, standard: 100.0, display: '100.0004', unit: 'g',  measured: 100.0004, deviationMg: +0.4000, status: 'matched', relation: 'after_speech' },
    { index: 1, standard: 20.0,  display: '20000.2',  unit: 'mg', measured: 20.0002,  deviationMg: +0.2000, status: 'matched', relation: 'after_speech' },
    { index: 2, standard: 20.0,  display: '20000.1',  unit: 'mg', measured: 20.0001,  deviationMg: +0.1000, status: 'matched', relation: 'after_speech' },
    { index: 3, standard: 20.0,  display: '20000.1',  unit: 'mg', measured: 20.0001,  deviationMg: +0.1000, status: 'matched', relation: 'after_speech' },
    { index: 1, standard: 2.0,   display: '2000.08',  unit: 'mg', measured: 2.00008,  deviationMg: +0.0800, status: 'matched', relation: 'after_speech' },
    { index: 2, standard: 2.0,   display: '2000.05',  unit: 'mg', measured: 2.00005,  deviationMg: +0.0500, status: 'matched', relation: 'after_speech' },
    { index: 3, standard: 2.0,   display: '2000.04',  unit: 'mg', measured: 2.00004,  deviationMg: +0.0400, status: 'matched', relation: 'after_speech' },
  ],
  groups: [
    { standard: 100.0, count: 3, spreadMg: 0.1000, meanMg: +0.3667 },
    { standard: 20.0,  count: 3, spreadMg: 0.1000, meanMg: +0.1333 },
    { standard: 2.0,   count: 3, spreadMg: 0.0400, meanMg: +0.0567 },
  ],
};

function clearAll() {
  stopPolling();
  clearTaskError();
  STATE.eventIndex = 0;
  STATE.streamIndex = 0;
  STATE.pollFailures = 0;
  STATE.failedPopupTask = null;
  STATE.phase = 'idle';
  STATE.recordSubmitted = false;
  STATE.recordReady = false;
  STATE.taskId = null;
  STATE.taskRecordId = null;
  STATE.taskRecordNo = null;
  STATE.taskStartedAt = null;
  STATE.taskMessage = null;
  renderVideo(null);
  renderProgress(EMPTY_PROGRESS);
  renderStream([]);
  renderLog([]);
  renderResult(null);
  renderIdentity(null);
  if (el.recordHint) el.recordHint.textContent = '';
  el.btnStop.classList.add('is-hidden');
  setPhase('idle');
}

function toggleSample() {
  if (STATE.running) return;

  STATE.sampleMode = !STATE.sampleMode;

  if (!STATE.sampleMode) {
    STATE.video = null;
    clearTaskState();
    clearAll();
    el.btnSample.textContent = '载入示例数据';
    clearNotice();
    return;
  }

  STATE.video = null;
  renderVideo(MOCK_VIDEO);
  el.btnRun.disabled = true;                 // 示例视频不能真的跑
  STATE.phase = 'done';
  setPhase('done');
  renderProgress(MOCK_PROGRESS);
  renderStream(MOCK_STREAM);
  renderLog(MOCK_LOG);
  renderResult(MOCK_RESULT);
  renderIdentity(MOCK_RESULT);
  if (el.recordHint) el.recordHint.textContent = '示例数据不能提交复核';
  el.btnSample.textContent = '清除示例数据';
  showNotice('当前显示的是示例数据（取自 13d9 视频的真实运行结果），不是本次运行。', 'info');
}

/* ══════════════════════════════════════════════════════════════════════
   对外接口：给 ui/pages/*.js 使用
   ----------------------------------------------------------------------
   页面脚本在 app.js 之前加载，只做「注册」；真正调用这些函数是在
   路由挂载页面时，那时 boot() 已经跑过，window.Balance 一定存在。
   ══════════════════════════════════════════════════════════════════════ */

function toast(message, kind = 'info') {
  const stack = document.getElementById('toast-stack');
  if (!stack) return;
  const node = document.createElement('div');
  node.className = `toast toast-${kind}`;
  node.textContent = message;
  stack.appendChild(node);
  setTimeout(() => node.classList.add('is-out'), 3200);
  setTimeout(() => node.remove(), 3900);
}

window.Balance = {
  apiFetch,
  getSession: () => SESSION,
  goTo,
  openRecord,
  navigate,
  refreshReturnedRecords,
  toast,
  helpers: { $, clear, dash, setText, formatDuration, formatMinutes, formatSize },
};

/* ══════════════════════════════════════════════════════════════════════
   启动
   ══════════════════════════════════════════════════════════════════════ */

async function boot() {
  // ① 先确认身份。未登录会被 requireSession 直接送到登录页，后面的初始化不再执行。
  let session;
  try {
    session = await requireSession();
  } catch (err) {
    return;
  }

  window.addEventListener('storage', (event) => {
    if (event.key !== ACTIVE_ACCOUNT_KEY || event.newValue === SESSION.user?.id) return;
    STATE.video = null;
    clearAll();
    SESSION.user = null;
    location.replace('/login.html?reason=expired');
  });
  try { localStorage.setItem(ACTIVE_ACCOUNT_KEY, SESSION.user.id); } catch (err) { /* ignore */ }

  // ② 路由：地址栏里已有 hash 就停在那儿（刷新保持位置），否则去角色默认入口
  const landingKey = keyFromRoute(session.landing) || 'workbench.new';
  const initialRoute = parseHash();
  const initialKey = initialRoute ? initialRoute.key : landingKey;
  navigate(initialKey, initialRoute?.param ?? null, initialRoute || {});
  if (session.landing && !location.hash) {
    history.replaceState(null, '', session.landing);   // 不触发 hashchange
  }
  window.addEventListener('hashchange', () => {
    const route = parseHash();
    if (route) navigate(route.key, route.param, route);
  });

  loadHealthInfo();                          // 页脚显示引擎位置（服务端告知）
  clearAll();
  clearNotice();

  el.btnPick.addEventListener('click', pickVideo);
  el.videoPreview.addEventListener('error', () => {
    if (el.videoPreview.getAttribute('src')) el.videoPreviewError.classList.remove('is-hidden');
  });
  el.btnSample.addEventListener('click', toggleSample);
  el.btnRun.addEventListener('click', startRun);
  el.btnStop.addEventListener('click', () => { if (STATE.sampleMode) toggleSample(); else stopRun(); });
  el.btnDraft.addEventListener('click', saveDraft);
  el.btnLogout.addEventListener('click', logout);
  el.btnCancel.addEventListener('click', exitSession);
  if (el.btnSubmitRecord) el.btnSubmitRecord.addEventListener('click', submitRecord);
  el.btnNext.addEventListener('click', () => {
    document.getElementById('result-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  window.addEventListener('beforeunload', stopPolling);
  window.addEventListener('beforeunload', stopMediaPlayback);
  window.addEventListener('pagehide', stopMediaPlayback);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && STATE.taskId && STATE.pollTimer) pollOnce();
    if (!document.hidden) refreshReturnedRecords();
  });

  // 开发辅助：?sample=1 直接看填满数据的布局
  if (new URLSearchParams(location.search).get('sample') === '1') {
    goTo('workbench.new');
    toggleSample();
    return;
  }

  const draft = readDraft();
  if (draft && draft.videoName && initialKey === 'workbench.new') {
    const when = new Date(draft.savedAt).toLocaleString('zh-CN', { hour12: false });
    showNotice(`存在未完成的草稿：${draft.videoName}（${when}）。重新选择该文件即可继续。`, 'info');
  }

  restoreOnBoot();                           // 刷新后接管仍在内存里的作业
  let showReminder = false;
  try {
    const loginUser = sessionStorage.getItem('balance-jiaoyan-returned-login');
    showReminder = loginUser === SESSION.user.id;
    sessionStorage.removeItem('balance-jiaoyan-returned-login');
  } catch (err) { /* 浏览器禁用会话存储 */ }
  refreshReturnedRecords({ showReminder });
}

boot();
