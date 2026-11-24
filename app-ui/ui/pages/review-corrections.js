'use strict';

(function (global) {
  const UI = global.UI;
  const Review = global.Review;
  const PAGE_SIZE = 20;
  const STATUS = { pending: '待审批', approved: '已批准', rejected: '已拒绝' };
  const STATUS_KIND = { pending: 'amber', approved: 'ok', rejected: 'red' };
  const CONDITIONS = {
    cleanliness: '清洁', levelStatus: '水平调节',
    innerCalibResult: '内部校正', outerCalibResult: '外部校验',
  };
  const FIELD_LABELS = { ...CONDITIONS, remark: '备注', abnormalNote: '异常说明' };
  const CONDITION_LABELS = { ok: '正常', abnormal: '异常', pass: '合格', fail: '不合格', na: '不适用' };

  function mount(root) {
    UI.clear(root);
    const state = {
      offset: 0, listRequest: 0, detailRequest: 0,
      list: UI.el('div'), detail: UI.el('div', 'correction-detail'),
    };
    const form = UI.el('form', 'filters');
    const status = UI.filterSelect('状态', 'status', [
      { value: 'pending', label: '待审批' },
      { value: 'approved', label: '已批准' },
      { value: 'rejected', label: '已拒绝' },
      { value: 'all', label: '全部' },
    ]);
    state.status = status.input;
    state.status.addEventListener('change', () => { state.offset = 0; load(state); });
    form.append(status.wrap, state.list);
    root.append(UI.pageHead('更正审批'), form, state.detail);
    load(state);
  }

  async function load(state) {
    const request = ++state.listRequest;
    state.detailRequest += 1;
    UI.clear(state.list);
    UI.clear(state.detail);
    state.list.append(UI.el('p', 'card-note', '正在查询更正申请…'));
    const params = new URLSearchParams({
      limit: String(PAGE_SIZE), offset: String(state.offset), status: state.status.value,
    });
    try {
      const data = await UI.api(`/api/corrections?${params}`);
      if (request !== state.listRequest || !state.list.isConnected) return;
      UI.clear(state.list);
      if (!data.items.length && state.offset) {
        state.offset = Math.max(0, state.offset - PAGE_SIZE);
        return load(state);
      }
      if (!data.items.length) {
        state.detail.append(UI.empty('没有符合条件的更正申请。'));
        return;
      }
      const chooser = UI.filterSelect('更正申请', 'correction', data.items.map(item => ({
        value: item.id,
        label: `${item.record_no} · ${item.requester_name || item.requester_login || '未记录人员'}`
          + ` · ${UI.fmtDateTime(item.requested_at)} · ${STATUS[item.status]}`,
      })));
      chooser.input.addEventListener('change', () => showDetail(state, chooser.input.value));
      state.list.append(chooser.wrap);
      if (data.total > PAGE_SIZE) state.list.append(UI.pager(data.total, PAGE_SIZE, state.offset, next => {
        state.offset = next;
        load(state);
      }));
      showDetail(state, chooser.input.value);
    } catch (err) {
      if (request !== state.listRequest) return;
      UI.clear(state.list);
      state.list.append(UI.el('p', 'notice is-error', `查询失败：${err.message}`));
    }
  }

  async function showDetail(state, id) {
    const request = ++state.detailRequest;
    UI.clear(state.detail);
    state.detail.append(UI.el('p', 'card-note', '正在读取测量明细…'));
    try {
      const data = await UI.api(`/api/corrections/${encodeURIComponent(id)}`);
      if (request !== state.detailRequest || !state.detail.isConnected) return;
      renderDetail(state, data);
    } catch (err) {
      if (request !== state.detailRequest) return;
      UI.clear(state.detail);
      state.detail.append(UI.el('p', 'notice is-error', `加载更正详情失败：${err.message}`));
    }
  }

  function renderDetail(state, data) {
    const { correction, record, fields, measurements, groups } = data;
    const root = state.detail;
    UI.clear(root);
    const header = UI.el('div', 'page-head');
    const heading = UI.el('div', 'record-heading');
    heading.append(UI.el('h2', null, correction.record_no),
      UI.badge(STATUS[correction.status], STATUS_KIND[correction.status]));
    if (data.overallResult) {
      const overall = Review.judgeBadge(data.overallResult,
        (correction.status === 'approved' ? '更正后' : '拟更正后') + (CONDITION_LABELS[data.overallResult] || '待判定'));
      heading.append(overall);
    }
    header.append(heading);
    if (correction.status === 'pending') {
      const actions = UI.el('div', 'actions');
      actions.append(
        UI.button('拒绝更正', { variant: 'btn-danger', onClick: () => decide(state, correction, false) }),
        UI.button('批准更正', { variant: 'btn-primary', disabled: !data.canApprove,
          title: data.canApprove ? '' : data.previewMessage,
          onClick: () => decide(state, correction, true) }),
      );
      header.append(actions);
    }
    root.append(header);

    const info = UI.el('section', 'card record-summary');
    info.append(Review.recordMeta(record), UI.kvGrid([
      ['申请人', correction.requester_name || correction.requester_login],
      ['申请时间', UI.fmtDateTime(correction.requested_at)],
      ['申请依据版本', data.baseVersion == null ? '未记录' : `v${data.baseVersion}`],
      ['申请原因', correction.reason],
    ]));
    if (correction.decided_at) {
      info.append(UI.kvGrid([
        ['审批人', correction.decider_name],
        ['审批时间', UI.fmtDateTime(correction.decided_at)],
        ['审批意见', correction.decision_note || '无'],
      ]));
    }
    root.append(info);

    const workspace = UI.el('div', 'record-workspace');
    const support = UI.el('aside', 'record-support');
    const conditions = UI.card('使用前条件');
    conditions.append(UI.kvGrid(Object.entries(CONDITIONS).map(([key, label]) => [
      label, CONDITION_LABELS[data.conditions[key]] || '未记录',
    ])));
    if (data.conditions.abnormalNote) {
      conditions.append(UI.el('p', 'card-note', `异常说明：${data.conditions.abnormalNote}`));
    }
    if (data.releaseStatus) {
      conditions.append(UI.el('p', 'card-note', `当天是否可使用：${data.releaseStatus === 'usable' ? '可使用' : '不可使用'}`));
    }
    support.append(conditions);
    const videoCard = UI.card('视频证据');
    const evidence = Review.evidenceBar(record, measurements);
    videoCard.append(evidence);
    support.append(videoCard);

    const measureCard = UI.card('测量与判定');
    if (data.previewMessage) measureCard.append(UI.el('p', 'notice is-warn', data.previewMessage));
    if (groups.length) {
      measureCard.append(Review.measurementTable(groups, evidence.querySelector('video')));
    } else if (Array.isArray(correction.changes?.measurements)) {
      const submitted = UI.el('ul', 'version-changes');
      correction.changes.measurements.forEach(item => {
        const line = UI.el('li');
        line.append(UI.el('b', null, `第 ${item.seq} 次申请示值`),
          UI.el('span', null, [item.rawDisplayValue, item.rawDisplayUnit].filter(Boolean).join(' ') || '未记录'));
        submitted.append(line);
      });
      measureCard.append(submitted);
    }
    if (fields.length) {
      const other = UI.el('section', 'correction-other');
      const list = UI.el('ul', 'version-changes');
      fields.forEach(({ key, before, after }) => {
        const display = value => Object.hasOwn(CONDITIONS, key)
          ? (CONDITION_LABELS[value] || '未填写') : (value || '未填写');
        const line = UI.el('li');
        line.append(UI.el('b', null, FIELD_LABELS[key]),
          UI.el('span', null, `${display(before)} → ${display(after)}`), UI.badge('更正', 'red'));
        list.append(line);
      });
      other.append(UI.el('h3', null, '其他修改'), list);
      measureCard.append(other);
    }
    workspace.append(measureCard, support);
    root.append(workspace);
  }

  async function decide(state, correction, approve) {
    const label = approve ? '批准' : '拒绝';
    const result = await UI.modal({
      title: `${label}更正 · ${correction.record_no}`,
      hint: `申请原因：${correction.reason}`,
      submitText: label,
      danger: !approve,
      fields: [{ name: 'note', label: '审批意见', type: 'textarea', rows: 2 }],
      onSubmit: async values => {
        await UI.api(`/api/corrections/${encodeURIComponent(correction.id)}/${approve ? 'approve' : 'reject'}`, {
          method: 'POST', body: { note: values.note },
        });
        UI.toast(`已${label}更正`, 'info');
        return true;
      },
    });
    if (result && state.list.isConnected) await load(state);
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['review.corrections'] = { mount };
})(window);
