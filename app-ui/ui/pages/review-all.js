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
  const MAX_EXPORT_DATES = 7;
  const RECORDS_ROUTE = '#/review/all';

  function mount(root) {
    UI.clear(root);
    const { role, user } = global.Balance.getSession();
    const route = location.hash;
    const params = new URLSearchParams(route.split('?')[1]);
    const saved = history.state?.allRecords;
    const previous = saved?.owner === user?.id && saved.route === route ? saved : {};
    const balanceId = params.get('balance');
    const mode = role === 'reviewer' && params.get('view') === 'downloaded' ? 'downloaded'
      : role === 'reviewer' && params.get('view') === 'export' && balanceId ? 'export' : 'records';
    const state = {
      rows: [],
      balances: [],
      total: 0,
      offset: previous.offset || 0,
      balanceBox: null,
      since: null,
      until: null,
      result: null,
      status: null,
      countLabel: null,
      tableBox: null,
      mode,
      route,
      owner: user?.id,
      backSteps: previous.backSteps || 0,
      balanceFilters: previous.balanceFilters || [],
      exportBalance: previous.exportBalance || (balanceId && mode === 'export' ? { id: balanceId } : null),
      selected: new Map(previous.selected || []),
      request: 0,
      exporting: false,
    };

    root.append(UI.pageHead('全部记录'));
    state.filters = buildFilters(state);
    for (const field of ['since', 'until', 'result', 'status']) {
      state[field].value = previous[field] || '';
    }
    if (role === 'reviewer') {
      state.back = UI.button('返回全部记录', { onClick: () => returnToRecords(state) });
      const tools = UI.el('div', 'records-filter-tools');
      state.multiButton = UI.button('导出多日记录', { onClick: () => chooseBalance(state) });
      state.downloadedButton = UI.button('已下载', { onClick: () => openMode(state, 'downloaded') });
      tools.append(state.back, state.multiButton, state.downloadedButton);
      state.filters.append(tools);
    }
    root.append(state.filters);

    const resultCard = UI.card('查询结果');
    state.cardTitle = resultCard.querySelector('.card-head h2');
    state.countLabel = UI.el('span', 'mono subtle', '');
    state.exportBar = UI.el('div', 'records-export-actions');
    state.exportBar.hidden = true;
    state.selectionLabel = UI.el('span', 'subtle');
    state.selectionLabel.setAttribute('role', 'status');
    state.exportButton = UI.button('导出所选 PDF', { variant: 'btn-primary', onClick: () => exportSelected(state) });
    state.exportBar.append(state.selectionLabel, state.exportButton);
    resultCard.querySelector('.card-head').append(state.countLabel);
    state.tableBox = UI.el('div');
    resultCard.append(state.exportBar, state.tableBox);
    root.append(resultCard);

    state.queryForm.hidden = mode === 'downloaded';
    state.balanceWrap.hidden = mode === 'export';
    state.statusWrap.hidden = mode === 'export';
    state.exportBar.hidden = mode !== 'export';
    if (state.back) {
      state.back.hidden = mode === 'records';
      state.multiButton.setAttribute('aria-pressed', String(mode === 'export'));
      state.downloadedButton.setAttribute('aria-pressed', String(mode === 'downloaded'));
    }
    state.cardTitle.textContent = mode === 'downloaded' ? '已下载' : '查询结果';
    if (mode === 'export') renderSelection(state);
    load(state);
  }

  function viewState(state) {
    return {
      owner: state.owner, route: state.route, backSteps: state.backSteps, offset: state.offset,
      balanceFilters: state.balanceFilters, since: state.since.value, until: state.until.value,
      result: state.result.value, status: state.status.value, exportBalance: state.exportBalance,
      selected: [...state.selected],
    };
  }

  function rememberView(state) {
    if (location.hash === state.route && state.tableBox?.isConnected) {
      history.replaceState({ ...history.state, allRecords: viewState(state) }, '');
    }
  }

  function openMode(state, mode, balance) {
    const params = new URLSearchParams({ view: mode });
    if (balance) params.set('balance', balance.id);
    const target = `${RECORDS_ROUTE}?${params}`;
    if (location.hash !== state.route) return;
    if (location.hash === target) return load(state);
    rememberView(state);
    const next = viewState(state);
    if (balance && balance.id !== next.exportBalance?.id) next.selected = [];
    next.exportBalance = balance || next.exportBalance;
    next.route = target;
    next.offset = 0;
    next.backSteps = state.mode === 'records' ? 1 : state.backSteps ? state.backSteps + 1 : 0;
    history.pushState({ allRecords: next }, '', target);
    global.Balance.navigate('review.all');
  }

  function returnToRecords(state) {
    if (state.backSteps) {
      history.go(-state.backSteps);
    } else {
      const next = { ...viewState(state), route: RECORDS_ROUTE, offset: 0, backSteps: 0 };
      history.replaceState({ allRecords: next }, '', RECORDS_ROUTE);
      global.Balance.navigate('review.all');
    }
  }

  async function chooseBalance(state) {
    try {
      const balances = state.balances.length ? state.balances
        : (await UI.api('/api/records?limit=1')).balances || [];
      if (!balances.length) return UI.toast('暂无天平清单', 'warn');
      const choices = balances.map(item => ({ value: item.id, label: item.serialNo }));
      const picked = await UI.modal({
        title: '导出多日记录',
        hint: '请选择天平，再勾选最多 7 天的已确认记录。每个日期选一条。',
        submitText: '查找记录',
        fields: [{ name: 'balanceId', label: '天平编号', type: 'select',
          options: choices, required: true, value: state.exportBalance?.id || choices[0].value }],
        onSubmit: values => balances.find(item => item.id === values.balanceId),
      });
      if (picked && state.tableBox.isConnected) openMode(state, 'export', picked);
    } catch (err) {
      UI.toast(err.message, 'error');
    }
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
          state.balanceFilters = [];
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
    form.addEventListener('change', (event) => {
      if (state.balanceBox.contains(event.target)) state.balanceFilters = selectedBalances(state);
      rememberView(state);
    });

    state.since = since.input;
    state.until = until.input;
    state.result = result.input;
    state.status = status.input;
    state.statusWrap = status.wrap;
    state.balanceWrap = balanceWrap;
    state.queryForm = form;

    const card = UI.el('section', 'card filter-card');
    card.append(form);
    return card;
  }

  function fillBalances(state) {
    const checked = new Set(state.balanceFilters);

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
    rememberView(state);
    const request = ++state.request;
    UI.clear(state.tableBox);
    state.tableBox.append(UI.el('p', 'card-note', '正在查询……'));

    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(state.offset),
    });
    try {
      if (state.mode === 'downloaded') {
        const data = await UI.api(`/api/pdf-exports?${params}`);
        if (request !== state.request || !state.tableBox.isConnected || location.hash !== state.route) return;
        state.countLabel.textContent = `共 ${data.total} 份`;
        renderDownloads(state, data);
        return;
      }
      if (state.since.value) params.set('since', state.since.value);
      if (state.until.value) params.set('until', state.until.value);
      if (state.result.value) params.set('result', state.result.value);
      if (state.mode === 'export') {
        params.set('status', 'confirmed');
        params.set('balance', state.exportBalance.id);
      } else {
        if (state.status.value) params.set('display_status', state.status.value);
        state.balanceFilters.forEach(id => params.append('balance', id));
      }
      const data = await UI.api(`/api/records?${params.toString()}`);
      if (request !== state.request || !state.tableBox.isConnected || location.hash !== state.route) return;
      state.rows = data.rows;
      state.total = data.total;
      state.balances = data.balances || [];
      if (state.mode === 'export') {
        state.exportBalance = state.balances.find(item => item.id === state.exportBalance.id) || state.exportBalance;
        rememberView(state);
      }
      fillBalances(state);
      state.countLabel.textContent = `共 ${data.total} 条`;
      renderTable(state);
    } catch (err) {
      if (request !== state.request || !state.tableBox.isConnected || location.hash !== state.route) return;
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
      ...(state.mode === 'export' ? [{ label: '勾选' }] : []),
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
      const open = () => {
        rememberView(state);
        global.Balance.openRecord(row.id, { returnToList: true });
      };
      tr.className = 'row-clickable';
      tr.addEventListener('click', open);

      if (state.mode === 'export') {
        const cell = UI.el('td');
        const box = UI.el('input');
        box.type = 'checkbox';
        box.dataset.recordId = row.id;
        box.dataset.verifiedOn = row.verifiedOn;
        box.setAttribute('aria-label', `勾选 ${row.recordNo}`);
        box.addEventListener('click', event => event.stopPropagation());
        box.addEventListener('change', () => {
          if (box.checked) state.selected.set(row.verifiedOn, row.id);
          else state.selected.delete(row.verifiedOn);
          rememberView(state);
          renderSelection(state);
        });
        cell.append(box);
        tr.append(cell);
      }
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
          open();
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
    if (state.mode === 'export') renderSelection(state);
  }

  function renderSelection(state) {
    const count = state.selected.size;
    state.selectionLabel.textContent = `${state.exportBalance.serialNo || '所选天平'} · 已勾选 ${count}/${MAX_EXPORT_DATES} 天`;
    state.exportButton.disabled = !count || state.exporting;
    for (const box of state.tableBox.querySelectorAll('input[data-verified-on]')) {
      const selectedId = state.selected.get(box.dataset.verifiedOn);
      box.checked = selectedId === box.dataset.recordId;
      box.disabled = state.exporting || (!box.checked && (count >= MAX_EXPORT_DATES || !!selectedId));
      box.title = !box.checked && selectedId ? '该日期已选择一条记录' : '';
    }
  }

  async function exportSelected(state) {
    state.exporting = true;
    state.exportButton.textContent = '正在生成 PDF…';
    renderSelection(state);
    try {
      await UI.exportPdf('multi', Array.from(state.selected.values()));
      UI.toast('多日 PDF 已生成并归档', 'info');
    } catch (err) {
      UI.toast(`导出失败：${err.message}`, 'error');
    } finally {
      state.exporting = false;
      state.exportButton.textContent = '导出所选 PDF';
      if (state.mode === 'export') renderSelection(state);
    }
  }

  function renderDownloads(state, data) {
    UI.clear(state.tableBox);
    if (!data.items.length) {
      state.tableBox.append(UI.empty('暂无已下载的 PDF。'));
      return;
    }
    const { wrap, tbody } = UI.table(['记录编号', '校验日期', '天平编号', '校验人员',
      '导出类型', '导出时间', '操作'].map(label => ({ label })));
    for (const item of data.items) {
      const row = UI.el('tr');
      const numbers = UI.el('td', 'pdf-export-records');
      const dates = UI.el('td', 'pdf-export-records');
      for (const record of item.records) {
        numbers.append(UI.el('div', null, record.recordNo));
        dates.append(UI.el('div', null, record.verifiedOn));
      }
      row.append(numbers, dates, UI.cell(item.balance || '—'),
        UI.cell([...new Set(item.records.map(record => record.operator).filter(Boolean))].join('、') || '—'),
        UI.cell(item.kind === 'multi' ? '多日' : '单日'), UI.cell(UI.fmtDateTime(item.createdAt)));
      const action = UI.el('td');
      action.append(UI.button('再次下载', { small: true, onClick: async event => {
        const button = event.currentTarget;
        button.disabled = true;
        try {
          UI.savePdf(await UI.api(`/api/pdfs/${encodeURIComponent(item.id)}`));
        } catch (err) {
          UI.toast(`下载失败：${err.message}`, 'error');
        } finally {
          button.disabled = false;
        }
      } }));
      row.append(action);
      tbody.append(row);
    }
    state.tableBox.append(wrap, UI.pager(data.total, PAGE_SIZE, state.offset, next => {
      state.offset = next;
      load(state);
    }));
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['review.all'] = { mount };
})(window);
