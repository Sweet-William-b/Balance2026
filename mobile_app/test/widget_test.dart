import 'package:flutter_test/flutter_test.dart';
import 'package:balance_mobile/main.dart';
import 'package:balance_mobile/src/session.dart';
import 'package:balance_mobile/src/api.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:shared_preferences/shared_preferences.dart';

class PairingTestCamera extends MobileScannerPlatform {
  @override
  Stream<BarcodeCapture?> get barcodesStream => const Stream.empty();
  @override
  Stream<TorchState> get torchStateStream => const Stream.empty();
  @override
  Stream<double> get zoomScaleStateStream => const Stream.empty();
  @override
  Future<MobileScannerViewAttributes> start(StartOptions options) async =>
      throw const MobileScannerException(
        errorCode: MobileScannerErrorCode.permissionDenied,
      );
  @override
  Future<void> dispose() async {}
}

class PairingTestSession extends Session {
  bool reachable = false;
  @override
  Future<Json> probeServer(String value) async {
    if (!reachable) throw const ApiError('无法连接测试电脑');
    return {'status': 'ok', 'service': 'balance-backend', 'api_version': 'v1'};
  }
}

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
  testWidgets('scan saves and returns only after a successful connection', (
    tester,
  ) async {
    final originalCamera = MobileScannerPlatform.instance;
    MobileScannerPlatform.instance = PairingTestCamera();
    addTearDown(() => MobileScannerPlatform.instance = originalCamera);
    const oldAddress = 'http://192.168.1.90:8770';
    const newAddress = 'http://192.168.1.91:8770';
    SharedPreferences.setMockInitialValues({'server': oldAddress});
    final prefs = await SharedPreferences.getInstance();
    final session = PairingTestSession()..server = oldAddress;
    await tester.pumpWidget(BalanceApp(session: session));
    await tester.tap(find.text('配置连接'));
    await tester.pumpAndSettle();

    Future<void> scan() async {
      await tester.tap(find.text('扫一扫'));
      await tester.pumpAndSettle();
      tester.widget<MobileScanner>(find.byType(MobileScanner)).onDetect!(
        BarcodeCapture(
          barcodes: [
            Barcode(
              rawValue:
                  'balance2026://connect?server=${Uri.encodeQueryComponent(newAddress)}',
            ),
          ],
        ),
      );
      await tester.pumpAndSettle();
    }

    await scan();
    expect(find.text('无法连接测试电脑'), findsOneWidget);
    expect(prefs.getString('server'), oldAddress);
    expect(session.server, oldAddress);

    session.reachable = true;
    await scan();
    expect(find.text('电脑服务：$newAddress'), findsOneWidget);
    expect(find.text('连接电脑'), findsNothing);
    expect(prefs.getString('server'), newAddress);
  });
}
