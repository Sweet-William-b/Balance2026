import 'package:flutter/material.dart';

import 'api.dart';
import 'record_video.dart';
import 'session.dart';
import 'widgets.dart';

const conditionLabels = {
  'cleaning_status': '清洁',
  'level_status': '水平',
  'internal_calibration_result': '内部校正',
  'external_calibration_result': '外部校验',
};

const conditionOptions = {
  'ok': '正常',
  'abnormal': '异常',
  'pass': '合格',
  'fail': '不合格',
  'na': '不适用',
};

bool canReview(Json record, String action) =>
    (record['review_actions'] as List? ?? []).contains(action) &&
    record['version_no'] is int;

bool requiresMeasurementReview(Json item) =>
    item['needs_review'] == true ||
    item['prefilled'] == true ||
    item['item_result'] == null ||
    item['measurement_time'] == null ||
    item['measurement_video_offset_s'] == null;

bool needsAbnormalNote(Json record, Iterable<Object?> conditions) =>
    conditions.any((value) => value == 'abnormal' || value == 'fail') ||
    record['overall_result'] == 'fail' ||
    (record['measurements'] as List? ?? [])
        .map(asJson)
        .any((m) => m['item_result'] == 'fail');

class RecordReviewEditor extends StatefulWidget {
  const RecordReviewEditor({
    super.key,
    required this.session,
    required this.record,
    required this.action,
    this.measurement,
  });

  final Session session;
  final Json record;
  final String action;
  final Json? measurement;

  @override
  State<RecordReviewEditor> createState() => _RecordReviewEditorState();
}

class _RecordReviewEditorState extends State<RecordReviewEditor> {
  final inputKey = GlobalKey<FormState>();
  late Json record;
  Json? measurement;
  late final TextEditingController value;
  late final TextEditingController offset;
  late final TextEditingController measuredAt;
  late final TextEditingController reason;
  late final Map<String, String?> conditions;
  String? unit;
  String? candidateId;
  String? error;
  bool busy = false;
  bool conflict = false;
  bool refreshed = false;

  String get id => record['record_id'].toString();
  int? get slot => widget.measurement?['measurement_seq'] as int?;

  @override
  void initState() {
    super.initState();
    record = widget.record;
    measurement = widget.measurement;
    value = TextEditingController(text: measurement?['raw_value']?.toString());
    offset = TextEditingController(
      text: measurement?['measurement_video_offset_s']?.toString(),
    );
    measuredAt = TextEditingController(
      text: measurement?['measurement_time']?.toString(),
    );
    reason = TextEditingController(
      text: widget.action == 'conditions'
          ? record['abnormal_note']?.toString()
          : null,
    );
    unit = measurement?['raw_unit']?.toString();
    if (unit != 'g' && unit != 'mg') unit = null;
    candidateId = measurement?['prefilled'] == true
        ? (measurement?['candidate_id']?.toString())
        : null;
    conditions = {
      for (final key in conditionLabels.keys) key: record[key]?.toString(),
    };
  }

  @override
  void dispose() {
    value.dispose();
    offset.dispose();
    measuredAt.dispose();
    reason.dispose();
    super.dispose();
  }

  bool get changedMeasurement {
    final m = measurement;
    return m?['prefilled'] == true ||
        value.text.trim() != (m?['raw_value']?.toString() ?? '') ||
        unit != m?['raw_unit'] ||
        double.tryParse(offset.text.trim()) !=
            double.tryParse(
              m?['measurement_video_offset_s']?.toString() ?? '',
            ) ||
        (record['video_started_at'] == null &&
            measuredAt.text.trim() !=
                (m?['measurement_time']?.toString() ?? '')) ||
        candidateId != null;
  }

  bool get needsReason =>
      widget.action == 'operator-verification' ||
      (widget.action == 'measurements' && changedMeasurement) ||
      (widget.action == 'conditions' &&
          needsAbnormalNote(record, conditions.values));

  String? validateReason(String? text) =>
      needsReason && ['', '无'].contains(text?.trim() ?? '') ? '请填写依据或说明' : null;

