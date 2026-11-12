// Uses the real web service with an isolated seeded database and worker disabled.
// Records are seed data. This checks app integration, not recognition accuracy.
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:image_picker_platform_interface/image_picker_platform_interface.dart';
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:balance_mobile/main.dart';
import 'package:balance_mobile/src/api.dart';
import 'package:balance_mobile/src/session.dart';
import 'package:balance_mobile/src/collection_draft.dart';
import 'app_test.dart' show FixturePicker;

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets('real backend login, read record, collect, upload and logout', (
    tester,
  ) async {
    Future<void> waitFor(Finder finder) async {
      for (var i = 0; i < 120; i++) {
        await tester.pump(const Duration(milliseconds: 500));
        if (finder.evaluate().isNotEmpty) return;
      }
      fail('Did not find $finder');
    }

    final session = Session();
    final client = HttpClient();
    final response = await (await client.getUrl(
      Uri.parse(
        const String.fromEnvironment(
          'TEST_FIXTURE_URL',
          defaultValue: 'http://10.0.2.2:8803/sample.mp4',
        ),
      ),
    )).close();
    expect(response.statusCode, 200);
    final fixture = File('${(await getTemporaryDirectory()).path}/sample.mp4');
    await response.pipe(fixture.openWrite());
    client.close();
    final originalPicker = ImagePickerPlatform.instance;
    ImagePickerPlatform.instance = FixturePicker(fixture.path);
    addTearDown(() => ImagePickerPlatform.instance = originalPicker);
    await tester.pumpWidget(BalanceApp(session: session));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).at(0), 'liyi');
    await tester.enterText(find.byType(TextField).at(1), 'Balance2026');
    FocusManager.instance.primaryFocus?.unfocus();
    await tester.pumpAndSettle();
    await tester.tap(find.text('登录'));
    await waitFor(find.text('拍摄校验视频'));
    expect(find.text('测试模式 · 模拟数据'), findsNothing);
    await (await SharedPreferences.getInstance()).remove(
      collectionDraftKey(session),
    );

    final records = asItems(await session.api.get('/records'));
    final expected = await session.api.get(
      '/records/${records.first['record_id']}',
    );
    await tester.tap(find.text('记录').last);
    await waitFor(find.text(records.first['balance_name'] as String));
    await tester.tap(find.text(records.first['balance_name'] as String).first);
    await waitFor(find.text('校验结果 · 只读'));
    await waitFor(find.text('记录编号：${expected['record_no']}'));
    expect(find.text('版本 ${expected['version_no']}'), findsOneWidget);
    expect(find.text('砝码套装：${expected['weight_set']['name']}'), findsOneWidget);
    await tester.scrollUntilVisible(
      find.textContaining('第 9 次 ·'),
      400,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.textContaining('第 9 次 ·'), findsOneWidget);
    expect(find.text('提交复核'), findsNothing);
    tester.state<NavigatorState>(find.byType(Navigator).first).pop();
    await tester.pumpAndSettle();
    await tester.tap(find.text('采集').last);
    await waitFor(find.text('选择已有视频'));
    await tester.tap(find.text('选择已有视频'));
    await waitFor(find.text('sample.mp4'));
    final balances = asItems(await session.api.get('/balances'));
    final weights = asItems(await session.api.get('/weight-sets'));
    await tester.pumpAndSettle();
    Finder field(String prefix) => find.byWidgetPredicate(
      (w) =>
          w.key is ValueKey<String> &&
          (w.key! as ValueKey<String>).value.startsWith(prefix),
    );
    await waitFor(
      find.descendant(
        of: field('balance'),
        matching: find.byWidgetPredicate(
          (w) => w is DropdownButton<String> && (w.items?.isNotEmpty ?? false),
        ),
      ),
    );
    await tester.ensureVisible(field('balance'));
    await tester.tap(field('balance'));
    await tester.pumpAndSettle();
    await waitFor(find.text(balances.first['name'] as String));
    await tester.tap(find.text(balances.first['name'] as String).last);
    await tester.pumpAndSettle();
    await tester.ensureVisible(field('weight'));
    await tester.tap(field('weight'));
    await tester.pumpAndSettle();
    await waitFor(find.text(weights.first['name'] as String));
    await tester.tap(find.text(weights.first['name'] as String).last);
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), '手机模拟器联调');
    FocusManager.instance.primaryFocus?.unfocus();
    await tester.pumpAndSettle();
    final timeButton = find.widgetWithIcon(
      OutlinedButton,
      Icons.calendar_today_outlined,
    );
    await tester.scrollUntilVisible(
      timeButton,
      200,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.tap(timeButton);
    await tester.pumpAndSettle();
    await tester.tap(find.text('确定'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextFormField), '09:30:05');
    await tester.tap(find.text('确定'));
    await tester.pumpAndSettle();
    expect(find.textContaining('09:30:05'), findsOneWidget);
    await tester.scrollUntilVisible(
      find.byType(CheckboxListTile),
      200,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.tap(find.byType(CheckboxListTile));
    await tester.pumpAndSettle();
    await tester.tap(find.text('上传到电脑'));
    await waitFor(find.text('任务进度'));
    await waitFor(find.text('排队中').first);
    final tasks = asItems(await session.api.get('/tasks'));
    expect(tasks.first['source'], 'mobile');
    expect(tasks.first['balance_id'], balances.first['id']);
    expect(
      DateTime.parse(
        tasks.first['video_start_time'] as String,
      ).toLocal().second,
      5,
    );
    tester.state<NavigatorState>(find.byType(Navigator).first).pop();
    await tester.pumpAndSettle();
    await tester.tap(find.text('我的'));
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
      find.text('退出登录'),
      250,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.tap(find.text('退出登录'));
    await waitFor(find.text('配置连接'));
  });
}
