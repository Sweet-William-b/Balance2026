/* 历史趋势：按天平、日期、标称砝码跨记录查询，使用各记录冻结限值。 */
'use strict';
(function (global) {
  const UI = global.UI;
  const ns = 'http://www.w3.org/2000/svg';
  const node = (tag, attrs, text) => {
    const n = document.createElementNS(ns, tag);
    Object.entries(attrs || {}).forEach(([k, v]) => n.setAttribute(k, v));
    if (text !== undefined) n.textContent = text;
    return n;
  };
  function mount(root) {
    UI.clear(root); root.append(UI.pageHead('历史校验趋势'));
    const form = UI.el('form', 'filters trend-filters');
    const balance = UI.filterSelect('天平', 'balance', []);
    const since = UI.filterInput('开始日期', 'since', { type: 'date' });
    const until = UI.filterInput('结束日期', 'until', { type: 'date' });
    const nominal = UI.filterSelect('砝码标称值', 'nominal', []);
    const series = UI.filterSelect('纵轴', 'series', [{ value: 'deviation', label: '偏差 (mg)' }, { value: 'value', label: '示值 (g)' }]);
    const chart = UI.card('历史测量');
    chart.classList.add('trend-card');
    const summary = UI.el('span', 'trend-summary');
    chart.querySelector('.card-head').append(summary);
    const legend = UI.el('div', 'trend-legend');
    [['正常示值', 'point'], ['超差', 'outlier'], ['历史限值', 'limit']].forEach(([label, kind]) => {
      const item = UI.el('span', `legend-item legend-${kind}`, label); legend.append(item);
    });
    chart.querySelector('.card-head').append(legend);
    const plot = UI.el('div', 'trend-plot'); chart.append(plot);
    let requestId = 0;
    let disposed = false;
    const queryButton = UI.button('查询', { variant: 'btn-primary', disabled: true, onClick: load });
    function showLoading(text) {
      summary.textContent = '';
      UI.clear(plot);
      const status = UI.el('p', 'card-note', text);
      status.setAttribute('role', 'status');
      plot.append(status);
    }
    async function load() {
      if (queryButton.disabled) return;
      const id = ++requestId;
      summary.textContent = '';
      UI.clear(plot);
      if (!nominal.input.value) { plot.append(UI.el('p', 'card-note', '该天平尚无已确认历史数据。')); return; }
      showLoading('正在查询历史测量…');
      try {
        const params = new URLSearchParams({ balance: balance.input.value, nominal: nominal.input.value, since: since.input.value, until: until.input.value });
        const data = await UI.api(`/api/records/trend?${params}`);
        if (id !== requestId || disposed) return;
        UI.clear(plot);
        summary.textContent = `${data.stats.records} 条记录 · ${data.points.length} 次测量${data.stats.outliers ? ' · ' + data.stats.outliers + ' 次超差' : ''}`;
        draw(plot, data, series.input.value);
      } catch (err) { if (id === requestId && !disposed) { UI.clear(plot); plot.append(UI.el('p', 'notice is-error', err.message)); } }
    }
    async function loadNominals() {
      const id = ++requestId;
      queryButton.disabled = true;
      nominal.input.disabled = true;
      UI.clear(nominal.input);
      showLoading('正在加载该天平的砝码标称值…');
      try {
        const data = await UI.api(`/api/records/nominals?balance=${encodeURIComponent(balance.input.value)}`);
        if (id !== requestId || disposed) return;
        (data.nominals || []).forEach(value => {
          const n = typeof value === 'object' ? value.nominalG : value;
          const option = UI.el('option', null, `${n} g`); option.value = n; nominal.input.append(option);
        });
        queryButton.disabled = false;
        nominal.input.disabled = false;
        await load();
      } catch (err) {
        if (id !== requestId || disposed) return;
        UI.clear(plot);
        plot.append(UI.el('p', 'notice is-error', err.message),
          UI.button('重新加载砝码标称值', { onClick: loadNominals }));
      }
    }
    form.append(balance.wrap, since.wrap, until.wrap, nominal.wrap, series.wrap, queryButton);
    form.addEventListener('submit', event => { event.preventDefault(); load(); });
    balance.input.addEventListener('change', loadNominals);
    nominal.input.addEventListener('change', load);
    series.input.addEventListener('change', load);
    root.append(form, chart);
    showLoading('正在加载天平台账…');
    UI.api('/api/record-options').then(data => {
      if (disposed) return;
      (data.balances || []).forEach(b => { const o = UI.el('option', null, b.serialNo || b.serial_no); o.value = b.id; balance.input.append(o); });
      if (balance.input.value) loadNominals();
      else { UI.clear(plot); plot.append(UI.el('p', 'card-note', '尚无天平台账。')); }
    }).catch(err => {
      if (disposed) return;
      UI.clear(plot);
      plot.append(UI.el('p', 'notice is-error', err.message));
    });
    return () => { disposed = true; requestId += 1; };
  }
  function draw(box, data, series) {
    if (!data.points.length) { box.append(UI.el('p', 'card-note', '所选日期区间没有已确认记录。')); return; }
    const W = 980, H = 340, L = 90, R = 30, T = 35, B = 60;
    const nominal = Number(data.nominalG), dev = series === 'deviation';
    const convert = v => dev ? (Number(v) - nominal) * 1000 : Number(v);
    const points = data.points.map(p => ({ ...p, t: Date.parse(p.measuredAt || `${p.date}T12:00:00+08:00`) })).sort((a, b) => a.t - b.t);
    const ys = points.flatMap(p => [p.value, p.lower, p.upper].filter(v => v !== null && v !== undefined).map(convert));
    let ymin = Math.min(...ys), ymax = Math.max(...ys);
    const pad = Math.max((ymax - ymin) * 0.15, dev ? 0.1 : 0.0001); ymin -= pad; ymax += pad;
    let xmin = points[0].t, xmax = points[points.length - 1].t;
    if (xmin === xmax) { xmin -= 3600000; xmax += 3600000; }
    const x = t => L + (t - xmin) / (xmax - xmin) * (W - L - R);
    const y = v => H - B - (convert(v) - ymin) / (ymax - ymin) * (H - T - B);
    const svg = node('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': '按测量日期排列的历史示值、允许上下限和异常点' });
    svg.style.width = '100%'; svg.style.minWidth = '650px';
    for (let i = 0; i <= 5; i += 1) {
      const value = ymin + (ymax - ymin) * i / 5;
      const yy = H - B - (H - T - B) * i / 5;
      svg.append(node('line', { x1: L, y1: yy, x2: W - R, y2: yy, stroke: '#d0d7de' }),
        node('text', { x: L - 10, y: yy + 4, 'text-anchor': 'end', 'font-size': 12 }, value.toFixed(dev ? 3 : 6)));
    }
    for (let i = 0; i <= 4; i += 1) {
      const t = xmin + (xmax - xmin) * i / 4;
      svg.append(node('text', { x: x(t), y: H - B + 26, 'text-anchor': 'middle', 'font-size': 12 }, new Date(t).toLocaleDateString('zh-CN', { timeZone: 'Asia/Shanghai' })));
    }
    points.forEach((p, i) => {
      const px = x(p.t);
      const left = i ? (x(points[i - 1].t) + px) / 2 : L;
      const right = i < points.length - 1 ? (px + x(points[i + 1].t)) / 2 : W - R;
      [p.lower, p.upper].filter(v => v !== null).forEach(v => svg.append(node('line', {
        x1: left, y1: y(v), x2: Math.max(right, left + 2), y2: y(v), stroke: '#747c87', 'stroke-width': 1.5, 'stroke-dasharray': '5 3' })));
      const circle = node('circle', { cx: px, cy: y(p.value), r: p.outlier ? 6 : 4.5, fill: p.outlier ? '#b42318' : '#1f6feb',
        tabindex: 0, role: 'link', 'aria-label': `${p.recordNo} 第${p.repeat}次 ${p.value} g` });
      circle.style.cursor = 'pointer';
      circle.append(node('title', {}, `${p.recordNo} · ${p.measuredAt || p.date} · ${p.value} g · 限值 ${p.lower}–${p.upper} g · ${p.outlier ? '超差' : '合格'}`));
      const open = () => global.Balance.openRecord(p.recordId);
      circle.addEventListener('click', open); circle.addEventListener('keydown', e => { if (e.key === 'Enter') open(); }); svg.append(circle);
    });
    svg.append(node('text', { x: L, y: 18, 'font-size': 13 }, dev ? '示值偏差 (mg)' : '规范化示值 (g)'),
      node('text', { x: W / 2, y: H - 18, 'text-anchor': 'middle', 'font-size': 13 }, '测量日期 / 时间'));
    const scroll = UI.el('div'); scroll.style.overflowX = 'auto'; scroll.append(svg); box.append(scroll);
  }
  global.BalancePages = global.BalancePages || {};
  global.BalancePages['review.trend'] = { mount };
})(window);
