import 'dart:io';
import 'package:dio/dio.dart';

typedef Json = Map<String, dynamic>;
Json asJson(dynamic value) {
  if (value is! Map) throw const ApiError('服务响应格式不正确，请联系服务管理员');
  return Map<String, dynamic>.from(value);
}

List<Json> asItems(dynamic value) =>
    (asJson(value)['items'] as List).map(asJson).toList();
String display(dynamic value) =>
    value == null || value.toString().isEmpty ? '—' : value.toString();

String localDateTime(dynamic value) {
  final parsed = DateTime.tryParse(value?.toString() ?? '');
  return parsed == null
      ? display(value)
      : parsed.toLocal().toString().split('.').first;
}

class ApiError implements Exception {
  const ApiError(this.message, {this.code, this.status});
  final String message;
  final String? code;
  final int? status;
  @override
  String toString() => message;
}

String normalizeServer(String value) {
  final uri = Uri.tryParse(value.trim());
  if (uri == null ||
      !['http', 'https'].contains(uri.scheme) ||
      uri.host.isEmpty ||
      uri.userInfo.isNotEmpty ||
      uri.hasQuery ||
      uri.hasFragment ||
      (uri.path.isNotEmpty && uri.path != '/')) {
    throw const ApiError('请输入电脑服务地址，如 http://192.168.1.100:8770，不包含 /api/v1');
  }
  return value.trim().replaceFirst(RegExp(r'/+$'), '');
}

class Api {
  Api(String server, {String? token, Dio? client, this.onUnauthorized})
    : dio = client ?? Dio() {
    dio.options = BaseOptions(
      baseUrl: '${normalizeServer(server)}/api/v1',
      connectTimeout: const Duration(seconds: 8),
      receiveTimeout: const Duration(seconds: 30),
      headers: {if (token != null) 'Authorization': 'Bearer $token'},
      followRedirects: false,
    );
  }
  final Dio dio;
  final void Function()? onUnauthorized;
  Future<dynamic> _request(Future<Response<dynamic>> Function() action) async {
    try {
      return (await action()).data;
    } on DioException catch (e) {
      final status = e.response?.statusCode;
      if (status == 401) onUnauthorized?.call();
      final body = e.response?.data;
      final err = body is Map ? body['error'] : null;
      if (err is Map) {
        throw ApiError(
          err['message']?.toString() ?? '请求失败',
          code: err['code']?.toString(),
          status: status,
        );
      }
      final message = switch (e.type) {
        DioExceptionType.connectionTimeout ||
        DioExceptionType.receiveTimeout ||
        DioExceptionType.sendTimeout => '连接超时，请检查电脑服务和局域网后重试',
        DioExceptionType.cancel => '上传已取消；如电脑已接收，可在任务列表查看',
        DioExceptionType.connectionError => '无法连接电脑，请检查服务地址、Wi-Fi 和电脑服务',
        _ =>
          status == 401
              ? '登录已过期，请重新登录'
              : '请求失败${status == null ? '' : '（$status）'}，请重试',
      };
      final offline = const {
        DioExceptionType.connectionTimeout,
        DioExceptionType.connectionError,
        DioExceptionType.receiveTimeout,
        DioExceptionType.sendTimeout,
      }.contains(e.type);
      throw ApiError(
        message,
        status: status,
        code: offline ? 'connection_unavailable' : null,
      );
    } on FormatException {
      throw const ApiError('电脑返回的内容无法解析，请核对服务地址');
    }
  }

  Future<Json> get(String path, {Json? query}) async =>
      asJson(await _request(() => dio.get(path, queryParameters: query)));
  Future<Json> updateRecord(
    String id,
    String action,
    int version,
    Json fields,
  ) async {
    final path = '/records/${Uri.encodeComponent(id)}/$action';
    final data = {...fields, 'version_no': version};
    return asJson(
      await _request(() {
        return switch (action) {
          'measurements' || 'conditions' => dio.patch(path, data: data),
          'operator-verification' || 'submit' => dio.post(path, data: data),
          _ => throw ArgumentError.value(action, 'action'),
        };
      }),
    );
  }

  Future<Json> login(String username, String password) async => asJson(
    await _request(
      () => dio.post(
        '/auth/login',
        data: {'username': username, 'password': password},
      ),
    ),
  );
  Future<void> logout() async {
    await _request(() => dio.post('/auth/logout'));
  }

  Future<Json> upload({
    required File file,
    required String filename,
    required Json fields,
    required CancelToken cancelToken,
    required void Function(int, int) onProgress,
  }) async {
    final form = FormData.fromMap({
      ...fields,
      'file': await MultipartFile.fromFile(file.path, filename: filename),
    });
    return asJson(
      await _request(
        () => dio.post(
          '/tasks',
          data: form,
          cancelToken: cancelToken,
          onSendProgress: onProgress,
          options: Options(
            // The local server can reject permissions before reading the body.
            // Do not reuse a connection with an unread multipart request.
            persistentConnection: false,
            sendTimeout: const Duration(minutes: 30),
            receiveTimeout: const Duration(seconds: 60),
          ),
        ),
      ),
    );
  }

  void close() => dio.close(force: true);
}
