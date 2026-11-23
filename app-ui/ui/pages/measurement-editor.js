'use strict';
(function (global) {
  const UI = global.UI;

  async function open(data, onSaved) {
    const { record, measurements } = data;
    const candidates = record.visualCandidates || [];
    const separationLabels = {
      first_visible_candidate: '首个可见候选，次序待核对',
      observed_unload: '与上一候选之间观察到回零',
      independence_not_proven: '与上一候选是否为两次称量待核对',
    };
    const weights = ((record.snapshot || {}).weights || []).slice().sort((a, b) => b.nominal_g - a.nominal_g);
    const content = UI.el('div');
    content.append(UI.el('p', 'notice', record.status === 'confirmed'
      ? '修改将作为受控更正申请，审批通过后生效。原始识别证据与正式旧版本保留。'
      : '请结合视频逐次核对。填写的视频秒数与拍摄起点决定测量时间；待复核记录修改后须重新提交。'));
    const { wrap, tbody } = UI.table(['次序 / 标准 g', '候选证据', '示值', '单位', '视频位置（秒）', '测量时间', '原识别证据'].map(label => ({ label })));
    const inputs = [];
    for (let seq = 1; seq <= 9; seq += 1) {
      const item = measurements.find(m => m.seq === seq) || {};
      const tr = UI.el('tr');
      tr.append(UI.cell(`${seq} / ${item.nominalG ?? (weights[Math.floor((seq - 1) / 3)] || {}).nominal_g ?? '—'}`));
      const select = UI.el('select');
      const blank = UI.el('option', null, '人工核对 / 录入'); blank.value = ''; select.append(blank);
      candidates.forEach((c, index) => {
        const interval = `${Number(c.start).toFixed(1)}–${Number(c.end).toFixed(1)} s`;
        const evidence = separationLabels[c.separation_evidence] || '称量次序待核对';
        const option = UI.el('option', null, `${c.display_value} ${c.display_unit} · ${interval} · ${evidence}`);
        option.value = String(index); select.append(option);
      });
      if (item.isPrefilled) {
        select.value = String(candidates.findIndex(c => c.candidate_id === item.candidateId));
      }
      const raw = UI.el('input'); raw.value = item.rawDisplayValue || ''; raw.style.width = '110px'; raw.setAttribute('aria-label', `第${seq}次示值`);
      const unit = UI.el('select'); ['g', 'mg'].forEach(u => { const o = UI.el('option', null, u); o.value = u; unit.append(o); }); unit.value = item.rawDisplayUnit || 'g';
      const offset = UI.el('input'); offset.type = 'number'; offset.step = 'any'; offset.min = '0'; offset.value = item.videoOffsetSec ?? ''; offset.style.width = '90px'; offset.setAttribute('aria-label', `第${seq}次视频秒数`);
      const time = UI.el('input'); time.value = item.measuredAt || ''; time.placeholder = 'YYYY-MM-DDTHH:mm:ss+08:00'; time.style.width = '220px'; time.setAttribute('aria-label', `第${seq}次时间`);
      function updateTime() {
        if (record.videoStartedAt && offset.value !== '') {
          const value = new Date(new Date(record.videoStartedAt).getTime() + Number(offset.value) * 1000);
          if (!Number.isNaN(value.getTime())) time.value = value.toISOString();
        }
      }
      offset.addEventListener('input', updateTime);
      select.addEventListener('change', () => {
        if (select.value === '') return;
        const c = candidates[Number(select.value)]; raw.value = c.display_value; unit.value = c.display_unit;
        offset.value = c.display_reading_timestamp; updateTime();
      });
      [select, raw, unit, offset, time].forEach(input => { const td = UI.el('td'); td.append(input); tr.append(td); });
      const original = item.original || {};
      tr.append(UI.cell(item.isPrefilled ? '视觉候选预填，砝码组与次数待核对'
        : original.raw_display_value ? `${original.raw_display_value} ${original.raw_display_unit} · ${original.measured_at || '时间缺失'}` : '无原始行，需核对候选录像'));
      tbody.append(tr); inputs.push({ seq, raw, unit, offset, time, select });
    }
    content.append(wrap);
    const result = await UI.modal({
      title: record.status === 'confirmed' ? '申请测量受控更正' : '核对与修正九次测量',
      width: 'min(1250px, 98vw)', content,
      fields: [{ name: 'reason', label: '核对依据 / 修正原因', type: 'textarea', required: true }],
      submitText: record.status === 'confirmed' ? '提交更正申请' : '核对并保存',
      onSubmit: async values => {
        const edits = inputs.map(i => ({ seq: i.seq, rawDisplayValue: i.raw.value,
          rawDisplayUnit: i.unit.value, videoOffsetSec: i.offset.value, measuredAt: i.time.value,
          candidateId: i.select.value === '' ? null : candidates[Number(i.select.value)].candidate_id }));
        const confirmed = record.status === 'confirmed';
        await UI.api(`/api/records/${encodeURIComponent(record.id)}/${confirmed ? 'corrections' : 'measurements'}`, {
          method: confirmed ? 'POST' : 'PATCH',
          body: confirmed ? { reason: values.reason, versionNo: record.versionNo, changes: { measurements: edits } }
            : { reason: values.reason, versionNo: record.versionNo, measurements: edits },
        });
        return true;
      },
    });
    if (result) { UI.toast('已保存测量核对', 'info'); await onSaved(); }
  }

  function archivePanel(data, onSaved) {
    const record = data.record;
    if (record.status !== 'confirmed' && !(record.pdfs || []).length && !(record.revisions || []).length) return null;
    const card = UI.card('正式 PDF 归档与历史版本');
    card.append(UI.el('p', 'card-note', '另存 PDF 后，在此上传并归档到对应版本。'));
    if (global.Balance.getSession().role === 'reviewer' && record.status === 'confirmed') {
      const input = UI.el('input'); input.type = 'file'; input.accept = 'application/pdf,.pdf'; input.setAttribute('aria-label', '选择正式 PDF');
      card.append(input, UI.button(`归档到 v${record.versionNo}`, { onClick: async () => {
        const file = input.files[0]; if (!file) return UI.toast('请先选择已保存的 PDF', 'warn');
        if (file.size > 20 * 1024 * 1024) return UI.toast('PDF 不得超过 20 MB', 'error');
        try {
          const base64 = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onerror = reject;
            reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.readAsDataURL(file); });
          await UI.api(`/api/records/${encodeURIComponent(record.id)}/pdfs`, { method: 'POST', body: { versionNo: record.versionNo, dataBase64: base64 } });
          UI.toast('正式 PDF 已归档', 'info'); await onSaved();
        } catch (err) { UI.toast(`归档失败，可重试：${err.message}`, 'error'); }
      } }));
    }
    (record.pdfs || []).forEach(file => card.append(UI.button(`下载 v${file.version_no} PDF · ${file.sha256.slice(0, 12)}`, { onClick: async () => {
      try {
        const result = await UI.api(`/api/pdfs/${encodeURIComponent(file.id)}`);
        const bytes = Uint8Array.from(atob(result.dataBase64), c => c.charCodeAt(0));
        const url = URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' }));
        const link = document.createElement('a'); link.href = url; link.download = result.filename; link.click(); setTimeout(() => URL.revokeObjectURL(url), 10000);
      } catch (err) { UI.toast(err.message, 'error'); }
    } })));
    (record.revisions || []).forEach(revision => card.append(UI.button(`查看正式 v${revision.versionNo}`, { onClick: async () => {
      try {
        const saved = await UI.api(`/api/records/${encodeURIComponent(record.id)}/versions/${revision.versionNo}`);
        const box = UI.el('div'); box.append(global.Review.measurementTable(saved.groups));
        const snapshot = saved.record.snapshot || {};
        box.prepend(UI.kvGrid([
          ['记录', saved.record.recordNo], ['版本', `v${saved.record.versionNo}`],
          ['校验日期', saved.record.verifiedOn], ['结论', saved.record.resultLabel],
          ['规则', snapshot.rule_version || '—'], ['量程 g', snapshot.max_value_g ?? '—'],
        ]));
        await UI.dialog({ title: `正式历史版本 v${revision.versionNo}`, content: box, width: 'min(1100px, 98vw)' });
      } catch (err) { UI.toast(err.message, 'error'); }
    } })));
    return UI.disclosure('正式 PDF 归档与历史版本', Array.from(card.children).slice(1), {
      meta: (record.pdfs || []).length ? `${record.pdfs.length} 份 PDF` : '待归档',
    });
  }
  global.MeasurementEditor = { open, archivePanel };
})(window);
