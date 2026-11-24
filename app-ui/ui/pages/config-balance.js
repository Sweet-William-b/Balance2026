/* ==========================================================================
   系统配置 · 天平清单（复核确认人员）
   --------------------------------------------------------------------------
   FR-CFG-01 / BR-06：维护天平、量程与砝码套装。
   ★ 停用不删除；历史记录靠 config_snapshot 冻结，改配置不会改写历史判定。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = window.UI;

  function mount(root) {
    UI.clear(root);
    const state = {
      balances: [],
      weightSets: [],
      templates: [],
      rangeTypes: [],
      balanceBox: null,
      setBox: null,
    };

    root.append(UI.pageHead(
      '天平清单',
      '',
      [UI.button('新增天平', {
        variant: 'btn-primary',
        onClick: () => openBalance(state, null),
      })],
    ));

    const balanceCard = UI.card('天平清单');
    state.balanceBox = UI.el('div');
    balanceCard.append(state.balanceBox);

    const setCard = UI.card('砝码套装');
    setCard.querySelector('.card-head').append(UI.button('新增套装', {
      onClick: () => openWeightSet(state, null),
    }));
    state.setBox = UI.el('div');
    setCard.append(state.setBox);

    root.append(balanceCard, setCard);
    load(state);
  }

  async function load(state) {
    UI.clear(state.balanceBox);
    UI.clear(state.setBox);
    state.balanceBox.append(UI.el('p', 'card-note', '正在加载……'));

    try {
      const [balances, sets, templates] = await Promise.all([
        UI.api('/api/balances'),
        UI.api('/api/weight-sets'),
        UI.api('/api/templates'),
      ]);
      state.balances = balances.balances || [];
      state.rangeTypes = balances.rangeTypes || [];
      state.weightSets = sets.weightSets || [];
      state.templates = templates.templates || [];
      renderBalances(state);
      renderWeightSets(state);
    } catch (err) {
      console.error(err);
      UI.clear(state.balanceBox);
      state.balanceBox.append(UI.el('p', 'notice is-error', `加载失败：${err.message}`));
    }
  }

  /* ------------------------------------------------------------------ */
  /* 天平                                                                */
  /* ------------------------------------------------------------------ */

  function renderBalances(state) {
    UI.clear(state.balanceBox);

    if (!state.balances.length) {
      state.balanceBox.append(UI.empty(
        '还没有天平。点右上角「新增天平」，或先写入演示数据。'));
      return;
    }

    const { wrap, tbody } = UI.table([
      { label: '天平编号', cls: 'mono' },
      { label: '天平唯一号', cls: 'mono' },
      { label: '科室' },
      { label: '内部校正' },
      { label: '砝码套装' },
      { label: '量程' },
      { label: '固定使用' },
      { label: '状态' },
      { label: '操作' },
    ]);

    const methodLabels = { auto: '自动', manual: '手动', na: 'NA' };

    state.balances.forEach((balance) => {
      const tr = UI.el('tr');
      tr.append(UI.cell(balance.serialNo, 'mono strong'));
      tr.append(UI.cell(balance.deviceSerial || '未录入', 'mono'));
      tr.append(UI.cell(balance.department || '—'));
      tr.append(UI.cell(methodLabels[balance.internalCalibrationMethod] || '—'));
      tr.append(UI.cell(balance.defaultWeightSetNo || '—'));

      const ranges = UI.el('td');
      ranges.className = 'range-cell';
      if (!balance.ranges.length) {
        ranges.append(UI.el('span', 'is-bad', '未配置量程'));
      } else {
        [...balance.ranges]
          .sort((a, b) => Number(b.maxValueG) - Number(a.maxValueG))
          .forEach((range) => {
            ranges.append(UI.el('div', 'range-line',
              `${num(range.maxValueG)} g · d ${num(range.divisionMg)} mg`
              + ` · ±${num(range.tolerancePct)}%`));
          });
      }
      tr.append(ranges);

      tr.append(UI.cell(
        (balance.usedNominals || []).length
          ? balance.usedNominals.map((value) => `${num(value, 3)} g`).join(' / ')
          : '未设置',
        'subtle'));

      const status = UI.el('td');
      status.append(UI.badge(
        balance.status === 'active' ? '启用' : '停用',
        balance.status === 'active' ? 'ok' : null));
      tr.append(status);

      const actions = UI.el('td');
      const box = UI.el('div', 'table-actions');
      box.append(
        UI.button('编辑', { small: true, onClick: () => openBalance(state, balance) }),
        UI.button(balance.status === 'active' ? '停用' : '启用', {
          small: true,
          variant: balance.status === 'active' ? 'btn-danger' : 'btn-ghost',
          onClick: () => toggleBalance(state, balance),
        }),
      );
      actions.append(box);
      tr.append(actions);

      tbody.append(tr);
    });

    state.balanceBox.append(wrap);
  }

  function num(value, digits) {
    if (value == null || value === '') return '—';
    const number = Number(value);
    if (!Number.isFinite(number)) return '—';
    return digits === undefined ? String(number) : String(Number(number.toFixed(digits)));
  }

  function parsePositive(text, label, fallback) {
    const raw = String(text === undefined || text === null ? '' : text).trim();
    if (!raw) {
      if (fallback !== undefined) return fallback;
      throw new Error(`${label}不能为空`);
    }
    const number = Number(raw);
    if (!isFinite(number) || number <= 0) {
      throw new Error(`${label}必须是大于 0 的数字`);
    }
    return number;
  }

  function buildRanges(values, rangeType) {
    const hasSecond = ['r2Max', 'r2Div', 'r2Tol']
      .some((name) => String(values[name] || '').trim() !== '');

    const first = {
      maxValueG: parsePositive(values.r1Max, '量程 1 的 Max'),
      divisionMg: parsePositive(values.r1Div, '量程 1 的分度值 d'),
      tolerancePct: parsePositive(values.r1Tol, '量程 1 的容差', 0.05),
      weightSetId: values.r1WeightSetId || '',
      usedNominals: parseUsedNominals(values.r1UsedText),
    };

    if (rangeType === 'dual') {
      if (!hasSecond) throw new Error('双量程天平必须填写第二组量程');
      return [first, {
        maxValueG: parsePositive(values.r2Max, '量程 2 的 Max'),
        divisionMg: parsePositive(values.r2Div, '量程 2 的分度值 d'),
        tolerancePct: parsePositive(values.r2Tol, '量程 2 的容差', 0.05),
        weightSetId: values.r2WeightSetId || '',
        usedNominals: parseUsedNominals(values.r2UsedText),
      }];
    }

    if (hasSecond) throw new Error('单量程天平只需填写第一组量程');
    return [first];
  }

  function parseUsedNominals(text) {
    const raw = String(text || '').trim();
    if (!raw) return [];
    return raw.split(/[\s,，、]+/).filter(Boolean).map((part) => {
      const value = Number(String(part).replace(/g$/i, ''));
      if (!Number.isFinite(value) || value <= 0) {
        throw new Error(`固定使用的砝码标称值不合法：${part}`);
      }
      return value;
    });
  }

  function weightSetOptions(state) {
    return [
      { value: '', label: '未绑定' },
      ...state.weightSets.map((item) => ({
        value: item.id,
        label: `${item.setNo}（${item.items.map((it) => num(it.nominalG, 3)).join(' / ')} g）`,
      })),
    ];
  }

  function templateOptions(state) {
    return [
      { value: '', label: '使用全局默认模板' },
      ...state.templates.filter((item) => item.status === 'active')
        .map((item) => ({ value: item.id, label: item.name })),
    ];
  }

  async function openBalance(state, balance) {
    const editing = Boolean(balance);
    const ranges = editing
      ? [...balance.ranges].sort(
        (a, b) => Number(b.maxValueG) - Number(a.maxValueG))
      : [];

    const fields = [
      {
        name: 'serialNo', label: '天平编号', required: true,
        value: editing ? balance.serialNo : '',
        readonly: editing,
        hint: editing ? '天平编号创建后不可修改' : '例：F001',
      },
      {
        name: 'deviceSerial', label: '天平唯一号',
        value: editing ? (balance.deviceSerial || '') : '',
        hint: '设备自带序列号，例：DZTP170911C；可后补',
      },
      {
        name: 'stabilityMarker', label: '设备稳定标志', type: 'select',
        value: balance?.stabilityMarker || 'unspecified',
        options: [
          { value: 'unspecified', label: '未指定' },
          { value: 'unit_visible', label: '稳定后显示单位' },
          { value: 'degree_disappears', label: '稳定后 ° 消失' },
        ],
      },
      {
        name: 'internalCalibrationMethod', label: '内部校正方式',
        type: 'select', value: editing
          ? (balance.internalCalibrationMethod || 'manual') : 'manual',
        options: [
          { value: 'auto', label: '自动触发' },
          { value: 'manual', label: '手动触发' },
          { value: 'na', label: 'NA' },
        ],
      },
      { name: 'model', label: '型号', value: editing ? (balance.model || '') : '' },
      {
        name: 'department', label: '科室',
        value: editing ? (balance.department || '') : '',
      },
      {
        name: 'defaultWeightSetId', label: '砝码唯一号（整盒套装）',
        type: 'select',
        value: editing ? (balance.defaultWeightSetId || '') : '',
        options: weightSetOptions(state),
        hint: '套装可多台天平共用；这里绑定的是整盒，不是三个',
      },
      {
        name: 'usedNominalsText', label: '固定使用的三个 (g)',
        value: editing ? (balance.usedNominals || []).join(', ') : '',
        hint: '从整盒里选三个，例：200, 50, 10；可稍后补',
      },
      {
        name: 'templateId', label: '记录模板', type: 'select',
        value: editing ? (balance.templateId || '') : '',
        options: templateOptions(state),
        hint: '留空使用全局默认模板；记录生成时冻结模板版本',
      },
      {
        name: 'rangeType', label: '量程类型', type: 'select', required: true,
        options: [
          { value: 'single', label: '单量程' },
          { value: 'dual', label: '双量程' },
        ],
        value: editing ? balance.rangeType : 'single',
      },
      {
        name: 'ruleVersion', label: '规则版本',
        value: editing ? (balance.ruleVersion || '') : '',
        hint: '例：F001 · V1.3',
      },
      { name: 'note', label: '备注', value: editing ? (balance.note || '') : '' },
      {
        name: 'r1Max', label: '量程 1 · Max (g)', required: true, type: 'number',
        step: 'any',
        value: ranges[0] ? ranges[0].maxValueG : '',
      },
      {
        name: 'r1Div', label: '量程 1 · d (mg)', required: true, type: 'number',
        step: 'any',
        value: ranges[0] ? ranges[0].divisionMg : '',
      },
      {
        name: 'r1Tol', label: '量程 1 · 容差 (%)', type: 'number',
        step: 'any',
        value: ranges[0] ? ranges[0].tolerancePct : 0.05,
      },
      {
        name: 'r1WeightSetId', label: '量程 1 · 砝码套装', type: 'select',
        value: ranges[0] ? (ranges[0].weightSetId || '') : '',
        options: weightSetOptions(state),
        hint: '可不同于整盒默认套装；留空继承默认',
      },
      {
        name: 'r1UsedText', label: '量程 1 · 固定三个 (g)',
        value: ranges[0] ? (ranges[0].usedWeights || [])
          .map((item) => num(item.nominalG, 3)).join(', ') : '',
        hint: '从该量程套装中选三个；留空继承天平级设置',
      },
      {
        name: 'r2Max', label: '量程 2 · Max (g)', type: 'number',
        step: 'any',
        value: ranges[1] ? ranges[1].maxValueG : '',
        hint: '双量程才需要填写；单量程留空',
      },
      {
        name: 'r2Div', label: '量程 2 · d (mg)', type: 'number',
        step: 'any',
        value: ranges[1] ? ranges[1].divisionMg : '',
      },
      {
        name: 'r2Tol', label: '量程 2 · 容差 (%)', type: 'number',
        step: 'any',
        value: ranges[1] ? ranges[1].tolerancePct : '',
      },
      {
        name: 'r2WeightSetId', label: '量程 2 · 砝码套装', type: 'select',
        value: ranges[1] ? (ranges[1].weightSetId || '') : '',
        options: weightSetOptions(state),
        hint: '双量程可使用不同套装',
      },
      {
        name: 'r2UsedText', label: '量程 2 · 固定三个 (g)',
        value: ranges[1] ? (ranges[1].usedWeights || [])
          .map((item) => num(item.nominalG, 3)).join(', ') : '',
        hint: '双量程第二组固定砝码',
      },
    ];

    try {
      await UI.modal({
        title: editing ? `编辑天平 ${balance.serialNo}` : '新增天平',
        hint: '天平编号不可改；砝码唯一号绑定整盒，固定使用的三个只是整盒中的三个；'
            + '修改后只影响新记录。',
        submitText: editing ? '保存' : '创建',
        fields,
        onSubmit: async (values) => {
          const payload = {
            serialNo: values.serialNo,
            deviceSerial: values.deviceSerial,
            internalCalibrationMethod: values.internalCalibrationMethod,
            stabilityMarker: values.stabilityMarker,
            defaultWeightSetId: values.defaultWeightSetId,
            templateId: values.templateId,
            usedNominals: parseUsedNominals(values.usedNominalsText),
            model: values.model,
            department: values.department,
            rangeType: values.rangeType,
            ruleVersion: values.ruleVersion,
            note: values.note,
            ranges: buildRanges(values, values.rangeType),
          };
          if (editing) {
            await UI.api(`/api/balances/${encodeURIComponent(balance.id)}`, {
              method: 'PATCH', body: payload,
            });
          } else {
            await UI.api('/api/balances', { method: 'POST', body: payload });
          }
          UI.toast(editing ? '天平已更新' : '天平已创建', 'info');
          await load(state);
        },
      });
    } catch (err) {
      if (err && err.message) UI.toast(err.message, 'error');
    }
  }

  async function toggleBalance(state, balance) {
    const active = balance.status !== 'active';
    const ok = await UI.confirmAction(
      active
        ? `确定启用天平「${balance.serialNo}」吗？`
        : `确定停用天平「${balance.serialNo}」吗？\n停用后不能用于新的校验记录；`
          + '已生成的记录仍按当时的配置快照判定。',
      { submitText: active ? '启用' : '停用', danger: !active },
    );
    if (!ok) return;
    try {
      await UI.api(`/api/balances/${encodeURIComponent(balance.id)}/status`, {
        method: 'POST', body: { active },
      });
      UI.toast(active ? '天平已启用' : '天平已停用', 'info');
      await load(state);
    } catch (err) {
      UI.toast(err.message, 'error');
    }
  }

  /* ------------------------------------------------------------------ */
  /* 砝码套装                                                            */
  /* ------------------------------------------------------------------ */

  function renderWeightSets(state) {
    UI.clear(state.setBox);

    if (!state.weightSets.length) {
      state.setBox.append(UI.empty('还没有砝码套装。'));
      return;
    }

    const { wrap, tbody } = UI.table([
      { label: '套装编号', cls: 'mono' },
      { label: '标称值' },
      { label: '校准有效期至' },
      { label: '状态' },
      { label: '备注' },
      { label: '操作' },
    ]);

    state.weightSets.forEach((weightSet) => {
      const tr = UI.el('tr');
      tr.append(UI.cell(weightSet.setNo, 'mono strong'));
      tr.append(UI.cell((weightSet.items || [])
        .map((item) => num(item.nominalG, 3))
        .join(' / ') + ' g'));
      tr.append(UI.cell((weightSet.calibrationDueOn || '未登记') +
        (weightSet.calibrationExpired ? '（已过期）' : '')));

      const status = UI.el('td');
      status.append(UI.badge(
        weightSet.status === 'active' ? '启用' : '停用',
        weightSet.status === 'active' ? 'ok' : null));
      tr.append(status);

      tr.append(UI.cell(weightSet.note || '—', 'subtle'));

      const actions = UI.el('td');
      const box = UI.el('div', 'table-actions');
      box.append(
        UI.button('编辑', {
          small: true, onClick: () => openWeightSet(state, weightSet),
        }),
        UI.button(weightSet.status === 'active' ? '停用' : '启用', {
          small: true,
          variant: weightSet.status === 'active' ? 'btn-danger' : 'btn-ghost',
          onClick: () => toggleWeightSet(state, weightSet),
        }),
      );
      actions.append(box);
      tr.append(actions);

      tbody.append(tr);
    });

    state.setBox.append(wrap);
  }

  function parseNominals(text) {
    const parts = String(text || '')
      .split(/[,，、;；\s]+/)
      .map((part) => part.trim())
      .filter(Boolean);
    if (!parts.length) throw new Error('至少填写一个砝码标称值');
    const values = parts.map((part) => {
      const number = Number(part);
      if (!isFinite(number) || number <= 0) {
        throw new Error(`标称值「${part}」必须是大于 0 的数字`);
      }
      return number;
    });
    return values;
  }

  async function openWeightSet(state, weightSet) {
    const editing = Boolean(weightSet);
    try {
      await UI.modal({
        title: editing ? `编辑砝码套装 ${weightSet.setNo}` : '新增砝码套装',
        hint: '标称值用逗号或空格分隔，例如：200, 50, 10。',
        submitText: editing ? '保存' : '创建',
        fields: [
          {
            name: 'setNo', label: '套装编号', required: true,
            value: editing ? weightSet.setNo : '',
            readonly: editing,
            hint: editing ? '套装编号创建后不可修改' : '例：FM2512920',
          },
          {
            name: 'nominals', label: '砝码标称值 (g)', required: true,
            value: editing
              ? weightSet.items.map((item) => num(item.nominalG, 3)).join(', ')
              : '200, 50, 10',
          },
          { name: 'calibrationDueOn', type: 'date', label: '校准有效期至', value: weightSet?.calibrationDueOn || '' },
          { name: 'note', label: '备注', value: editing ? (weightSet.note || '') : '' },
        ],
        onSubmit: async (values) => {
          const nominals = parseNominals(values.nominals);
          const original = editing ? weightSet.items.map(item => item.nominalG).sort((a, b) => a - b) : [];
          const payload = { setNo: values.setNo, calibrationDueOn: values.calibrationDueOn, note: values.note };
          if (!editing || JSON.stringify([...nominals].sort((a, b) => a - b)) !== JSON.stringify(original)) {
            payload.nominals = nominals;
          }
          if (editing) {
            await UI.api(`/api/weight-sets/${encodeURIComponent(weightSet.id)}`, {
              method: 'PATCH', body: payload,
            });
          } else {
            await UI.api('/api/weight-sets', { method: 'POST', body: payload });
          }
          UI.toast(editing ? '砝码套装已更新' : '砝码套装已创建', 'info');
          await load(state);
        },
      });
    } catch (err) {
      if (err && err.message) UI.toast(err.message, 'error');
    }
  }

  async function toggleWeightSet(state, weightSet) {
    const active = weightSet.status !== 'active';
    const ok = await UI.confirmAction(
      active
        ? `确定启用砝码套装「${weightSet.setNo}」吗？`
        : `确定停用砝码套装「${weightSet.setNo}」吗？\n停用后不能用于新的校验记录。`,
      { submitText: active ? '启用' : '停用', danger: !active },
    );
    if (!ok) return;
    try {
      await UI.api(`/api/weight-sets/${encodeURIComponent(weightSet.id)}/status`, {
        method: 'POST', body: { active },
      });
      UI.toast(active ? '砝码套装已启用' : '砝码套装已停用', 'info');
      await load(state);
    } catch (err) {
      UI.toast(err.message, 'error');
    }
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['config.balance'] = { mount };
})(window);
