/* ==========================================================================
   复核中心公共组件
   --------------------------------------------------------------------------
   - 记录状态 / 结论徽标
   - 流程步骤条
   - 记录元信息、视频证据、测量与判定表、版本痕迹
   - 确认 / 退回两个动作（直接调接口，成功后由调用方刷新）
   ========================================================================== */
'use strict';

(function (global) {
  const UI = global.UI;

  const STATUS_KIND = {
    draft: null,
    pending_review: 'amber',
    confirmed: 'ok',
    rejected: 'red',
  };

  const RESULT_KIND = {
    pass: 'ok',
    fail: 'red',
    undetermined: 'amber',
  };

  function statusBadge(record) {
    return UI.badge(record.statusLabel || record.status,
      STATUS_KIND[record.status]);
  }

  function resultBadge(record) {
    return UI.badge(record.resultLabel || record.result || '—',
      RESULT_KIND[record.result]);
  }

  function judgeBadge(judgement, label) {
    return UI.badge(label || (judgement === 'pass' ? '合格'
      : judgement === 'fail' ? '不合格' : '待判定'),
    RESULT_KIND[judgement]);
  }

  function fmtNominal(value) {
    const number = Number(value);
    return Number.isInteger(number) ? `${number} g` : `${UI.fmtNumber(number, 3)} g`;
  }

  function fmtOffset(seconds) {
    if (seconds === null || seconds === undefined) return '—';
    const total = Math.max(0, Math.round(Number(seconds)));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const pad = (value) => String(value).padStart(2, '0');
    return h ? `${pad(h)}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
  }

  /** 四步流程条；active 是当前第几步（1..4）。 */
  function stepsBar(active) {
    const labels = ['导入视频', '核对测量', '提交复核', '确认归档'];
    const list = UI.el('ol', 'steps');
    labels.forEach((label, index) => {
      const step = index + 1;
      const item = UI.el('li');
      item.dataset.step = String(step);
      item.append(UI.el('i', null, String(step)),
        document.createTextNode(label));
      if (step < active) item.classList.add('is-done');
      if (step === active) item.classList.add('is-active');
      list.append(item);
    });
    return list;
  }

  function recordMeta(record) {
    return UI.kvGrid([
      ['天平唯一号', record.balance ? record.balance.serialNo : '—'],
      ['校验人员', record.operator ? record.operator.name : '—'],
      ['砝码套装', record.weightSet ? record.weightSet.setNo : '—'],
      ['校验日期', record.verifiedOn],
    ]);
  }

  /** 记录编号 + 状态徽标的标题行。 */
  function recordTitle(record, options) {
    const settings = options || {};
    const row = UI.el('div', 'record-title-row');
    const title = UI.el('b', 'mono record-title', record.recordNo);
    row.append(title, statusBadge(record));
    if (record.versionNo) {
      row.append(UI.el('span', 'subtle', `v${record.versionNo}`));
    }
    if (settings.extra) row.append(settings.extra);
    return row;
  }

  /** 视频证据条。 */
  function evidenceBar(record, measurements) {
    const box = UI.el('div', 'evidence');
    const videoInfo = record.video;

    if (videoInfo && videoInfo.url) {
      box.classList.add('has-video');
      const player = UI.el('div', 'video-player');
      const video = document.createElement('video');
      video.controls = true;
      video.preload = 'metadata';
      video.playsInline = true;
      video.src = videoInfo.url;
      const error = UI.el('p', 'video-error is-hidden',
        '浏览器无法播放该格式，请点右下角「下载原视频」后用本地播放器查看。');
      video.addEventListener('error', () => error.classList.remove('is-hidden'));
      player.append(video, error);
      box.append(player);
    }

    const row = UI.el('div', 'evidence-row');
    const left = UI.el('div', 'evidence-text');
    left.append(UI.el('span', 'evidence-label', '视频证据'));
    left.append(UI.el('b', null, videoInfo
      ? '原始视频 · 九次测量已关联时间轴'
      : '视频文件未关联'));
    if (videoInfo) {
      left.append(UI.el('p', null,
        `${videoInfo.name || '视频'} · ${UI.fmtBytes(videoInfo.sizeBytes || 0)}`));
    } else {
      left.append(UI.el('p', null, '未关联视频。'));
    }
    row.append(left);

    if (videoInfo && videoInfo.url) {
      const download = document.createElement('a');
      download.className = 'btn btn-ghost';
      download.href = `${videoInfo.url}?download=1`;
      download.setAttribute('download', '');
      download.textContent = '下载原视频';
      row.append(download);
    }
    row.append(UI.button('查看关键时间点', {
      onClick: () => openEvidence(record, measurements),
    }));
    box.append(row);
    const evidence = record.recognitionEvidence || {};
    if (evidence.visual_weighings?.length) {
      box.append(UI.el('p', 'card-note', `保留 ${evidence.visual_weighings.length} 组屏显分段证据供核对。`));
    }
    const video = box.querySelector('video');
    (evidence.screen_reviews || []).forEach(item => {
      const notice = UI.el('div', 'notice is-warn');
      notice.append(UI.el('p', null,
        `语音为 ${item.standard_value_g} g（第 ${item.measurement_index} 次），屏显为 ${item.display_value} ${item.display_unit || '单位待核对'}。请回看原录像。`));
      if (video && Number.isFinite(item.display_reading_timestamp)) {
        notice.append(UI.button('定位屏显证据', { small: true, onClick: () => {
          video.currentTime = item.display_reading_timestamp;
        } }));
      }
      box.append(notice);
    });
    return box;
  }

  function openEvidence(record, measurements) {
    const content = UI.el('div', 'evidence-dialog');

    const { wrap, tbody } = UI.table([
      { label: '次序', cls: 'num' },
      { label: '视频位置', cls: 'mono' },
      { label: '测量时间' },
      { label: '原始示值', cls: 'num' },
      { label: '判定' },
    ]);
    measurements.forEach((item) => {
      const tr = UI.el('tr');
      tr.append(UI.cell(String(item.seq).padStart(2, '0'), 'num'));
      tr.append(UI.cell(fmtOffset(item.videoOffsetSec), 'mono'));
      tr.append(UI.cell(item.measuredAt ? UI.fmtClock(item.measuredAt) : '—'));
      tr.append(UI.cell(`${item.rawDisplayValue} ${item.rawDisplayUnit}`, 'num strong'));
      const judge = UI.el('td');
      judge.append(judgeBadge(item.judgement, item.judgementLabel));
      tr.append(judge);
      tbody.append(tr);
    });
    content.append(wrap);

    return UI.dialog({
      title: `关键时间点 · ${record.recordNo}`,
      content,
      width: 'min(760px, 100%)',
    });
  }

  /** 测量与判定表（按砝码分组）；传 videoEl 时每行出现「定位」按钮。 */
  function measurementTable(groups, videoEl, { showVideoOffset = false, manualChanges } = {}) {
    const { wrap, tbody } = UI.table([
      { label: '次序', cls: 'num' },
      { label: '测量时间' },
      { label: '原始示值', cls: 'num' },
      { label: '判定值 g', cls: 'num' },
      { label: '允许范围 g', cls: 'num' },
      { label: '判定' },
      { label: showVideoOffset ? '视频位置' : '视频' },
    ]);

    (groups || []).forEach((group) => {
      const head = UI.el('tr', 'group-row');
      const cell = UI.el('td');
      cell.colSpan = 7;
      cell.append(UI.el('b', null, `${fmtNominal(group.nominalG)} 标准砝码`));
      cell.append(document.createTextNode(
        `　重复测量 ${group.items.length} 次`));
      head.append(cell);
      tbody.append(head);

      group.items.forEach((item) => {
        const tr = UI.el('tr');
        const manual = manualChanges?.get(item.seq);
        const currentManual = manual && sameReading(manual.after, item) ? manual : null;
        const changeLabel = item.correctionChanged ? '更正' : currentManual?.label;
        const original = item.correctionChanged ? item.correctionBefore : currentManual?.before;
        if (changeLabel) tr.classList.add('correction-changed-row');
        tr.append(UI.cell(String(item.seq).padStart(2, '0'), 'num'));
        tr.append(UI.cell(item.measuredAt
          ? UI.fmtClock(item.measuredAt)
          : `视频 ${fmtOffset(item.videoOffsetSec)}`));
        const reading = UI.cell([item.rawDisplayValue, item.rawDisplayUnit]
          .filter(value => value != null && value !== '').join(' ') || '—', 'num strong');
        if (original && !sameReading(item, original)) {
          reading.append(UI.el('span', 'correction-before', `原示值 ${[original.rawDisplayValue, original.rawDisplayUnit]
            .filter(value => value != null && value !== '').join(' ')}`));
        }
        tr.append(reading);
        tr.append(UI.cell(item.normalizedGText ?? item.normalizedG, 'num'));
        tr.append(UI.cell(
          `${UI.fmtNumber(item.lowerLimitG, 4)}–${UI.fmtNumber(item.upperLimitG, 4)}`,
          'num subtle'));
        const judge = UI.el('td');
        if (changeLabel) {
          const marker = UI.badge(changeLabel, 'red');
          marker.title = `更正后判定：${item.judgementLabel || (item.judgement === 'pass' ? '合格' : '待判定')}`;
          judge.append(marker);
          if (item.judgement === 'fail') judge.append(UI.badge('不合格', 'red'));
        } else {
          judge.append(judgeBadge(item.judgement, item.judgementLabel));
        }
        if (currentManual?.reason) {
          judge.append(UI.el('p', 'measurement-change-reason', `修改原因：${currentManual.reason}`));
        }
        if (!changeLabel && item.needsReview) {
          judge.append(UI.badge(item.anomalies && item.anomalies.includes('low_confidence')
            ? '低置信待核对' : '待核对', 'amber'));
        } else if (!changeLabel && item.reviewedAt) {
          const reviewed = UI.el('span', 'review-mark', '已人工核对');
          reviewed.title = `核对时间：${UI.fmtDateTime(item.reviewedAt)}${item.reviewNote ? ' · ' + item.reviewNote : ''}`;
          judge.append(reviewed);
        }
        tr.append(judge);

        const seek = UI.el('td');
        if (videoEl && item.videoOffsetSec !== null
            && item.videoOffsetSec !== undefined) {
          seek.append(UI.button('定位', {
            small: true,
            title: `跳到视频 ${fmtOffset(item.videoOffsetSec)}`,
            onClick: () => {
              videoEl.currentTime = Number(item.videoOffsetSec);
              videoEl.play().catch(() => {});
              videoEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
            },
          }));
        } else {
          seek.textContent = showVideoOffset ? fmtOffset(item.videoOffsetSec) : '—';
        }
        tr.append(seek);
        tbody.append(tr);
      });
    });

    return wrap;
  }

  const VERSION_FIELDS = {
    status: ['记录状态', { draft: '草稿', pending_review: '待复核', confirmed: '已确认', rejected: '已退回' }],
    record_no: ['记录编号'],
    overall: ['校验结论', { pass: '合格', fail: '不合格', undetermined: '待判定', None: '待判定' }],
    remark: ['备注'],
    cleanliness: ['清洁', { ok: '正常', abnormal: '异常' }],
    levelStatus: ['水平调节', { ok: '正常', abnormal: '异常' }, 'level_status'],
    innerCalibResult: ['内部校正', { pass: '合格', fail: '不合格', na: '不适用' }, 'inner_calib_result'],
    outerCalibResult: ['外部校验', { pass: '合格', fail: '不合格', na: '不适用' }, 'outer_calib_result'],
    abnormalNote: ['异常说明', null, 'abnormal_note'],
  };
  const VERSION_NOTES = {
    edit: '修改说明',
    confirm: '复核意见',
    reject: '退回原因',
    correct: '更正说明',
  };
  const MEASUREMENT_VERSION_FIELDS = {
    reading: '屏显示值',
    normalized: '换算示值',
    precision: '小数位数',
    offset: '视频取值位置',
    time: '测量时间',
    judgement: '单次判定',
    reviewed: '核对状态',
    reviewedAt: '核对时间',
  };

  function readVersionValue(value) {
    if (!value) return {};
    if (value.startsWith('remark=')) return { remark: value.slice(7) };
    if (value.startsWith('status=')) {
      const fields = new URLSearchParams(value.replaceAll(';', '&'));
      return Object.fromEntries(fields);
    }
    try {
      const decoded = JSON.parse(value);
      return decoded && typeof decoded === 'object' ? decoded : {};
    } catch (_) {
      return {};
    }
  }

  function sameReading(before, after) {
    return before.rawDisplayValue === after.rawDisplayValue
      && before.rawDisplayUnit === after.rawDisplayUnit;
  }

  function manualMeasurementChanges(versions, operatorId) {
    const changes = new Map();
    if (!operatorId) return changes;
    (versions || []).forEach(version => {
      if (version.change_type !== 'edit' || version.changed_by !== operatorId) return;
      const before = readVersionValue(version.before_value);
      const after = readVersionValue(version.after_value);
      if (!Array.isArray(before) || !Array.isArray(after)) return;
      const previous = new Map(before.map(row => [row.seq, row]));
      after.forEach(row => {
        const saved = previous.get(row.seq);
        const candidate = !saved && readVersionValue(row.original_json).candidate;
        const original = saved
          ? { rawDisplayValue: saved.raw_display_value, rawDisplayUnit: saved.raw_display_unit }
          : candidate ? { rawDisplayValue: candidate.display_value, rawDisplayUnit: candidate.display_unit } : null;
        const reading = { rawDisplayValue: row.raw_display_value, rawDisplayUnit: row.raw_display_unit };
        if (original && sameReading(original, reading)) return;
        changes.set(row.seq, {
          before: original, after: reading,
          label: original ? '人工修正' : '人工补录',
          reason: version.reason || row.review_note,
        });
      });
    });
    return changes;
  }

  function addVersionChange(list, label, before, after) {
    if (after === undefined || before === after) return;
    const value = after === null || after === '' ? '未填写' : after;
    const previous = before === null || before === '' ? '未填写' : before;
    const li = UI.el('li');
    li.append(UI.el('b', null, label),
      UI.el('span', null, before === undefined ? value : `${previous} → ${value}`));
    list.append(li);
  }

  function versionMeasurementValues(row) {
    if (!row) return {};
    const raw = row.rawDisplayValue ?? row.raw_display_value;
    const unit = row.rawDisplayUnit ?? row.raw_display_unit;
    const offset = row.videoOffsetSec ?? row.video_offset_sec;
    const time = row.measuredAt ?? row.measured_at;
    const normalized = row.normalizedGText ?? row.normalizedG ?? row.normalized_g;
    const reviewedAt = row.reviewedAt ?? row.reviewed_at;
    return {
      reading: raw != null && raw !== '' ? [raw, unit].filter(Boolean).join(' ') : null,
      normalized: normalized == null || normalized === '' ? undefined : `${normalized} g`,
      precision: row.decimalPlaces ?? row.decimal_places,
      offset: offset != null && offset !== '' ? `${offset} 秒` : null,
      time: time ? UI.fmtDateTime(time) : null,
      judgement: VERSION_FIELDS.overall[1][row.judgement],
      reviewed: ('reviewedAt' in row || 'reviewed_at' in row)
        ? (reviewedAt ? '已人工核对' : '未人工核对') : undefined,
      reviewedAt: reviewedAt ? UI.fmtDateTime(reviewedAt) : undefined,
    };
  }

  function appendMeasurementChanges(container, before, after) {
    const previous = new Map(before.map(row => [Number(row.seq), row]));
    const updated = new Map(after.map(row => [Number(row.seq), row]));
    updated.forEach((row, seq) => {
      const oldRow = previous.get(seq);
      const oldValues = versionMeasurementValues(oldRow);
      const values = versionMeasurementValues(row);
      const fields = UI.el('ul', 'version-changes');
      Object.entries(MEASUREMENT_VERSION_FIELDS).forEach(([key, label]) => {
        if (values[key] == null && !oldRow) return;
        const old = oldValues[key] ?? (oldRow && values[key] !== undefined ? null : undefined);
        addVersionChange(fields, label, old, values[key]);
      });
      if (!fields.childElementCount) return;
      const nominal = row.nominalG ?? row.nominal_g ?? oldRow?.nominalG ?? oldRow?.nominal_g;
      const repeat = row.repeatIndex ?? row.repeat_index ?? oldRow?.repeatIndex ?? oldRow?.repeat_index;
      const group = UI.el('section', 'version-measurement');
      group.append(UI.el('b', null, `第 ${seq} 次测量`
        + (nominal != null ? ` · ${nominal} g 砝码` : '')
        + (repeat != null ? ` · 组内第 ${repeat} 次` : '')), fields);
      container.append(group);
    });
  }

  function appendVersionOutcome(list, before, after) {
    const outcomes = VERSION_FIELDS.overall[1];
    addVersionChange(list, '校验结论', outcomes[before.overallResult] || '待判定',
      outcomes[after.overallResult] || '待判定');
    const release = { usable: '可使用', unusable: '不可使用' };
    addVersionChange(list, '放行结论', release[before.releaseStatus] || '待判定',
      release[after.releaseStatus] || '待判定');
  }

  function historicalGroups(rows) {
    const groups = new Map();
    rows.slice().sort((a, b) => a.seq - b.seq).forEach((row) => {
      const nominalG = row.nominalG ?? row.nominal_g;
      if (!groups.has(nominalG)) groups.set(nominalG, { nominalG, items: [] });
      groups.get(nominalG).items.push({
        ...row,
        rawDisplayValue: row.rawDisplayValue ?? row.raw_display_value,
        rawDisplayUnit: row.rawDisplayUnit ?? row.raw_display_unit,
        normalizedG: row.normalizedG ?? row.normalized_g,
        measuredAt: row.measuredAt ?? row.measured_at,
        videoOffsetSec: row.videoOffsetSec ?? row.video_offset_sec,
        lowerLimitG: row.lowerLimitG ?? row.lower_limit_g,
        upperLimitG: row.upperLimitG ?? row.upper_limit_g,
        reviewedAt: row.reviewedAt ?? row.reviewed_at,
        needsReview: row.needsReview ?? Boolean(row.needs_review && !row.reviewed_at),
      });
    });
    return Array.from(groups.values());
  }

  async function versionMeasurements(data, version, after, getSaved) {
    const number = Number(version.version_no);
    if (Array.isArray(after)) return { rows: after };
    if (data.record.revisions?.some(item => Number(item.versionNo) === number)
        || Array.isArray(after.measurements)) {
      const saved = await getSaved(number);
      if (Array.isArray(saved?.measurements)) return { rows: saved.measurements, record: saved.record };
    }
    // Before the next measurement edit, these values still belong to this version.
    const next = (data.record.versions || []).find((item) => {
      if (Number(item.version_no) <= number) return false;
      const values = readVersionValue(item.after_value);
      return Array.isArray(values) || Array.isArray(values.measurements);
    });
    const unchangedArchive = data.record.revisions?.find((item) => Number(item.versionNo) > number
      && (!next || Number(item.versionNo) < Number(next.version_no)));
    if (unchangedArchive) {
      const saved = await getSaved(Number(unchangedArchive.versionNo));
      if (Array.isArray(saved?.measurements)) return { rows: saved.measurements };
    }
    if (next) {
      const before = readVersionValue(next.before_value);
      if (Array.isArray(before)) return { rows: before };
      const saved = await getSaved(Number(next.version_no) - 1);
      return { rows: Array.isArray(saved?.measurements) ? saved.measurements : null };
    }
    return { rows: (data.measurements || []).filter(item => !item.isPrefilled) };
  }

  function openVersionDetails(data, version, after, changes, measurementChanges, getSaved) {
    const { record } = data;
    const content = UI.el('div', 'version-popup');
    const sections = UI.el('div', 'version-popup-sections');
    const statuses = VERSION_FIELDS.status[1];
    const operation = UI.kvGrid([
      ['操作人', version.changed_by_name || '未记录'],
      ['操作时间', UI.fmtDateTime(version.changed_at)],
      ['版本状态', statuses[after.status] || '未记录'],
      ['版本校验结论', '正在读取…'],
    ]);
    const result = operation.querySelector('div:last-child dd');
    content.append(recordMeta(record), operation);
    if (changes.childElementCount || measurementChanges.childElementCount || Array.isArray(after.measurements) || version.reason) {
      const changeSection = UI.el('details', 'change-details version-popup-changes');
      changeSection.open = !measurementChanges.childElementCount && !Array.isArray(after.measurements);
      changeSection.append(UI.el('summary', null, '当次变更内容'));
      if (version.reason) {
        const note = UI.el('p', 'version-note');
        note.append(UI.el('b', null, VERSION_NOTES[version.change_type] || '操作说明'),
          UI.el('span', null, version.reason));
        changeSection.append(note);
      }
      if (changes.childElementCount) changeSection.append(changes.cloneNode(true));
      if (measurementChanges.childElementCount) changeSection.append(measurementChanges);
      content.append(changeSection);
      if (Array.isArray(after.measurements)) {
        const correction = UI.el('div', 'version-measurements');
        correction.append(UI.el('p', 'subtle', '正在读取更正前后的正式版本…'));
        changeSection.append(correction);
        Promise.all([getSaved(Number(version.version_no) - 1), getSaved(Number(version.version_no))])
          .then(([before, updated]) => {
            correction.replaceChildren();
            if (Array.isArray(before?.measurements) && Array.isArray(updated?.measurements)) {
              const outcomes = UI.el('ul', 'version-changes');
              appendVersionOutcome(outcomes, before.record || {}, updated.record || {});
              if (outcomes.childElementCount) correction.append(outcomes);
              appendMeasurementChanges(correction, before.measurements, updated.measurements);
            } else {
              correction.append(UI.el('p', 'subtle', '以下为该次保存的更正内容。'));
              appendMeasurementChanges(correction, [], after.measurements);
            }
            if (!correction.childElementCount) correction.append(UI.el('p', 'subtle', '测量明细没有变化。'));
          });
      }
    }
    const measurementSection = UI.el('section', 'version-popup-section');
    measurementSection.append(UI.el('h3', null, '测量与判定'), sections);
    content.append(measurementSection);
    sections.append(UI.el('p', 'subtle', '正在读取该版本的测量明细…'));
    versionMeasurements(data, version, after, getSaved).then((history) => {
      sections.replaceChildren();
      const rows = history.rows?.filter(item => !item.isPrefilled);
      if (!rows) {
        result.textContent = '未留存';
        sections.append(UI.el('p', 'notice', '该版本未留存可核实的测量明细。'));
        return;
      }
      const complete = rows.length === 9 && rows.every(item => ['pass', 'fail'].includes(item.judgement));
      const overall = history.record ? history.record.overallResult
        : after.overall || (complete ? (rows.some(item => item.judgement === 'fail') ? 'fail' : 'pass') : null);
      result.replaceChildren(judgeBadge(overall));
      if (rows.length) {
        sections.append(UI.el('p', 'card-note', `已保存 ${rows.length}/9 次测量`),
          measurementTable(historicalGroups(rows), null, { showVideoOffset: true }));
      } else {
        sections.append(UI.el('p', 'card-note', '该版本尚未保存测量明细。'));
      }
    }).catch(() => {
      result.textContent = '读取失败';
      sections.replaceChildren(UI.el('p', 'notice is-error', '读取该版本失败，请关闭弹窗后重试。'));
    });
    return UI.dialog({
      title: `v${version.version_no} 详情 · ${record.recordNo}`,
      content,
      width: 'min(820px, 100%)',
    });
  }

  /** 版本痕迹（只追加）。 */
  function versionsTable(data) {
    const { record } = data;
    const saved = new Map();
    function getSaved(number) {
      if (!saved.has(number)) {
        const path = `/api/records/${encodeURIComponent(record.id)}/versions/${number}`;
        saved.set(number, UI.api(path).catch(() => {
          saved.delete(number);
          return null;
        }));
      }
      return saved.get(number);
    }
    const { wrap, tbody } = UI.table([
      { label: '版本', cls: 'num' },
      { label: '类型' },
      { label: '操作时间' },
      { label: '操作人' },
      { label: '变更内容' },
      { label: '操作' },
    ]);
    wrap.classList.add('version-table');
    (record.versions || []).forEach((version) => {
      const tr = UI.el('tr');
      tr.append(UI.cell(`v${version.version_no}`, 'num'));
      tr.append(UI.cell(version.changeLabel || '记录更新'));
      tr.append(UI.cell(UI.fmtDateTime(version.changed_at)));
      tr.append(UI.cell(version.changed_by_name || '未记录'));
      const detail = UI.el('td', 'version-detail');
      const before = readVersionValue(version.before_value);
      const after = readVersionValue(version.after_value);
      const changes = UI.el('ul', 'version-changes');
      Object.entries(VERSION_FIELDS).forEach(([key, [label, options, oldKey]]) => {
        if (!Object.hasOwn(after, key)) return;
        const old = before.extra?.[oldKey || key] ?? before[key];
        const oldText = options && old != null ? options[old] || '未记录' : old;
        const newText = options && after[key] != null ? options[after[key]] || '未记录' : after[key];
        addVersionChange(changes, label, oldText ?? (version.change_type === 'create' ? undefined : null), newText);
      });
      if (after.employeeNo) {
        const person = [after.operatorName, after.employeeNo].filter(Boolean).join(' · ');
        addVersionChange(changes, '人员核验', '未核验', `已核验（${person}）`);
      }
      if (version.reason) {
        const note = UI.el('p', 'version-note');
        note.append(UI.el('b', null, VERSION_NOTES[version.change_type] || '操作说明'),
          UI.el('span', null, version.reason));
        detail.append(note);
      }
      if (changes.childElementCount) detail.append(changes);
      const measurementChanges = UI.el('div', 'version-measurements');
      if (Array.isArray(after)) appendMeasurementChanges(measurementChanges, Array.isArray(before) ? before : [], after);
      const measurementCount = measurementChanges.childElementCount || after.measurements?.length || 0;
      if (measurementCount) detail.append(UI.el('span', 'subtle', `修改了 ${measurementCount} 次测量`));
      if (!detail.childElementCount) {
        detail.append(UI.el('span', 'subtle', '未记录具体变更内容'));
      }
      const actions = UI.el('td');
      actions.append(UI.button('查看详情', {
        small: true,
        title: `查看 v${version.version_no} 的测量结果与变更`,
        onClick: () => openVersionDetails(data, version, after, changes, measurementChanges.cloneNode(true), getSaved),
      }));
      tr.append(detail, actions);
      tbody.append(tr);
    });
    return wrap;
  }

  /** 确认复核（成功后返回 true）。 */
  async function confirmRecord(record) {
    const result = await UI.modal({
      title: `确认复核 ${record.recordNo}`,
      hint: '确认后记录将锁定，普通用户不能再修改；'
          + '后续更正须走受控更正流程。',
      submitText: '确认并锁定',
      fields: [...(record.collection?.timePending ? [{
        name: 'timeChecked', label: `手机开始时间 ${UI.fmtDateTime(record.videoStartedAt)}`,
        type: 'select', required: true, options: [
          { value: '', label: '请选择时间核对结果' },
          { value: 'checked', label: '已核对录像开始时间' },
        ],
      }] : []), {
        name: 'note', label: '复核意见（可选）', type: 'textarea', rows: 2,
        placeholder: '例如：测量明细与视频一致',
      }],
      onSubmit: async (values) => UI.api(
        `/api/records/${encodeURIComponent(record.id)}/confirm`,
        { method: 'POST', body: { versionNo: record.versionNo, note: values.note, collectionTimeChecked: values.timeChecked === 'checked' } }),
    });
    if (result) UI.toast(`已确认并锁定 ${record.recordNo}`, 'info');
    return Boolean(result);
  }

  /** 退回（必须填原因，成功后返回 true）。 */
  async function rejectRecord(record) {
    const result = await UI.modal({
      title: `退回 ${record.recordNo}`,
      hint: '退回必须填写原因。记录会恢复为可编辑状态，'
          + '本次退回保留版本痕迹与操作人员。',
      submitText: '退回',
      danger: true,
      fields: [{
        name: 'reason', label: '退回原因', type: 'textarea', rows: 3,
        required: true, placeholder: '例如：第 2 次示值与视频不一致',
      }],
      onSubmit: async (values) => {
        if (!values.reason || !values.reason.trim()) {
          throw new Error('退回必须填写原因');
        }
        return UI.api(`/api/records/${encodeURIComponent(record.id)}/reject`,
          { method: 'POST', body: { versionNo: record.versionNo, reason: values.reason } });
      },
    });
    if (result) UI.toast(`已退回 ${record.recordNo}`, 'warn');
    return Boolean(result);
  }

  global.Review = {
    STATUS_KIND, RESULT_KIND,
    statusBadge, resultBadge, judgeBadge,
    fmtNominal, fmtOffset, stepsBar, recordMeta, recordTitle,
    evidenceBar, openEvidence, measurementTable, versionsTable,
    manualMeasurementChanges,
    confirmRecord, rejectRecord,
  };
})(window);
