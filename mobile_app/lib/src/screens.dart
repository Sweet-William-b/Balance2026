import 'dart:async';
import 'package:flutter/material.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'api.dart';
import 'session.dart';
import 'upload.dart';
import 'dashboard.dart';
import 'collection_draft.dart';
import 'collection_queue_page.dart';
import 'record_review.dart';
import 'record_video.dart';
import 'widgets.dart';
import 'package:image_picker/image_picker.dart';

export 'widgets.dart' show note;

String label(dynamic value) =>
    const {
      'queued': '排队中',
      'processing': '处理中',
      'completed': '处理完成',
      'failed': '处理失败',
      'draft': '草稿',
      'pending_review': '待复核',
      'returned': '已退回',
      'confirmed': '已确认',
      'pass': '合格',
      'fail': '不合格',
      'usable': '可使用',
      'unusable': '不可使用',
      'preprocessing': '视频预处理',
      'recognizing': '识别读数',
      'evaluating': '执行判定',
      'saving': '保存记录',
      'operator': '校验人员',
      'calibrator': '校验人员',
      'reviewer': '复核确认人员',
      'admin': '管理员',
      'administrator': '管理员',
      'viewer': '只读用户',
      'clean': '清洁',
      'dirty': '不清洁',
      'level': '水平',
      'unlevel': '不水平',
      'missing': '缺少读数',
      'needs_review': '待核对',
      'corrected': '已人工修正',
      'low_confidence': '识别置信度低',
      'ok': '正常',
      'abnormal': '异常',
      'na': '不适用',
    }[value] ??
    display(value);
String problem(Object error) =>
    error is ApiError ? error.message : '操作未完成，请重试或联系管理员';
Widget gap([double n = 16]) => SizedBox(height: n);
Future<void> openPage(BuildContext context, Widget page) =>
    Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => page));

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key, required this.session});
  final Session session;
  @override
  State<LoginScreen> createState() => _LoginState();
}

class _LoginState extends State<LoginScreen> {
  final name = TextEditingController(), password = TextEditingController();
  bool busy = false, hide = true;
  String? error;
  @override
  void dispose() {
    name.dispose();
    password.dispose();
    super.dispose();
  }

