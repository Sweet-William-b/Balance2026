import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:uuid/uuid.dart';
import 'api.dart';
import 'session.dart';
import 'screens.dart';
import 'widgets.dart';
import 'collection_draft.dart';

String isoOffset(DateTime value) {
  if (value.isUtc) return value.toIso8601String();
  final o = value.timeZoneOffset;
  String two(int v) => v.abs().toString().padLeft(2, '0');
  return '${value.toIso8601String()}${o.isNegative ? '-' : '+'}${two(o.inHours)}:${two(o.inMinutes.remainder(60))}';
}

class UploadScreen extends StatefulWidget {
  const UploadScreen({super.key, required this.session, this.initialSource});
  final Session session;
  final ImageSource? initialSource;
  @override
  State<UploadScreen> createState() => _UploadState();
}

class _UploadState extends State<UploadScreen> {
  final department = TextEditingController();
  List<Json> balances = [], weights = [];
  Json? policy;
  String? balance, weight, error, path, filename, requestId, fingerprint;
  DateTime? start;
  bool loading = true, busy = false, picking = false, confirmed = false;
  bool initialPickerHandled = false, restoredDraft = false;
  double? progress;
  int? bytes, duration;
  CancelToken? cancel;
  late final String draftKey = collectionDraftKey(widget.session);
  @override
  void initState() {
    super.initState();
    init();
  }

  @override
  void dispose() {
    cancel?.cancel();
    department.dispose();
    super.dispose();
  }

