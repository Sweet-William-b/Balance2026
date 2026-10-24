import 'package:flutter/material.dart';
import 'api.dart';
import 'session.dart';
import 'widgets.dart';
import 'collection_draft.dart';

class CalibrationDashboard extends StatefulWidget {
  const CalibrationDashboard({
    super.key,
    required this.session,
    required this.onUpload,
    required this.onCapture,
    required this.onSelect,
    required this.onTasks,
    required this.onRecords,
    required this.onRecord,
  });
  final Session session;
  final VoidCallback onUpload, onCapture, onSelect, onTasks, onRecords;
  final ValueChanged<String> onRecord;
  @override
  State<CalibrationDashboard> createState() => _DashboardState();
}

class _DashboardState extends State<CalibrationDashboard> {
  List<Json>? tasks, records;
  Json? draft;
  int totalTasks = 0;
  bool busy = false;
  String? error, draftError;
  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() async {
    if (busy) return;
    setState(() {
      busy = true;
      error = null;
      draftError = null;
    });
    try {
      final saved = await readCollectionDraft(widget.session);
      if (mounted) setState(() => draft = saved);
    } catch (_) {
      if (mounted) setState(() => draftError = '上次采集暂时无法读取，请进入采集页检查。');
    }
    try {
      final values = await Future.wait([
        widget.session.api.get('/tasks', query: {'page': 1, 'page_size': 20}),
        widget.session.api.get('/records', query: {'page': 1, 'page_size': 2}),
      ]);
      if (!mounted) return;
      setState(() {
        tasks = asItems(values[0]);
        records = asItems(values[1]);
        totalTasks = values[0]['total'] as int;
      });
    } catch (_) {
      if (mounted) setState(() => error = '暂时无法更新任务，请检查与电脑的连接。');
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final pending = tasks
        ?.where((t) => ['queued', 'processing'].contains(t['status']))
        .length;
    return RefreshIndicator(
      onRefresh: load,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  SizedBox(
                    width: double.infinity,
                    child: FilledButton.icon(
                      onPressed: widget.session.canUpload
                          ? widget.onCapture
                          : null,
                      icon: const Icon(Icons.videocam_outlined),
                      label: const Text('拍摄校验视频'),
                    ),
                  ),
                  const SizedBox(height: 8),
                  Center(
                    child: TextButton.icon(
                      onPressed: widget.session.canUpload
                          ? widget.onSelect
                          : null,
                      icon: const Icon(Icons.video_library_outlined, size: 20),
                      label: const Text('选择已有视频'),
                    ),
                  ),
                  if (!widget.session.canUpload)
                    const Text('当前账号没有采集权限，请联系管理员。'),
                ],
              ),
            ),
          ),
          if (draft != null || draftError != null) ...[
            const SizedBox(height: 16),
            Card(
              color: const Color(0xfffff8e9),
              child: ListTile(
                contentPadding: const EdgeInsets.symmetric(
                  horizontal: 16,
                  vertical: 8,
                ),
                leading: const Icon(
                  Icons.drafts_outlined,
                  color: Color(0xff996500),
                ),
                title: const Text(
                  '继续上次采集',
                  style: TextStyle(fontWeight: FontWeight.w600),
                ),
                subtitle: Text(draftError ?? '待上传'),
                trailing: const Icon(Icons.chevron_right),
                onTap: widget.session.canUpload ? widget.onUpload : null,
              ),
            ),
          ],
          const SizedBox(height: 12),
          if (busy) const LinearProgressIndicator(minHeight: 2),
          if (error != null) ...[
            Text(error!, style: const TextStyle(color: Color(0xff946200))),
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton(onPressed: load, child: const Text('重新连接')),
            ),
          ] else
            Card(
              child: ListTile(
                leading: const Icon(Icons.cloud_upload_outlined, color: blue),
                title: Text(totalTasks > 20 ? '处理中（最近 20 条）' : '处理中'),
                trailing: Text(
                  pending == null ? '—' : '$pending 项',
                  style: const TextStyle(
                    fontWeight: FontWeight.w600,
                    color: blue,
                  ),
                ),
                onTap: widget.onTasks,
              ),
            ),
          const SizedBox(height: 12),
          Row(
            children: [
              const Expanded(
                child: Text(
                  '最近记录',
                  style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600),
                ),
              ),
              TextButton(onPressed: widget.onRecords, child: const Text('全部')),
            ],
          ),
          if (records != null && records!.isEmpty)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 12),
              child: Text('暂无记录', style: TextStyle(color: Color(0xff64748b))),
            ),
          for (final r in records ?? <Json>[]) ...[
            Card(
              child: ListTile(
                contentPadding: const EdgeInsets.symmetric(
                  horizontal: 16,
                  vertical: 8,
                ),
                title: Text(
                  display(r['balance_name'] ?? r['balance_id'] ?? r['id']),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                subtitle: Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(
                    localDateTime(r['created_at'] ?? r['updated_at']),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                trailing: StatusTag(
                  const {
                        'draft': '草稿',
                        'pending_review': '待复核',
                        'returned': '已退回',
                        'confirmed': '已确认',
                      }[r['record_status']] ??
                      display(r['record_status']),
                  value: r['record_status'],
                ),
                onTap: () =>
                    widget.onRecord(display(r['id'] ?? r['record_id'])),
              ),
            ),
            const SizedBox(height: 8),
          ],
        ],
      ),
    );
  }
}