  Future<void> login() async {
    FocusScope.of(context).unfocus();
    if (name.text.trim().isEmpty || password.text.isEmpty) {
      setState(() => error = '请填写账号和密码');
      return;
    }
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await widget.session.login(name.text.trim(), password.text);
    } catch (e) {
      if (mounted) setState(() => error = problem(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: SafeArea(
      child: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 460),
            child: Card(
              child: Padding(
                padding: const EdgeInsets.all(22),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      '电子天平日常校验系统',
                      style: TextStyle(
                        fontSize: 23,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    gap(10),
                    const Row(
                      children: [
                        Icon(
                          Icons.lan_outlined,
                          size: 18,
                          color: Color(0xff647b98),
                        ),
                        SizedBox(width: 8),
                        Text(
                          '实验室内网',
                          style: TextStyle(color: Color(0xff647b98)),
                        ),
                      ],
                    ),
                    gap(24),
                    TextField(
                      controller: name,
                      enabled: !busy,
                      autofillHints: const [AutofillHints.username],
                      decoration: const InputDecoration(
                        labelText: '用户名',
                        hintText: '请输入用户名',
                        prefixIcon: Icon(Icons.person_outline),
                      ),
                    ),
                    gap(),
                    TextField(
                      controller: password,
                      enabled: !busy,
                      obscureText: hide,
                      onSubmitted: (_) {
                        if (!busy) login();
                      },
                      autofillHints: const [AutofillHints.password],
                      decoration: InputDecoration(
                        labelText: '密码',
                        prefixIcon: const Icon(Icons.lock_outline),
                        suffixIcon: IconButton(
                          onPressed: () => setState(() => hide = !hide),
                          icon: Icon(
                            hide
                                ? Icons.visibility_outlined
                                : Icons.visibility_off_outlined,
                          ),
                        ),
                      ),
                    ),
                    gap(),
                    if (error != null || widget.session.notice != null) ...[
                      note(error ?? widget.session.notice!, error: true),
                      gap(),
                    ],
                    SizedBox(
                      width: double.infinity,
                      child: FilledButton(
                        onPressed: busy ? null : login,
                        child: Text(busy ? '正在登录…' : '登录'),
                      ),
                    ),
                    gap(16),
                    const Text(
                      '账号和权限由管理员在内网维护',
                      style: TextStyle(color: Color(0xff647b98), height: 1.6),
                    ),
                    const Divider(height: 24),
                    Text(
                      '电脑服务：${widget.session.server}',
                      style: const TextStyle(
                        fontSize: 12,
                        color: Color(0xff647b98),
                      ),
                    ),
                    TextButton.icon(
                      onPressed: busy
                          ? null
                          : () => openPage(
                              context,
                              ConfigScreen(session: widget.session),
                            ),
                      icon: const Icon(Icons.settings_ethernet, size: 18),
                      label: const Text('配置连接'),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    ),
  );
}

class ConfigScreen extends StatefulWidget {
  const ConfigScreen({super.key, required this.session});
  final Session session;
  @override
  State<ConfigScreen> createState() => _ConfigState();
}

class _ConfigState extends State<ConfigScreen> {
  late final address = TextEditingController(text: widget.session.server);
  bool busy = false;
  String? message;
  bool failed = false;
  @override
  void dispose() {
    address.dispose();
    super.dispose();
  }

  Future<void> scan() async {
    final result = await Navigator.of(
      context,
    ).push<String>(MaterialPageRoute(builder: (_) => const _PairingScanner()));
    if (!mounted || result == null) return;
    address.text = result;
    await check(save: true);
  }

  Future<void> check({bool save = false}) async {
    final candidate = address.text;
    setState(() {
      busy = true;
      message = null;
    });
    try {
      final health = await widget.session.probeServer(candidate);
      if (!mounted) return;
      if (save) {
        await widget.session.setServer(candidate);
        if (mounted && ModalRoute.of(context)?.isCurrent == true) {
          Navigator.pop(context);
        }
        return;
      }
      setState(() {
        failed = false;
        message = health['mode'] == 'test' ? '连接成功：联调测试服务（模拟结果）' : '电脑服务连接成功';
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          failed = true;
          message = problem(e);
        });
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('连接电脑')),
    body: ListView(
      padding: const EdgeInsets.all(24),
      children: [
        const Text(
          '服务地址',
          style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
        ),
        gap(),
        TextField(
          controller: address,
          enabled: !busy,
          keyboardType: TextInputType.url,
          decoration: const InputDecoration(
            labelText: 'http://电脑IP:端口',
            helperText: '只填地址和端口，不包含 /api/v1',
          ),
        ),
        gap(),
        const Text(
          '真机示例：http://192.168.1.100:8770\n安卓模拟器：http://10.0.2.2:8770\n手机与电脑连接同一 Wi-Fi。',
        ),
        gap(),
        OutlinedButton.icon(
          onPressed: busy ? null : scan,
          icon: const Icon(Icons.qr_code_scanner),
          label: const Text('扫一扫'),
        ),
        gap(),
        if (message != null) ...[note(message!, error: failed), gap()],
        OutlinedButton(
          onPressed: busy ? null : check,
          child: Text(busy ? '正在连接…' : '测试连接'),
        ),
        gap(),
        FilledButton(
          onPressed: busy
              ? null
              : () async {
                  try {
                    await widget.session.setServer(address.text);
                    if (context.mounted) Navigator.pop(context);
                  } catch (e) {
                    if (mounted) {
                      setState(() {
                        failed = true;
                        message = problem(e);
                      });
                    }
                  }
                },
          child: const Text('保存地址'),
        ),
      ],
    ),
  );
}

class _PairingScanner extends StatefulWidget {
  const _PairingScanner();
  @override
  State<_PairingScanner> createState() => _PairingScannerState();
}

class _PairingScannerState extends State<_PairingScanner> {
  final scanner = MobileScannerController(formats: [BarcodeFormat.qrCode]);
  bool scanned = false;
  String hint = '扫描电脑工作台的手机连接二维码';

  @override
  void dispose() {
    scanner.dispose();
    super.dispose();
  }

  void detect(BarcodeCapture capture) {
    if (scanned) return;
    for (final code in capture.barcodes) {
      final value = Uri.tryParse(code.rawValue ?? '');
      final server = value?.queryParameters['server'];
      if (value?.scheme != 'balance2026' ||
          value?.host != 'connect' ||
          server == null) {
        continue;
      }
      try {
        final normalized = normalizeServer(server);
        scanned = true;
        Navigator.of(context).pop(normalized);
        return;
      } on ApiError {
        continue;
      }
    }
    setState(() => hint = '请扫描天平系统生成的连接二维码');
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('扫描电脑连接码')),
    body: Column(
      children: [
        Expanded(
          child: MobileScanner(controller: scanner, onDetect: detect),
        ),
        Padding(padding: const EdgeInsets.all(16), child: Text(hint)),
      ],
    ),
  );
}

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key, required this.session});
  final Session session;
  @override
  State<HomeScreen> createState() => _HomeState();
}

class _HomeState extends State<HomeScreen> with WidgetsBindingObserver {
  int tab = 0, revision = 0;
  String? error;
  bool busy = false;
  late final queue = CollectionQueue(widget.session);
  Timer? retry;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    startSync();
    if (widget.session.canUpload) {
      unawaited(
        queue.store.loadCatalog(widget.session.api).catchError((Object _) {}),
      );
    }
  }

