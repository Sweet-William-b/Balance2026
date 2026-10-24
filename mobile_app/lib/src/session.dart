import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'api.dart';

class Session extends ChangeNotifier {
  final FlutterSecureStorage _vault = const FlutterSecureStorage();
  String server = const String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'http://10.0.2.2:8000',
  );
  String? token;
  String? expiresAt;
  Json? user;
  String? notice;
  bool isTestService = false;
  Api? _api;
  Api get api => _api ??= Api(server, token: token, onUnauthorized: expire);
  bool get canUpload =>
      (user?['permissions'] as List? ?? []).contains('task:create');

  Future<void> restore() async {
    final prefs = await SharedPreferences.getInstance();
    server = prefs.getString('server') ?? server;
    try {
      normalizeServer(server);
      token = await _vault.read(key: 'access_token');
      expiresAt = await _vault.read(key: 'expires_at');
      final expiry = DateTime.tryParse(expiresAt ?? '');
      if (token != null && expiry != null && expiry.isAfter(DateTime.now())) {
        user = await api.get('/auth/me');
        isTestService = (await api.get('/health'))['mode'] == 'test';
      } else {
        await _clear();
      }
    } catch (_) {
      await _clear();
      notice = '请连接电脑服务并重新登录';
    }
  }

  Future<void> setServer(String value) async {
    if (user != null) throw const ApiError('请先退出登录，再更换电脑服务地址');
    final normalized = normalizeServer(value);
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('server', normalized);
    _api?.close();
    _api = null;
    server = normalized;
    notifyListeners();
  }

  Future<void> login(String username, String password) async {
    final health = await api.get('/health');
    final result = await api.login(username, password);
    final incomingToken = result['access_token'];
    final expiry = DateTime.tryParse(result['expires_at']?.toString() ?? '');
    if (incomingToken is! String ||
        incomingToken.isEmpty ||
        expiry == null ||
        !expiry.isAfter(DateTime.now())) {
      throw const ApiError('登录响应缺少有效凭证或有效期');
    }
    final incomingUser = asJson(result['user']);
    await _vault.write(key: 'access_token', value: incomingToken);
    await _vault.write(
      key: 'expires_at',
      value: result['expires_at'].toString(),
    );
    _api?.close();
    _api = null;
    token = incomingToken;
    expiresAt = result['expires_at'].toString();
    user = incomingUser;
    isTestService = health['mode'] == 'test';
    notice = null;
    notifyListeners();
  }

  Future<void> logout() async {
    await api.logout();
    await _clear();
    notifyListeners();
  }

  Future<void> _clear() async {
    token = null;
    expiresAt = null;
    user = null;
    isTestService = false;
    _api?.close();
    _api = null;
    await _vault.delete(key: 'access_token');
    await _vault.delete(key: 'expires_at');
  }

  void expire() {
    if (token == null) return;
    notice = '登录已过期，请重新登录';
    user = null;
    token = null;
    final oldApi = _api;
    _api = null;
    Future.microtask(() async {
      oldApi?.close();
      await _vault.delete(key: 'access_token');
      await _vault.delete(key: 'expires_at');
    });
    notifyListeners();
  }
}
