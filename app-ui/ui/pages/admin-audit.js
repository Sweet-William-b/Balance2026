/* ==========================================================================
   系统配置 · 审计日志（系统管理员）
   --------------------------------------------------------------------------
   FR-AUD-01：登录、导入、修正、提交、复核、配置变更、导出、受控更正等
   关键行为留痕；只追加，不可修改或删除。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = global.UI;
  const PAGE_SIZE = 50;

  function mount(root) {
    UI.clear(root);
    const state = {
      dict: { actions: Object.keys(UI.ACTION_LABELS), results: Object.keys(UI.RESULT_LABELS) },
      offset: 0,
      total: 0,
      body: null,
      countLabel: null,
      filters: {},
    };

    root.append(UI.pageHead('审计日志'));

    const filterCard = UI.card('筛选条件');
    state.filters = buildFilters(state);
    filterCard.append(state.filters.form);

    const resultCard = UI.card('查询结果');
    state.countLabel = UI.el('span', 'mono subtle', '');
    resultCard.querySelector('.card-head').append(state.countLabel);
    state.body = UI.el('div');
    resultCard.append(state.body);

    root.append(filterCard, resultCard);
    init(state);
  }

  function buildFilters(state) {
    const form = UI.el('form', 'filters');

    const action = selectField('动作', 'action', [
      { value: '', label: '全部动作' },
      ...state.dict.actions.map((value) => ({
        value, label: UI.ACTION_LABELS[value] || value,
      })),
    ]);
    const result = selectField('结果', 'result', [
      { value: '', label: '全部结果' },
      ...state.dict.results.map((value) => ({
        value, label: UI.RESULT_LABELS[value] || value,
      })),
    ]);
    const actor = inputField('操作者', 'actor', '登录名，可只输一部分');
    const since = inputField('开始日期', 'since', '', 'date');
    const until = inputField('结束日期', 'until', '', 'date');

    const buttons = UI.el('div', 'filter-actions');
    buttons.append(
      UI.button('查询', { variant: 'btn-primary', onClick: () => submit(state) }),
      UI.button('清空', {
        onClick: () => {
          form.reset();
          submit(state);
        },
      }),
    );

    form.append(action.wrap, result.wrap, actor.wrap, since.wrap, until.wrap, buttons);
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      submit(state);
    });

    return {
      form,
      values() {
        return {
          action: action.input.value,
          result: result.input.value,
          actor: actor.input.value.trim(),
          since: since.input.value,
          until: until.input.value,
        };
      },
    };
  }

  function selectField(label, name, options) {
    const wrap = UI.el('label', 'filter');
    wrap.append(UI.el('span', null, label));
    const input = UI.el('select');
    input.name = name;
    options.forEach((option) => {
      const item = UI.el('option', null, option.label);
      item.value = option.value;
      input.append(item);
    });
    wrap.append(input);
    return { wrap, input };
  }

  function inputField(label, name, placeholder, type) {
    const wrap = UI.el('label', 'filter');
    wrap.append(UI.el('span', null, label));
    const input = UI.el('input');
    input.name = name;
    input.type = type || 'text';
    if (placeholder) input.placeholder = placeholder;
    wrap.append(input);
    return { wrap, input };
  }

  function submit(state) {
    state.offset = 0;
    load(state);
  }

  async function init(state) {
    try {
      const meta = await UI.api('/api/audit?limit=1');
      if (meta.actions) state.dict.actions = meta.actions;
      if (meta.results) state.dict.results = meta.results;
    } catch (err) {
      // 取字典失败也继续：下拉框至少有前端的兜底标签
    }
    await load(state);
  }

  async function load(state) {
    const values = state.filters.values();
    const params = new URLSearchParams();
    Object.entries(values).forEach(([key, value]) => {
      if (value) params.set(key, value);
    });
    params.set('limit', String(PAGE_SIZE));
    params.set('offset', String(state.offset));

    UI.clear(state.body);
    state.body.append(UI.el('p', 'card-note', '正在查询……'));

    try {
      const data = await UI.api(`/api/audit?${params.toString()}`);
      state.total = data.total;
      state.countLabel.textContent = `共 ${data.total} 条`;
      renderRows(state, data);
    } catch (err) {
      UI.clear(state.body);
      state.body.append(UI.el('p', 'notice is-error', `查询失败：${err.message}`));
    }
  }

  function renderRows(state, data) {
    UI.clear(state.body);

    if (!data.rows.length) {
      state.body.append(UI.empty('没有符合条件的审计记录。'));
      state.body.append(UI.pager(0, PAGE_SIZE, 0, () => {}));
      return;
    }

    const { wrap, tbody } = UI.table([
      { label: '时间', cls: 'mono' }, { label: '操作者' }, { label: '角色' },
      { label: '动作' }, { label: '对象' }, { label: '结果' },
      { label: '摘要' }, { label: '详情' },
    ]);

    data.rows.forEach((row) => {
      const tr = UI.el('tr');
      tr.append(UI.cell(UI.fmtDateTime(row.occurred_at), 'mono'));
      tr.append(UI.cell(row.actor_login || '匿名'));
      tr.append(UI.cell(UI.ROLE_LABELS[row.actor_role] || row.actor_role || '—'));

      const action = UI.el('td');
      action.append(UI.el('span', null, UI.ACTION_LABELS[row.action] || row.action));
      if (row.action === 'access_denied') action.append(UI.el('span', 'self-tag', '越权'));
      tr.append(action);

      const target = row.target_type
        ? `${row.target_type}${row.target_id ? ' · ' + row.target_id : ''}`
        : '—';
      tr.append(UI.cell(target, 'subtle'));

      const result = UI.el('td');
      const kind = row.result === 'success' ? 'ok' : row.result === 'denied' ? 'red' : 'amber';
      result.append(UI.badge(UI.RESULT_LABELS[row.result] || row.result, kind));
      tr.append(result);

      tr.append(UI.cell(row.detail || '—', 'subtle'));

      const detailCell = UI.el('td');
      const toggle = UI.button('查看', { small: true, onClick: () => toggleDetail(tr, row) });
      detailCell.append(toggle);
      tr.append(detailCell);

      tbody.append(tr);
    });

    state.body.append(wrap);
    state.body.append(UI.pager(state.total, PAGE_SIZE, state.offset, (next) => {
      state.offset = next;
      load(state);
    }));
  }

  /** 在行下方插入/移除一行详情（前后值原样展示）。 */
  function toggleDetail(tr, row) {
    const next = tr.nextElementSibling;
    if (next && next.classList.contains('detail-row')) {
      next.remove();
      return;
    }

    const detail = UI.el('tr', 'detail-row');
    const td = UI.el('td');
    td.colSpan = 8;

    const grid = UI.el('div', 'detail-grid');
    grid.append(kv('操作时间', UI.fmtDateTime(row.occurred_at)));
    grid.append(kv('操作者', `${row.actor_login || '匿名'}（${row.actor_role || '—'}）`));
    grid.append(kv('对象', `${row.target_type || '—'} ${row.target_id || ''}`.trim()));
    grid.append(kv('来源地址', row.client_ip || '—'));
    td.append(grid);

    if (row.before_value) td.append(pre('修改前', row.before_value));
    if (row.after_value) td.append(pre('修改后', row.after_value));
    if (!row.before_value && !row.after_value) {
      td.append(UI.el('p', 'subtle', '这条记录没有前后值（例如登录、越权拒绝）。'));
    }

    detail.append(td);
    tr.after(detail);
  }

  function kv(key, value) {
    const box = UI.el('div');
    box.append(UI.el('span', 'k', key), UI.el('b', 'v', value));
    return box;
  }

  function pre(label, text) {
    const box = UI.el('div', 'detail-pre');
    box.append(UI.el('span', 'k', label));
    const code = UI.el('pre');
    code.textContent = pretty(text);
    box.append(code);
    return box;
  }

  function pretty(text) {
    try {
      return JSON.stringify(JSON.parse(text), null, 2);
    } catch (err) {
      return String(text);
    }
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['config.audit'] = { mount };
})(window);
