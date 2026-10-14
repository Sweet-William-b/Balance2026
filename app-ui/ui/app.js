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
  steps:       $('steps'),
  crumbCurrent:$('crumb-current'),

  // 视图
  viewNew:     $('view-new'),
  viewHolder:  $('view-placeholder'),
  phTitle:     $('ph-title'),
  phDesc:      $('ph-desc'),
  phMeta:      $('ph-meta'),
  defaultPwdWarning: $('default-pwd-warning'),

  // 视频卡
  videoBadge:  $('video-badge'),
  dropzone:    $('dropzone'),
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
  result: null,
};

const POLL_INTERVAL_MS = 1000;
const POLL_MAX_FAILURES = 5;
const DRAFT_KEY = 'balance-jiaoyan-draft';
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
 * 已经实现了页面的目录项。P1 只做了「新建校验」这一页。
 * 其余条目仍然**按权限正常置灰或可点**，只是会跳到占位视图说明"后续阶段实现"。
 */
const IMPLEMENTED_PAGES = new Set(['workbench.new']);

/**
 * 每个目录项的标题与说明。标题与菜单一致，说明用于占位视图。
 * ``phase`` 是计划在哪一期实现 —— 让人知道这块不是漏了，是排期在后面。
 */
const ROUTE_INFO = {
  'workbench.overview': { title: '工作台概览', desc: '汇总本人待处理的校验任务与最近的校验记录。', phase: 'P3' },
  'workbench.new':      { title: '新建校验',   desc: '导入完整视频，确认人员、天平和砝码套后进入数据核对。', phase: null },
  'workbench.mine':     { title: '我的记录',   desc: '查看本人创建或授权范围内的校验记录。', phase: 'P3' },
  'review.pending':     { title: '待复核记录', desc: '复核确认人员查看记录明细与判定依据，执行确认或退回。', phase: 'P5' },
  'review.all':         { title: '全部记录',   desc: '按天平、日期范围、人员、结论、状态组合查询。', phase: 'P7' },
  'review.trend':       { title: '历史趋势',   desc: '示值或示值偏差随时间的变化趋势、允许上下限与异常点。', phase: 'P7' },
  'config.balance':     { title: '天平清单',   desc: '维护天平及其量程、分度值、砝码组合与允许限值。', phase: 'P6' },
  // ★ 人员与权限页已于 2026-10-14 随管理员相关内容一并移除。
  //   菜单项仍按 FR-AUTH-02 保留在固定位置（置灰），点进去是这个占位页。
  'config.users':       { title: '人员与权限', desc: '新增、修改、停用账户并分配角色。该页面暂未开放。', phase: null },
  'config.audit':       { title: '审计日志',   desc: '登录、导入、修正、提交、复核、配置变更、导出等关键行为的留痕。', phase: 'P2' },
  'config.backup':      { title: '备份与恢复', desc: '备份与恢复数据库和文件。', phase: 'P8' },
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

/** 当前地址栏 hash 对应的目录项 key。 */
function keyFromHash() {
  return keyFromRoute(location.hash);
}

/** 切换视图。 */
function navigate(key) {
  const info = ROUTE_INFO[key] || { title: key, desc: '', phase: null };
  const implemented = IMPLEMENTED_PAGES.has(key);

  if (el.viewNew) el.viewNew.hidden = key !== 'workbench.new';
  if (el.viewHolder) el.viewHolder.hidden = implemented;

  if (!implemented) {
    if (el.phTitle) el.phTitle.textContent = info.title;
    if (el.phDesc) el.phDesc.textContent = info.desc || '该功能将在后续阶段实现。';
    if (el.phMeta) {
      el.phMeta.textContent = info.phase ? `计划在 ${info.phase} 阶段实现` : '';
    }
  }

  if (el.crumbCurrent) el.crumbCurrent.textContent = info.title;
  document.title = `${info.title} · 电子天平日常校验`;

  document.querySelectorAll('.nav-item').forEach((node) => {
    const on = node.dataset.key === key;
    node.classList.toggle('is-active', on);
    if (on) node.setAttribute('aria-current', 'page');
    else node.removeAttribute('aria-current');
  });

  window.scrollTo({ top: 0, behavior: 'smooth' });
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
  try {
    await fetch('/api/logout', { method: 'POST' });
  } catch (err) {
    /* 服务端不可达也要让前端回到登录页 */
  }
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

/* ── 阶段与徽标 ───────────────────────────────────────────────────────── */

function setPhase(phase) {
  STATE.phase = phase;

  const badges = {
    idle:    ['待导入', ''],
    ready:   ['已就绪', 'badge-blue'],
    running: ['识别中', 'badge-blue'],
    done:    ['已完成', 'badge-ok'],
    failed:  ['失败', 'badge-red'],
    stopped: ['已中止', 'badge-amber'],
  };
  const [text, cls] = badges[phase] || badges.idle;
  el.videoBadge.textContent = text;
  el.videoBadge.className = `badge ${cls}`;

  const infoBadges = {
    idle:    ['导入前确认', 'badge-amber'],
    ready:   ['导入前确认', 'badge-amber'],
    running: ['识别中', 'badge-blue'],
    done:    ['已确认', 'badge-ok'],
    failed:  ['未完成', 'badge-red'],
    stopped: ['未完成', 'badge-amber'],
  };
  const [itext, icls] = infoBadges[phase] || infoBadges.idle;
  el.infoBadge.textContent = itext;
  el.infoBadge.className = `badge ${icls}`;

  // 步骤条：1 导入视频 → 2 核对测量 → 3 提交复核 → 4 确认归档
  const active = phase === 'done' ? 2 : 1;
  [...el.steps.children].forEach((li) => {
    const n = Number(li.dataset.step);
    li.classList.toggle('is-active', n === active);
    li.classList.toggle('is-done', n < active);
  });
}

/* ══════════════════════════════════════════════════════════════════════
   渲染：视频信息
   ══════════════════════════════════════════════════════════════════════ */

function renderVideo(video) {
  if (!video) {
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

/* ══════════════════════════════════════════════════════════════════════
   渲染：进度
   ══════════════════════════════════════════════════════════════════════ */

const STATUS_DOT = { idle: 'dot-idle', running: 'dot-running', done: 'dot-done', failed: 'dot-failed', stopped: 'dot-idle' };
const STATUS_TEXT = { idle: '空闲', running: '正在识别', done: '已完成', failed: '失败', stopped: '已中止' };

function renderProgress(p) {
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
  setText(el.fDepartment, null, true);
  setText(el.fWeights, null, true);
  setText(el.fDate, origin.calendar_date, !origin.calendar_date);
  setText(el.fTime, origin.video_start, !origin.video_start);

  // 来源
  el.srcOperator.textContent = SOURCE_LABEL[sources.operator_id] || '未识别';
  el.srcBalance.textContent = SOURCE_LABEL[sources.balance_id] || '未识别';

  // 顶栏人员
  el.userLabel.textContent = dash(operatorId);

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

function renderResult(result) {
  STATE.result = result || null;

  if (!result) {
    el.resultCard.classList.add('is-muted');
    el.resultBadge.classList.add('is-hidden');
    clear(el.resultSummary);
    clear(el.resultRows);
    clear(el.resultGroups);
    el.btnNext.disabled = true;
    return;
  }

  el.resultCard.classList.remove('is-muted');
  el.resultBadge.classList.remove('is-hidden');
  el.resultBadge.className = `badge ${result.matched === result.total ? 'badge-ok' : 'badge-amber'}`;
  el.resultBadge.textContent = result.matched === result.total ? '全部匹配' : `部分匹配 ${result.matched}/${result.total}`;
  el.btnNext.disabled = false;

  // 概要
  clear(el.resultSummary);
  [
    ['天平编号', result.balanceId || '未识别'],
    ['人员编号', result.operatorId || '未识别'],
    ['称量匹配', `${result.matched} / ${result.total}`],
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
      { text: dash(m.measured), cls: 'num strong' },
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
    badge.className = `badge ${ok ? 'badge-ok' : 'badge-red'}`;
    badge.textContent = ok ? 'matched' : 'unmatched';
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
    title.textContent = `标准 ${g.standard.toFixed(1)} g · ${g.count} 次`;
    box.appendChild(title);
    [['组内极差', `${g.spreadMg.toFixed(4)} mg`],
     ['平均偏差', `${g.meanMg >= 0 ? '+' : ''}${g.meanMg.toFixed(4)} mg`]].forEach(([k, v]) => {
      const row = document.createElement('div');
      row.className = 'g-row';
      const kk = document.createElement('span'); kk.textContent = k;
      const vv = document.createElement('span'); vv.className = 'mono'; vv.textContent = v;
      row.append(kk, vv);
      box.appendChild(row);
    });
    el.resultGroups.appendChild(box);
  });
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
    STATE.video = data;
    renderVideo(data);
  } catch (err) {
    renderVideo(STATE.video);
    showNotice(`无法连接本地服务：${err.message}`);
  } finally {
    setBusy(el.btnPick, false);
    if (STATE.video) renderVideo(STATE.video);
    else el.videoMeta.textContent = previousMeta;
  }
}

/* ══════════════════════════════════════════════════════════════════════
   运行识别 + 实时轮询
   ══════════════════════════════════════════════════════════════════════ */

function lockForRun() {
  STATE.running = true;
  el.btnRun.disabled = true;
  el.btnPick.disabled = true;
  el.btnSample.disabled = true;
  el.btnStop.classList.remove('is-hidden');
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

  clearNotice();
  STATE.eventIndex = 0;
  STATE.streamIndex = 0;
  STATE.pollFailures = 0;
  renderStream([]);
  renderLog([]);
  renderResult(null);
  renderIdentity(null);
  renderProgress({
    ...EMPTY_PROGRESS,
    status: 'running',
    videoTotal: STATE.video.duration,
    remaining: STATE.video.eta_seconds ?? null,
  });
  lockForRun();
  setPhase('running');

  try {
    const resp = await apiFetch('/api/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ video: STATE.video.path }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || data.error) {
      throw new Error(data.message || `启动失败（HTTP ${resp.status}）`);
    }
    startPolling();
  } catch (err) {
    unlockAfterRun();
    setPhase(STATE.video ? 'ready' : 'idle');
    showNotice(`无法启动识别：${err.message}`);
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
  try {
    const resp = await apiFetch(
      `/api/poll?event=${STATE.eventIndex}&stream=${STATE.streamIndex}`,
      { cache: 'no-store' });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    STATE.pollFailures = 0;
    applyPoll(await resp.json());
  } catch (err) {
    STATE.pollFailures += 1;
    if (STATE.pollFailures >= POLL_MAX_FAILURES) {
      stopPolling();
      unlockAfterRun();
      setPhase('failed');
      showNotice(`与本地服务失去联系（连续 ${STATE.pollFailures} 次）：${err.message}`);
    }
  }
}

function applyPoll(data) {
  if (data.progress) renderProgress(data.progress);

  (data.events || []).forEach((e) => appendLine(el.log, logRow(e.raw)));
  el.logCount.textContent = `${data.event_total} 行`;
  STATE.eventIndex = data.event_total;

  (data.stream || []).forEach((s) => appendLine(el.stream, streamRow(s)));
  el.streamCount.textContent = `${data.stream_total} 行`;
  STATE.streamIndex = data.stream_total;

  if (['done', 'failed', 'stopped'].includes(data.status)) finishRun(data);
}

async function finishRun(data) {
  stopPolling();
  unlockAfterRun();

  if (data.status === 'done') {
    const outcome = await loadResult();
    setPhase('done');
    const calibration = data.calibrated && data.per_call_seconds
      ? `　本机速度基准已更新：单次 OCR ${Math.round(data.per_call_seconds * 1000)} ms`
      : '';
    if (outcome.ok) {
      showNotice(`识别完成，共 ${outcome.count} 条称量。可进入「测量核对」。${calibration}`, 'info');
    } else {
      showNotice(`识别完成，但结果读取失败：${outcome.error}`);
    }
  } else if (data.status === 'stopped') {
    setPhase('stopped');
    showNotice('已中止。中止的运行不产出结果，该输出目录作废。');
  } else {
    setPhase('failed');
    showNotice(data.error || '识别失败，请查看运行日志。');
  }
}

async function loadResult() {
  try {
    const resp = await apiFetch('/api/result', { cache: 'no-store' });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.message || `HTTP ${resp.status}`);
    renderResult(data);
    renderIdentity(data);
    return { ok: true, count: (data.measurements || []).length };
  } catch (err) {
    renderResult(null);
    renderIdentity(null);
    return { ok: false, count: 0, error: err.message };
  }
}

async function stopRun() {
  if (!STATE.running) return;
  const ok = window.confirm('中止后本次运行不会产出结果，该输出目录将作废。\n确定要中止吗？');
  if (!ok) return;
  el.btnStop.disabled = true;
  try {
    await apiFetch('/api/stop', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                               body: '{}' });
  } catch (err) {
    showNotice(`中止请求失败：${err.message}`);
  } finally {
    el.btnStop.disabled = false;
  }
}

/** 刷新页面后接管内存里仍在的作业 */
async function restoreOnBoot() {
  // ★ 先看权限。这个角色如果压根不能跑识别，就别去调 /api/poll ——
  //   否则服务端会正确地返回 403，而界面上什么都不显示，看着像坏了。
  //   （实测踩过：管理员登录后日志里出现 GET /api/poll 403）
  if (!SESSION.permissions.includes('verification.create')) {
    return;
  }

  let data;
  try {
    const resp = await apiFetch('/api/poll?event=0&stream=0', { cache: 'no-store' });
    if (!resp.ok) return;
    data = await resp.json();
  } catch {
    return;
  }
  if (!data || data.status === 'idle') return;

  if (data.video && !STATE.video) {
    STATE.video = (data.video_info && data.video_info.path)
      ? data.video_info
      : { path: data.video, duration: (data.progress || {}).videoTotal || 0 };
    renderVideo(STATE.video);
  }

  STATE.eventIndex = 0;
  STATE.streamIndex = 0;
  if (data.status === 'running') { lockForRun(); setPhase('running'); }
  applyPoll(data);
  if (data.status === 'running') startPolling();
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
    savedAt: new Date().toISOString(),
    videoName: STATE.video ? (STATE.video.name || STATE.video.path) : null,
    videoPath: STATE.video ? STATE.video.path : null,
    balanceId: STATE.result ? STATE.result.balanceId : null,
    operatorId: STATE.result ? STATE.result.operatorId : null,
    matched: STATE.result ? `${STATE.result.matched}/${STATE.result.total}` : null,
  };
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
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
    const raw = localStorage.getItem(DRAFT_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function exitSession() {
  if (STATE.running) {
    showNotice('识别正在进行中。请先点「中止」，再退出本次校验。');
    return;
  }
  const ok = window.confirm('退出后本页的识别结果与运行日志将清空（磁盘上的输出目录不受影响）。\n确定退出本次校验吗？');
  if (!ok) return;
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
  STATE.eventIndex = 0;
  STATE.streamIndex = 0;
  STATE.pollFailures = 0;
  STATE.phase = 'idle';
  renderVideo(null);
  renderProgress(EMPTY_PROGRESS);
  renderStream([]);
  renderLog([]);
  renderResult(null);
  renderIdentity(null);
  el.btnStop.classList.add('is-hidden');
  setPhase('idle');
}

function toggleSample() {
  if (STATE.running) return;

  STATE.sampleMode = !STATE.sampleMode;

  if (!STATE.sampleMode) {
    STATE.video = null;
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
  el.btnSample.textContent = '清除示例数据';
  showNotice('当前显示的是示例数据（取自 13d9 视频的真实运行结果），不是本次运行。', 'info');
}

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

  // ② 路由：地址栏里已有 hash 就停在那儿（刷新保持位置），否则去角色默认入口
  const landingKey = keyFromRoute(session.landing) || 'workbench.new';
  const initialKey = keyFromHash() || landingKey;
  navigate(initialKey);
  if (session.landing && location.hash !== session.landing) {
    history.replaceState(null, '', session.landing);   // 不触发 hashchange
  }
  window.addEventListener('hashchange', () => {
    const key = keyFromHash();
    if (key) navigate(key);
  });

  loadHealthInfo();                          // 页脚显示引擎位置（服务端告知）
  clearAll();
  clearNotice();

  el.btnPick.addEventListener('click', pickVideo);
  el.btnSample.addEventListener('click', toggleSample);
  el.btnRun.addEventListener('click', startRun);
  el.btnStop.addEventListener('click', () => { if (STATE.sampleMode) toggleSample(); else stopRun(); });
  el.btnDraft.addEventListener('click', saveDraft);
  el.btnLogout.addEventListener('click', logout);
  el.btnCancel.addEventListener('click', exitSession);
  el.btnNext.addEventListener('click', () => {
    document.getElementById('result-card').scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  window.addEventListener('beforeunload', stopPolling);

  // 开发辅助：?sample=1 直接看填满数据的布局
  if (new URLSearchParams(location.search).get('sample') === '1') {
    goTo('workbench.new');
    toggleSample();
    return;
  }

  const draft = readDraft();
  if (draft && draft.videoName && IMPLEMENTED_PAGES.has(initialKey)) {
    const when = new Date(draft.savedAt).toLocaleString('zh-CN', { hour12: false });
    showNotice(`存在未完成的草稿：${draft.videoName}（${when}）。重新选择该文件即可继续。`, 'info');
  }

  restoreOnBoot();                           // 刷新后接管仍在内存里的作业
}

boot();
