import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:image_picker_platform_interface/image_picker_platform_interface.dart';
import 'package:path_provider/path_provider.dart';
import 'package:balance_mobile/main.dart';
import 'package:balance_mobile/src/session.dart';

class FixturePicker extends ImagePickerPlatform {
  FixturePicker(this.path);
  final String path;
  @override
  Future<XFile?> getVideo({
    required ImageSource source,
    CameraDevice preferredCameraDevice = CameraDevice.rear,
    Duration? maxDuration,
  }) async => XFile(path, name: 'sample.mp4');
  @override
  Future<LostDataResponse> getLostData() async => LostDataResponse.empty();
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets(
    'login, select fixture, upload, progress, read nine measurements, logout',
    (tester) async {
      Future<void> waitFor(Finder finder, {int seconds = 40}) async {
        for (var i = 0; i < seconds * 2; i++) {
          await tester.pump(const Duration(milliseconds: 500));
          if (finder.evaluate().isNotEmpty) return;
        }
        fail('Did not find $finder');
      }

      final session = Session();
      final client = HttpClient();
      final response = await (await client.getUrl(
        Uri.parse('${session.server}/api/v1/test-fixture'),
      )).close();
      expect(response.statusCode, 200);
      final fixture = File(
        '${(await getTemporaryDirectory()).path}/sample.mp4',
      );
      await response.pipe(fixture.openWrite());
      client.close();
      ImagePickerPlatform.instance = FixturePicker(fixture.path);
      await tester.pumpWidget(BalanceApp(session: session));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField).at(0), 'operator');
      await tester.enterText(find.byType(TextField).at(1), 'demo123456');
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('登录'));
      await tester.tap(find.text('登录'));
      await waitFor(find.text('拍摄校验视频'));
      expect(find.text('测试模式 · 模拟数据'), findsOneWidget);
      await tester.ensureVisible(find.text('选择已有视频'));
      await tester.tap(find.text('选择已有视频'));
      await waitFor(find.text('sample.mp4'));
      final balanceField = find.byWidgetPredicate(
        (w) =>
            w.key is ValueKey<String> &&
            (w.key! as ValueKey<String>).value.startsWith('balance'),
      );
      await tester.scrollUntilVisible(
        balanceField,
        250,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();
      await tester.tap(balanceField);
      await tester.pumpAndSettle();
      await waitFor(find.text('联调天平（模拟）'));
      await tester.tap(find.text('联调天平（模拟）').last);
      await tester.pumpAndSettle();
      final weightField = find.byWidgetPredicate(
        (w) =>
            w.key is ValueKey<String> &&
            (w.key! as ValueKey<String>).value.startsWith('weight'),
      );
      await tester.scrollUntilVisible(
        weightField,
        250,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();
      await tester.tap(weightField);
      await tester.pumpAndSettle();
      await waitFor(find.text('联调砝码 20/50/100 g（模拟）'));
      await tester.tap(find.text('联调砝码 20/50/100 g（模拟）').last);
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), '模拟器集成测试');
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pumpAndSettle();
      final timeButton = find.widgetWithIcon(
        OutlinedButton,
        Icons.calendar_today_outlined,
      );
      await tester.ensureVisible(timeButton);
      await tester.tap(timeButton);
      await tester.pumpAndSettle();
      await tester.tap(find.text('确定'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('确定'));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.byType(CheckboxListTile));
      await tester.tap(find.byType(CheckboxListTile));
      await tester.pumpAndSettle();
      await tester.tap(find.text('上传到电脑'));
      await waitFor(find.text('任务进度'));
      await waitFor(find.text('查看校验结果'));
      await tester.tap(find.text('查看校验结果'));
      await waitFor(find.text('校验结果 · 只读'));
      await tester.ensureVisible(find.text('测量明细'));
      await tester.pumpAndSettle();
      expect(find.text('20.0000 g'), findsWidgets);
      await tester.scrollUntilVisible(
        find.text('第 9 次 · 100 g'),
        500,
        scrollable: find.byType(Scrollable).first,
      );
      expect(find.text('第 9 次 · 100 g'), findsOneWidget);
      tester.state<NavigatorState>(find.byType(Navigator).first).pop();
      await tester.pumpAndSettle();
      tester.state<NavigatorState>(find.byType(Navigator).first).pop();
      await tester.pumpAndSettle();
      await tester.tap(find.text('我的'));
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(
        find.text('退出登录'),
        250,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('退出登录'));
      await waitFor(find.text('配置连接'));
    },
  );
}
