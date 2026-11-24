/* ==========================================================================
   校验工作台 · 我的记录（operator）
   --------------------------------------------------------------------------
   只查本人记录；草稿也在列表里。已退回记录点开详情后可重新提交。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = global.UI;
  const PAGE_SIZE = 20;

  const STATUS_KIND = {
    draft: 'amber',
    pending_review: 'amber',
    rejected: 'red',
    confirmed: 'ok',
  };
  const RESULT_KIND = { pass: 'ok', fail: 'red', undetermined: 'amber' };

  function mount(root, { param } = {}) {
    UI.clear(root);
    const state = {
      offset: 0,
      total: 0,
      tableBox: null,
      countLabel: null,
      status: null,
      since: null,
      until: null,
      ownOnly: param === 'rejected',
    };

    root.append(UI.pageHead('我的记录'));

    root.append(buildFilters(state));
    if (state.ownOnly) state.status.value = 'rejected';

    const card = UI.card('记录列表');
    state.countLabel = UI.el('span', 'mono subtle', '');
    card.querySelector('.card-head').append(state.countLabel);
    state.tableBox = UI.el('div');
    card.append(state.tableBox);
    root.append(card);

    load(state);
  }

  function buildFilters(state) {
    const form = UI.el('form', 'filters');
    const status = UI.filterSelect('状态', 'status', [
      { value: '', label: '全部' },
      { value: 'draft', label: '草稿' },
      { value: 'pending_review', label: '待复核' },
      { value: 'rejected', label: '已退回' },
      { value: 'confirmed', label: '已确认' },
    ]);
    const since = UI.filterInput('开始日期', 'since', { type: 'date' });
    const until = UI.filterInput('结束日期', 'until', { type: 'date' });

    const actions = UI.el('div', 'filter-actions');
    actions.append(
      UI.button('查询', {
        variant: 'btn-primary',
        onClick: () => { state.offset = 0; load(state); },
      }),
      UI.button('清空', {
        onClick: () => {
          form.reset();
          state.offset = 0;
          load(state);
        },
      }),
    );

    form.append(status.wrap, since.wrap, until.wrap, actions);
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      state.offset = 0;
      load(state);
    });

    state.status = status.input;
    state.since = since.input;
    state.until = until.input;

    const card = UI.el('section', 'card filter-card');
    card.append(form);
    return card;
  }

  async function load(state) {
    UI.clear(state.tableBox);
    state.tableBox.append(UI.el('p', 'card-note', '正在查询……'));

    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(state.offset),
    });
    // “全部”要显式带上四种状态，否则后端默认排除草稿
    params.set('status', state.status.value
      || 'draft,pending_review,rejected,confirmed');
    if (state.ownOnly) params.set('mine', '1');
    if (state.since.value) params.set('since', state.since.value);
    if (state.until.value) params.set('until', state.until.value);

    try {
      const data = await UI.api(`/api/records?${params.toString()}`);
      state.total = data.total || 0;
      state.countLabel.textContent = `共 ${state.total} 条`;
      render(state, data);
    } catch (err) {
      UI.clear(state.tableBox);
      state.tableBox.append(UI.el('p', 'notice is-error', `查询失败：${err.message}`));
    }
  }

  function render(state, data) {
    UI.clear(state.tableBox);
    if (!data.rows || !data.rows.length) {
      state.tableBox.append(UI.empty('没有符合条件的记录。'));
      return;
    }

    const { wrap, tbody } = UI.table([
      { label: '记录编号', cls: 'mono' },
      { label: '日期' },
      { label: '天平' },
      { label: '状态' },
      { label: '结论' },
      { label: '更新时间' },
      { label: '操作' },
    ]);

    data.rows.forEach((row) => {
      const tr = UI.el('tr', 'row-clickable');
      tr.addEventListener('click', () => global.Balance.openRecord(row.id));

      tr.append(UI.cell(row.recordNo, 'mono strong'));
      tr.append(UI.cell(row.verifiedOn));
      tr.append(UI.cell(row.balanceSerial || '—'));

      const status = UI.el('td');
      status.append(UI.badge(row.statusLabel || row.status,
        STATUS_KIND[row.status] || null));
      tr.append(status);

      const result = UI.el('td');
      result.append(UI.badge(row.resultLabel || row.result || '—',
        RESULT_KIND[row.result] || null));
      tr.append(result);

      tr.append(UI.cell(UI.fmtDateTime(row.updatedAt || row.createdAt), 'subtle'));

      const action = UI.el('td');
      action.append(UI.button('查看', {
        small: true,
        onClick: (event) => {
          event.stopPropagation();
          global.Balance.openRecord(row.id);
        },
      }));
      if (row.status === 'rejected') {
        action.append(UI.el('span', 'self-tag', '待处理'));
      }
      tr.append(action);
      tbody.append(tr);
    });

    state.tableBox.append(wrap);
    state.tableBox.append(UI.pager(state.total, PAGE_SIZE, state.offset, (next) => {
      state.offset = next;
      load(state);
    }));
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['workbench.mine'] = { mount };
})(window);
