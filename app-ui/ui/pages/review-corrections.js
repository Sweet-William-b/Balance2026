/* ==========================================================================
   复核中心 · 更正审批
   --------------------------------------------------------------------------
   检测人员对已确认记录提交的受控更正申请；复核人员批准或拒绝。
   批准后只改允许的非测量字段，并追加版本痕迹与审计。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = global.UI;
  const PAGE_SIZE = 20;

  const STATUS = { pending: '待审批', approved: '已批准', rejected: '已拒绝' };
  const FIELD_LABEL = {
    remark: '备注',
    cleanliness: '清洁',
    levelStatus: '水平',
    innerCalibResult: '内部校正',
    outerCalibResult: '外部校验',
    abnormalNote: '异常说明',
  };

  function mount(root) {
    UI.clear(root);
    const state = {
      offset: 0, total: 0, status: null, tableBox: null, countLabel: null,
    };

    root.append(UI.pageHead('更正审批'));

    const form = UI.el('form', 'filters');
    const status = UI.filterSelect('状态', 'status', [
      { value: 'pending', label: '待审批' },
      { value: 'approved', label: '已批准' },
      { value: 'rejected', label: '已拒绝' },
      { value: '', label: '全部' },
    ]);
    const actions = UI.el('div', 'filter-actions');
    actions.append(UI.button('查询', {
      variant: 'btn-primary',
      onClick: () => { state.offset = 0; load(state); },
    }));
    form.append(status.wrap, actions);
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      state.offset = 0;
      load(state);
    });
    state.status = status.input;

    const filterCard = UI.el('section', 'card filter-card');
    filterCard.append(form);
    root.append(filterCard);

    const card = UI.card('申请列表');
    state.countLabel = UI.el('span', 'mono subtle', '');
    card.querySelector('.card-head').append(state.countLabel);
    state.tableBox = UI.el('div');
    card.append(state.tableBox);
    root.append(card);

    load(state);
  }

  async function load(state) {
    UI.clear(state.tableBox);
    state.tableBox.append(UI.el('p', 'card-note', '正在查询……'));
    const params = new URLSearchParams({
      limit: String(PAGE_SIZE), offset: String(state.offset),
    });
    if (state.status.value) params.set('status', state.status.value);

    try {
      const data = await UI.api(`/api/corrections?${params.toString()}`);
      state.total = data.total || 0;
      state.countLabel.textContent = `共 ${state.total} 条`;
      render(state, data);
    } catch (err) {
      UI.clear(state.tableBox);
      state.tableBox.append(UI.el('p', 'notice is-error', `查询失败：${err.message}`));
    }
  }

  function changeText(changes) {
    const keys = Object.keys(changes || {}).filter(key => !key.startsWith('_'));
    if (!keys.length) return '—';
    return keys.map((key) => key === 'measurements'
      ? changes[key].map(m => `第${m.seq}次：${m.rawDisplayValue || '原示值'} ${m.rawDisplayUnit || ''}，${m.measuredAt || '原时间'}`).join('；')
      : `${FIELD_LABEL[key] || key}=${changes[key]}`).join('；');
  }

  function render(state, data) {
    UI.clear(state.tableBox);
    if (!data.items || !data.items.length) {
      state.tableBox.append(UI.empty('没有符合条件的更正申请。'));
      return;
    }

    const { wrap, tbody } = UI.table([
      { label: '记录编号', cls: 'mono' },
      { label: '校验人员' },
      { label: '申请时间' },
      { label: '原因' },
      { label: '申请修改' },
      { label: '状态' },
      { label: '操作' },
    ]);

    data.items.forEach((item) => {
      const tr = UI.el('tr');
      tr.append(UI.cell(item.record_no, 'mono strong'));
      tr.append(UI.cell(item.requester_name || item.requester_login || '—'));
      tr.append(UI.cell(UI.fmtDateTime(item.requested_at), 'subtle'));
      tr.append(UI.cell(item.reason, 'subtle'));
      tr.append(UI.cell(changeText(item.changes), 'subtle'));

      const status = UI.el('td');
      status.append(UI.badge(STATUS[item.status] || item.status,
        item.status === 'pending' ? 'amber'
          : item.status === 'approved' ? 'ok' : 'red'));
      tr.append(status);

      const action = UI.el('td');
      action.append(UI.button('查看记录', {
        small: true,
        onClick: () => global.Balance.openRecord(item.verification_id),
      }));
      if (item.status === 'pending') {
        action.append(UI.button('批准', {
          small: true,
          onClick: () => decide(item, true, () => load(state)),
        }));
        action.append(UI.button('拒绝', {
          small: true,
          onClick: () => decide(item, false, () => load(state)),
        }));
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

  async function decide(item, approve, after) {
    const label = approve ? '批准' : '拒绝';
    const result = await UI.modal({
      title: `${label}更正 · ${item.record_no}`,
      hint: `申请原因：${item.reason}\n拟修改：${changeText(item.changes)}`,
      submitText: label,
      danger: !approve,
      fields: [{
        name: 'note', label: '审批意见', value: '',
        hint: approve ? '可选；会写入版本痕迹与审计' : '拒绝时建议填写原因',
      }],
      onSubmit: async (values) => {
        await UI.api(`/api/corrections/${encodeURIComponent(item.id)}/${approve ? 'approve' : 'reject'}`, {
          method: 'POST',
          body: { note: values.note },
        });
        UI.toast(`已${label}更正`, 'info');
        return true;
      },
    });
    if (result) after();
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['review.corrections'] = { mount };
})(window);
