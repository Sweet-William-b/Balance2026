import 'package:flutter_test/flutter_test.dart';
import 'package:balance_mobile/main.dart';
import 'package:balance_mobile/src/session.dart';
import 'package:balance_mobile/src/api.dart';

void main() {
  test('server origin rejects paths and embedded credentials', () {
    expect(normalizeServer(' http://10.0.2.2:8000/ '), 'http://10.0.2.2:8000');
    for (final url in [
      'file:///tmp',
      'http://host/api/v1',
      'http://u:p@host',
      'http://host?x=1',
    ]) {
      expect(() => normalizeServer(url), throwsA(isA<ApiError>()));
    }
  });
  test('decimal strings and zero remain unmodified for display', () {
    expect(display('20.0000'), '20.0000');
    expect(display(0), '0');
    expect(display(null), '—');
  });
  testWidgets('login requires credentials and exposes connection settings', (
    tester,
  ) async {
    await tester.pumpWidget(BalanceApp(session: Session()));
    expect(find.text('配置连接'), findsOneWidget);
    await tester.tap(find.text('登录'));
    await tester.pump();
    expect(find.text('请填写账号和密码'), findsOneWidget);
  });
}
