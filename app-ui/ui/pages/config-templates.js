/* ==========================================================================
   系统配置 · 记录模板
   --------------------------------------------------------------------------
   结构化字段编辑：字段分组、显示/隐藏、显示名称、顺序，保存即发布新版本。
   模板按天平可覆盖；记录生成时冻结版本。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = window.UI;
  const SECTION_LABELS = {
    base: '基本信息',
    conditions: '使用前条件',
    data: '测量数据',
    conclusion: '结论与意见',
  };

  function mount(root) {
    UI.clear(root);
    const state = {
      templates: [],
      editing: null,
      fields: [],
      title: '',
      name: '',
      listBox: null,
      editorBox: null,
    };
    root.append(UI.pageHead('记录模板', '复核确认人员可设计字段、名称和顺序。', [
      UI.button('新增模板', {
        variant: 'btn-primary',
        onClick: () => beginCreate(state),
      }),
    ]));
    state.listBox = UI.el('div');
    state.editorBox = UI.el('div');
    const listCard = UI.card('模板列表');
    listCard.append(state.listBox);
    root.append(listCard, state.editorBox);
    load(state);
  }

  async function load(state) {
    UI.clear(state.listBox);
    state.listBox.append(UI.el('p', 'card-note', '正在加载……'));
    try {
      const data = await UI.api('/api/templates');
      state.templates = data.templates || [];
      renderList(state);
    } catch (err) {
      UI.clear(state.listBox);
      state.listBox.append(UI.el('p', 'notice is-error', `加载失败：${err.message}`));
    }
  }

  function renderList(state) {
    UI.clear(state.listBox);
    const { wrap, tbody } = UI.table([
      { label: '模板名称' }, { label: '标题' }, { label: '版本', cls: 'num' },
      { label: '状态' }, { label: '更新时间' }, { label: '操作' },
    ]);
    state.templates.forEach((template) => {
      const tr = UI.el('tr');
      tr.append(UI.cell(template.name));
      tr.append(UI.cell(template.title));
      tr.append(UI.cell(String(template.currentVersion), 'num'));
      tr.append(UI.cell(template.code === 'default' ? '默认' :
        (template.status === 'active' ? '启用' : '停用')));
      tr.append(UI.cell(template.updatedAt ? UI.fmtDateTime(template.updatedAt) : '—'));
      const actions = UI.el('td');
      const box = UI.el('div', 'table-actions');
      box.append(
        UI.button('编辑', { small: true, onClick: () => beginEdit(state, template) }),
        UI.button('预览', { small: true, onClick: () => preview(template) }),
        UI.button(template.status === 'active' ? '停用' : '启用', {
          small: true,
          disabled: template.code === 'default' && template.status === 'active',
          onClick: () => toggle(state, template),
        }),
      );
      actions.append(box);
      tr.append(actions);
      tbody.append(tr);
    });
    state.listBox.append(wrap);
  }

  function beginCreate(state) {
    const source = state.templates.find((item) => item.code === 'default')
      || state.templates[0];
    if (!source) {
      UI.toast('还没有默认模板，请先刷新。', 'error');
      return;
    }
    state.editing = null;
    state.name = '复制模板';
    state.title = source.title || '电子天平日常校验记录表';
    state.fields = (source.fields || []).map((item) => ({ ...item }));
    renderEditor(state, '新增记录模板');
  }

  function beginEdit(state, template) {
    state.editing = template;
    state.name = template.name;
    state.title = template.title || '电子天平日常校验记录表';
    state.fields = (template.fields || []).map((item) => ({ ...item }));
    renderEditor(state, `编辑：${template.name}`);
  }

  function renderEditor(state, heading) {
    UI.clear(state.editorBox);
    const card = UI.card(heading);
    const form = UI.el('div', 'template-editor');

    const nameRow = UI.el('label', 'filter');
    nameRow.append(UI.el('span', null, '模板名称'));
    const nameInput = UI.el('input');
    nameInput.value = state.name;
    nameInput.addEventListener('input', () => { state.name = nameInput.value; });
    nameRow.append(nameInput);

    const titleRow = UI.el('label', 'filter');
    titleRow.append(UI.el('span', null, '打印标题'));
    const titleInput = UI.el('input');
    titleInput.value = state.title;
    titleInput.addEventListener('input', () => { state.title = titleInput.value; });
    titleRow.append(titleInput);

    form.append(nameRow, titleRow);

    Object.entries(SECTION_LABELS).forEach(([section, label]) => {
      const fields = state.fields.filter((item) => item.section === section);
      if (!fields.length) return;
      form.append(UI.el('h4', 'panel-title', label));
      fields.forEach((field) => form.append(fieldRow(state, field)));
    });

    const actions = UI.el('div', 'actions');
    actions.append(
      UI.button('保存并发布', {
        variant: 'btn-primary',
        onClick: () => save(state),
      }),
      UI.button('取消', { onClick: () => UI.clear(state.editorBox) }),
    );
    form.append(actions);
    card.append(form);
    state.editorBox.append(card);
  }

  function fieldRow(state, field) {
    const row = UI.el('div', 'template-field');
    const toggle = UI.el('label', 'chip-check');
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.checked = field.visible !== false;
    box.addEventListener('change', () => { field.visible = box.checked; });
    toggle.append(box, UI.el('span', null, '显示'));

    const label = UI.el('input');
    label.value = field.label;
    label.addEventListener('input', () => { field.label = label.value; });

    const key = UI.el('span', 'mono subtle', field.key);
    const up = UI.button('↑', {
      small: true,
      disabled: state.fields.indexOf(field) === 0,
      onClick: () => move(state, field, -1),
    });
    const down = UI.button('↓', {
      small: true,
      disabled: state.fields.indexOf(field) === state.fields.length - 1,
      onClick: () => move(state, field, 1),
    });
    row.append(toggle, label, key, up, down);
    return row;
  }

  function move(state, field, direction) {
    const index = state.fields.indexOf(field);
    const target = index + direction;
    if (target < 0 || target >= state.fields.length) return;
    [state.fields[index], state.fields[target]] =
      [state.fields[target], state.fields[index]];
    const heading = state.editing ? `编辑：${state.editing.name}` : '新增记录模板';
    renderEditor(state, heading);
  }

  async function save(state) {
    if (!state.name.trim()) {
      UI.toast('模板名称不能为空', 'error');
      return;
    }
    if (!state.fields.some((item) => item.visible !== false)) {
      UI.toast('至少显示一个字段', 'error');
      return;
    }
    const schema = { title: state.title, fields: state.fields };
    try {
      if (state.editing) {
        await UI.api(`/api/templates/${encodeURIComponent(state.editing.id)}`, {
          method: 'PATCH', body: { name: state.name, schema },
        });
      } else {
        await UI.api('/api/templates', {
          method: 'POST', body: { name: state.name, schema },
        });
      }
      UI.toast('模板已保存并发布', 'info');
      UI.clear(state.editorBox);
      await load(state);
    } catch (err) {
      UI.toast(`保存失败：${err.message}`, 'error');
    }
  }

  async function toggle(state, template) {
    const active = template.status !== 'active';
    try {
      await UI.api(`/api/templates/${encodeURIComponent(template.id)}/status`, {
        method: 'POST', body: { active },
      });
      await load(state);
    } catch (err) {
      UI.toast(`操作失败：${err.message}`, 'error');
    }
  }

  function preview(template) {
    const lines = (template.fields || [])
      .filter((item) => item.visible !== false)
      .map((item) => `${SECTION_LABELS[item.section] || item.section} · ${item.label}`);
    UI.modal({
      title: `预览：${template.name}`,
      hint: template.title,
      fields: [],
      submitText: '关闭',
      onSubmit: async () => null,
      content: UI.el('pre', 'template-preview', lines.join('\n')),
    }).catch(() => {});
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['config.templates'] = { mount };
})(window);
