/* ==========================================================================
   系统配置 · 任务队列（管理员 / 复核人员）
   --------------------------------------------------------------------------
   手机上传与网页本地文件共用的识别任务。只读监控，不提供取消/重试：
   协议没有取消字段，重试需要重新上传并生成新任务。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = global.UI;
  const PAGE_SIZE = 20;
  let refreshTimer = null;

  const STATUS_LABEL = {
    queued: '排队', processing: '处理中', completed: '已完成', failed: '失败',
  };
  const STAGE_LABEL = {
    queued: '排队中', preprocessing: '预处理', recognizing: '识别示值',
    evaluating: '判定', saving: '保存记录', completed: '完成', failed: '失败',
  };
  const SOURCE_LABEL = { mobile: '手机', web: '网页' };

  function mount(root) {
    UI.clear(root);
    const state = {
      offset: 0,
      total: 0,
      status: null,
      tableBox: null,
      countLabel: null,
    };

    root.append(UI.pageHead(
      '任务队列',
      '',
      [UI.button('刷新', {
        onClick: () => load(state),
      })],
    ));

    root.append(buildFilters(state));

    const card = UI.card('任务列表');
    state.countLabel = UI.el('span', 'mono subtle', '');
    card.querySelector('.card-head').append(state.countLabel);
    state.tableBox = UI.el('div');
    card.append(state.tableBox);
    root.append(card);

    load(state);
    refreshTimer = setInterval(() => load(state, true), 5000);
  }

  function unmount() {
    if (refreshTimer) clearInterval(refreshTimer);
    refreshTimer = null;
  }

  function buildFilters(state) {
    const form = UI.el('form', 'filters');
    const status = UI.filterSelect('状态', 'status', [
      { value: '', label: '全部' },
      { value: 'queued', label: '排队' },
      { value: 'processing', label: '处理中' },
      { value: 'completed', label: '已完成' },
      { value: 'failed', label: '失败' },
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
          state.offset = 0;
          load(state);
        },
      }),
    );
    form.append(status.wrap, actions);
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      state.offset = 0;
      load(state);
    });
    state.status = status.input;

    const card = UI.el('section', 'card filter-card');
    card.append(form);
    return card;
  }

  async function load(state, quiet) {
    if (!quiet) {
      UI.clear(state.tableBox);
      state.tableBox.append(UI.el('p', 'card-note', '正在查询……'));
    }
    const params = new URLSearchParams({
      page: String(Math.floor(state.offset / PAGE_SIZE) + 1),
      page_size: String(PAGE_SIZE),
    });
    if (state.status.value) params.set('status', state.status.value);

    try {
      const data = await UI.api(`/api/tasks?${params.toString()}`);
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
    if (!data.items || !data.items.length) {
      state.tableBox.append(UI.empty('没有符合条件的任务。'));
      return;
    }

    const { wrap, tbody } = UI.table([
      { label: '任务号', cls: 'mono' },
      { label: '来源' },
      { label: '操作员' },
      { label: '天平' },
      { label: '状态' },
      { label: '阶段' },
      { label: '进度' },
      { label: '记录' },
      { label: '创建时间' },
      { label: '错误' },
    ]);

    data.items.forEach((task) => {
      const tr = UI.el('tr');
      tr.append(UI.cell(String(task.task_id).slice(0, 8), 'mono'));
      tr.append(UI.cell(SOURCE_LABEL[task.source] || task.source || '—'));
      tr.append(UI.cell(task.user_name || '—'));
      tr.append(UI.cell(task.balance_serial || '—'));

      const status = UI.el('td');
      status.append(UI.badge(STATUS_LABEL[task.status] || task.status,
        task.status === 'failed' ? 'red'
          : task.status === 'completed' ? 'ok' : 'amber'));
      tr.append(status);

      tr.append(UI.cell(STAGE_LABEL[task.stage] || task.stage || '—'));
      tr.append(UI.cell(task.progress_percent === null
        || task.progress_percent === undefined
        ? '—' : `${Number(task.progress_percent).toFixed(1)}%`));

      const record = UI.el('td');
      if (task.record_id) {
        record.append(UI.button('查看记录', {
          small: true,
          onClick: () => global.Balance.openRecord(task.record_id),
        }));
      } else {
        record.append(document.createTextNode('—'));
      }
      tr.append(record);
      tr.append(UI.cell(UI.fmtDateTime(task.created_at), 'subtle'));
      tr.append(UI.cell(task.error ? task.error.message : '—', 'subtle'));
      tbody.append(tr);
    });

    state.tableBox.append(wrap);
    state.tableBox.append(UI.pager(state.total, PAGE_SIZE, state.offset, (next) => {
      state.offset = next;
      load(state);
    }));
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['config.tasks'] = { mount, unmount };
})(window);
