import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'api.dart';

class Session extends ChangeNotifier {
  final FlutterSecureStorage _vault = const FlutterSecureStorage();
  String server = const String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'http://10.0.2.2:8770',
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
        try {
          user = await api.get('/auth/me');
          final health = await api.get('/health');
          isTestService = health['mode'] == 'test';
          await _cacheUser();
        } on ApiError catch (error) {
          if (error.code != 'connection_unavailable') rethrow;
          final cached = await _vault.read(key: 'offline_user:$server');
          if (cached == null) rethrow;
          final entry = asJson(jsonDecode(cached));
          user = asJson(entry['user']);
          isTestService = entry['test'] == true;
        }
      } else {
        await _clear();
      }
    } catch (_) {
      await _clear();
      notice = '请连接电脑服务并重新登录';
    }
  }

  Future<Json> probeServer(String value) async {
    final candidate = Api(value);
    try {
      final health = await candidate
          .get('/health')
          .timeout(
            const Duration(seconds: 8),
            onTimeout: () => throw const ApiError('连接超时，请检查电脑服务和 Wi-Fi'),
          );
      final compatible =
          health['mode'] == 'test' ||
          (health['service'] == 'balance-backend' &&
              health['api_version'] == 'v1');
      if (health['status'] != 'ok' || !compatible) {
        throw const ApiError('无法确认这是天平校验服务，请核对电脑地址');
      }
      return health;
    } finally {
      candidate.close();
    }
  }

  Future<void> setServer(String value) async {
    if (user != null) throw const ApiError('请先退出登录，再更换电脑服务地址');
    final normalized = normalizeServer(value);
    final prefs = await SharedPreferences.getInstance();
    if (!await prefs.setString('server', normalized)) {
      throw const ApiError('无法保存电脑地址，请重试');
    }
    _api?.close();
    _api = null;
    server = normalized;
    notice = null;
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
    await _cacheUser();
    notice = null;
    notifyListeners();
  }

  Future<void> logout() async {
    try {
      await api.logout();
    } on ApiError catch (error) {
      if (error.code != 'connection_unavailable') rethrow;
    }
    await _clear();
    notifyListeners();
  }

  Future<void> _cacheUser() => _vault.write(
    key: 'offline_user:$server',
    value: jsonEncode({'user': user, 'test': isTestService}),
  );

  Future<void> _clear() async {
    token = null;
    expiresAt = null;
    user = null;
    isTestService = false;
    _api?.close();
    _api = null;
    await _vault.delete(key: 'access_token');
    await _vault.delete(key: 'expires_at');
    await _vault.delete(key: 'offline_user:$server');
  }

  void expire() {
    if (token == null) return;
    notice = '登录已过期，请重新登录';
    user = null;
    token = null;
    final oldApi = _api;
    final oldServer = server;
    _api = null;
    Future.microtask(() async {
      oldApi?.close();
      await _vault.delete(key: 'access_token');
      await _vault.delete(key: 'expires_at');
      await _vault.delete(key: 'offline_user:$oldServer');
    });
    notifyListeners();
  }
}
