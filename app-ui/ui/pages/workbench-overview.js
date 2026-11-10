/* ==========================================================================
   校验工作台 · 工作台概览（operator）
   --------------------------------------------------------------------------
   检测人员登录后的默认页：本人各状态记录数量、最近记录、最近识别任务。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = global.UI;

  const STATUS_KIND = {
    draft: 'amber',
    pending_review: 'amber',
    rejected: 'red',
    confirmed: 'ok',
  };
  const RESULT_KIND = { pass: 'ok', fail: 'red', undetermined: 'amber' };
  const TASK_STAGE = {
    queued: '排队中', preprocessing: '预处理', recognizing: '识别示值',
    evaluating: '判定', saving: '保存记录', completed: '完成', failed: '失败',
  };
  const TASK_STATUS = {
    queued: '排队', processing: '处理中', completed: '已完成', failed: '失败',
  };

  function mount(root) {
    UI.clear(root);
    const state = { statsBox: null, recentBox: null, taskBox: null };

    root.append(UI.pageHead('工作台概览'));

    state.statsBox = UI.el('div', 'stat-cards');
    root.append(state.statsBox);

    const recentCard = UI.card('最近记录');
    state.recentBox = UI.el('div');
    recentCard.append(state.recentBox);
    root.append(recentCard);

    const taskCard = UI.card('最近识别任务');
    state.taskBox = UI.el('div');
    taskCard.append(state.taskBox);
    root.append(UI.disclosure('最近识别任务', Array.from(taskCard.children).slice(1)));

    load(state);
  }

  function statCard(label, value, warn) {
    const box = UI.el('div', `stat${warn ? ' is-warn' : ''}`);
    box.append(UI.el('div', 'stat-label', label));
    const row = UI.el('div', 'stat-value-row');
    row.append(UI.el('span', 'stat-value', String(value)));
    row.append(UI.el('span', 'stat-unit', '条'));
    box.append(row);
    return box;
  }

  async function load(state) {
    UI.clear(state.statsBox);
    state.statsBox.append(UI.el('p', 'card-note', '正在加载……'));
    UI.clear(state.recentBox);
    UI.clear(state.taskBox);

    try {
      const [draft, pending, rejected, confirmed] = await Promise.all([
        UI.api('/api/records?status=draft&limit=1'),
        UI.api('/api/records?status=pending_review&limit=1'),
        UI.api('/api/records?status=rejected&limit=1'),
        UI.api('/api/records?status=confirmed&limit=1'),
      ]);

      UI.clear(state.statsBox);
      state.statsBox.append(
        statCard('待提交草稿', draft.total || 0, false),
        statCard('待复核', pending.total || 0, false),
        statCard('已退回', rejected.total || 0, (rejected.total || 0) > 0),
        statCard('已确认', confirmed.total || 0, false),
      );

      await loadRecent(state);
    } catch (err) {
      UI.clear(state.statsBox);
      state.statsBox.append(UI.el('p', 'notice is-error', `加载失败：${err.message}`));
    }

    loadTasks(state);
  }

  async function loadRecent(state) {
    const data = await UI.api(
      '/api/records?status=draft,pending_review,rejected,confirmed&limit=6');
    UI.clear(state.recentBox);

    if (!data.rows || !data.rows.length) {
      state.recentBox.append(UI.empty('还没有记录。点「新建校验」开始第一次。'));
      return;
    }

    const { wrap, tbody } = UI.table([
      { label: '记录编号', cls: 'mono' },
      { label: '日期' },
      { label: '天平' },
      { label: '状态' },
      { label: '结论' },
      { label: '更新时间' },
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
      tbody.append(tr);
    });
    state.recentBox.append(wrap);
  }

  async function loadTasks(state) {
    try {
      const data = await UI.api('/api/v1/tasks?page=1&page_size=5');
      UI.clear(state.taskBox);
      const items = data.items || [];
      if (!items.length) {
        state.taskBox.append(UI.empty('还没有识别任务。'));
        return;
      }

      const { wrap, tbody } = UI.table([
        { label: '任务号', cls: 'mono' },
        { label: '状态' },
        { label: '阶段' },
        { label: '进度' },
        { label: '记录' },
        { label: '创建时间' },
      ]);

      items.forEach((task) => {
        const tr = UI.el('tr');
        tr.append(UI.cell(task.task_id.slice(0, 8), 'mono'));
        tr.append(UI.cell(TASK_STATUS[task.status] || task.status));
        tr.append(UI.cell(TASK_STAGE[task.stage] || task.stage || '—'));
        tr.append(UI.cell(task.progress_percent === null
          || task.progress_percent === undefined
          ? '—' : `${Number(task.progress_percent).toFixed(1)}%`));
        const recordCell = UI.el('td');
        if (task.record_id) {
          recordCell.append(UI.button('查看记录', {
            small: true,
            onClick: () => global.Balance.openRecord(task.record_id),
          }));
        } else if (task.status === 'failed') {
          recordCell.append(UI.el('span', 'is-bad',
            (task.error && task.error.message) || '失败'));
        } else {
          recordCell.append(document.createTextNode('—'));
        }
        tr.append(recordCell);
        tr.append(UI.cell(UI.fmtDateTime(task.created_at), 'subtle'));
        tbody.append(tr);
      });
      state.taskBox.append(wrap);
    } catch (err) {
      UI.clear(state.taskBox);
      state.taskBox.append(UI.el('p', 'notice is-error', `任务加载失败：${err.message}`));
    }
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['workbench.overview'] = { mount };
})(window);
