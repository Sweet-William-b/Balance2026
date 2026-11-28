/* ==========================================================================
   复核中心 · 记录详情（#/review/records/<id>）
   --------------------------------------------------------------------------
   已确认记录只读（图 3-5）；待复核记录可直接确认或退回。
   版本痕迹与配置快照都是冻结的历史事实，页面只展示、不提供修改入口。
   ========================================================================== */
'use strict';

(function (global) {
  const UI = window.UI;
  const Review = window.Review;

  async function exportSingleDay(recordId, button, onSaved) {
    button.disabled = true;
    button.textContent = '正在生成 PDF…';
    try {
      await UI.exportPdf('single', [recordId]);
      UI.toast('单日 PDF 已生成并归档', 'info');
      await onSaved();
    } catch (err) {
      UI.toast(`导出失败：${err.message}`, 'error');
    } finally {
      button.disabled = false;
      button.textContent = '导出单日记录';
    }
  }

  function mount(root, context) {
    const recordId = context && context.param;
    root.dataset.recordId = recordId || '';
    UI.clear(root);

    if (!recordId) {
      root.append(UI.pageHead('校验记录', '缺少记录编号。'));
      root.append(UI.el('p', 'notice is-error', '地址里没有记录编号，无法打开详情。'));
      return;
    }

    load(root, recordId, Boolean(context.correct));
  }

  async function load(root, recordId, correct = false) {
    if (root.dataset.recordId !== recordId) return;
    UI.clear(root);
    root.append(UI.el('p', 'card-note', '正在加载记录……'));

    try {
      const data = await UI.api(`/api/records/${encodeURIComponent(recordId)}`);
      if (root.dataset.recordId !== recordId) return;
      render(root, recordId, data);
      if (correct && location.hash.endsWith('?correct=1')) {
        history.replaceState(null, '', location.hash.slice(0, -'?correct=1'.length));
        const session = global.Balance.getSession();
        if (session.role === 'operator' && data.record.status === 'rejected'
            && data.record.operator?.id === session.user?.id) {
          await global.MeasurementEditor.open(data, () => load(root, recordId));
        }
      }
    } catch (err) {
      if (root.dataset.recordId !== recordId) return;
      UI.clear(root);
      root.append(UI.pageHead('校验记录', '记录加载失败。'));
      root.append(UI.el('p', 'notice is-error', `加载失败：${err.message}`));
    }
  }

  const incidentField = {
    name: 'incident', label: '常用异常', type: 'select', value: '',
    options: ['', '读数不稳', '量程未切换', '屏幕变暗', '画面偏移', '单位无法辨认'].map(value => ({
      value, label: value || '选择一项（可选）',
    })),
  };
  function incidentNote(values) {
    const note = values.abnormalNote;
    if (!values.incident || note.includes(values.incident)) return note;
    return !note || note === '无' ? values.incident : `${note}，${values.incident}`;
  }

  async function openConditions(root, recordId, record) {
    const extra = record.extra || {};
    const result = await UI.modal({
      title: '使用前条件',
      hint: '四项须全部填写。九次测量和外部校验合格、清洁与水平正常，且内部校正合格或不适用时，方可放行。',
      submitText: '保存条件',
      fields: [
        {
          name: 'cleanliness', label: '清洁', type: 'select', required: true,
          value: extra.cleanliness || 'ok',
          options: [{ value: 'ok', label: '正常' },
                    { value: 'abnormal', label: '异常' }],
        },
        {
          name: 'levelStatus', label: '水平调节', type: 'select', required: true,
          value: extra.levelStatus || 'ok',
          options: [{ value: 'ok', label: '正常' },
                    { value: 'abnormal', label: '异常' }],
        },
        {
          name: 'innerCalibResult', label: '内部校正', type: 'select',
          required: true, value: extra.innerCalibResult || 'pass',
          options: [{ value: 'pass', label: '合格' },
                    { value: 'fail', label: '不合格' },
                    { value: 'na', label: '不适用' }],
        },
        {
          name: 'outerCalibResult', label: '外部校验', type: 'select',
          required: true, value: extra.outerCalibResult || '',
          options: [{ value: 'pass', label: '合格' },
                    { value: 'fail', label: '不合格' },
                    { value: 'na', label: '未完成（不可使用）' }],
        },
        incidentField, {
          name: 'abnormalNote', label: '异常说明', value: extra.abnormalNote || '',
          hint: '有异常时填写；没有可留空',
        },
      ],
      onSubmit: async (values) => {
        await UI.api(`/api/records/${encodeURIComponent(recordId)}/conditions`, {
          method: 'POST',
          body: {
            cleanliness: values.cleanliness,
            levelStatus: values.levelStatus,
            innerCalibResult: values.innerCalibResult,
            outerCalibResult: values.outerCalibResult,
            abnormalNote: incidentNote(values),
          },
        });
        UI.toast('使用前条件已保存', 'info');
        return true;
      },
    });
    if (result) await load(root, recordId);
  }

  async function openCorrection(root, recordId, record) {
    const extra = record.extra || {};
    const result = await UI.modal({
      title: '申请受控更正',
      hint: '已确认记录不能直接修改。提交后由复核人员审批；批准后生成新版本并留痕。',
      submitText: '提交申请',
      fields: [
        {
          name: 'reason', label: '更正原因', required: true,
          placeholder: '例如：备注写错、使用前条件漏填',
        },
        {
          name: 'remark', label: '备注', value: record.remark || '',
        },
        {
          name: 'cleanliness', label: '清洁', type: 'select',
          value: extra.cleanliness || 'ok',
          options: [{ value: 'ok', label: '正常' },
                    { value: 'abnormal', label: '异常' }],
        },
        {
          name: 'levelStatus', label: '水平调节', type: 'select',
          value: extra.levelStatus || 'ok',
          options: [{ value: 'ok', label: '正常' },
                    { value: 'abnormal', label: '异常' }],
        },
        {
          name: 'innerCalibResult', label: '内部校正', type: 'select',
          value: extra.innerCalibResult || 'pass',
          options: [{ value: 'pass', label: '合格' },
                    { value: 'fail', label: '不合格' },
                    { value: 'na', label: '不适用' }],
        },
        {
          name: 'outerCalibResult', label: '外部校验', type: 'select',
          value: extra.outerCalibResult || '',
          options: [{ value: 'pass', label: '合格' },
                    { value: 'fail', label: '不合格' },
                    { value: 'na', label: '未完成（不可使用）' }],
        },
        incidentField, {
          name: 'abnormalNote', label: '异常说明', value: extra.abnormalNote || '',
        },
      ],
      onSubmit: async (values) => {
        const changes = {};
        if ((values.remark || '') !== (record.remark || '')) {
          changes.remark = values.remark;
        }
        const current = {
          cleanliness: extra.cleanliness || null,
          levelStatus: extra.levelStatus || null,
          innerCalibResult: extra.innerCalibResult || null,
          outerCalibResult: extra.outerCalibResult || null,
          abnormalNote: extra.abnormalNote || '',
        };
        ["cleanliness", "levelStatus", "innerCalibResult", "outerCalibResult"]
          .forEach((key) => {
            if (values[key] !== current[key]) changes[key] = values[key];
          });
        if (incidentNote(values) !== current.abnormalNote) {
          changes.abnormalNote = incidentNote(values);
        }
        if (!Object.keys(changes).length) {
          throw new Error('没有修改任何内容');
        }
        await UI.api(`/api/records/${encodeURIComponent(recordId)}/corrections`, {
          method: 'POST',
          body: { reason: values.reason, changes },
        });
        UI.toast('更正申请已提交，等待复核人员审批', 'info');
        return true;
      },
    });
    if (result) await load(root, recordId);
  }

  async function openRemark(root, recordId, record) {
    const values = await UI.modal({
      title: '修改备注',
      hint: '复核确认前可以修改；复核确认后只能走受控更正。',
      submitText: '保存',
      fields: [
        {
          name: 'remark', label: '备注',
          value: (record.remark || '').trim() || '无',
          required: true,
        },
      ],
      onSubmit: async (input) => input,
    });
    if (!values) return;
    try {
      await UI.api(`/api/records/${encodeURIComponent(recordId)}/remark`, {
        method: 'PATCH', body: { remark: values.remark },
      });
      UI.toast('备注已更新', 'info');
      await load(root, recordId);
    } catch (err) {
      UI.toast(`备注修改失败：${err.message}`, 'error');
    }
  }

  async function submitOwn(root, recordId, record) {
    const resubmit = record.status === 'rejected';
    const values = await UI.modal({
      title: resubmit ? '重新提交复核' : '提交复核',
      hint: '提交后记录进入待复核；备注默认为“无”，复核确认前仍可修改。',
      submitText: '提交',
      fields: [
        {
          name: 'remark', label: '备注',
          value: (record.remark || '').trim() || '无',
          required: true,
        },
      ],
      onSubmit: async (input) => input,
    });
    if (!values) return;

    try {
      if ((values.remark || '').trim() !== (record.remark || '无')) {
        await UI.api(`/api/records/${encodeURIComponent(recordId)}/remark`, {
          method: 'PATCH', body: { remark: values.remark },
        });
      }
      await UI.api(`/api/records/${encodeURIComponent(recordId)}/submit`, {
        method: 'POST',
        body: {},
      });
      UI.toast(resubmit ? '已重新提交复核' : '已提交复核', 'info');
      if (resubmit) global.Balance.refreshReturnedRecords();
      await load(root, recordId);
    } catch (err) {
      await UI.dialog({ title: '提交复核失败', hint: err.message });
    }
  }

  async function verifyOperator(root, record) {
    const options = [{ value: '', label: '请选择实际校验人员' },
      ...record.operatorIdentityOptions.map(person => ({
        value: person.id, label: `${person.name} · ${person.employeeNo}`,
      }))];
    const saved = await UI.modal({
      title: '人工核验人员',
      hint: '请回看原录像并选择实际校验人员，填写判断依据。所选人员须与登录人员一致。',
      fields: [
        { name: 'operatorId', label: '实际校验人员', type: 'select', options, required: true },
        { name: 'reason', label: '核验依据', type: 'textarea', required: true },
      ],
      submitText: '保存核验',
      onSubmit: values => UI.api(`/api/records/${encodeURIComponent(record.id)}/operator-verification`, {
        method: 'POST', body: { ...values, versionNo: record.versionNo },
      }),
    });
    if (saved) await load(root, record.id);
  }

  function render(root, recordId, data) {
    const { record, measurements, groups } = data;
    UI.clear(root);

    document.title = `${record.recordNo} · 校验记录`;
    const crumb = document.getElementById('crumb-current');
    if (crumb) crumb.textContent = record.recordNo;

    const role = global.Balance.getSession().role;
    const currentUserId = (global.Balance.getSession().user || {}).id;
    const isOwner = Boolean(record.operator && record.operator.id === currentUserId);
    const canReview = role === 'reviewer' && record.status === 'pending_review';
    const identityPending = record.operatorIdentityStatus === 'unverified' && !record.operatorIdentityReview;
    const canSubmit = isOwner && role === 'operator'
      && ['draft', 'rejected'].includes(record.status)
      && !identityPending
      && measurements.length === 9
      && !measurements.some(m => m.needsReview)
      && Boolean(record.overallResult);
    const actions = UI.el('div', 'actions');
    if (role === 'reviewer') {
      actions.append(UI.button('返回列表', { onClick: () => {
        if (currentUserId && history.state?.returnToAllRecords === currentUserId) {
          history.back();
        } else {
          history.replaceState(null, '', '#/review/all');
          global.Balance.navigate('review.all');
        }
      } }));
    }
    if (isOwner && role === 'operator') {
      actions.append(UI.button(record.status === 'confirmed' ? '申请测量更正' : '核对 / 修正测量', {
        onClick: () => global.MeasurementEditor.open(data, () => load(root, recordId)),
      }));
    }
    if (isOwner && role === 'operator' && record.status === 'confirmed') {
      actions.append(UI.button('申请更正', {
        onClick: () => openCorrection(root, recordId, record),
      }));
    }
    if (role === 'reviewer' && record.status === 'confirmed') {
      actions.append(
        UI.button('导出单日记录', {
          variant: 'btn-primary',
          onClick: event => exportSingleDay(recordId, event.currentTarget, () => load(root, recordId)),
        }),
      );
    }
    if (isOwner && role === 'operator' && ['draft', 'rejected'].includes(record.status)) {
      actions.append(UI.button('提交复核', {
        variant: 'btn-primary',
        disabled: !canSubmit,
        title: identityPending ? '请先完成人工人员核验'
          : canSubmit ? '' : '请补齐并核对九次测量',
        onClick: () => submitOwn(root, recordId, record),
      }));
    }
    if (canReview) {
      actions.append(
        UI.button('退回记录', {
          variant: 'btn-danger',
          onClick: async () => {
            const ok = await Review.rejectRecord(record);
            if (ok) await load(root, recordId);
          },
        }),
        UI.button('确认复核', {
          variant: 'btn-primary',
          onClick: async () => {
            const ok = await Review.confirmRecord(record);
            if (ok) await load(root, recordId);
          },
        }),
      );
    }

    const head = UI.el('div', 'page-head');
    const left = UI.el('div');
    left.className = 'record-heading';
    left.append(UI.el('h1', 'mono', record.recordNo), Review.statusBadge(record));
    left.append(Review.judgeBadge(record.overallResult, record.resultLabel));
    head.append(left, actions);
    root.append(head);

    /* ── 基本信息 ─────────────────────────────────────────────── */
    const infoCard = UI.el('section', 'card record-summary');
    infoCard.setAttribute('aria-label', '记录信息');
    infoCard.append(Review.recordMeta(record));
    if (record.operatorIdentityStatus === 'matched') {
      const verified = UI.el('span', 'identity-note', `人员已核验 · ${record.videoOperatorNo || '—'}`);
      infoCard.append(verified);
    } else if (record.operatorIdentityReview) {
      const review = record.operatorIdentityReview;
      infoCard.append(UI.el('p', 'identity-note',
        `人员已人工核验 · ${review.operatorName}（${review.employeeNo}） · ${UI.fmtDateTime(review.reviewedAt)} · ${review.reason}`));
    } else if (identityPending) {
      infoCard.append(UI.el('p', 'notice is-warn',
        '视频开头 30 秒未识别到人员编号。提交前请回看录像并人工核验人员。'));
      if (isOwner && role === 'operator' && ['draft', 'rejected'].includes(record.status)) {
        if (record.operatorIdentityOptions?.some(person => person.id === currentUserId)) {
          infoCard.append(UI.button('人工核验人员', { onClick: () => verifyOperator(root, record) }));
        } else {
          infoCard.append(UI.el('p', 'notice is-warn', '请先联系管理员为本账号配置有效的校验人员编号。'));
        }
      }
    }
    root.append(infoCard);
    const workspace = UI.el('div', 'record-workspace');
    const support = UI.el('aside', 'record-support');
    support.setAttribute('aria-label', '使用前条件与视频证据');

    /* ── 使用前条件 ───────────────────────────────────────────── */
    const extra = record.extra || {};
    const conditionText = (value, map) => (value ? (map[value] || value) : '未记录');
    const extraCard = UI.card('使用前条件');
    extraCard.append(UI.kvGrid([
      ['清洁', conditionText(extra.cleanliness, { ok: '正常', abnormal: '异常' })],
      ['水平调节', conditionText(extra.levelStatus, { ok: '正常', abnormal: '异常' })],
      ['内部校正', conditionText(extra.innerCalibResult,
        { pass: '合格', fail: '不合格', na: '不适用' })],
      ['外部校验', conditionText(extra.outerCalibResult,
        { pass: '合格', fail: '不合格', na: '未完成（不可使用）' })],
    ]));
    if (extra.abnormalNote) {
      extraCard.append(UI.el('p', 'notice is-warn', `异常说明：${extra.abnormalNote}`));
    }
    const canEditConditions = (isOwner && role === 'operator'
      && ['draft', 'rejected'].includes(record.status))
      || (role === 'reviewer' && record.status === 'pending_review');
    if (canEditConditions) {
      extraCard.append(UI.button('填写 / 修改使用前条件', {
        onClick: () => openConditions(root, recordId, record),
      }));
    }
    if (record.releaseStatus === null || record.releaseStatus === undefined) {
      extraCard.append(UI.el('p', 'card-note', '四项未填齐，暂不计算放行状态。'));
    } else {
      extraCard.append(UI.el('p', 'card-note',
        `当天是否可使用：${record.releaseStatus === 'usable' ? '可使用' : '不可使用'}`));
    }
    support.append(extraCard);

    const due = record.weightSet?.calibrationDueOn;
    if (due && record.verifiedOn > due) {
      extraCard.append(UI.el('p', 'notice is-warn', `本次使用的砝码套装校准有效期至 ${due}，请核对处置。`));
    }
    /* ── 视频证据 ─────────────────────────────────────────────── */
    const evidenceCard = UI.card('视频证据');
    const evidence = Review.evidenceBar(record, measurements);
    const videoEl = evidence.querySelector('video');
    evidenceCard.append(evidence);
    const collection = record.collection || {};
    const checks = collection.checks || {};
    if (Object.keys(checks).length || collection.timePending) {
      const checklist = UI.el('div', 'card-note');
      const names = { equipment: '天平与砝码', identity_card: '编号卡', camera_frame: '秤盘与显示屏' };
      const rows = Object.keys(names).filter(key => checks[key])
        .map(key => [names[key], UI.fmtDateTime(checks[key])]);
      if (collection.timePending) rows.push(['手机拍摄时间', record.status === 'confirmed' ? '复核已确认' : '时间待确认']);
      checklist.append(UI.kvGrid(rows));
      if (videoEl && Object.keys(checks).length) checklist.append(UI.button('查看录像片头', {
        small: true, onClick: () => { videoEl.currentTime = 0; videoEl.scrollIntoView({ block: 'nearest' }); },
      }));
      evidenceCard.append(checklist);
    }
    const recognition = record.recognitionEvidence || {};
    const tail = recognition.unconfirmed_tail;
    if (tail) {
      const unit = tail.display_unit || '单位待核对';
      evidenceCard.append(UI.el('p', 'notice is-warn',
        `片尾观察 ${tail.display_value} ${unit}，稳定证据不足，请核对原录像。`));
      if (videoEl && Number.isFinite(tail.timestamp)) {
        evidenceCard.append(UI.button('定位片尾观察', {
          onClick: () => { videoEl.currentTime = tail.timestamp; },
        }));
      }
    }
    support.append(evidenceCard);

    /* ── 测量与判定 ───────────────────────────────────────────── */
    const measureCard = UI.card('测量与判定');
    const prefilledCount = measurements.filter(item => item.isPrefilled).length;
    if (prefilledCount || recognition.recognition_mode === 'visual_candidates') {
      measureCard.append(UI.el('p', 'notice is-warn',
        prefilledCount ? `已按冻结台账预填 ${prefilledCount} 条视觉示值，请逐次核对砝码组、称量次序和示值后保存。`
          : `无称量语音事件，已保留 ${(record.visualCandidates || []).length} 个视觉稳定候选，请逐次核对砝码组和称量次序。`));
    }
    const recognitionWarnings = {
      speech_visual_evidence_count_mismatch: '语音事件与视觉候选数量不同，请核对每次称量的关联。',
      visual_candidate_independence_not_proven: '部分视觉候选的独立称量次数尚未证实，请结合录像核对。',
    };
    (recognition.warnings || []).forEach((warning) => {
      if (recognitionWarnings[warning]) {
        measureCard.append(UI.el('p', 'notice is-warn', recognitionWarnings[warning]));
      }
    });
    const manualChanges = role === 'reviewer'
      ? Review.manualMeasurementChanges(record.versions, record.operator?.id) : undefined;
    measureCard.append(Review.measurementTable(groups, videoEl, { manualChanges }));
    workspace.append(measureCard, support);
    root.append(workspace);
    if (measurements.some(item => item.needsReview) || measurements.length !== 9) {
      measureCard.querySelector('.card-head').after(UI.el('p', 'notice is-error', '先定位缺测或低置信片段。屏幕偏暗可唤醒，画面偏移请重新对准，读数跳动请等稳定后补拍。'));
    }
    const archive = global.MeasurementEditor.archivePanel(data, () => load(root, recordId));

    /* ── 结论、备注与意见 ─────────────────────────────────────── */
    const resultCard = UI.card('结论与意见');
    if (isOwner && role === 'operator'
        && ['draft', 'rejected', 'pending_review'].includes(record.status)) {
      resultCard.querySelector('.card-head').append(UI.button('修改备注', {
        small: true,
        onClick: () => openRemark(root, recordId, record),
      }));
    }
    const templateFields = (record.template && record.template.fields) || [];
    const templateField = (key) => templateFields.find((item) => item.key === key) || {};
    const fieldLabel = (key, fallback) => templateField(key).label || fallback;
    const visible = (key) => templateField(key).visible !== false;
    const conclusionRows = [];
    if (visible('release_status')) {
      conclusionRows.push([fieldLabel('release_status', '使用前放行'),
        record.releaseStatus === null || record.releaseStatus === undefined
          ? '未评估' : record.releaseStatus === 'usable' ? '可使用' : '不可使用']);
    }
    if (visible('remark')) {
      conclusionRows.push([fieldLabel('remark', '备注'), record.remark || '无']);
    }
    if (visible('reviewer')) {
      conclusionRows.push([fieldLabel('reviewer', '复核人员'),
        record.reviewer && record.reviewer.name ? record.reviewer.name : '—']);
    }
    if (visible('reviewed_at')) {
      conclusionRows.push([fieldLabel('reviewed_at', '复核时间'),
        record.reviewedAt ? UI.fmtDateTime(record.reviewedAt) : '—']);
    }
    if (visible('submitted_at')) {
      conclusionRows.push([fieldLabel('submitted_at', '校验人员确认'),
        record.submittedAt ? UI.fmtDateTime(record.submittedAt) : '—']);
    }
    resultCard.append(UI.kvGrid(conclusionRows));
    if (record.rejectReason) {
      resultCard.append(UI.el('p', 'notice is-warn',
        `退回原因：${record.rejectReason}`));
    }
    root.append(UI.disclosure('备注与复核信息', Array.from(resultCard.children).slice(1), {
      meta: record.rejectReason ? '有退回意见' : record.reviewer && record.reviewer.name || '',
      open: Boolean(record.rejectReason || record.remark && record.remark !== '无'),
    }));
    const remarkAction = resultCard.querySelector('.card-head .btn');
    if (remarkAction) root.lastElementChild.querySelector('.disclosure-body').prepend(remarkAction);
    if (archive) root.append(archive);

    /* ── 版本痕迹 ─────────────────────────────────────────────── */
    const versionCard = UI.card('版本痕迹');
    versionCard.append(Review.versionsTable(data));
    root.append(UI.disclosure('版本记录', Array.from(versionCard.children).slice(1), {
      meta: `v${record.versionNo} · ${(record.versions || []).length} 次变更`,
    }));

    /* ── 配置快照 ─────────────────────────────────────────────── */
    const snapshot = record.snapshot;
    const snapshotCard = UI.card('配置快照');
    if (!snapshot) {
      snapshotCard.append(UI.empty('这条记录没有配置快照。'));
    } else {
      snapshotCard.append(UI.kvGrid([
        ['天平型号', snapshot.balance_model || '—'],
        ['量程序号', snapshot.range_index === null ? '—' : String(snapshot.range_index)],
        ['Max (g)', UI.fmtNumber(snapshot.max_value_g, 1)],
        ['d (mg)', UI.fmtNumber(snapshot.division_mg, 2)],
        ['容差', `${UI.fmtNumber(snapshot.tolerance_pct, 3)} %`],
        ['规则版本', snapshot.rule_version || '—'],
        ['砝码套装', snapshot.weight_set_no || '—'],
        ['冻结时间', UI.fmtDateTime(snapshot.captured_at)],
      ]));

      if (snapshot.weights && snapshot.weights.length) {
        const { wrap, tbody } = UI.table([
          { label: '标称值 g', cls: 'num' },
          { label: '下限 g', cls: 'num' },
          { label: '上限 g', cls: 'num' },
          { label: '重复次数', cls: 'num' },
        ]);
        snapshot.weights.forEach((weight) => {
          const tr = UI.el('tr');
          tr.append(UI.cell(UI.fmtNumber(weight.nominal_g, 4), 'num'));
          tr.append(UI.cell(UI.fmtNumber(weight.lower_limit_g, 4), 'num'));
          tr.append(UI.cell(UI.fmtNumber(weight.upper_limit_g, 4), 'num'));
          tr.append(UI.cell(String(weight.repeat_count), 'num'));
          tbody.append(tr);
        });
        snapshotCard.append(wrap);
      }
    }
    const snapshotContent = Array.from(snapshotCard.children).slice(1);
    if (record.taskId) snapshotContent.push(UI.el('p', 'card-note', `来源任务：${record.taskId}`));
    root.append(UI.disclosure('校验配置', snapshotContent, { meta: snapshot && snapshot.rule_version || '' }));
  }

  global.BalancePages = global.BalancePages || {};
  global.BalancePages['review.record'] = { mount };
})(window);
