/* 登录 / 初始化页面的逻辑。 */
'use strict';

const $ = (id) => document.getElementById(id);

/** 统一的 JSON 请求。失败时抛 {status, message}。 */
async function api(method, path, body) {
  const options = { method, headers: {} };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  let payload = {};
  try {
    payload = await response.json();
  } catch (err) {
    payload = {};
  }
  if (!response.ok) {
    const error = new Error(payload.message || `请求失败（HTTP ${response.status}）`);
    error.status = response.status;
    error.payload = payload;
    throw error;
  }
  return payload;
}

/** 在某个 pane 里显示提示。 */
function showNotice(element, message, kind) {
  if (!message) {
    element.classList.add('is-hidden');
    element.textContent = '';
    return;
  }
  element.textContent = message;
  element.classList.remove('is-hidden');
  element.classList.remove('is-info', 'is-warn', 'is-error');
  if (kind) element.classList.add(kind);
}

/** 按钮忙碌态。 */
function busy(button, on, label) {
  if (on) {
    button.dataset.label = button.textContent;
    button.textContent = label || '处理中…';
    button.classList.add('is-busy');
    button.disabled = true;
  } else {
    button.textContent = button.dataset.label || button.textContent;
    button.classList.remove('is-busy');
    button.disabled = false;
  }
}

/** 切换到某个面板：setup / login / blocked。 */
function setMode(mode) {
  $('auth-card').dataset.mode = mode;
  $('pane-setup').hidden = mode !== 'setup';
  $('pane-login').hidden = mode !== 'login';
  $('pane-blocked').hidden = mode !== 'blocked';
  if (mode === 'login') {
    const field = $('login-name');
    if (field) setTimeout(() => field.focus(), 30);
  }
  if (mode === 'setup') {
    const field = $('setup-login');
    if (field) setTimeout(() => field.focus(), 30);
  }
}

/** 登录成功后跳转。带 ?next= 时回原页，否则去角色默认入口。 */
function goAfterLogin(user) {
  try {
    if (user?.role === 'operator') sessionStorage.setItem('balance-jiaoyan-returned-login', user.id);
    else sessionStorage.removeItem('balance-jiaoyan-returned-login');
  } catch (err) { /* 浏览器禁用会话存储 */ }
  const params = new URLSearchParams(location.search);
  const next = params.get('next');
  const target = next && next.startsWith('/') && !next.startsWith('//')
    ? next
    : '/';
  location.replace(target);
}

/* ── 启动：先问服务端现在处于什么状态 ─────────────────────────── */
async function boot() {
  let session;
  try {
    session = await api('GET', '/api/session');
  } catch (err) {
    showNotice($('login-notice'), `无法连接服务：${err.message}`, 'is-error');
    return;
  }

  if (session.authenticated) {
    // 已经登录过了，直接进主界面
    location.replace('/');
    return;
  }

  if (session.setupRequired) {
    setMode(session.setupAllowedFromHere ? 'setup' : 'blocked');
    return;
  }

  setMode('login');
  if (new URLSearchParams(location.search).get('reason') === 'expired') {
    showNotice($('login-notice'), '会话已过期，请重新登录。', 'is-warn');
  }
}

/** 把服务端给的口令规则显示在密码框下面。
 *  规则只有服务端一份 —— 不在这里重写一遍，免得改了不同步。 */
async function loadPasswordRule() {
  const hint = $('setup-password-hint');
  if (!hint) return;
  try {
    const status = await api('GET', '/api/setup/status');
    hint.textContent = status.passwordRule || '';
    renderQuickAccounts(status.quickAccounts || []);
  } catch (err) {
    hint.textContent = '';
    renderQuickAccounts([]);
  }
}

/** 本机测试账号：点击直接填表并登录。服务端只在初始口令未改时下发。 */
function renderQuickAccounts(items) {
  const box = $('quick-login');
  const list = $('quick-list');
  if (!box || !list) return;

  list.textContent = '';
  if (!Array.isArray(items) || !items.length) {
    box.hidden = true;
    return;
  }

  items.forEach((item) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'quick-account';
    button.dataset.login = item.loginName;
    button.dataset.password = item.password;
    button.title = `直接登录：${item.displayName || item.loginName}（${item.loginName}）`;

    const login = document.createElement('span');
    login.className = 'qa-login';
    login.textContent = item.displayName || item.loginName;

    const role = document.createElement('span');
    role.className = 'qa-role';
    role.textContent = item.roleLabel || item.role || '';

    const password = document.createElement('span');
    password.className = 'qa-pass';
    password.textContent = item.password;

    button.append(login, role, password);
    list.append(button);
  });
  box.hidden = false;
}

/* 静态兜底按钮和动态重建的按钮共用一套点击逻辑。 */
const quickList = $('quick-list');
if (quickList) {
  quickList.addEventListener('click', (event) => {
    const button = event.target.closest('.quick-account');
    if (!button || !button.dataset.login) return;
    $('login-name').value = button.dataset.login;
    $('login-password').value = button.dataset.password || '';
    $('form-login').requestSubmit();
  });
}

/* ── 登录 ──────────────────────────────────────────────────── */
$('form-login').addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = $('btn-login');
  const notice = $('login-notice');
  showNotice(notice, '');

  const loginName = $('login-name').value.trim();
  const password = $('login-password').value;

  if (!loginName || !password) {
    showNotice(notice, '请填写登录名和密码。', 'is-error');
    return;
  }

  busy(button, true, '登录中…');
  try {
    const result = await api('POST', '/api/login', { loginName, password });
    $('login-password').value = '';
    goAfterLogin(result.user);
  } catch (err) {
    busy(button, false);
    showNotice(notice, err.message, 'is-error');
    $('login-password').value = '';
    $('login-password').focus();
  }
});

/* ── 初始化 ────────────────────────────────────────────────── */
$('form-setup').addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = $('btn-setup');
  const notice = $('setup-notice');
  showNotice(notice, '');

  const loginName = $('setup-login').value.trim();
  const displayName = $('setup-name').value.trim();
  const password = $('setup-password').value;
  const password2 = $('setup-password2').value;

  if (!loginName || !displayName || !password) {
    showNotice(notice, '请把四项都填完整。', 'is-error');
    return;
  }
  if (password !== password2) {
    showNotice(notice, '两次输入的密码不一致。', 'is-error');
    $('setup-password2').focus();
    return;
  }

  busy(button, true, '创建中…');
  try {
    await api('POST', '/api/setup', { loginName, displayName, password });
    // 建好了就自动登录，省一步
    const result = await api('POST', '/api/login', { loginName, password });
    goAfterLogin(result.user);
  } catch (err) {
    busy(button, false);
    showNotice(notice, err.message, 'is-error');
    if (err.payload && err.payload.error === 'conflict') {
      setMode('login');
      showNotice($('login-notice'), err.message, 'is-warn');
    }
  }
});

boot();
loadPasswordRule();
