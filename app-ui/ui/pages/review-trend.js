/* ==========================================================================
   复核中心 · 记录趋势（单条记录视图）
   --------------------------------------------------------------------------
   选择一条已确认记录，按该记录实际使用的三个砝码分别出一张图：
   每张图只画该砝码三次测量的点，不连线；纵轴固定为标称值 ±0.2%。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = window.UI;
  const SVN = 'http://www.w3.org/2000/svg';
  const POINT_COLOR = '#1f6feb';

  function mount(root) {
    UI.clear(root);
    const state = {
      balances: [],
      records: [],
      detail: null,
      balanceId: '',
      filters: null,
      statsBox: null,
      chartBox: null,
      chartTitle: null,
      chartNote: null,
      recordBox: null,
    };

    root.append(UI.pageHead('记录趋势'));

    root.append(buildFilters(state));
    state.statsBox = UI.el('div', 'stat-cards');
    root.append(state.statsBox);

    const chartCard = UI.card('三个砝码 · 三次测量');
    state.chartTitle = UI.el('div', 'chart-title', '—');
    state.chartNote = UI.el('div', 'chart-note', '');
    state.chartBox = UI.el('div', 'chart-box');
    chartCard.append(state.chartTitle, state.chartNote, state.chartBox);

    const recordCard = UI.card('当前记录');
    state.recordBox = UI.el('div');
    recordCard.append(state.recordBox);

    root.append(chartCard, recordCard);
    init(state);
  }

  function buildFilters(state) {
    const form = UI.el('form', 'filters');
    const balance = UI.filterSelect('天平', 'balance', []);
    const since = UI.filterInput('开始日期', 'since', { type: 'date' });
    const until = UI.filterInput('结束日期', 'until', { type: 'date' });
    const record = UI.filterSelect('检测记录', 'record', []);
    const series = UI.filterSelect('纵轴', 'series', [
      { value: 'value', label: '示值 (g)' },
      { value: 'deviation', label: '偏差 (mg)' },
    ]);

    const actions = UI.el('div', 'filter-actions');
    actions.append(UI.button('查询', {
      variant: 'btn-primary',
      onClick: () => loadRecords(state),
    }));

    balance.input.addEventListener('change', () => {
      state.balanceId = balance.input.value;
      loadRecords(state);
    });
    record.input.addEventListener('change', () => loadDetail(state));
    series.input.addEventListener('change', () => {
      if (state.detail) renderCharts(state);
    });

    form.append(balance.wrap, since.wrap, until.wrap, record.wrap, series.wrap, actions);
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      loadRecords(state);
    });

    state.filters = {
      balance: balance.input,
      since: since.input,
      until: until.input,
      record: record.input,
      series: series.input,
    };

    const card = UI.el('section', 'card filter-card');
    card.append(form);
    return card;
  }

  async function init(state) {
    try {
      const data = await UI.api('/api/record-options');
      state.balances = data.balances || [];
      if (!state.balances.length) {
        showEmpty(state, '还没有天平清单。请先由复核确认人员维护天平清单。');
        return;
      }
      fillBalances(state);

      // 优先选第一台有已确认记录的天平
      for (const balance of state.balances) {
        const params = new URLSearchParams({
          status: 'confirmed', balance: balance.id, limit: '1',
        });
        try {
          const rows = await UI.api(`/api/records?${params.toString()}`);
          if ((rows.total || 0) > 0) {
            state.balanceId = balance.id;
            state.filters.balance.value = balance.id;
            break;
          }
        } catch (err) { /* 换下一台 */ }
      }
      await loadRecords(state);
    } catch (err) {
      showEmpty(state, `加载失败：${err.message}`);
    }
  }

  function fillBalances(state) {
    const select = state.filters.balance;
    UI.clear(select);
    state.balances.forEach((balance) => {
      const option = UI.el('option', null,
        `${balance.serialNo}${balance.model ? ' · ' + balance.model : ''}`);
      option.value = balance.id;
      select.append(option);
    });
    state.balanceId = state.balances[0].id;
    select.value = state.balanceId;
  }

  async function loadRecords(state) {
    const balanceId = state.filters.balance.value;
    if (!balanceId) return;
    state.balanceId = balanceId;

    const params = new URLSearchParams({
      status: 'confirmed', balance: balanceId, limit: '200',
    });
    if (state.filters.since.value) params.set('since', state.filters.since.value);
    if (state.filters.until.value) params.set('until', state.filters.until.value);

    UI.clear(state.chartBox);
    state.chartBox.append(UI.el('p', 'card-note', '正在查询……'));
    UI.clear(state.recordBox);

    try {
      const data = await UI.api(`/api/records?${params.toString()}`);
      state.records = data.rows || [];
      fillRecords(state);
      if (!state.records.length) {
        showEmpty(state, '这台天平在所选日期内没有已确认记录。');
        return;
      }
      await loadDetail(state);
    } catch (err) {
      showEmpty(state, `查询失败：${err.message}`);
    }
  }

  function fillRecords(state) {
    const select = state.filters.record;
    UI.clear(select);
    state.records.forEach((record) => {
      const option = UI.el('option', null,
        `${record.recordNo} · ${record.verifiedOn}`);
      option.value = record.id;
      select.append(option);
    });
    const preferred = state.records[0];
    if (preferred) select.value = preferred.id;
  }

  async function loadDetail(state) {
    const recordId = state.filters.record.value;
    if (!recordId) return;
    UI.clear(state.chartBox);
    state.chartBox.append(UI.el('p', 'card-note', '正在加载记录……'));

    try {
      const data = await UI.api(`/api/records/${encodeURIComponent(recordId)}`);
      state.detail = data;
      renderStats(state);
      renderCharts(state);
      renderRecord(state);
    } catch (err) {
      showEmpty(state, `加载记录失败：${err.message}`);
    }
  }

  function showEmpty(state, message) {
    UI.clear(state.statsBox);
    UI.clear(state.chartBox);
    UI.clear(state.recordBox);
    state.chartBox.append(UI.empty(message));
    state.chartTitle.textContent = '三个砝码 · 三次测量';
    state.chartNote.textContent = '';
  }

  function renderStats(state) {
    const data = state.detail || {};
    const record = data.record || {};
    const measurements = data.measurements || [];
    const outliers = measurements.filter((item) => item.judgement === 'fail').length;
    UI.clear(state.statsBox);
    state.statsBox.append(
      statCard('当前记录', record.recordNo || '—', ''),
      statCard('砝码组', (data.groups || []).length, '组'),
      statCard('测量点', measurements.length, '次'),
      statCard('超差点', outliers, '次', outliers > 0),
    );
  }

  function statCard(label, value, unit, warn) {
    const box = UI.el('div', `stat${warn ? ' is-warn' : ''}`);
    box.append(UI.el('span', 'stat-label', label));
    const row = UI.el('div', 'stat-value-row');
    row.append(UI.el('b', 'stat-value', String(value)));
    if (unit) row.append(UI.el('span', 'stat-unit', unit));
    box.append(row);
    return box;
  }

  function renderCharts(state) {
    const data = state.detail || {};
    const record = data.record || {};
    const groups = data.groups || [];
    const deviation = state.filters.series.value === 'deviation';

    state.chartTitle.textContent = `${record.recordNo || '—'} · ${record.verifiedOn || ''}`;
    state.chartNote.textContent = deviation
      ? '只画点、不连线；纵轴默认 ±0.4 mg（0.2 mg/格），数据超出时自动扩展。'
      : '只画点、不连线；纵轴默认 ±0.0004 g（0.2 mg/格），数据超出时自动扩展。';

    UI.clear(state.chartBox);
    if (!groups.length) {
      state.chartBox.append(UI.empty('这条记录没有可绘制的测量组。'));
      return;
    }

    groups.forEach((group) => {
      state.chartBox.append(chartBlock(state, group, deviation));
    });
    state.chartBox.append(UI.el('p', 'chart-note',
      '红色空心点为超差点；把鼠标停在点上可看原始示值与判定。'));
  }

  function chartBlock(state, group, deviation) {
    const nominal = Number(group.nominalG);
    const items = group.items || [];
    const values = items
      .map((item) => Number(item.normalizedG))
      .filter((value) => Number.isFinite(value));

    // 默认 ±0.4 mg；数据超出时按实际范围自动扩展（留 20% 余量）。
    const baseHalf = 0.0004;
    const maxDeviation = values.length
      ? Math.max(...values.map((value) => Math.abs(value - nominal)))
      : 0;
    const expanded = maxDeviation > baseHalf;
    const half = expanded ? maxDeviation * 1.2 : baseHalf;
    const y0 = deviation ? -half * 1000 : nominal - half;
    const y1 = deviation ? half * 1000 : nominal + half;
    const identical = values.length > 1
      && values.every((value) => value === values[0]);

    const block = UI.el('section', 'chart-block');
    const title = UI.el('div', 'chart-title',
      `${UI.fmtNumber(nominal, 0)} g 砝码 · 三次测量`);
    const axisText = deviation
      ? `纵轴 ${(-half * 1000).toFixed(1)} – +${(half * 1000).toFixed(1)} mg`
      : `纵轴 ${fmtAxis(nominal - half, false)} – ${fmtAxis(nominal + half, false)} g`;
    const note = UI.el('div', 'chart-note',
      `${axisText}（${expanded ? '已自动扩展' : '默认 ±0.4 mg'}，`
      + `${UI.fmtNumber((half * 2) / 4, 4)} g/格）`
      + `　允许范围 ${UI.fmtNumber(group.lowerLimitG, 4)} – `
      + `${UI.fmtNumber(group.upperLimitG, 4)} g`);
    block.append(title, note);
    if (identical) {
      block.append(UI.el('p', 'card-note', '三次示值完全一致，图中三个点重合。'));
    }

    const W = 920;
    const H = 250;
    const M = { left: 82, right: 34, top: 16, bottom: 38 };
    const plotW = W - M.left - M.right;
    const plotH = H - M.top - M.bottom;
    const x = (index) => M.left + (index / 2) * plotW;
    const y = (value) => M.top + (1 - (value - y0) / (y1 - y0)) * plotH;

    const svg = document.createElementNS(SVN, 'svg');
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', `${nominal} g 三次测量`);

    const ticks = 5;
    for (let i = 0; i < ticks; i += 1) {
      const value = y0 + ((y1 - y0) * i) / (ticks - 1);
      const py = y(value);
      svg.append(svgNode('line', {
        x1: M.left, y1: py, x2: W - M.right, y2: py,
        class: 'chart-grid',
      }));
      svg.append(svgText(M.left - 10, py + 3.5,
        deviation ? value.toFixed(1) : value.toFixed(4),
        { class: 'chart-axis', 'text-anchor': 'end' }));
    }

    items.forEach((item, index) => {
      const px = x(index);
      const actual = fmtValueForGroup(item, group, deviation);
      const out = actual === null || actual < y0 || actual > y1;
      const clipped = actual === null ? y0 : Math.max(y0, Math.min(y1, actual));
      const py = y(clipped);
      const failed = item.judgement === 'fail';
      const circle = svgNode('circle', {
        cx: px, cy: py, r: failed ? 6 : 5,
        fill: failed ? '#ffffff' : POINT_COLOR,
        stroke: failed ? '#b03a2e' : POINT_COLOR,
        'stroke-width': failed ? 2 : 1,
        class: failed ? 'chart-point is-outlier' : 'chart-point',
      });
      circle.style.animationDelay = `${index * 35}ms`;
      const titleNode = document.createElementNS(SVN, 'title');
      titleNode.textContent = `第 ${item.repeatIndex || index + 1} 次：`
        + `${UI.fmtNumber(item.normalizedG, 4)} g`
        + `${failed ? '（超差）' : ''}`
        + (out ? '（超出纵轴范围）' : '');
      circle.append(titleNode);
      svg.append(circle);

      svg.append(svgText(px, H - M.bottom + 20,
        `第${index + 1}次`, { class: 'chart-axis', 'text-anchor': 'middle' }));
    });

    block.append(svg);
    return block;
  }

  function fmtValueForGroup(item, group, deviation) {
    const nominal = Number(group.nominalG);
    if (item.normalizedG === null || item.normalizedG === undefined) return null;
    return deviation
      ? (Number(item.normalizedG) - nominal) * 1000
      : Number(item.normalizedG);
  }

  function fmtAxis(value, withUnit) {
    return UI.fmtNumber(value, 4) + (withUnit ? ' g' : '');
  }

  function renderRecord(state) {
    const data = state.detail || {};
    const record = data.record || {};
    UI.clear(state.recordBox);
    state.recordBox.append(UI.kvGrid([
      ['记录编号', record.recordNo || '—'],
      ['校验日期', record.verifiedOn || '—'],
      ['天平', record.balance ? record.balance.serialNo : '—'],
      ['砝码套装', record.weightSet ? record.weightSet.setNo : '—'],
      ['总体结论', record.resultLabel || '—'],
      ['状态', record.statusLabel || '—'],
    ]));
  }

  function svgNode(tag, attrs) {
    const node = document.createElementNS(SVN, tag);
    Object.entries(attrs || {}).forEach(([key, value]) => {
      node.setAttribute(key, value);
    });
    return node;
  }

  function svgText(x, y, content, attrs) {
    const node = svgNode('text', { x, y, ...(attrs || {}) });
    node.textContent = content;
    return node;
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['review.trend'] = { mount };
})(window);
