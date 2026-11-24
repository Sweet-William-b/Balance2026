'use strict';
(function (global) {
  const UI = global.UI;

  async function open(data, onSaved) {
    const { record, measurements } = data;
    const candidates = [...(record.visualCandidates || [])];
    if (record.tailMeasurementCandidate) candidates.push(record.tailMeasurementCandidate);
    const separationLabels = {
      first_visible_candidate: '首个可见候选，次序待核对',
      observed_unload: '与上一候选之间观察到回零',
      independence_not_proven: '与上一候选是否为两次称量待核对',
    };
    const weights = ((record.snapshot || {}).weights || []).slice().sort((a, b) => b.nominal_g - a.nominal_g);
    const content = UI.el('div');
    content.append(UI.el('p', 'notice', record.status === 'confirmed'
      ? '修改将作为受控更正申请，审批通过后生效。'
      : '请逐次核对示值和单位。待复核记录修改后须重新提交。'));
    const missing = Array.from({ length: 9 }, (_, i) => i + 1)
      .filter(seq => !measurements.some(item => item.seq === seq && item.rawDisplayValue));
    if (missing.length) content.append(UI.el('p', 'notice is-warn',
      `缺少第 ${missing.join('、')} 次示值。可选择候选，或填写示值和单位并补录取值位置。`));
    const timing = UI.el('details', 'change-details measurement-timing');
    timing.append(UI.el('summary', null, '补录取值位置或回看原画面'));
    const timingInputs = UI.el('div', 'measurement-timing-inputs');
    const video = record.video?.url ? UI.el('video') : null;
    if (video) {
      const player = UI.el('div', 'video-player');
      player.hidden = true;
      video.controls = true;
      video.preload = 'none';
      video.playsInline = true;
      player.append(video);
      timing.append(player);
      video.addEventListener('error', () => {
        if (!player.querySelector('p')) player.append(UI.el('p', 'notice is-error', '无法播放该视频，请在记录详情下载原视频查看。'));
      });
    }
    const { wrap, tbody } = UI.table(['次序 / 标准 g', '候选证据', '示值', '单位'].map(label => ({ label })));
    const inputs = [];
    for (let seq = 1; seq <= 9; seq += 1) {
      const item = measurements.find(m => m.seq === seq) || {};
      const tr = UI.el('tr');
      tr.append(UI.cell(`${seq} / ${item.nominalG ?? (weights[Math.floor((seq - 1) / 3)] || {}).nominal_g ?? '—'}`));
      const select = UI.el('select');
      const blank = UI.el('option', null, '人工核对 / 录入'); blank.value = ''; select.append(blank);
      candidates.forEach((c, index) => {
        const tail = c.source === 'unconfirmed_tail';
        const interval = tail ? `${Number(c.timestamp).toFixed(1)} s`
          : `${Number(c.start).toFixed(1)}–${Number(c.end).toFixed(1)} s`;
        const evidence = tail ? '片尾观察，稳定性待核对'
          : c.possible_continuation
            ? '与上一候选之间仍读到相近示值，可能是同一次称量'
            : separationLabels[c.separation_evidence] || '称量次序待核对';
        const option = UI.el('option', null,
          `${c.display_value} ${c.display_unit || '单位待核对'} · ${interval} · ${evidence}`);
        option.value = String(index); select.append(option);
      });
      if (item.isPrefilled) {
        const index = candidates.findIndex(c => c.candidate_id === item.candidateId);
        if (index >= 0) select.value = String(index);
      }
      const raw = UI.el('input'); raw.value = item.rawDisplayValue || ''; raw.style.width = '110px'; raw.setAttribute('aria-label', `第${seq}次示值`);
      const unit = UI.el('select');
      unit.setAttribute('aria-label', `第${seq}次单位`);
      ['', 'g', 'mg'].forEach(u => { const o = UI.el('option', null, u || '请选择'); o.value = u; unit.append(o); });
      unit.value = ['g', 'mg'].includes(item.rawDisplayUnit) ? item.rawDisplayUnit : '';
      const offset = UI.el('input'); offset.type = 'number'; offset.step = 'any'; offset.min = '0'; offset.max = '86400'; offset.value = item.videoOffsetSec ?? ''; offset.style.width = '90px'; offset.setAttribute('aria-label', `第${seq}次视频秒数`);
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
        const c = candidates[Number(select.value)];
        raw.value = c.display_value;
        unit.value = ['g', 'mg'].includes(c.display_unit) ? c.display_unit : '';
        offset.value = c.display_reading_timestamp ?? c.start ?? '';
        updateTime();
      });
      [select, raw, unit].forEach(input => { const td = UI.el('td'); td.append(input); tr.append(td); });
      const timingRow = UI.el('div');
      const position = UI.el('label');
      position.append(UI.el('span', null, `第 ${seq} 次取值（秒）`), offset);
      timingRow.append(position);
      if (!record.videoStartedAt) {
        const measured = UI.el('label');
        measured.append(UI.el('span', null, '测量时间'), time);
        timingRow.append(measured);
      }
      if (video) timingRow.append(UI.button('查看原画面', { small: true, onClick: () => {
        if (offset.value === '' || !offset.validity.valid) return UI.toast('请先选择候选或输入有效的视频秒数', 'warn');
        video.parentElement.hidden = false;
        if (!video.getAttribute('src')) video.src = record.video.url;
        video.currentTime = Number(offset.value);
        video.parentElement.scrollIntoView({ block: 'nearest' });
      } }));
      timingInputs.append(timingRow);
      tbody.append(tr); inputs.push({ seq, raw, unit, offset, time, select });
    }
    timing.append(timingInputs);
    content.append(wrap, timing);
    const result = await UI.modal({
      title: record.status === 'confirmed' ? '申请测量受控更正' : '核对与修正九次测量',
      width: 'min(780px, 100%)', content,
      fields: [{ name: 'reason', label: '核对依据 / 修正原因', type: 'textarea', required: true }],
      submitText: record.status === 'confirmed' ? '提交更正申请' : '核对并保存',
      onSubmit: async values => {
        const missingValues = inputs.filter(i => !i.raw.value.trim()).map(i => i.seq);
        const missingUnits = inputs.filter(i => i.raw.value.trim() && !i.unit.value).map(i => i.seq);
        const missingOffsets = inputs.filter(i => i.raw.value.trim() && i.offset.value === '').map(i => i.seq);
        const missingTimes = record.videoStartedAt ? []
          : inputs.filter(i => i.raw.value.trim() && !i.time.value.trim()).map(i => i.seq);
        const gaps = [];
        if (missingValues.length) gaps.push(`第 ${missingValues.join('、')} 次缺示值`);
        if (missingUnits.length) gaps.push(`第 ${missingUnits.join('、')} 次缺单位`);
        if (missingOffsets.length) gaps.push(`第 ${missingOffsets.join('、')} 次缺视频位置`);
        if (missingTimes.length) gaps.push(`第 ${missingTimes.join('、')} 次缺测量时间`);
        if (missingOffsets.length || missingTimes.length) timing.open = true;
        if (gaps.length) throw new Error(`${gaps.join('，')}。请选择对应候选或补齐后保存。`);
        const edits = inputs.map(i => ({ seq: i.seq, rawDisplayValue: i.raw.value,
          rawDisplayUnit: i.unit.value, videoOffsetSec: i.offset.value, measuredAt: i.time.value,
          candidateId: i.select.value === '' ? null : candidates[Number(i.select.value)].candidate_id,
          ...(i.retake?.checked ? { retake: true } : {}) }));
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
    card.append(UI.el('p', 'card-note', '请上传从本记录打印页另存的 PDF，系统会核对内容和版本。'));
    if (global.Balance.getSession().role === 'reviewer' && record.status === 'confirmed') {
      const input = UI.el('input'); input.type = 'file'; input.accept = 'application/pdf,.pdf'; input.setAttribute('aria-label', '选择正式 PDF');
      const status = UI.el('p', 'card-note');
      status.setAttribute('role', 'status');
      const archive = UI.button(`归档到 v${record.versionNo}`, { onClick: async () => {
        const file = input.files[0]; if (!file) return UI.toast('请先选择已保存的 PDF', 'warn');
        if (file.size > 20 * 1024 * 1024) return UI.toast('PDF 不得超过 20 MB', 'error');
        archive.disabled = input.disabled = true;
        status.textContent = '正在归档…';
        try {
          const base64 = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onerror = reject;
            reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.readAsDataURL(file); });
          await UI.api(`/api/records/${encodeURIComponent(record.id)}/pdfs`, { method: 'POST', body: { versionNo: record.versionNo, dataBase64: base64 } });
        } catch (err) {
          status.textContent = `归档失败：${err.message}`;
          archive.textContent = `重试归档到 v${record.versionNo}`;
          return;
        } finally {
          archive.disabled = input.disabled = false;
        }
        status.textContent = '正式 PDF 已归档';
        UI.toast('正式 PDF 已归档', 'info');
        await onSaved();
      } });
      card.append(input, archive, status);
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