  void startSync() {
    if (!widget.session.canUpload || retry != null) return;
    unawaited(queue.drain());
    retry = Timer.periodic(const Duration(seconds: 12), (_) => queue.drain());
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      startSync();
    } else if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.detached) {
      retry?.cancel();
      retry = null;
    }
  }

  @override
  void dispose() {
    retry?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    queue.dispose();
    super.dispose();
  }

  Future<void> upload({ImageSource? source}) async {
    await openPage(
      context,
      UploadScreen(
        session: widget.session,
        initialSource: source,
        queue: queue,
      ),
    );
    if (mounted) {
      unawaited(queue.drain());
      setState(() {
        revision++;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.session;
    return Scaffold(
      appBar: AppBar(
        title: Text(['视频采集', '上传与处理', '我的记录', '我的'][tab]),
        actions: [
          if (tab == 1 || tab == 2)
            IconButton(
              tooltip: '刷新',
              onPressed: () => setState(() => revision++),
              icon: const Icon(Icons.refresh),
            ),
        ],
      ),
      body: Column(
        children: [
          if (s.isTestService)
            Container(
              width: double.infinity,
              color: const Color(0xfffff5df),
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
              child: const Text(
                '测试模式 · 模拟数据',
                style: TextStyle(fontSize: 12, color: Color(0xff946200)),
              ),
            ),
          Expanded(
            child: switch (tab) {
              0 => CalibrationDashboard(
                key: ValueKey('collection$revision'),
                session: s,
                queue: queue,
                onPending: () =>
                    openPage(context, CollectionQueuePage(queue: queue)),
                onCapture: () => upload(source: ImageSource.camera),
                onSelect: () => upload(source: ImageSource.gallery),
                onTasks: () => setState(() => tab = 1),
                onRecords: () => setState(() => tab = 2),
                onRecord: (id) =>
                    openPage(context, RecordScreen(session: s, id: id)),
              ),
              1 => RemoteList(
                key: ValueKey('tasks$revision'),
                session: s,
                records: false,
              ),
              2 => RemoteList(
                key: ValueKey('records$revision'),
                session: s,
                records: true,
              ),
              _ => ListView(
                padding: const EdgeInsets.all(24),
                children: [
                  const Icon(
                    Icons.account_circle_outlined,
                    size: 64,
                    color: Color(0xff19375b),
                  ),
                  gap(),
                  Text(
                    display(s.user?['name']),
                    style: const TextStyle(
                      fontSize: 24,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                  gap(),
                  Text(
                    '角色：${(s.user?['roles'] as List? ?? []).map(label).join('、')}',
                  ),
                  gap(),
                  Text('电脑服务\n${s.server}'),
                  gap(),
                  Text('登录有效期\n${localDateTime(s.expiresAt)}'),
                  gap(24),
                  const Text('测量结果仅供查看，修改与复核由网页端处理。'),
                  gap(),
                  if (error != null) ...[note(error!, error: true), gap()],
                  OutlinedButton(
                    onPressed: busy
                        ? null
                        : () async {
                            setState(() => busy = true);
                            try {
                              await s.logout();
                            } catch (e) {
                              if (mounted) setState(() => error = problem(e));
                            } finally {
                              if (mounted) setState(() => busy = false);
                            }
                          },
                    child: Text(busy ? '正在退出…' : '退出登录'),
                  ),
                ],
              ),
            },
          ),
        ],
      ),
      floatingActionButton: tab == 1 && s.canUpload
          ? FloatingActionButton(
              onPressed: upload,
              child: const Icon(Icons.add),
            )
          : null,
      bottomNavigationBar: NavigationBar(
        selectedIndex: tab,
        onDestinationSelected: (i) => setState(() => tab = i),
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.dashboard_outlined),
            label: '采集',
          ),
          NavigationDestination(
            icon: Icon(Icons.cloud_upload_outlined),
            label: '进度',
          ),
          NavigationDestination(
            icon: Icon(Icons.assignment_outlined),
            label: '记录',
          ),
          NavigationDestination(icon: Icon(Icons.person_outline), label: '我的'),
        ],
      ),
    );
  }
}

class RemoteList extends StatefulWidget {
  const RemoteList({super.key, required this.session, required this.records});
  final Session session;
  final bool records;
  @override
  State<RemoteList> createState() => _RemoteListState();
}

class _RemoteListState extends State<RemoteList> {
  List<Json> items = [];
  int page = 1, total = 0;
  bool busy = false;
  String? error, status;
  DateTime? from, to;
  @override
  void initState() {
    super.initState();
    load(reset: true);
  }

  Future<void> load({bool reset = false}) async {
    if (busy) return;
    setState(() {
      busy = true;
      error = null;
    });
    final next = reset ? 1 : page + 1;
    try {
      final data = await widget.session.api.get(
        widget.records ? '/records' : '/tasks',
        query: {
          'page': next,
          'page_size': 20,
          if (status != null) 'record_status': status,
          if (from != null)
            'date_from': from!.toIso8601String().split('T').first,
          if (to != null) 'date_to': to!.toIso8601String().split('T').first,
        },
      );
      if (mounted) {
        setState(() {
          items = reset ? asItems(data) : [...items, ...asItems(data)];
          page = next;
          total = data['total'] as int;
        });
      }
    } catch (e) {
      if (mounted) setState(() => error = problem(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> date(bool start) async {
    final d = await showDatePicker(
      context: context,
      initialDate: (start ? from : to) ?? DateTime.now(),
      firstDate: DateTime(2000),
      lastDate: DateTime(2100),
    );
    if (d != null && mounted) {
      setState(() {
        if (start) {
          from = d;
        } else {
          to = d;
        }
      });
      if (from != null && to != null && from!.isAfter(to!)) {
        setState(() => error = '开始日期不能晚于结束日期');
        return;
      }
      load(reset: true);
    }
  }

  @override
  Widget build(BuildContext context) => RefreshIndicator(
    onRefresh: () => load(reset: true),
    child: ListView(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.all(20),
      children: [
        if (widget.records) ...[
          DropdownButtonFormField<String>(
            initialValue: status,
            decoration: const InputDecoration(labelText: '记录状态'),
            items: [
              const DropdownMenuItem(value: null, child: Text('全部状态')),
              for (final st in [
                'draft',
                'pending_review',
                'returned',
                'confirmed',
              ])
                DropdownMenuItem(value: st, child: Text(label(st))),
            ],
            onChanged: busy
                ? null
                : (v) {
                    setState(() => status = v);
                    load(reset: true);
                  },
          ),
          gap(8),
          Wrap(
            spacing: 8,
            children: [
              TextButton(
                onPressed: busy ? null : () => date(true),
                child: Text(
                  from == null ? '开始日期' : from!.toString().split(' ').first,
                ),
              ),
              TextButton(
                onPressed: busy ? null : () => date(false),
                child: Text(
                  to == null ? '结束日期' : to!.toString().split(' ').first,
                ),
              ),
              if (from != null || to != null)
                TextButton(
                  onPressed: busy
                      ? null
                      : () {
                          setState(() {
                            from = null;
                            to = null;
                          });
                          load(reset: true);
                        },
                  child: const Text('清除日期'),
                ),
            ],
          ),
          gap(),
        ],
        if (error != null) ...[
          note(error!, error: true),
          TextButton(
            onPressed: () => load(reset: true),
            child: const Text('重新加载'),
          ),
          gap(),
        ],
        if (!busy && items.isEmpty && error == null)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 64),
            child: Center(child: Text(widget.records ? '暂无授权记录' : '暂无处理任务')),
          ),
        for (final item in items) ...[
          Card(
            child: ListTile(
              contentPadding: const EdgeInsets.all(16),
              leading: Icon(
                widget.records
                    ? Icons.fact_check_outlined
                    : Icons.video_file_outlined,
                color: const Color(0xff3076b8),
              ),
              title: Text(
                display(
                  item['balance_name'] ??
                      item['balance_serial'] ??
                      item['filename'] ??
                      item['id'] ??
                      item['task_id'],
                ),
              ),
              subtitle: Text(
                '${label(widget.records ? item['record_status'] : item['status'])}\n${localDateTime(item['created_at'] ?? item['updated_at'])}',
              ),
              trailing: const Icon(Icons.chevron_right),
              onTap: () async {
                await openPage(
                  context,
                  widget.records
                      ? RecordScreen(
                          session: widget.session,
                          id: display(item['id'] ?? item['record_id']),
                        )
                      : TaskScreen(
                          session: widget.session,
                          id: display(item['task_id']),
                        ),
                );
                if (mounted) load(reset: true);
              },
            ),
          ),
          gap(10),
        ],
        if (busy)
          const Padding(
            padding: EdgeInsets.all(20),
            child: Center(child: CircularProgressIndicator()),
          ),
        if (!busy && items.length < total)
          OutlinedButton(onPressed: () => load(), child: const Text('加载更多')),
      ],
    ),
  );
}

class TaskScreen extends StatefulWidget {
  const TaskScreen({super.key, required this.session, required this.id});
  final Session session;
  final String id;
  @override
  State<TaskScreen> createState() => _TaskState();
}

class _TaskState extends State<TaskScreen> with WidgetsBindingObserver {
  Json? task;
  String? error;
  Timer? timer;
  bool busy = false, active = true;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    load();
  }

  @override
  void dispose() {
    timer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    active = state == AppLifecycleState.resumed;
    timer?.cancel();
    if (active) load();
  }

  Future<void> load() async {
    if (busy) return;
    timer?.cancel();
    busy = true;
    try {
      final data = await widget.session.api.get(
        '/tasks/${Uri.encodeComponent(widget.id)}',
      );
      if (mounted) {
        setState(() {
          task = data;
          error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => error = problem(e));
    } finally {
      busy = false;
      if (mounted &&
          active &&
          !['completed', 'failed'].contains(task?['status'])) {
        timer = Timer(const Duration(seconds: 3), load);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = task;
    final progress = t?['progress_percent'];
    return Scaffold(
      appBar: AppBar(
        title: const Text('任务进度'),
        actions: [
          IconButton(
            onPressed: load,
            icon: const Icon(Icons.refresh),
            tooltip: '刷新',
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(24),
        children: [
          Text(
            '任务 ${widget.id}',
            style: const TextStyle(fontWeight: FontWeight.bold),
          ),
          gap(24),
          if (error != null) ...[
            note('$error\n网络异常不会改变电脑上的任务状态。', error: true),
            gap(),
            OutlinedButton(onPressed: load, child: const Text('重试连接')),
            gap(),
          ],
          if (t == null && error == null)
            const Center(child: CircularProgressIndicator()),
          if (t != null) ...[
            Text(
              label(t['status']),
              style: const TextStyle(fontSize: 30, fontWeight: FontWeight.bold),
            ),
            gap(),
            Text(label(t['stage'])),
            gap(),
            if (!['completed', 'failed'].contains(t['status']))
              LinearProgressIndicator(
                value: progress is num ? (progress / 100).clamp(0, 1) : null,
              ),
            gap(),
            if (progress is num) Text('处理进度 $progress%'),
            gap(),
            if (t['message'] != null) Text(display(t['message'])),
            if (t['needs_start_time'] == true) note('请在网页补充拍摄时间，完成后可查看记录。'),
            gap(),
            if (t['error'] != null)
              note(
                t['error'] is Map
                    ? display(t['error']['message'])
                    : display(t['error']),
                error: true,
              ),
            gap(),
            Text('更新时间：${localDateTime(t['updated_at'])}'),
            const SectionHeading('处理步骤'),
            ProcessingSteps(
              status: t['status']?.toString(),
              stage: t['stage']?.toString(),
            ),
            gap(24),
            if (t['record_id'] != null)
              FilledButton(
                onPressed: () => openPage(
                  context,
                  RecordScreen(
                    session: widget.session,
                    id: t['record_id'].toString(),
                  ),
                ),
                child: Text(widget.session.canUpload ? '查看并核对结果' : '查看校验结果'),
              ),
          ],
        ],
      ),
    );
  }
}

class RecordScreen extends StatefulWidget {
  const RecordScreen({super.key, required this.session, required this.id});
  final Session session;
  final String id;
  @override
  State<RecordScreen> createState() => _RecordState();
}

class _RecordState extends State<RecordScreen> {
  Json? record;
  String? error;
  bool busy = false;
  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() async {
    if (busy) return;
    setState(() => busy = true);
    try {
      final r = await widget.session.api.get(
        '/records/${Uri.encodeComponent(widget.id)}',
      );
      if (mounted) {
        setState(() {
          record = r;
          error = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => error = problem(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> edit(Json record, String action, {Json? measurement}) async {
    final updated = await Navigator.of(context).push<Json>(
      MaterialPageRoute(
        builder: (_) => RecordReviewEditor(
          session: widget.session,
          record: record,
          action: action,
          measurement: measurement,
        ),
      ),
    );
    if (!mounted) return;
    if (updated == null) {
      await load();
      return;
    }
    setState(() {
      this.record = updated;
      error = null;
    });
    final message = action == 'submit'
        ? '已提交复核'
        : record['record_status'] == 'pending_review' &&
              updated['record_status'] == 'draft'
        ? '已保存为草稿，请重新提交'
        : '已保存';
    ScaffoldMessenger.of(
      context,
    ).showSnackBar(SnackBar(content: Text(message)));
  }

  Widget reviewSummary(Json record, List<Json> measurements) {
    final pending = measurements.where(requiresMeasurementReview).length;
    final missingSlots = (9 - measurements.length).clamp(0, 9);
    final remaining = pending + missingSlots;
    final conditions = conditionLabels.keys.map((key) => record[key]);
    final needsConditions =
        conditions.any((value) => value == null) ||
        (needsAbnormalNote(record, conditions) &&
            [
              '',
              '无',
            ].contains(record['abnormal_note']?.toString().trim() ?? ''));
    final needsIdentity = record['operator_verification_required'] == true;
    final ready =
        remaining == 0 &&
        measurements.length == 9 &&
        !needsConditions &&
        !needsIdentity;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (record['record_status'] == 'pending_review')
          const Text('复核中。修正后需要重新提交。')
        else
          Text(
            [
              if (remaining > 0) '待核对 $remaining 项',
              if (needsConditions) '检查未完整',
              if (needsIdentity) '人员待核验',
              if (ready) '可提交复核',
            ].join(' · '),
          ),
        if (needsIdentity &&
            !canReview(record, 'operator-verification') &&
            record['record_status'] != 'pending_review')
          const Text('请先在电脑服务配置本人工号。'),
        Wrap(
          spacing: 8,
          children: [
            if (canReview(record, 'conditions'))
              OutlinedButton(
                onPressed: busy ? null : () => edit(record, 'conditions'),
                child: Text(needsConditions ? '填写使用前检查' : '使用前检查'),
              ),
            if (canReview(record, 'operator-verification'))
              OutlinedButton(
                onPressed: busy
                    ? null
                    : () => edit(record, 'operator-verification'),
                child: const Text('核验校验人员'),
              ),
            if (canReview(record, 'submit'))
              FilledButton(
                onPressed: ready && !busy ? () => edit(record, 'submit') : null,
                child: const Text('提交复核'),
              ),
          ],
        ),
      ],
    );
  }

  Widget row(String k, dynamic v) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 5),
    child: Text('$k：${v is bool ? (v ? '是' : '否') : display(v)}'),
  );
  @override
  Widget build(BuildContext context) {
    final r = record;
    final measurements = (r?['measurements'] as List? ?? [])
        .map(asJson)
        .toList();
    final canEdit = r != null && canReview(r, 'measurements');
    final video = r == null
        ? null
        : recordVideoUri(widget.session, widget.id, r['video_url']);
    return Scaffold(
      appBar: AppBar(
        title: Text(canEdit ? '校验核对' : '校验结果'),
        actions: [
          IconButton(
            onPressed: load,
            icon: const Icon(Icons.refresh),
            tooltip: '获取最新状态',
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: load,
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            if (error != null) ...[
              note(error!, error: true),
              TextButton(onPressed: load, child: const Text('重试')),
            ],
            if (busy) const LinearProgressIndicator(),
            if (r != null) ...[
              gap(),
              Text(
                display(
                  (r['balance'] as Map?)?['name'] ??
                      r['balance_name'] ??
                      r['balance_id'],
                ),
                style: const TextStyle(
                  fontSize: 26,
                  fontWeight: FontWeight.bold,
                ),
              ),
              gap(),
              Wrap(
                spacing: 8,
                children: [
                  StatusTag(
                    label(r['record_status']),
                    value: r['record_status'],
                  ),
                  Chip(
                    label: Text(
                      '版本 ${display(r['version_no'] ?? r['version'])}',
                    ),
                  ),
                ],
              ),
              row('记录编号', r['record_no'] ?? r['id'] ?? r['record_id']),
              if (r['review_comment'] != null) row('复核意见', r['review_comment']),
              if (canEdit) ...[
                gap(8),
                reviewSummary(r, measurements),
              ] else if (!r.containsKey('review_actions') &&
                  widget.session.canUpload &&
                  r['record_status'] != 'confirmed')
                note('更新电脑端后即可在手机核对；当前可在网页操作。'),
              if (video != null)
                TextButton.icon(
                  onPressed: () => openRecordVideo(
                    context,
                    session: widget.session,
                    uri: video,
                  ),
                  icon: const Icon(Icons.play_circle_outline),
                  label: const Text('原视频'),
                ),
              row('校验日期', r['verified_on']),
              row(
                '拍摄开始',
                localDateTime(r['video_started_at'] ?? r['video_start_time']),
              ),
              if ((r['collection'] as Map?)?['timePending'] == true)
                row(
                  '时间核对',
                  r['record_status'] == 'confirmed' ? '复核已确认' : '时间待确认',
                ),
              row('部门', r['department']),
              row('校验人员', (r['operator'] as Map?)?['name']),
              row(
                '砝码套装',
                (r['weight_set'] as Map?)?['name'] ??
                    r['weight_set_name'] ??
                    r['weight_set_id'],
              ),
              gap(),
              note(
                '九次汇总：${r['overall_result'] == null ? '待判定' : label(r['overall_result'])}\n当日放行：${r['daily_release_status'] == null ? '待判定' : label(r['daily_release_status'])}',
              ),
              gap(),
              for (final field in {
                'cleaning_status': '清洁',
                'level_status': '水平',
                'internal_calibration_result': '内校',
                'external_calibration_result': '外校',
              }.entries)
                row(field.value, label(r[field.key])),
              gap(),
              const Text(
                '测量明细',
                style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
              ),
              const Text(
                '按砝码分组 · 原始示值保留 g / mg，规范化值和限值统一为 g',
                style: TextStyle(color: Color(0xff647b98), height: 1.6),
              ),
              gap(),
              ..._measurementGroups(r, measurements, video),
              if (measurements.isEmpty) note('暂无测量明细，请等待电脑处理或在网页核对。'),
              gap(),
              row('备注', r['remark']),
              if (r['abnormal_note'] != null) row('异常说明', r['abnormal_note']),
              if (r['reviewer'] != null)
                row('复核人员', (r['reviewer'] as Map)['name']),
              if (r['reviewed_at'] != null)
                row('复核时间', localDateTime(r['reviewed_at'])),
              row('更新时间', localDateTime(r['last_updated'] ?? r['updated_at'])),
              gap(),
              if (canReview(r, 'submit') && measurements.isNotEmpty)
                reviewSummary(r, measurements),
            ],
          ],
        ),
      ),
    );
  }

  List<Widget> _measurementGroups(Json record, List<Json> raw, Uri? video) {
    final groups = <String, List<Json>>{};
    for (final item in raw) {
      final nominal = item['nominal_value_g']?.toString();
      final key = nominal == null
          ? 'unknown'
          : (num.tryParse(nominal)?.toDouble().toString() ?? nominal);
      groups.putIfAbsent(key, () => []).add(item);
    }
    final widgets = <Widget>[];
    if (raw.isNotEmpty && raw.length != 9) {
      widgets.add(
        note('测量数量异常：返回 ${raw.length} 次，应为三组各三次。请在网页核对。', error: true),
      );
      widgets.add(gap());
    }
    var index = 0;
    for (final entries in groups.entries) {
      index++;
      widgets.add(
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: navy,
            borderRadius: BorderRadius.circular(6),
          ),
          child: Text(
            '砝码 L$index = ${display(entries.value.first['nominal_value_g'])} g · ${entries.value.length} 次',
            style: const TextStyle(
              color: Colors.white,
              fontWeight: FontWeight.bold,
            ),
          ),
        ),
      );
      widgets.add(gap(10));
      if (entries.value.length != 3) {
        widgets.add(note('本组应有 3 次测量，请在网页核对。', error: true));
        widgets.add(gap(8));
      }
      for (final m in entries.value) {
        widgets.add(_measurement(record, m, video));
        widgets.add(gap(12));
      }
    }
    return widgets;
  }

  Widget _measurement(Json record, Json m, Uri? video) => Card(
    child: Padding(
      padding: const EdgeInsets.all(18),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            '第 ${display(m['measurement_seq'])} 次 · ${display(m['nominal_value_g'])} g',
            style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 17),
          ),
          gap(10),
          Text(
            '${display(m['raw_value'])} ${display(m['raw_unit'])}',
            style: const TextStyle(fontSize: 25, fontWeight: FontWeight.bold),
          ),
          gap(8),
          StatusTag(
            requiresMeasurementReview(m)
                ? '待人工核对'
                : m['item_result'] == null
                ? '待判定'
                : label(m['item_result']),
            value: requiresMeasurementReview(m)
                ? 'pending_review'
                : m['item_result'],
          ),
          row(
            '规范化值',
            m['normalized_value_g'] == null
                ? null
                : '${m['normalized_value_g_display'] ?? m['normalized_value_g']} g',
          ),
          row(
            '限值范围',
            '${display(m['lower_limit_g'])} ～ ${display(m['upper_limit_g'])} g',
          ),
          row('测量时间', localDateTime(m['measurement_time'])),
          row(
            '视频证据位置',
            m['measurement_video_offset_s'] == null
                ? null
                : '${m['measurement_video_offset_s']} 秒',
          ),
          if ((m['anomalies'] as List? ?? []).isNotEmpty)
            row('识别标记', (m['anomalies'] as List).map(label).join('、')),
          Wrap(
            spacing: 8,
            children: [
              if (video != null &&
                  videoPosition(m['measurement_video_offset_s']) != null)
                TextButton.icon(
                  onPressed: () => openRecordVideo(
                    context,
                    session: widget.session,
                    uri: video,
                    start: videoPosition(m['measurement_video_offset_s'])!,
                  ),
                  icon: const Icon(Icons.play_arrow),
                  label: const Text('回看取值'),
                ),
              if (canReview(record, 'measurements'))
                OutlinedButton(
                  onPressed: busy
                      ? null
                      : () => edit(record, 'measurements', measurement: m),
                  child: Text(requiresMeasurementReview(m) ? '核对本次' : '查看或修正'),
                ),
            ],
          ),
        ],
      ),
    ),
  );
}
