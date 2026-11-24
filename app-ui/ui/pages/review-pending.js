/* ==========================================================================
   复核中心 · 待复核记录
   --------------------------------------------------------------------------
   左侧复核队列 + 右侧记录详情（图 3-7 / 图 3-4）。
   确认与退回都直接调用记录接口；成功后刷新队列。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = window.UI;
  const Review = window.Review;

  function mount(root) {
    UI.clear(root);
    const state = {
      rows: [],
      balances: [],
      selectedId: null,
      queueBox: null,
      queueCount: null,
      panel: null,
      filters: null,
    };

    root.append(UI.pageHead('待复核记录'));

    root.append(buildFilterCard(state));

    const split = UI.el('div', 'review-split');
    const queueCard = UI.card('复核队列');
    state.queueCount = UI.badge('0 条', 'amber');
    queueCard.querySelector('.card-head').append(state.queueCount);
    state.queueBox = UI.el('div', 'queue');
    queueCard.append(state.queueBox);

    state.panel = UI.el('section', 'card record-panel');

    split.append(queueCard, state.panel);
    root.append(split);

    load(state);
  }

  function buildFilterCard(state) {
    const form = UI.el('form', 'filters review-filters');

    const balance = UI.filterSelect('天平', 'balance', [{ value: '', label: '全部天平' }]);
    const since = UI.filterInput('开始日期', 'since', { type: 'date' });
    const until = UI.filterInput('结束日期', 'until', { type: 'date' });
    const status = UI.filterSelect('复核状态', 'status', [
      { value: 'pending_review', label: '待复核' },
      { value: 'rejected', label: '已退回' },
      { value: '', label: '全部（不含草稿）' },
    ], 'pending_review');

    const actions = UI.el('div', 'filter-actions');
    actions.append(UI.button('查询复核记录', {
      variant: 'btn-primary',
      onClick: () => load(state),
    }));

    form.append(balance.wrap, since.wrap, until.wrap, status.wrap, actions);
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      load(state);
    });

    const card = UI.el('section', 'card filter-card');
    card.append(form);

    state.filters = {
      form,
      balance: balance.input,
      since: since.input,
      until: until.input,
      status: status.input,
    };
    return card;
  }

  function fillBalances(state) {
    const select = state.filters.balance;
    const current = select.value;
    UI.clear(select);
    const all = UI.el('option', null, '全部天平');
    all.value = '';
    select.append(all);
    state.balances.forEach((balance) => {
      const option = UI.el('option', null,
        `${balance.serialNo}${balance.model ? ' · ' + balance.model : ''}`);
      option.value = balance.id;
      select.append(option);
    });
    if (current) select.value = current;
  }

  async function load(state) {
    UI.clear(state.queueBox);
    state.queueBox.append(UI.el('p', 'card-note', '正在查询……'));

    const params = new URLSearchParams({ limit: '100' });
    if (state.filters.status.value) params.set('status', state.filters.status.value);
    if (state.filters.balance.value) params.set('balance', state.filters.balance.value);
    if (state.filters.since.value) params.set('since', state.filters.since.value);
    if (state.filters.until.value) params.set('until', state.filters.until.value);

    try {
      const data = await UI.api(`/api/records?${params.toString()}`);
      state.rows = data.rows;
      state.balances = data.balances || [];
      fillBalances(state);
      renderQueue(state);

      if (!state.rows.length) {
        state.selectedId = null;
        renderEmptyPanel(state);
        return;
      }
      const keep = state.rows.some((row) => row.id === state.selectedId);
      const target = keep ? state.selectedId : state.rows[0].id;
      await selectRecord(state, target);
    } catch (err) {
      UI.clear(state.queueBox);
      state.queueBox.append(UI.el('p', 'notice is-error', `查询失败：${err.message}`));
      renderEmptyPanel(state);
    }
  }

  function renderQueue(state) {
    UI.clear(state.queueBox);
    state.queueCount.textContent = `${state.rows.length} 条`;

    state.rows.forEach((row) => {
      const item = UI.el('button', 'queue-item');
      item.type = 'button';
      item.dataset.recordId = row.id;
      item.append(UI.el('b', 'mono', row.recordNo));
      item.append(UI.el('span', 'queue-meta',
        `${row.balanceSerial || '—'} · ${row.verifiedOn}`));
      const who = row.operatorName || row.operatorLogin || '—';
      const when = row.submittedAt ? UI.fmtClock(row.submittedAt) : '';
      item.append(UI.el('span', 'queue-meta', `${who}${when ? ' · ' + when : ''}`));
      if (row.rejectReason) {
        item.append(UI.el('span', 'queue-note', `退回：${row.rejectReason}`));
      }
      if (row.id === state.selectedId) item.classList.add('is-active');
      item.addEventListener('click', () => selectRecord(state, row.id));
      state.queueBox.append(item);
    });
  }

  async function selectRecord(state, recordId) {
    state.selectedId = recordId;
    state.queueBox.querySelectorAll('.queue-item').forEach((node) => {
      node.classList.toggle('is-active', node.dataset.recordId === recordId);
    });

    UI.clear(state.panel);
    state.panel.append(UI.el('p', 'card-note', '正在加载记录……'));

    try {
      const data = await UI.api(`/api/records/${encodeURIComponent(recordId)}`);
      renderDetail(state, data);
    } catch (err) {
      UI.clear(state.panel);
      state.panel.append(UI.el('p', 'notice is-error', `加载失败：${err.message}`));
    }
  }

  function renderDetail(state, data) {
    const { record, measurements, groups } = data;
    UI.clear(state.panel);

    const head = UI.el('div', 'record-head');
    head.append(Review.recordTitle(record));
    state.panel.append(head);
    state.panel.append(Review.recordMeta(record));

    if (record.remark && record.remark !== '无') {
      const inspectorRemark = UI.el('div', 'review-remark');
      inspectorRemark.append(UI.el('span', 'review-remark-label', '检验人员备注'));
      inspectorRemark.append(UI.el('p', null, record.remark));
      state.panel.append(inspectorRemark);
    }

    state.panel.append(Review.evidenceBar(record, measurements));

    const title = UI.el('h3', 'panel-title', '测量与判定');
    const unit = UI.el('span', 'panel-note', 'g 为统一判定单位');
    title.append(unit);
    state.panel.append(title);
    const manualChanges = Review.manualMeasurementChanges(record.versions, record.operator?.id);
    state.panel.append(Review.measurementTable(groups, null, { manualChanges }));

    const canReview = record.status === 'pending_review';
    const actions = UI.el('div', 'actions record-actions');
    if (!canReview) {
      actions.append(UI.el('span', 'subtle',
        `该记录当前状态为「${record.statusLabel}」，不可复核。`));
    }
    actions.append(
      UI.button('退回记录', {
        variant: 'btn-danger',
        disabled: !canReview,
        onClick: async () => {
          const ok = await Review.rejectRecord(record);
          if (ok) await load(state);
        },
      }),
      UI.button('确认复核', {
        variant: 'btn-primary',
        disabled: !canReview,
        onClick: async () => {
          const ok = await Review.confirmRecord(record);
          if (ok) await load(state);
        },
      }),
    );
    state.panel.append(actions);
  }

  function renderEmptyPanel(state) {
    UI.clear(state.panel);
    const empty = UI.el('div', 'record-empty');
    empty.append(UI.el('p', null, '当前没有符合条件的记录。'));
    state.panel.append(empty);
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['review.pending'] = { mount };
})(window);
