// Local layout verification with synthetic data. No backend or recognition test.
import 'dart:io';
import 'dart:convert';
import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:balance_mobile/main.dart';
import 'package:balance_mobile/src/api.dart';
import 'package:balance_mobile/src/session.dart';
import 'package:balance_mobile/src/screens.dart';
import 'package:balance_mobile/src/upload.dart';
import 'package:image_picker_platform_interface/image_picker_platform_interface.dart';
import 'package:shared_preferences/shared_preferences.dart';

class CapturePicker extends ImagePickerPlatform {
  int calls = 0;
  ImageSource? lastSource;
  @override
  Future<XFile?> getVideo({
    required ImageSource source,
    CameraDevice preferredCameraDevice = CameraDevice.rear,
    Duration? maxDuration,
  }) async {
    calls++;
    lastSource = source;
    return null;
  }

  @override
  Future<LostDataResponse> getLostData() async => LostDataResponse.empty();
}

class PreviewApi extends Api {
  PreviewApi() : super('http://127.0.0.1:8000');
  @override
  Future<Json> get(String path, {Json? query}) async {
    if (path == '/balances') {
      return {
        'items': [
          {
            'id': 'b1',
            'name': 'F001 天平（排版样例）',
            'default_weight_set_id': 'w1',
            'used_nominals_g': [100, 50, 20],
          },
        ],
      };
    }
    if (path == '/weight-sets') {
      return {
        'items': [
          {'id': 'w1', 'name': '20 / 50 / 100 g（排版样例）'},
        ],
      };
    }
    if (path == '/upload-policy') {
      return {
        'allowed_extensions': ['mp4'],
        'max_file_size_bytes': null,
        'max_duration_seconds': null,
      };
    }
    if (path == '/tasks') {
      return {
        'total': 2,
        'items': [
          {'status': 'processing'},
          {'status': 'completed'},
        ],
      };
    }
    if (path == '/records') {
      return {
        'total': 1,
        'items': [
          {
            'id': 'preview',
            'balance_name': 'F001 电子天平（排版样例）',
            'record_status': 'draft',
            'created_at': '2026-10-24 09:30',
          },
        ],
      };
    }
    return {
      'record_id': 'UI-PREVIEW',
      'record_no': 'R-20261112-001',
      'balance': {'id': 'b1', 'name': 'F001 电子天平（排版样例）'},
      'record_status': 'draft',
      'version_no': 2,
      'department': '实验室',
      'verified_on': '2026-11-12',
      'video_started_at': '2026-11-12T09:30:05+08:00',
      'weight_set': {'id': 'w1', 'name': 'FM-05'},
      'operator': {'id': 'preview', 'name': '李一'},
      'last_updated': '2026-11-12T09:40:06+08:00',
      'cleaning_status': 'ok',
      'level_status': 'abnormal',
      'internal_calibration_result': 'pass',
      'external_calibration_result': 'na',
      'overall_result': 'pass',
      'measurements': [
        for (var i = 0; i < 9; i++)
          {
            'measurement_seq': i + 1,
            'nominal_value_g': i == 1 ? '20.0000' : ['20', '50', '100'][i ~/ 3],
            'raw_value': ['20.0000', '50.0000', '100.0000'][i ~/ 3],
            'raw_unit': 'g',
            'normalized_value_g': ['20.0000', '50.0000', '100.0000'][i ~/ 3],
            'normalized_value_g_display': i == 0 ? '20.00000' : null,
            'lower_limit_g': ['19.9900', '49.9750', '99.9500'][i ~/ 3],
            'upper_limit_g': ['20.0100', '50.0250', '100.0500'][i ~/ 3],
            'item_result': 'pass',
            'measurement_time': '09:3${i ~/ 3}:0${i % 3}',
            'measurement_video_offset_s': i * 20,
          },
      ],
    };
  }
}

