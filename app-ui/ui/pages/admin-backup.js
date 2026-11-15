/* ==========================================================================
   系统配置 · 备份与恢复（系统管理员）
   --------------------------------------------------------------------------
   NFR-REL-02：数据库、配置、视频索引、PDF 和审计日志按受控策略备份，
   并定期验证恢复有效性。
   ★ 页面只做「备份 + 核对备份文件」；恢复是停机窗口内的受控操作，
     不在浏览器里提供一键覆盖。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = global.UI;

  function mount(root) {
    UI.clear(root);
    const state = {
      data: null, dbBox: null, filesBox: null, backupBtn: null,
      fileBox: null, includeFiles: null,
    };

    state.backupBtn = UI.button('立即备份', {
      variant: 'btn-primary',
      onClick: () => createBackup(state),
    });

    root.append(UI.pageHead(
      '备份与恢复',
      '',
      [state.backupBtn],
    ));

    const dbCard = UI.card('数据库');
    state.dbBox = UI.el('div');
    dbCard.append(state.dbBox);

    const fileCard = UI.card('视频与附件');
    state.fileBox = UI.el('div');
    fileCard.append(state.fileBox);

    const fileToggle = UI.el('label', 'chip-check');
    state.includeFiles = document.createElement('input');
    state.includeFiles.type = 'checkbox';
    state.includeFiles.checked = false;
    fileToggle.append(state.includeFiles, UI.el('span', null, '同时归档视频/附件'));
    fileCard.append(fileToggle);

    const filesCard = UI.card('备份文件');
    state.filesBox = UI.el('div');
    filesCard.append(state.filesBox);

    const policyCard = UI.card('恢复步骤（受控操作）');
    policyCard.append(UI.el('p', 'notice is-warn',
      '恢复会整体覆盖当前数据库。程序不提供「一键恢复」—— 必须停服务、手工替换文件，'
      + '并在恢复后核对记录与审计日志。'));
    policyCard.append(steps());

    root.append(fileCard, filesCard,
      UI.disclosure('数据库与存储位置', Array.from(dbCard.children).slice(1)),
      UI.disclosure('恢复步骤（受控操作）', Array.from(policyCard.children).slice(1)));
    load(state);
  }

  async function load(state) {
    UI.clear(state.dbBox);
    state.dbBox.append(UI.el('p', 'card-note', '正在读取……'));
    UI.clear(state.filesBox);

    try {
      state.data = await UI.api('/api/backups');
      renderDb(state);
      renderFiles(state);
      renderFileSummary(state);
    } catch (err) {
      UI.clear(state.dbBox);
      state.dbBox.append(UI.el('p', 'notice is-error', `读取失败：${err.message}`));
    }
  }

  function renderDb(state) {
    const { db, dir } = state.data;
    UI.clear(state.dbBox);
    state.dbBox.append(UI.kvGrid([
      ['数据库文件', db.path],
      ['结构版本', `v${db.version}（${db.backend}）`],
      ['文件大小', db.exists ? UI.fmtBytes(db.sizeBytes) : '尚未创建'],
      ['备份目录', dir],
    ]));
  }

  function renderFiles(state) {
    UI.clear(state.filesBox);

    const items = state.data.items || [];
    if (!items.length) {
      state.filesBox.append(UI.empty(
        '还没有备份文件。点右上角「立即备份」会生成第一份。'));
      return;
    }

    const { wrap, tbody } = UI.table([
      { label: '备份文件', cls: 'mono' },
      { label: '备份时间' },
      { label: '大小', cls: 'num' },
      { label: '用途' },
    ]);

    items.forEach((item) => {
      const tr = UI.el('tr');
      tr.append(UI.cell(item.name, 'mono'));
      tr.append(UI.cell(UI.fmtDateTime(item.modifiedAt)));
      tr.append(UI.cell(UI.fmtBytes(item.sizeBytes), 'num'));
      tr.append(UI.cell(
        item.name.includes('before-migrate') ? '升级前自动备份' : '手工备份',
        'subtle'));
      tbody.append(tr);
    });

    state.filesBox.append(wrap);
    state.filesBox.append(UI.el('p', 'card-note',
      `共 ${items.length} 份。备份文件本身就是完整数据库，可以直接复制到受控介质归档。`));
  }

  async function createBackup(state) {
    state.backupBtn.disabled = true;
    state.backupBtn.textContent = '备份中……';
    try {
      const includeFiles = Boolean(state.includeFiles && state.includeFiles.checked);
      const data = await UI.api('/api/backups', {
        method: 'POST', body: { includeFiles },
      });
      const extra = includeFiles && data.files
        ? `；附件归档 ${data.files.copied} 个，缺失 ${data.files.missing} 个`
        : '';
      UI.toast(`已备份：${data.item.name}${extra}`, 'info');
      await load(state);
    } catch (err) {
      UI.toast(err.message, 'error');
    } finally {
      state.backupBtn.disabled = false;
      state.backupBtn.textContent = '立即备份';
    }
  }

  function renderFileSummary(state) {
    UI.clear(state.fileBox);
    const files = state.data.files || {};
    state.fileBox.append(UI.kvGrid([
      ['文件索引', `${files.count || 0} 个`],
      ['实际存在', `${files.present || 0} 个`],
      ['缺失', `${files.missing || 0} 个`],
      ['总大小', UI.fmtBytes(files.totalBytes || 0)],
    ]));
    if (files.missing) {
      state.fileBox.append(UI.el('p', 'notice is-warn',
        `有 ${files.missing} 个文件索引指向的文件不存在；备份时会记入 files.json 的 missing，不阻塞数据库备份。`));
    }
    state.fileBox.append(UI.el('p', 'card-note',
      '恢复时先恢复数据库，再按 files.json 核对视频/附件是否齐全。'));
  }

  function steps() {
    const list = UI.el('ol', 'steps-text');
    [
      '停止服务（在服务窗口按 Ctrl+C），确认没有识别任务在运行。',
      '使用在线数据库备份并勾选附件；仅已在记录详情归档的 PDF 会进入备份。恢复到全新目录可使用 tools/restore_backup.py，并核对 files.json 与 SHA256。',
      '需要恢复时，把选定的备份文件复制为 data/balance.db，并删除同目录下的 balance.db-wal 与 balance.db-shm。',
      '重新启动服务，系统会自动建库、升级并套用加固触发器。',
      '登录后抽查一条记录的测量明细与审计日志，确认恢复结果可追溯。',
    ].forEach((text) => list.append(UI.el('li', null, text)));
    return list;
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['config.backup'] = { mount };
})(window);