  Future<void> init() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final saved = prefs.getString(draftKey);
      if (saved != null) {
        final d = asJson(jsonDecode(saved));
        if (await File(d['path']).exists()) {
          restoredDraft = true;
          path = d['path'];
          filename = d['filename'];
          balance = d['balance'];
          weight = d['weight'];
          start = DateTime.tryParse(d['start'] ?? '');
          department.text = d['department'] ?? '';
          requestId = d['request_id'];
          fingerprint = d['fingerprint'];
          confirmed = d['confirmed'] == true;
          bytes = await File(path!).length();
          duration = await videoDuration(path!);
        }
      }
      final lost = await ImagePicker().retrieveLostData();
      if (lost.exception != null) {
        error = '上次视频选择未完成，请重新选择视频';
      }
      if (lost.files?.isNotEmpty == true) {
        await accept(lost.files!.first);
      }
      if (!initialPickerHandled &&
          widget.initialSource == ImageSource.gallery &&
          mounted) {
        initialPickerHandled = true;
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted && !picking && !busy) pick(widget.initialSource!);
        });
      }
      final data = await Future.wait([
        widget.session.api.get('/balances'),
        widget.session.api.get('/weight-sets'),
        widget.session.api.get('/upload-policy'),
      ]);
      if (!mounted) return;
      balances = asItems(data[0]);
      weights = asItems(data[1]);
      policy = data[2];
      if (!balances.any((b) => b['id'] == balance)) balance = null;
      if (!weights.any((w) => w['id'] == weight)) weight = null;
    } catch (e) {
      if (mounted) error = problem(e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  List<num> suggestedNominals(Json selected, String? setId) {
    final used = (selected['used_nominals_g'] as List? ?? []).whereType<num>();
    final ranges = asItems({'items': selected['ranges'] as List? ?? []});
    final byRange = {
      for (final range in ranges)
        if (range['weight_set_id'] == null || range['weight_set_id'] == setId)
          ...(range['nominals_g'] as List? ?? []).whereType<num>(),
    };
    final amounts = byRange.length == 3 ? byRange : used.toSet();
    if (amounts.length != 3) return [];
    return amounts.toList()..sort((a, b) => b.compareTo(a));
  }

  String? weightHint() {
    final selected = balances.where((b) => b['id'] == balance).firstOrNull;
    final kit = weights.where((w) => w['id'] == weight).firstOrNull;
    if (selected == null || kit == null) return null;
    final nominal = suggestedNominals(selected, weight);
    final expired = kit['calibration_expired'] == true ? ' · 校准已过期' : '';
    if (nominal.isEmpty) return '请按台账核对本次砝码规格$expired';
    final amounts = nominal.map((value) => '$value g').join('、');
    final available = kit['nominals_g'] as List?;
    if (available != null && !nominal.every(available.contains)) {
      return '套装缺少规定规格，请重新选择。应使用 $amounts';
    }
    return '取用 $amounts$expired';
  }

  Future<int?> videoDuration(String file) async => await const MethodChannel(
    'cn.group6.balance_mobile/video',
  ).invokeMethod<int>('duration', {'path': file});

  Future<void> keepDraft() async {
    if (path == null) return;
    try {
      await save();
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text('已暂存，可在首页继续上次采集')));
        Navigator.of(context).pop();
      }
    } catch (_) {
      if (mounted) setState(() => error = '保存采集信息失败，请留在本页重试');
    }
  }

  Future<void> save() async {
    if (path == null) return;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
      draftKey,
      jsonEncode({
        'path': path,
        'filename': filename,
        'balance': balance,
        'weight': weight,
        'start': start?.toIso8601String(),
        'department': department.text.trim(),
        'request_id': requestId,
        'fingerprint': fingerprint,
        'confirmed': confirmed,
      }),
    );
  }

  Future<void> accept(XFile file) async {
    final dir = await getApplicationSupportDirectory();
    final extension = file.name.contains('.')
        ? file.name.split('.').last.toLowerCase()
        : 'mp4';
    final target = File('${dir.path}/upload_${const Uuid().v4()}.$extension');
    await File(file.path).copy(target.path);
    final selectedDuration = await videoDuration(target.path);
    if (selectedDuration == null || selectedDuration <= 0) {
      await target.delete();
      throw const ApiError('无法读取该视频，请选择能正常播放的完整视频');
    }
    final selectedBytes = await target.length();
    final recordedAt = await const MethodChannel(
      'cn.group6.balance_mobile/video',
    ).invokeMethod<String>('recordedAt', {'path': target.path});
    final old = path;
    path = target.path;
    filename = file.name;
    final suggested = DateTime.tryParse(recordedAt ?? '')?.toLocal();
    start =
        suggested != null &&
            suggested.year >= 2000 &&
            !suggested.isAfter(DateTime.now())
        ? suggested
        : null;
    bytes = selectedBytes;
    duration = selectedDuration;
    requestId = null;
    fingerprint = null;
    confirmed = false;
    await save();
    if (old != null && old != path) {
      try {
        final f = File(old);
        if (await f.exists()) await f.delete();
      } catch (_) {
        // The saved draft remains valid if obsolete cache cleanup fails.
      }
    }
  }

  Future<void> pick(ImageSource source) async {
    setState(() {
      picking = true;
      error = null;
    });
    try {
      if (path != null) {
        final replace = await showDialog<bool>(
          context: context,
          builder: (context) => AlertDialog(
            title: const Text('替换当前视频？'),
            content: const Text(
              '当前视频尚未确认上传完成。选用新视频后，它会替换本次采集的视频；若取消拍摄或选择，原视频仍会保留。',
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context, false),
                child: const Text('保留原视频'),
              ),
              FilledButton(
                onPressed: () => Navigator.pop(context, true),
                child: const Text('继续替换'),
              ),
            ],
          ),
        );
        if (!mounted || replace != true) return;
      }
      final f = await ImagePicker().pickVideo(source: source);
      if (f != null) {
        await accept(f);
      }
    } catch (e) {
      if (mounted) {
        setState(
          () => error = e is PlatformException
              ? '无法读取视频：${e.message ?? e.code}'
              : problem(e),
        );
      }
    } finally {
      if (mounted) setState(() => picking = false);
    }
  }

  Future<void> chooseTime() async {
    final now = DateTime.now();
    final date = await showDatePicker(
      context: context,
      initialDate: start != null && start!.year >= 2000 && !start!.isAfter(now)
          ? start!
          : now,
      firstDate: DateTime(2000),
      lastDate: now,
    );
    if (date == null || !mounted) return;
    var timeText = (start ?? now).toString().substring(11, 19);
    final formKey = GlobalKey<FormState>();
    final value = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('拍摄开始时间'),
        content: Form(
          key: formKey,
          child: TextFormField(
            initialValue: timeText,
            onChanged: (value) => timeText = value,
            keyboardType: TextInputType.datetime,
            autofocus: true,
            decoration: const InputDecoration(
              labelText: '时:分:秒',
              hintText: '09:30:05',
            ),
            validator: (value) =>
                RegExp(
                  r'^([01]\d|2[0-3]):[0-5]\d:[0-5]\d$',
                ).hasMatch(value?.trim() ?? '')
                ? null
                : '请填写有效的时:分:秒',
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () {
              if (formKey.currentState!.validate()) {
                Navigator.pop(context, timeText.trim());
              }
            },
            child: const Text('确定'),
          ),
        ],
      ),
    );
    if (value == null || !mounted) return;
    final parts = value.split(':').map(int.parse).toList();
    setState(() {
      start = DateTime(
        date.year,
        date.month,
        date.day,
        parts[0],
        parts[1],
        parts[2],
      );
      confirmed = false;
    });
    await save();
  }

  String? validate() {
    if (!widget.session.canUpload) return '当前账号没有上传权限';
    if (policy == null) return '请先加载电脑上传规则';
    if (path == null) return '请拍摄或选择完整视频';
    if (balance == null || weight == null) return '请选择天平和砝码组';
    final selectedBalance = balances.firstWhere((b) => b['id'] == balance);
    final selectedKit = weights.firstWhere((w) => w['id'] == weight);
    final available = selectedKit['nominals_g'] as List?;
    if (available != null &&
        !suggestedNominals(selectedBalance, weight).every(available.contains)) {
      return '所选套装缺少规定的砝码规格，请重新选择';
    }
    if (department.text.trim().isEmpty) return '请填写使用部门';
    if (start == null || !confirmed) return '请填写并确认视频开始时间';
    if (start!.isAfter(DateTime.now())) return '视频开始时间不能晚于当前时间';
    final exts = policy!['allowed_extensions'] as List?;
    final ext = filename!.split('.').last.toLowerCase();
    if (exts == null ||
        !exts
            .map((e) => e.toString().toLowerCase().replaceFirst('.', ''))
            .contains(ext)) {
      return '该视频格式不在电脑允许范围';
    }
    final max = policy!['max_file_size_bytes'];
    if (max is num && bytes! > max) return '视频超过电脑允许的文件大小';
    final limit = policy!['max_duration_seconds'];
    if (limit is num && (duration == null || duration! > limit * 1000)) {
      return duration == null ? '无法读取视频时长，请重新选择有效视频' : '视频超过电脑允许的时长';
    }
    if (duration == null || duration! <= 0) return '无法读取有效视频，请重新选择';
    return null;
  }

  Future<void> submit() async {
    FocusScope.of(context).unfocus();
    final issue = validate();
    if (issue != null) {
      setState(() => error = issue);
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(issue)));
      return;
    }
    final fields = <String, dynamic>{
      'balance_id': balance,
      'weight_set_id': weight,
      'video_start_time': isoOffset(start!),
      'department': department.text.trim(),
      'source': 'mobile',
    };
    final current = jsonEncode({'path': path, ...fields});
    if (fingerprint != current) {
      requestId = const Uuid().v4();
      fingerprint = current;
    }
    fields['client_request_id'] = requestId;
    setState(() {
      busy = true;
      progress = 0;
      error = null;
    });
    cancel = CancelToken();
    try {
      await save();
      final result = await widget.session.api.upload(
        file: File(path!),
        filename: filename!,
        fields: fields,
        cancelToken: cancel!,
        onProgress: (sent, total) {
          if (mounted) {
            setState(() => progress = total > 0 ? sent / total : null);
          }
        },
      );
      if (result['task_id'] == null) throw const ApiError('电脑未返回任务编号，请保留视频重试');
      try {
        final prefs = await SharedPreferences.getInstance();
        await prefs.remove(draftKey);
        await File(path!).delete();
      } catch (_) {
        // The accepted task remains valid even if local cache cleanup fails.
      }
      path = null;
      if (!mounted) return;
      setState(() => busy = false);
      await Navigator.of(context).pushReplacement(
        MaterialPageRoute<void>(
          builder: (_) => TaskScreen(
            session: widget.session,
            id: result['task_id'].toString(),
          ),
        ),
      );
    } catch (e) {
      if (mounted) {
        setState(() => error = '${problem(e)}\n视频已保留，可重试本次上传。');
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(problem(e))));
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void showHelp() => showDialog<void>(
    context: context,
    builder: (context) => AlertDialog(
      title: const Text('拍摄说明'),
      content: SingleChildScrollView(
        child: Text(
          '先固定手机，让秤盘和显示屏同时入镜。拍清人员编号卡和天平编号卡，从清零起连续录下三组各三次测量。\n\n核对实际拍摄开始时间，精确到秒。视频自带时间仅供参考。${policy == null ? '' : '\n\n支持格式：${(policy!['allowed_extensions'] as List? ?? []).join('、')}\n文件大小：${policy!['max_file_size_bytes'] == null ? '未限制' : '${((policy!['max_file_size_bytes'] as num) / 1024 / 1024).toStringAsFixed(0)} MB 以内'}'}',
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('知道了'),
        ),
      ],
    ),
  );

  Widget actions() => Material(
    color: Colors.white,
    child: SafeArea(
      top: false,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 12, 20, 12),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (busy) ...[
              LinearProgressIndicator(value: progress),
              gap(8),
              Text(
                progress == 1
                    ? '视频已发送，等待电脑确认…'
                    : '正在上传${progress == null ? '' : ' ${(progress! * 100).toStringAsFixed(0)}%'}',
              ),
              TextButton(
                onPressed: () => cancel?.cancel(),
                child: const Text('取消上传'),
              ),
            ],
            Row(
              children: [
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: busy || picking || path == null
                        ? null
                        : keepDraft,
                    icon: const Icon(Icons.save_outlined, size: 20),
                    label: const Text('暂存'),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  flex: 2,
                  child: FilledButton.icon(
                    onPressed: busy || picking || loading || policy == null
                        ? null
                        : submit,
                    icon: const Icon(Icons.cloud_upload_outlined, size: 20),
                    label: Text(busy ? '正在上传…' : '上传到电脑'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    ),
  );

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !busy && !picking,
    onPopInvokedWithResult: (didPop, result) {
      if (didPop) {
        save();
      }
    },
    child: Scaffold(
      appBar: AppBar(
        title: const Text('采集信息'),
        actions: [
          IconButton(
            onPressed: showHelp,
            tooltip: '拍摄说明',
            icon: const Icon(Icons.help_outline),
          ),
        ],
      ),
      bottomNavigationBar: actions(),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
        children: [
          if (restoredDraft) ...[
            const Text(
              '已恢复暂存',
              style: TextStyle(fontSize: 12, color: Color(0xff64748b)),
            ),
            gap(8),
          ],
          if (loading) const LinearProgressIndicator(),
          if (error != null) ...[note(error!, error: true), gap()],
          if (!loading && policy == null)
            OutlinedButton(
              onPressed: () {
                setState(() {
                  loading = true;
                  error = null;
                });
                init();
              },
              child: const Text('重新加载上传规则'),
            ),
          DropdownButtonFormField<String>(
            key: ValueKey('balance$balance${balances.length}'),
            initialValue: balances.any((b) => b['id'].toString() == balance)
                ? balance
                : null,
            isExpanded: true,
            decoration: InputDecoration(
              labelText: '天平',
              isDense: true,
              contentPadding: const EdgeInsets.symmetric(
                horizontal: 12,
                vertical: 14,
              ),
              helperText: balances.isEmpty && balance != null
                  ? '已保存编号：$balance；连接电脑后核对'
                  : null,
            ),
            items: [
              for (final b in balances)
                DropdownMenuItem(
                  value: b['id'].toString(),
                  child: Text(display(b['name'])),
                ),
            ],
            onChanged: busy
                ? null
                : (v) {
                    setState(() {
                      balance = v;
                      final selected = balances.firstWhere((b) => b['id'] == v);
                      final defaultSet = selected['default_weight_set_id'];
                      weight = weights.any((w) => w['id'] == defaultSet)
                          ? defaultSet as String
                          : null;
                      department.text =
                          selected['department']?.toString() ?? department.text;
                    });
                    save();
                  },
          ),
          gap(12),
          DropdownButtonFormField<String>(
            key: ValueKey('weight$weight${weights.length}'),
            initialValue: weights.any((w) => w['id'].toString() == weight)
                ? weight
                : null,
            isExpanded: true,
            decoration: InputDecoration(
              labelText: '砝码套装',
              isDense: true,
              contentPadding: const EdgeInsets.symmetric(
                horizontal: 12,
                vertical: 14,
              ),
              helperText: weights.isEmpty && weight != null
                  ? '已保存编号：$weight；连接电脑后核对'
                  : weightHint(),
              helperMaxLines: 2,
            ),
            items: [
              for (final w in weights)
                DropdownMenuItem(
                  value: w['id'].toString(),
                  child: Text(display(w['name'])),
                ),
            ],
            onChanged: busy
                ? null
                : (v) {
                    setState(() => weight = v);
                    save();
                  },
          ),
          gap(12),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      const Icon(
                        Icons.video_file_outlined,
                        size: 28,
                        color: blue,
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              path == null ? '未选择视频' : '已选择视频',
                              style: const TextStyle(
                                fontSize: 15,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                            if (filename != null) ...[
                              gap(4),
                              Text(
                                filename!,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(
                                  fontSize: 12,
                                  color: Color(0xff64748b),
                                ),
                              ),
                            ],
                          ],
                        ),
                      ),
                    ],
                  ),
                  if (bytes != null)
                    Text(
                      '${(bytes! / 1024 / 1024).toStringAsFixed(1)} MB · ${duration == null ? '时长未知' : '${(duration! / 1000).toStringAsFixed(1)} 秒'}',
                    ),
                  gap(8),
                  Wrap(
                    spacing: 12,
                    children: [
                      FilledButton.icon(
                        onPressed: busy || picking
                            ? null
                            : () => pick(ImageSource.camera),
                        icon: const Icon(Icons.videocam_outlined),
                        label: Text(path == null ? '拍摄视频' : '重新拍摄'),
                      ),
                      OutlinedButton.icon(
                        onPressed: busy || picking
                            ? null
                            : () => pick(ImageSource.gallery),
                        icon: const Icon(Icons.folder_open),
                        label: const Text('选择视频'),
                      ),
                    ],
                  ),
                  if (picking) const LinearProgressIndicator(),
                ],
              ),
            ),
          ),
          gap(12),
          TextField(
            controller: department,
            enabled: !busy,
            onChanged: (_) => save(),
            maxLength: 100,
            decoration: const InputDecoration(
              labelText: '使用部门',
              counterText: '',
              isDense: true,
              contentPadding: EdgeInsets.symmetric(
                horizontal: 12,
                vertical: 14,
              ),
            ),
          ),
          gap(8),
          OutlinedButton.icon(
            onPressed: busy ? null : chooseTime,
            icon: const Icon(Icons.calendar_today_outlined),
            label: Text(
              start == null
                  ? '填写视频开始时间'
                  : '开始时间 ${start!.toString().substring(0, 19)}',
            ),
          ),
          CheckboxListTile(
            contentPadding: EdgeInsets.zero,
            value: confirmed,
            onChanged: busy || start == null
                ? null
                : (v) {
                    setState(() => confirmed = v ?? false);
                    save();
                  },
            title: const Text('确认拍摄时间'),
          ),
        ],
      ),
    ),
  );
}