  Future<void> reload() async {
    setState(() => busy = true);
    try {
      final latest = await widget.session.api.get(
        '/records/${Uri.encodeComponent(id)}',
      );
      if (!mounted) return;
      setState(() {
        record = latest;
        if (slot != null) {
          measurement = (latest['measurements'] as List? ?? [])
              .map(asJson)
              .where((m) => m['measurement_seq'] == slot)
              .firstOrNull;
        }
        refreshed = true;
        conflict = false;
        error = null;
      });
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Json fields() {
    switch (widget.action) {
      case 'measurements':
        final changed = changedMeasurement;
        return {
          'measurements': [
            {
              'seq': measurement?['review_seq'] ?? slot,
              if (changed) ...{
                'rawDisplayValue': value.text.trim(),
                'rawDisplayUnit': unit,
                'videoOffsetSec': offset.text.trim(),
                'measuredAt': record['video_started_at'] == null
                    ? measuredAt.text.trim()
                    : null,
                if (candidateId != null) 'candidateId': candidateId,
              },
            },
          ],
          'reason': changed ? reason.text.trim() : '对照原始视频核对无误',
        };
      case 'conditions':
        return {...conditions, 'abnormal_note': reason.text.trim()};
      case 'operator-verification':
        return {
          'operator_id': asJson(record['operator_verification_option'])['id'],
          'reason': reason.text.trim(),
        };
      default:
        return {};
    }
  }

  Future<void> save() async {
    if (!inputKey.currentState!.validate() || busy) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final updated = await widget.session.api.updateRecord(
        id,
        widget.action,
        record['version_no'] as int,
        fields(),
      );
      if (mounted) Navigator.of(context).pop(updated);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        error = e.toString();
        conflict = e is ApiError && e.status == 409;
      });
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> evidence({required bool pick}) async {
    final uri = recordVideoUri(widget.session, id, record['video_url']);
    if (uri == null) return;
    final selected = await openRecordVideo(
      context,
      session: widget.session,
      uri: uri,
      start: videoPosition(offset.text) ?? Duration.zero,
      pickPosition: pick,
    );
    if (selected != null && mounted) {
      setState(() {
        offset.text = (selected.inMilliseconds / 1000).toStringAsFixed(3);
        candidateId = null;
      });
    }
  }

  List<Json> get candidates =>
      [
            for (final item in record['visual_candidates'] as List? ?? [])
              asJson(item),
            if (record['tail_measurement_candidate'] is Map)
              asJson(record['tail_measurement_candidate']),
          ]
          .where(
            (c) =>
                c['candidate_id'] != null &&
                c['display_value'] != null &&
                videoPosition(c['display_reading_timestamp']) != null,
          )
          .toList();

  Future<void> pickCandidate() async {
    final options = candidates;
    final row = await showModalBottomSheet<Json>(
      context: context,
      showDragHandle: true,
      builder: (context) => SafeArea(
        child: ListView.builder(
          itemCount: options.length,
          itemBuilder: (context, index) {
            final c = options[index];
            return ListTile(
              title: Text(
                "${c['display_value']} ${c['display_unit'] ?? '单位待核对'}",
              ),
              subtitle: Text(
                videoClock(videoPosition(c['display_reading_timestamp'])!),
              ),
              onTap: () => Navigator.pop(context, c),
            );
          },
        ),
      ),
    );
    if (row == null || !mounted) return;
    setState(() {
      value.text = row['display_value'].toString();
      final rawUnit = row['display_unit'];
      unit = rawUnit == 'mg' || rawUnit == 'g' ? rawUnit as String : null;
      offset.text = row['display_reading_timestamp'].toString();
      candidateId = row['candidate_id'].toString();
    });
  }

  Widget videoButton({required bool pick}) =>
      recordVideoUri(widget.session, id, record['video_url']) == null
      ? const Text('原视频暂不可用')
      : OutlinedButton.icon(
          onPressed: busy ? null : () => evidence(pick: pick),
          icon: const Icon(Icons.play_circle_outline),
          label: Text(pick ? '打开视频并定位' : '查看原视频'),
        );

  List<Widget> measurementFields() => [
    videoButton(pick: true),
    if (candidates.isNotEmpty)
      TextButton(
        onPressed: busy ? null : pickCandidate,
        child: const Text('选用识别候选'),
      ),
    const SizedBox(height: 12),
    Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Expanded(
          child: TextFormField(
            controller: value,
            enabled: !busy,
            maxLength: 32,
            decoration: const InputDecoration(labelText: '原始示值'),
            keyboardType: const TextInputType.numberWithOptions(
              decimal: true,
              signed: true,
            ),
            onChanged: (_) => setState(() {}),
            validator: (v) =>
                RegExp(r'^[+-]?\d+(\.\d+)?$').hasMatch(v?.trim() ?? '')
                ? null
                : '请输入示值',
          ),
        ),
        const SizedBox(width: 12),
        SizedBox(
          width: 104,
          child: DropdownButtonFormField<String>(
            key: ValueKey(unit),
            initialValue: unit,
            decoration: const InputDecoration(labelText: '单位'),
            items: const [
              DropdownMenuItem(value: 'g', child: Text('g')),
              DropdownMenuItem(value: 'mg', child: Text('mg')),
            ],
            onChanged: busy
                ? null
                : (v) => setState(() {
                    unit = v;
                  }),
            validator: (v) => v == null ? '请选择' : null,
          ),
        ),
      ],
    ),
    TextFormField(
      controller: offset,
      enabled: !busy,
      decoration: const InputDecoration(labelText: '视频位置（秒）'),
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      onChanged: (_) => setState(() => candidateId = null),
      validator: (v) => videoPosition(v?.trim()) == null ? '请输入有效的视频位置' : null,
    ),
    if (record['video_started_at'] == null) ...[
      const SizedBox(height: 12),
      TextFormField(
        controller: measuredAt,
        enabled: !busy,
        decoration: const InputDecoration(
          labelText: '测量时间',
          hintText: '2026-11-26T09:10:00+08:00',
        ),
        onChanged: (_) => setState(() {}),
        validator: (v) =>
            DateTime.tryParse(v?.trim() ?? '') == null ? '请输入有效的测量时间' : null,
      ),
    ],
  ];

  List<Widget> conditionFields() => [
    for (final entry in conditions.entries) ...[
      DropdownButtonFormField<String>(
        initialValue: conditionOptions.containsKey(entry.value)
            ? entry.value
            : null,
        decoration: InputDecoration(labelText: conditionLabels[entry.key]),
        items:
            (entry.key == 'cleaning_status' || entry.key == 'level_status'
                    ? ['ok', 'abnormal']
                    : ['pass', 'fail', 'na'])
                .map(
                  (code) => DropdownMenuItem(
                    value: code,
                    child: Text(conditionOptions[code]!),
                  ),
                )
                .toList(),
        onChanged: busy
            ? null
            : (value) => setState(() => conditions[entry.key] = value),
        validator: (v) => v == null ? '请选择' : null,
      ),
      const SizedBox(height: 12),
    ],
  ];

  String latestSummary() {
    if (slot != null) {
      return '电脑当前：${display(measurement?['raw_value'])} '
          '${display(measurement?['raw_unit'])} · '
          '${display(measurement?['measurement_video_offset_s'])} 秒';
    }
    if (widget.action == 'conditions') {
      final latest = conditionLabels.entries
          .map(
            (field) =>
                '${field.value} ${conditionOptions[record[field.key]] ?? '未填'}',
          )
          .join(' · ');
      final currentNote = record['abnormal_note'];
      return '电脑当前：$latest${currentNote == null ? '' : '\n异常说明：$currentNote'}';
    }
    return '已加载电脑版本 ${display(record['version_no'])}';
  }

  @override
  Widget build(BuildContext context) {
    final action = widget.action;
    final editable =
        canReview(record, action) && (slot == null || measurement != null);
    final title = switch (action) {
      'measurements' => '第 $slot 次核对',
      'conditions' => '使用前检查',
      'operator-verification' => '校验人员核验',
      _ => '提交复核',
    };
    final person = record['operator_verification_option'] as Map?;
    return PopScope(
      canPop: !busy,
      child: Scaffold(
        appBar: AppBar(
          leading: IconButton(
            tooltip: '返回',
            onPressed: busy ? null : () => Navigator.of(context).pop(),
            icon: const Icon(Icons.arrow_back),
          ),
          title: Text(title),
        ),
        body: SafeArea(
          child: Form(
            key: inputKey,
            child: ListView(
              padding: const EdgeInsets.all(20),
              children: [
                if (record['record_status'] == 'pending_review' && editable)
                  note('保存修改后，记录将退回草稿，请核对后重新提交。'),
                if (refreshed) note(latestSummary()),
                if (!editable) note('电脑上的状态已变化，本页输入仍可查看。'),
                if (action == 'measurements') ...measurementFields(),
                if (action == 'conditions') ...conditionFields(),
                if (action == 'operator-verification') ...[
                  Text(
                    "${display(person?['name'])} · 工号 ${display(person?['employeeNo'])}",
                  ),
                  videoButton(pick: false),
                ],
                if (action != 'submit' &&
                    (action != 'measurements' || needsReason)) ...[
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: reason,
                    enabled: !busy && editable,
                    maxLength: 1000,
                    minLines: 2,
                    maxLines: 4,
                    decoration: InputDecoration(
                      labelText: switch (action) {
                        'conditions' =>
                          needsReason ? '异常现象及处置（必填）' : '异常说明（选填）',
                        'operator-verification' => '人员核验依据（必填）',
                        _ => '修正原因（必填）',
                      },
                    ),
                    validator: validateReason,
                  ),
                ],
                if (action == 'submit') const Text('提交后，由复核人员在网页确认。'),
                if (error != null) ...[
                  const SizedBox(height: 12),
                  note(error!, error: true),
                  if (conflict)
                    OutlinedButton(
                      onPressed: busy ? null : reload,
                      child: const Text('对照最新记录 · 保留本页输入'),
                    ),
                ],
                const SizedBox(height: 16),
                if (busy) const LinearProgressIndicator(),
                FilledButton(
                  onPressed: busy || conflict || !editable ? null : save,
                  child: Text(switch (action) {
                    'measurements' => changedMeasurement ? '保存修正' : '确认本次读数',
                    'submit' => '确认提交',
                    _ => '保存',
                  }),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