class PreviewSession extends Session {
  final previewApi = PreviewApi();
  @override
  Api get api => previewApi;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUpAll(() async {
    final iconFont = File(
      'D:/Tools/flutter/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
    );
    if (iconFont.existsSync()) {
      await (FontLoader('MaterialIcons')..addFont(
            Future.value(ByteData.sublistView(await iconFont.readAsBytes())),
          ))
          .load();
    }
    final font = File('C:/Windows/Fonts/msyh.ttc');
    if (font.existsSync()) {
      await (FontLoader('Roboto')..addFont(
            Future.value(ByteData.sublistView(await font.readAsBytes())),
          ))
          .load();
    }
  });
  testWidgets('SRS layout on a narrow phone and grouped read-only results', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(720, 1280);
    tester.view.devicePixelRatio = 2;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final boundary = GlobalKey();
    Future<void> capture(String name) async {
      expect(tester.takeException(), isNull);
      await tester.runAsync(() async {
        final render =
            boundary.currentContext!.findRenderObject()!
                as RenderRepaintBoundary;
        final picture = await render.toImage(pixelRatio: 2);
        final bytes = await picture.toByteData(format: ui.ImageByteFormat.png);
        final file = File('docs/screenshots/$name.png');
        await file.parent.create(recursive: true);
        await file.writeAsBytes(bytes!.buffer.asUint8List());
        picture.dispose();
      });
    }

    final session = PreviewSession();
    SharedPreferences.setMockInitialValues({});
    final originalPicker = ImagePickerPlatform.instance;
    final picker = CapturePicker();
    ImagePickerPlatform.instance = picker;
    addTearDown(() => ImagePickerPlatform.instance = originalPicker);
    await tester.pumpWidget(
      RepaintBoundary(
        key: boundary,
        child: BalanceApp(session: session),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('电子天平日常校验系统'), findsOneWidget);
    expect(find.text('实验室内网'), findsOneWidget);
    await capture('srs-login');
    session.user = {
      'id': 'preview',
      'name': '校验人员（排版样例）',
      'permissions': ['task:create'],
    };
    // This harness controls the session to isolate layout from authentication.
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(
      RepaintBoundary(
        key: boundary,
        child: BalanceApp(session: session),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('拍摄校验视频'), findsOneWidget);
    expect(find.text('选择已有视频'), findsOneWidget);
    await capture('srs-dashboard');
    await tester.scrollUntilVisible(
      find.text('1 项'),
      200,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.pumpAndSettle();
    expect(find.text('1 项'), findsOneWidget);
    final navigator = tester.state<NavigatorState>(
      find.byType(Navigator).first,
    );
    navigator.push(
      MaterialPageRoute<void>(
        builder: (_) => RecordScreen(session: session, id: 'preview'),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('版本 2'), findsOneWidget);
    expect(find.text('记录编号：R-20261112-001'), findsOneWidget);
    expect(find.text('砝码套装：FM-05'), findsOneWidget);
    await tester.scrollUntilVisible(
      find.text('外校：不适用'),
      110,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('清洁：正常'), findsOneWidget);
    expect(find.text('水平：异常'), findsOneWidget);
    expect(find.text('内校：合格'), findsOneWidget);
    expect(find.text('外校：不适用'), findsOneWidget);
    final recordScroll = tester.state<ScrollableState>(
      find.byType(Scrollable).first,
    );
    final normalized = find.text('规范化值：20.00000 g');
    for (
      var attempt = 0;
      attempt < 12 && normalized.hitTestable().evaluate().isEmpty;
      attempt++
    ) {
      recordScroll.position.jumpTo(recordScroll.position.pixels + 40);
      await tester.pump();
    }
    expect(find.text('砝码 L1 = 20 g · 3 次'), findsOneWidget);
    expect(find.text('20.0000 g'), findsWidgets);
    expect(find.text('规范化值：20.00000 g'), findsOneWidget);
    expect(find.text('修正'), findsNothing);
    expect(find.text('确认通过并锁定'), findsNothing);
    await capture('srs-measurements');
    navigator.pop();
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.text('拍摄校验视频'),
      -200,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('拍摄校验视频'));
    await tester.pumpAndSettle();
    expect(find.text('采集信息'), findsOneWidget);
    expect(find.text('上传到电脑'), findsOneWidget);
    expect(tester.getBottomRight(find.text('上传到电脑')).dy, lessThan(640));
    expect(picker.calls, 0);
    await tester.tap(find.byKey(const ValueKey('balancenull1')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('F001 天平（排版样例）').last);
    await tester.pumpAndSettle();
    expect(find.text('取用 100 g、50 g、20 g'), findsOneWidget);
    await tester.ensureVisible(find.text('拍摄视频'));
    await tester.tap(find.text('拍摄视频'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 350));
    expect(picker.calls, 0);
    expect(find.text('开拍前确认'), findsOneWidget);
    expect(
      tester
          .widget<FilledButton>(find.widgetWithText(FilledButton, '打开相机'))
          .onPressed,
      isNull,
    );
    for (final step in ['天平与砝码已核对', '人员和天平编号卡已备齐', '秤盘和显示屏可同时入镜']) {
      await tester.tap(find.text(step));
      await tester.pump();
    }
    await tester.tap(find.text('打开相机'));
    await tester.pumpAndSettle();
    expect(picker.calls, 1);
    expect(picker.lastSource, ImageSource.camera);
    await capture('collection-form');
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets(
    'cancel replacement preserves the saved video and does not open camera',
    (tester) async {
      final file = await tester.runAsync(() async {
        final dir = await Directory.systemTemp.createTemp(
          'balance_draft_test_',
        );
        return File('${dir.path}/saved-video.mp4').writeAsBytes([1, 2, 3]);
      });
      addTearDown(() async {
        await file!.delete();
        await file.parent.delete();
      });
      final session = PreviewSession()
        ..user = {
          'id': 'preview',
          'permissions': ['task:create'],
        };
      final key = 'upload:${session.server}:preview';
      SharedPreferences.setMockInitialValues({
        key: jsonEncode({
          'path': file!.path,
          'filename': 'saved-video.mp4',
          'balance': 'b1',
          'weight': 'w1',
          'department': 'Lab',
          'start': '2026-10-24T09:30:00',
          'confirmed': true,
        }),
      });
      final original = ImagePickerPlatform.instance;
      final picker = CapturePicker();
      ImagePickerPlatform.instance = picker;
      addTearDown(() => ImagePickerPlatform.instance = original);
      const channel = MethodChannel('cn.group6.balance_mobile/video');
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        channel,
        (_) async => 9600,
      );
      addTearDown(
        () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
          channel,
          null,
        ),
      );
      await tester.pumpWidget(
        MaterialApp(
          home: UploadScreen(
            session: session,
            initialSource: ImageSource.camera,
          ),
        ),
      );
      for (var i = 0; i < 30 && find.text('重新拍摄').evaluate().isEmpty; i++) {
        await tester.runAsync(
          () => Future<void>.delayed(const Duration(milliseconds: 30)),
        );
        await tester.pump();
      }
      await tester.pump(const Duration(milliseconds: 300));
      await tester.ensureVisible(find.text('重新拍摄'));
      await tester.tap(find.text('重新拍摄'));
      await tester.pump(const Duration(milliseconds: 350));
      expect(find.text('替换当前视频？'), findsOneWidget);
      expect(picker.calls, 0);
      await tester.tap(find.text('保留原视频'));
      await tester.pumpAndSettle();
      expect(find.text('saved-video.mp4'), findsOneWidget);
      expect(picker.calls, 0);
      final saved = (await SharedPreferences.getInstance()).getString(key)!;
      expect((jsonDecode(saved) as Map)['path'], file.path);
    },
  );
}
