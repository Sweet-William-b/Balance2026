/* ==========================================================================
   页面公共组件（无构建、无依赖）
   --------------------------------------------------------------------------
   - 每个页面脚本挂到 window.BalancePages[key]，由 app.js 的路由调用 mount()
   - 这里只放与业务无关的 DOM / 请求 / 表格 / 弹窗工具
   - 所有文本一律用 textContent 写入，避免把用户输入当 HTML 解析
   ========================================================================== */
'use strict';

(function (global) {
  const ROLE_LABELS = {
    admin: '系统管理员',
    operator: '校验人员',
    reviewer: '复核确认人员',
  };

  const ACTION_LABELS = {
    login: '登录',
    import: '导入',
    correct: '识别修正',
    submit: '提交复核',
    review: '复核',
    preuse: '使用前条件',
    config_change: '配置变更',
    export: '导出',
    controlled_correction: '受控更正',
    access_denied: '越权拒绝',
  };

  const RESULT_LABELS = {
    success: '成功',
    denied: '拒绝',
    failed: '失败',
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function clear(node) {
    node.querySelectorAll('video, audio').forEach((media) => {
      try {
        media.pause();
        media.removeAttribute('src');
        media.load();
      } catch (err) { /* 已卸载的媒体元素忽略 */ }
    });
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  /** 统一请求：JSON 进出，非 2xx 抛带 message 的 Error。 */
  async function api(path, options) {
    const opts = Object.assign({ cache: 'no-store' }, options || {});
    if (opts.body && typeof opts.body !== 'string') {
      opts.headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers || {});
      opts.body = JSON.stringify(opts.body);
    }
    const response = await global.Balance.apiFetch(path, opts);
    let data = {};
    try { data = await response.json(); } catch (err) { data = {}; }
    if (!response.ok) {
      const error = new Error(data.message || `请求失败（HTTP ${response.status}）`);
      error.status = response.status;
      error.code = data.error;
      throw error;
    }
    return data;
  }

  function toast(message, kind) {
    if (global.Balance && global.Balance.toast) {
      global.Balance.toast(message, kind || 'info');
    }
  }

  function pageHead(title, desc, actions) {
    const head = el('div', 'page-head');
    const left = el('div');
    left.append(el('h1', null, title));
    if (desc) left.append(el('p', null, desc));
    head.append(left);

    const list = (actions || []).filter(Boolean);
    if (list.length) {
      const box = el('div', 'actions');
      list.forEach((action) => box.append(action));
      head.append(box);
    }
    return head;
  }

  function card(title, note) {
    const box = el('section', 'card');
    const head = el('div', 'card-head');
    head.append(el('h2', null, title));
    box.append(head);
    if (note) box.append(el('p', 'card-note', note));
    return box;
  }

  /** 次要信息按需展开；原生 details 保留键盘和屏幕阅读器行为。 */
  function disclosure(title, content, options) {
    const settings = options || {};
    const box = el('details', 'card disclosure');
    box.open = Boolean(settings.open);
    const summary = el('summary', 'disclosure-head');
    summary.append(el('h2', null, title));
    if (settings.meta) summary.append(el('span', 'disclosure-meta', settings.meta));
    const body = el('div', 'disclosure-body');
    (Array.isArray(content) ? content : [content]).filter(Boolean).forEach(node => body.append(node));
    box.append(summary, body);
    return box;
  }

  function button(label, opts) {
    const options = opts || {};
    const node = el('button',
      `btn ${options.variant || 'btn-ghost'}${options.small ? ' btn-sm' : ''}`, label);
    node.type = 'button';
    if (options.title) node.title = options.title;
    if (options.disabled) node.disabled = true;
    if (options.onClick) node.addEventListener('click', options.onClick);
    return node;
  }

  function badge(text, kind) {
    return el('span', `badge${kind ? ' badge-' + kind : ''}`, text);
  }

  function cell(text, className) {
    return el('td', className || null, text === null || text === undefined ? '—' : text);
  }

  function fmtDateTime(value) {
    if (!value) return '—';
    return String(value)
      .replace('T', ' ')
      .replace(/\.\d+/, '')
      .replace(/([+-]\d{2}:\d{2}|Z)$/, '');
  }

  function fmtDate(value) {
    const text = fmtDateTime(value);
    return text === '—' ? text : text.slice(0, 10);
  }

  function fmtBytes(bytes) {
    if (bytes === null || bytes === undefined) return '—';
    const mb = bytes / 1024 / 1024;
    if (mb >= 1024) return `${(mb / 1024).toFixed(2)} GB`;
    if (mb >= 1) return `${mb.toFixed(1)} MB`;
    return `${Math.max(0, Math.round(bytes / 1024))} KB`;
  }

  /** 数值格式化（默认 4 位小数，与天平 d = 0.1 mg 的显示精度一致）。 */
  function fmtNumber(value, digits) {
    if (value === null || value === undefined) return '—';
    const number = Number(value);
    if (Number.isNaN(number)) return '—';
    return number.toFixed(digits === undefined ? 4 : digits);
  }

  /** 只取时间部分（HH:MM:SS）。 */
  function fmtClock(value) {
    const text = fmtDateTime(value);
    return text === '—' ? '—' : text.slice(11);
  }

  /** 筛选条里的下拉框。 */
  function filterSelect(label, name, options, value) {
    const wrap = el('label', 'filter');
    wrap.append(el('span', null, label));
    const input = el('select');
    input.name = name;
    (options || []).forEach((option) => {
      const item = el('option', null, option.label);
      item.value = option.value;
      input.append(item);
    });
    if (value !== undefined && value !== null) input.value = value;
    wrap.append(input);
    return { wrap, input };
  }

  /** 筛选条里的输入框。 */
  function filterInput(label, name, options) {
    const settings = options || {};
    const wrap = el('label', 'filter');
    wrap.append(el('span', null, label));
    const input = el('input');
    input.name = name;
    input.type = settings.type || 'text';
    if (settings.placeholder) input.placeholder = settings.placeholder;
    if (settings.value !== undefined && settings.value !== null) input.value = settings.value;
    wrap.append(input);
    return { wrap, input };
  }

  function table(columns) {
    const wrap = el('div', 'table-wrap');
    const node = el('table', 'data');
    const thead = el('thead');
    const headRow = el('tr');
    (columns || []).forEach((column) => {
      headRow.append(el('th', column.cls || null, column.label));
    });
    thead.append(headRow);
    const tbody = el('tbody');
    node.append(thead, tbody);
    wrap.append(node);
    return { wrap, table: node, tbody };
  }

  function empty(text) {
    return el('p', 'empty', text);
  }

  function savePdf(result) {
    const bytes = Uint8Array.from(atob(result.dataBase64), char => char.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' }));
    const link = el('a');
    link.href = url;
    link.download = result.filename;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }

  async function exportPdf(kind, recordIds) {
    const file = await api('/api/pdf-exports', { method: 'POST', body: { kind, recordIds } });
    savePdf(file);
  }

  function kvGrid(items) {
    const grid = el('dl', 'kv-grid');
    items.forEach(([key, value]) => {
      const box = el('div');
      box.append(el('dt', null, key), el('dd', null, value === null || value === undefined ? '—' : value));
      grid.append(box);
    });
    return grid;
  }

  /* ------------------------------------------------------------------ */
  /* 弹窗                                                                */
  /* ------------------------------------------------------------------ */

  function fieldNode(field) {
    const wrap = el('label', 'modal-field');
    const label = el('span', null, field.label + (field.required ? ' *' : ''));
    wrap.append(label);

    let input;
    if (field.type === 'select') {
      input = el('select');
      (field.options || []).forEach((option) => {
        const item = el('option', null, option.label);
        item.value = option.value;
        input.append(item);
      });
    } else if (field.type === 'textarea') {
      input = el('textarea');
      input.rows = field.rows || 3;
      if (field.placeholder) input.placeholder = field.placeholder;
    } else {
      input = el('input');
      input.type = field.type || 'text';
      if (field.step !== undefined) input.step = field.step;
      if (field.placeholder) input.placeholder = field.placeholder;
      if (field.autocomplete) input.autocomplete = field.autocomplete;
    }
    input.name = field.name;
    input.value = field.value === null || field.value === undefined ? '' : field.value;
    if (field.required) input.required = true;
    if (field.readonly) input.readOnly = true;
    wrap.append(input);

    if (field.hint) wrap.append(el('em', 'modal-field-hint', field.hint));
    return wrap;
  }

  /**
   * 打开一个弹窗。返回 Promise：
   *   提交成功 → resolve(onSubmit 的返回值)；取消 / 关闭 → resolve(null)
   *
   * ``submitText: null`` 时不显示提交按钮，只用于展示内容（见 :func:`dialog`）。
   */
  function modal(options) {
    const settings = options || {};
    const fields = settings.fields || [];
    const hasSubmit = typeof settings.onSubmit === 'function'
      && settings.submitText !== null;

    return new Promise((resolve) => {
      let settled = false;
      const overlay = el('div', 'modal-overlay');
      const box = el('div', 'modal');
      if (settings.width) box.style.width = settings.width;

      const head = el('div', 'modal-head');
      head.append(el('h2', null, settings.title || '请填写'));
      const closeBtn = el('button', 'modal-close', '×');
      closeBtn.type = 'button';
      closeBtn.setAttribute('aria-label', '关闭');
      head.append(closeBtn);
      box.append(head);

      if (settings.hint) box.append(el('p', 'modal-hint', settings.hint));

      const form = el('form', 'modal-form');
      fields.forEach((field) => form.append(fieldNode(field)));
      if (settings.content) form.append(settings.content);

      const notice = el('p', 'modal-notice is-hidden');
      form.append(notice);

      const foot = el('div', 'modal-foot');
      const cancel = button(settings.cancelText || (hasSubmit ? '取消' : '关闭'), { onClick: () => close(null) });
      let submit = null;
      if (hasSubmit) {
        submit = el('button',
          `btn ${settings.danger ? 'btn-danger' : 'btn-primary'}`,
          settings.submitText || '保存');
        submit.type = 'submit';
        foot.append(cancel, submit);
      } else {
        foot.append(cancel);
      }
      form.append(foot);
      box.append(form);
      overlay.append(box);

      function close(value) {
        if (settled) return;
        settled = true;
        const finish = () => {
          overlay.remove();
          document.removeEventListener('keydown', onKey);
          resolve(value);
        };
        overlay.classList.add('is-closing');
        if (window.matchMedia
            && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
          finish();
        } else {
          setTimeout(finish, 120);
        }
      }

      function onKey(event) {
        if (event.key === 'Escape') close(null);
      }

      if (hasSubmit) {
        form.addEventListener('submit', async (event) => {
          event.preventDefault();
          const values = {};
          fields.forEach((field) => {
            const input = form.querySelector(`[name="${field.name}"]`);
            values[field.name] = input ? input.value.trim() : '';
          });

          notice.classList.add('is-hidden');
          submit.disabled = true;
          cancel.disabled = true;
          try {
            const result = await settings.onSubmit(values);
            close(result === undefined ? true : result);
          } catch (err) {
            notice.textContent = err.message;
            notice.classList.remove('is-hidden');
          } finally {
            submit.disabled = false;
            cancel.disabled = false;
          }
        });
      }

      closeBtn.addEventListener('click', () => close(null));
      overlay.addEventListener('click', (event) => {
        if (event.target === overlay) close(null);
      });
      document.addEventListener('keydown', onKey);

      document.body.append(overlay);
      const first = form.querySelector('input:not([readonly]), select, textarea');
      if (first) first.focus();
    });
  }

  /** 只读内容弹窗（关闭按钮）。 */
  function dialog(options) {
    const settings = options || {};
    return modal({
      title: settings.title,
      hint: settings.hint,
      content: settings.content,
      width: settings.width,
      fields: [],
      submitText: null,
    });
  }

  /** 二次确认。返回 Promise<boolean>。 */
  async function confirmAction(message, options) {
    const settings = options || {};
    const result = await modal({
      title: settings.title || '请确认',
      hint: message,
      fields: [],
      submitText: settings.submitText || '确定',
      danger: Boolean(settings.danger),
      onSubmit: async () => true,
    });
    return result === true;
  }

  /** 分页条：返回元素，内部回调 (offset)。 */
  function pager(total, limit, offset, onChange) {
    const wrap = el('div', 'pager');
    const from = total === 0 ? 0 : offset + 1;
    const to = Math.min(offset + limit, total);
    wrap.append(el('span', 'pager-info',
      total === 0 ? '没有符合条件的记录' : `第 ${from}–${to} 条，共 ${total} 条`));

    const actions = el('div', 'pager-actions');
    const prev = button('上一页', {
      small: true,
      disabled: offset <= 0,
      onClick: () => onChange(Math.max(0, offset - limit)),
    });
    const next = button('下一页', {
      small: true,
      disabled: offset + limit >= total,
      onClick: () => onChange(offset + limit),
    });
    actions.append(prev, next);
    wrap.append(actions);
    return wrap;
  }

  global.UI = {
    el, clear, api, toast, pageHead, card, button, badge, cell,
    fmtDateTime, fmtDate, fmtClock, fmtBytes, fmtNumber,
    table, empty, savePdf, exportPdf, kvGrid, filterSelect, filterInput, disclosure,
    modal, dialog, confirmAction, pager,
    ROLE_LABELS, ACTION_LABELS, RESULT_LABELS,
  };
})(window);
