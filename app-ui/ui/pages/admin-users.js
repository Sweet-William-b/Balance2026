/* ==========================================================================
   系统配置 · 人员与权限（系统管理员）
   --------------------------------------------------------------------------
   FR-PER-01：新增、修改、停用人员并分配角色。
   ★ 账户只停用不删除；停用后历史记录中的人员信息仍可追溯。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = global.UI;

  function mount(root) {
    UI.clear(root);
    const state = { data: null, listBox: null, matrixBox: null };

    root.append(UI.pageHead(
      '人员权限',
      '',
      [UI.button('新增人员', { variant: 'btn-primary', onClick: () => openCreate(state) })],
    ));

    const listCard = UI.card('人员列表');
    state.listBox = UI.el('div');
    listCard.append(state.listBox);

    const matrixCard = UI.card('角色与菜单权限');
    state.matrixBox = UI.el('div');
    matrixCard.append(state.matrixBox);

    root.append(listCard, UI.disclosure('角色与菜单权限', Array.from(matrixCard.children).slice(1)));
    load(state);
  }

  async function load(state) {
    try {
      state.data = await UI.api('/api/users');
      renderList(state);
      renderMatrix(state);
    } catch (err) {
      UI.clear(state.listBox);
      state.listBox.append(UI.el('p', 'notice is-error', `加载失败：${err.message}`));
    }
  }

  function roleOptions(state) {
    return {
      labelOf(role) {
        const found = state.data.roles.find((item) => item.value === role);
        return found ? found.label : role;
      },
    };
  }

  function renderList(state) {
    const { users, me } = state.data;
    const { labelOf } = roleOptions(state);
    UI.clear(state.listBox);

    const { wrap, tbody } = UI.table([
      { label: '姓名' }, { label: '人员编号' }, { label: '账号' }, { label: '角色' },
      { label: '状态' }, { label: '最近登录' }, { label: '操作' },
    ]);

    const self = users.find((user) => user.id === me.id) || null;

    users.forEach((user) => {
      const isSelf = user.id === me.id;
      const isActive = user.status === 'active';
      const tr = UI.el('tr');

      const nameCell = UI.el('td');
      nameCell.append(document.createTextNode(user.display_name || user.login_name));
      if (isSelf) nameCell.append(UI.el('span', 'self-tag', '本人'));
      tr.append(nameCell);

      tr.append(UI.cell(user.employee_no || '—', 'mono'));
      tr.append(UI.cell(user.login_name, 'mono'));
      tr.append(UI.cell(labelOf(user.role)));
      tr.append(statusCell(user.status));

      const login = UI.el('td', 'mono');
      login.textContent = user.last_login_at ? UI.fmtDateTime(user.last_login_at) : '从未登录';
      tr.append(login);

      const actions = UI.el('td');
      const box = UI.el('div', 'table-actions');
      box.append(UI.button('编辑', { small: true, onClick: () => openEdit(state, user) }));
      box.append(UI.button(isActive ? '停用' : '启用', {
        small: true,
        variant: isActive ? 'btn-danger' : 'btn-ghost',
        disabled: isActive && isSelf,
        title: isActive && isSelf ? '不能停用自己的账户' : '',
        onClick: () => toggleActive(state, user),
      }));
      box.append(UI.button('重置口令', { small: true, onClick: () => openReset(state, user) }));
      actions.append(box);
      tr.append(actions);

      tbody.append(tr);
    });

    if (users.length) {
      state.listBox.append(wrap);
    } else {
      state.listBox.append(UI.empty('库里还没有账户。'));
    }

    // 最后一个管理员必须保留 —— 提前把风险说明白
    if (self) {
      const admins = users.filter((u) => u.role === 'admin' && u.status === 'active');
      if (admins.length <= 1 && self.role === 'admin') {
        state.listBox.append(UI.el('p', 'notice is-info',
          '当前只有一个在用的系统管理员。系统会阻止把它停用或降级 —— 需要先新增另一位管理员。'));
      }
    }
  }

  function statusCell(status) {
    const td = UI.el('td');
    const active = status === 'active';
    td.append(UI.badge(active ? '启用' : '停用', active ? 'ok' : null));
    return td;
  }

  function renderMatrix(state) {
    UI.clear(state.matrixBox);
    const { wrap, tbody } = UI.table([
      { label: '角色' }, { label: '默认入口' }, { label: '记录与查询' }, { label: '关键操作' },
    ]);

    state.data.matrix.forEach((row) => {
      const tr = UI.el('tr');
      tr.append(UI.cell(row.label, 'strong'));
      tr.append(UI.cell(row.landing));
      tr.append(UI.cell(row.records));
      tr.append(UI.cell(row.actions));
      tbody.append(tr);
    });

    state.matrixBox.append(wrap);
  }

  /* ------------------------------------------------------------------ */
  /* 新增 / 编辑 / 停用 / 重置口令                                        */
  /* ------------------------------------------------------------------ */

  async function openCreate(state) {
    const { roles } = roleOptions(state);
    try {
      await UI.modal({
        title: '新增人员',
        hint: '账号创建后不可修改；口令由管理员设定，交付后请提醒本人尽快修改。',
        submitText: '创建',
        fields: [
          { name: 'displayName', label: '姓名', required: true, placeholder: '例：李一' },
          { name: 'loginName', label: '账号', required: true, placeholder: '例：operator2' },
          {
            name: 'employeeNo', label: '人员编号',
            placeholder: '校验人员必填，例：JY001',
            hint: '格式：2 位大写字母 + 3~8 位数字；用于视频人员比对',
          },
          {
            name: 'role', label: '角色', type: 'select', required: true,
            options: roles.map((item) => ({ value: item.value, label: item.label })),
            value: 'operator',
          },
          {
            name: 'password', label: '初始口令', type: 'password', required: true,
            autocomplete: 'new-password', hint: state.data.passwordRule,
          },
          {
            name: 'password2', label: '确认口令', type: 'password', required: true,
            autocomplete: 'new-password',
          },
        ],
        onSubmit: async (values) => {
          if (values.password !== values.password2) throw new Error('两次输入的口令不一致。');
          await UI.api('/api/users', {
            method: 'POST',
            body: {
              displayName: values.displayName,
              loginName: values.loginName,
              employeeNo: values.employeeNo,
              role: values.role,
              password: values.password,
            },
          });
          UI.toast(`已创建账户 ${values.loginName}`, 'info');
          await load(state);
        },
      });
    } catch (err) {
      UI.toast(err.message, 'error');
    }
  }

  async function openEdit(state, user) {
    const isSelf = user.id === state.data.me.id;
    const fields = [
      { name: 'displayName', label: '姓名', required: true, value: user.display_name },
      {
        name: 'employeeNo', label: '人员编号',
        value: user.employee_no || '',
        hint: '校验人员必填；格式：2 位大写字母 + 3~8 位数字',
      },
    ];
    if (!isSelf) {
      fields.push({
        name: 'role', label: '角色', type: 'select',
        options: state.data.roles.map((item) => ({ value: item.value, label: item.label })),
        value: user.role,
      });
    }

    try {
      await UI.modal({
        title: `编辑账户 ${user.login_name}`,
        hint: isSelf ? '不能修改自己的角色，请让另一位管理员操作。' : '角色变更会立即影响该账户的可用页面。',
        fields,
        onSubmit: async (values) => {
          await UI.api(`/api/users/${encodeURIComponent(user.id)}`, {
            method: 'PATCH',
            body: {
              displayName: values.displayName,
              employeeNo: values.employeeNo,
              role: isSelf ? undefined : values.role,
            },
          });
          UI.toast('账户资料已更新', 'info');
          await load(state);
        },
      });
    } catch (err) {
      UI.toast(err.message, 'error');
    }
  }

  async function toggleActive(state, user) {
    const active = user.status !== 'active';
    const name = user.display_name || user.login_name;
    const ok = await UI.confirmAction(
      active
        ? `确定启用「${name}」吗？启用后该账户可以立即登录。`
        : `确定停用「${name}」吗？\n停用后该账户立即失效（含已登录的会话），历史记录仍保留其身份信息。`,
      { submitText: active ? '启用' : '停用', danger: !active },
    );
    if (!ok) return;

    try {
      await UI.api(`/api/users/${encodeURIComponent(user.id)}/status`, {
        method: 'POST',
        body: { active },
      });
      UI.toast(active ? '账户已启用' : '账户已停用', 'info');
      await load(state);
    } catch (err) {
      UI.toast(err.message, 'error');
    }
  }

  async function openReset(state, user) {
    try {
      const result = await UI.modal({
        title: `重置口令：${user.display_name || user.login_name}`,
        hint: '重置后该账户的全部会话立即失效，需要用新口令重新登录。',
        submitText: '重置',
        fields: [
          {
            name: 'password', label: '新口令', type: 'password', required: true,
            autocomplete: 'new-password', hint: state.data.passwordRule,
          },
          {
            name: 'password2', label: '确认新口令', type: 'password', required: true,
            autocomplete: 'new-password',
          },
        ],
        onSubmit: async (values) => {
          if (values.password !== values.password2) throw new Error('两次输入的口令不一致。');
          return UI.api(`/api/users/${encodeURIComponent(user.id)}/password`, {
            method: 'POST',
            body: { password: values.password },
          });
        },
      });

      if (!result) return;
      if (result.self) {
        UI.toast('自己的口令已重置，请重新登录', 'warn');
        location.replace('/login.html?reason=expired');
        return;
      }
      UI.toast('口令已重置，该账户需要重新登录', 'info');
      await load(state);
    } catch (err) {
      UI.toast(err.message, 'error');
    }
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['config.users'] = { mount };
})(window);
