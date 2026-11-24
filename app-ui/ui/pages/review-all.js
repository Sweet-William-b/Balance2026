/* ==========================================================================
   复核中心 · 全部记录
   --------------------------------------------------------------------------
   按天平（可多选）、日期范围、结论与状态组合查询（图 3-6）。
   草稿不进入正式查询结果（FR-REC-02）。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = window.UI;
  const Review = window.Review;
  const PAGE_SIZE = 50;

  function mount(root) {
    UI.clear(root);
    const state = {
      rows: [],
      balances: [],
      total: 0,
      offset: 0,
      balanceBox: null,
      since: null,
      until: null,
      result: null,
      status: null,
      countLabel: null,
      tableBox: null,
    };

    root.append(UI.pageHead('全部记录'));

    root.append(buildFilters(state));

    const resultCard = UI.card('查询结果');
    state.countLabel = UI.el('span', 'mono subtle', '');
    resultCard.querySelector('.card-head').append(state.countLabel);
    state.tableBox = UI.el('div');
    resultCard.append(state.tableBox);
    root.append(resultCard);

    load(state);
  }

  function buildFilters(state) {
    const form = UI.el('form', 'filters');

    const balanceWrap = UI.el('div', 'filter filter-wide');
    balanceWrap.append(UI.el('span', null, '天平（可多选）'));
    state.balanceBox = UI.el('div', 'balance-checks');
    balanceWrap.append(state.balanceBox);

    const since = UI.filterInput('开始日期', 'since', { type: 'date' });
    const until = UI.filterInput('结束日期', 'until', { type: 'date' });
    const result = UI.filterSelect('结论', 'result', [
      { value: '', label: '全部' },
      { value: 'pass', label: '合格' },
      { value: 'fail', label: '不合格' },
      { value: 'undetermined', label: '待判定' },
    ]);
    const status = UI.filterSelect('状态', 'status', [
      { value: '', label: '全部' },
      { value: 'pending_review', label: '待复核' },
      { value: 'confirmed', label: '已确认' },
      { value: 'correction_pending', label: '申请更正' },
      { value: 'rejected', label: '已退回' },
    ]);

    const actions = UI.el('div', 'filter-actions');
    actions.append(
      UI.button('查询', {
        variant: 'btn-primary',
        onClick: () => { state.offset = 0; load(state); },
      }),
      UI.button('清空', {
        onClick: () => {
          form.reset();
          state.balanceBox.querySelectorAll('input[type="checkbox"]')
            .forEach((box) => { box.checked = false; });
          state.offset = 0;
          load(state);
        },
      }),
    );

    form.append(balanceWrap, since.wrap, until.wrap, result.wrap, status.wrap, actions);
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      state.offset = 0;
      load(state);
    });

    state.since = since.input;
    state.until = until.input;
    state.result = result.input;
    state.status = status.input;

    const card = UI.el('section', 'card filter-card');
    card.append(form);
    return card;
  }

  function fillBalances(state) {
    const checked = new Set(Array.from(
      state.balanceBox.querySelectorAll('input[type="checkbox"]:checked'),
    ).map((box) => box.value));

    UI.clear(state.balanceBox);
    if (!state.balances.length) {
      state.balanceBox.append(UI.el('span', 'subtle', '暂无天平清单'));
      return;
    }

    state.balances.forEach((balance) => {
      const label = UI.el('label', 'chip-check');
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.value = balance.id;
      box.checked = checked.has(balance.id);
      const text = UI.el('span', null,
        `${balance.serialNo}${balance.model ? ' · ' + balance.model : ''}`);
      label.append(box, text);
      state.balanceBox.append(label);
    });
  }

  function selectedBalances(state) {
    return Array.from(
      state.balanceBox.querySelectorAll('input[type="checkbox"]:checked'),
    ).map((box) => box.value);
  }

  async function load(state) {
    UI.clear(state.tableBox);
    state.tableBox.append(UI.el('p', 'card-note', '正在查询……'));

    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(state.offset),
    });
    if (state.since.value) params.set('since', state.since.value);
    if (state.until.value) params.set('until', state.until.value);
    if (state.result.value) params.set('result', state.result.value);
    if (state.status.value) params.set('display_status', state.status.value);
    selectedBalances(state).forEach((id) => params.append('balance', id));

    try {
      const data = await UI.api(`/api/records?${params.toString()}`);
      state.rows = data.rows;
      state.total = data.total;
      state.balances = data.balances || [];
      fillBalances(state);
      state.countLabel.textContent = `共 ${data.total} 条`;
      renderTable(state);
    } catch (err) {
      console.error(err);
      UI.clear(state.tableBox);
      state.tableBox.append(UI.el('p', 'notice is-error', `查询失败：${err.message}`));
    }
  }

  function renderTable(state) {
    UI.clear(state.tableBox);

    if (!state.rows.length) {
      state.tableBox.append(UI.empty('没有符合条件的记录。'));
      return;
    }

    const { wrap, tbody } = UI.table([
      { label: '记录编号', cls: 'mono' },
      { label: '校验日期' },
      { label: '天平唯一号' },
      { label: '校验人员' },
      { label: '总体结论' },
      { label: '状态' },
      { label: '操作' },
    ]);

    state.rows.forEach((row) => {
      const tr = UI.el('tr');
      tr.className = 'row-clickable';
      tr.addEventListener('click', () => global.Balance.openRecord(row.id));

      tr.append(UI.cell(row.recordNo, 'mono strong'));
      tr.append(UI.cell(row.verifiedOn));
      tr.append(UI.cell(row.balanceSerial || '—'));
      tr.append(UI.cell(row.operatorName || row.operatorLogin || '—'));

      const resultCell = UI.el('td');
      resultCell.append(Review.resultBadge(row));
      tr.append(resultCell);

      const statusCell = UI.el('td');
      if (row.displayStatus === 'correction_pending') {
        const badge = UI.badge(row.displayStatusLabel, 'amber');
        badge.title = '更正申请待审批';
        statusCell.append(badge);
      } else {
        statusCell.append(Review.statusBadge(row));
      }
      tr.append(statusCell);

      const actionCell = UI.el('td');
      actionCell.append(UI.button('查看记录', {
        small: true,
        onClick: (event) => {
          event.stopPropagation();
          global.Balance.openRecord(row.id);
        },
      }));
      tr.append(actionCell);

      tbody.append(tr);
    });

    state.tableBox.append(wrap);
    state.tableBox.append(UI.pager(state.total, PAGE_SIZE, state.offset, (next) => {
      state.offset = next;
      load(state);
    }));
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['review.all'] = { mount };
})(window);
