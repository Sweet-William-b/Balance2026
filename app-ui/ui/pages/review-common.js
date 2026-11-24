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
  function measurementTable(groups, videoEl) {
    const { wrap, tbody } = UI.table([
      { label: '次序', cls: 'num' },
      { label: '测量时间' },
      { label: '原始示值', cls: 'num' },
      { label: '判定值 g', cls: 'num' },
      { label: '允许范围 g', cls: 'num' },
      { label: '判定' },
      { label: '视频' },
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
        tr.append(UI.cell(String(item.seq).padStart(2, '0'), 'num'));
        tr.append(UI.cell(item.measuredAt
          ? UI.fmtClock(item.measuredAt)
          : `视频 ${fmtOffset(item.videoOffsetSec)}`));
        tr.append(UI.cell(`${item.rawDisplayValue} ${item.rawDisplayUnit}`,
          'num strong'));
        tr.append(UI.cell(item.normalizedGText ?? item.normalizedG, 'num'));
        tr.append(UI.cell(
          `${UI.fmtNumber(item.lowerLimitG, 4)}–${UI.fmtNumber(item.upperLimitG, 4)}`,
          'num subtle'));
        const judge = UI.el('td');
        judge.append(judgeBadge(item.judgement, item.judgementLabel));
        const range = item.rangeObservation;
        if (range?.mismatch) {
          const basis = range.basis === 'configured' ? '台账' : '最小可用量程估算';
          judge.append(UI.el('div', 'card-note',
            `量程待核对（${basis}） · ${range.expectedMaxG} g 预期 ${range.expectedDivisionMg} mg，画面推算 ${range.displayDivisionMg} mg`));
        }
        const frame = item.videoObservation;
        if (frame) {
          const details = [];
          if (frame.intervalSeconds != null) details.push(`稳定区间 ${frame.intervalSeconds} 秒`);
          if (frame.displaySeconds != null) details.push(`同一示值 ${Number(frame.displaySeconds).toFixed(1)} 秒`);
          if (frame.unitSource === 'recent_same_roi') details.push('本帧单位待核对');
          else if (frame.unitSource && frame.unitSource !== 'unknown') details.push('识别到单位');
          if (frame.unstableSymbolObserved) details.push('OCR 观察到 °，请核对设备稳定标志');
          else if (frame.configuredMarker === 'degree_disappears') details.push('请回看 ° 是否消失');
          if (frame.configuredMarker === 'unit_visible' && (!frame.unitSource || frame.unitSource === 'unknown')) {
            details.push('请回看本帧是否已显示单位');
          }
          if (details.length) judge.append(UI.el('div', 'card-note', details.join(' · ')));
        }
        if (item.needsReview) {
          judge.append(UI.badge(item.anomalies && item.anomalies.includes('low_confidence')
            ? '低置信待核对' : '待核对', 'amber'));
        } else if (item.reviewedAt) {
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
          seek.textContent = '—';
        }
        tr.append(seek);
        tbody.append(tr);
      });
    });

    return wrap;
  }

  /** 版本痕迹（只追加）。 */
  function versionsTable(versions) {
    const { wrap, tbody } = UI.table([
      { label: '版本', cls: 'num' },
      { label: '类型' },
      { label: '时间' },
      { label: '说明' },
    ]);
    (versions || []).forEach((version) => {
      const tr = UI.el('tr');
      tr.append(UI.cell(`v${version.version_no}`, 'num'));
      tr.append(UI.cell(version.changeLabel || version.change_type));
      tr.append(UI.cell(UI.fmtDateTime(version.changed_at)));
      const detail = UI.el('td', 'version-detail');
      detail.append(UI.el('span', null, version.reason || version.changeLabel || '记录状态更新'));
      if (version.retakeSeqs?.length) {
        detail.append(UI.el('p', 'card-note', `重测第 ${version.retakeSeqs.join('、')} 次，原尝试保存在修改前记录。`));
      }
      if (version.before_value || version.after_value) {
        const changes = UI.el('details', 'change-details');
        changes.append(UI.el('summary', null, '查看变更'));
        [['修改前', version.before_value], ['修改后', version.after_value]].forEach(([label, value]) => {
          if (!value) return;
          const section = UI.el('div'); section.append(UI.el('b', null, label));
          let text = value;
          try { text = JSON.stringify(JSON.parse(value), null, 2); } catch (_) { /* 状态流转保留原文 */ }
          section.append(UI.el('pre', 'change-value', text)); changes.append(section);
        });
        detail.append(changes);
      }
      tr.append(detail);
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
        { method: 'POST', body: { note: values.note, collectionTimeChecked: values.timeChecked === 'checked' } }),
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
          { method: 'POST', body: { reason: values.reason } });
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
    confirmRecord, rejectRecord,
  };
})(window);
