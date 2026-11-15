// Opt-in checks against a disposable, seeded instance of the real web backend.
// Run with BALANCE_TASK_WORKER=0 so uploads remain queued, without fake results.
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:balance_mobile/src/api.dart';
import 'package:balance_mobile/src/upload.dart';

void main() {
  const server = String.fromEnvironment('WEB_TEST_URL');
  test(
    'real web login, catalog, multipart, idempotency, records and permissions',
    () async {
      final publicApi = Api(server);
      addTearDown(publicApi.close);
      expect((await publicApi.get('/health'))['service'], 'balance-backend');
      await expectLater(
        publicApi.get('/tasks'),
        throwsA(isA<ApiError>().having((e) => e.status, 'status', 401)),
      );
      final login = await publicApi.login('liyi', 'Balance2026');
      final api = Api(server, token: login['access_token'] as String);
      addTearDown(api.close);
      expect((await api.get('/auth/me'))['id'], login['user']['id']);
      final balances = asItems(await api.get('/balances'));
      final weights = asItems(await api.get('/weight-sets'));
      expect(balances, isNotEmpty);
      expect(weights, isNotEmpty);
      expect(
        (await api.get('/upload-policy'))['max_file_size_bytes'],
        2147483648,
      );

      final fields = <String, dynamic>{
        'client_request_id':
            'phone-test-${DateTime.now().microsecondsSinceEpoch}',
        'balance_id': balances.first['id'],
        'weight_set_id': weights.first['id'],
        'department': '手机接口联调',
        'video_start_time': isoOffset(DateTime(2026, 10, 24, 9, 30, 5)),
        'source': 'mobile',
      };
      Future<Json> upload(Api client, Json data) => client.upload(
        file: File('tools/fixtures/sample.mp4'),
        filename: 'sample.mp4',
        fields: data,
        cancelToken: CancelToken(),
        onProgress: (_, _) {},
      );
      final task = await upload(api, fields);
      expect(task['task_id'], isNotEmpty);
      expect(task['status'], 'queued');
      expect((await upload(api, fields))['task_id'], task['task_id']);
      await expectLater(
        upload(api, {...fields, 'department': 'changed'}),
        throwsA(isA<ApiError>().having((e) => e.status, 'status', 409)),
      );
      final uploaded = await api.get('/tasks/${task['task_id']}');
      expect(
        DateTime.parse(uploaded['video_start_time'] as String),
        DateTime.parse(fields['video_start_time'] as String),
      );
      expect(
        asItems(
          await api.get('/tasks'),
        ).any((row) => row['task_id'] == task['task_id']),
        isTrue,
      );
      final reviewerLogin = await publicApi.login('qiyi', 'Balance2026');
      final webOptions = Options(
        headers: {'Cookie': 'balance_session=${reviewerLogin['access_token']}'},
      );
      final web = Dio();
      addTearDown(web.close);
      final webTasks = asJson(
        (await web.get('$server/api/tasks', options: webOptions)).data,
      );
      expect(
        asItems(webTasks).any(
          (row) =>
              row['task_id'] == task['task_id'] && row['source'] == 'mobile',
        ),
        isTrue,
      );

      final records = asItems(await api.get('/records'));
      expect(records, isNotEmpty);
      final detail = await api.get('/records/${records.first['record_id']}');
      expect(detail['balance'], isA<Map>());
      expect(detail['weight_set'], isA<Map>());
      expect(detail['version_no'], isA<int>());
      expect(detail['last_updated'], isNotNull);
      final measurements = detail['measurements'] as List;
      expect(measurements, hasLength(9));
      expect(measurements.first['raw_value'], isA<String>());
      final webRecord = asJson(
        (await web.get(
          '$server/api/records/${detail['record_id']}',
          options: webOptions,
        )).data,
      );
      expect(webRecord['record']['recordNo'], detail['record_no']);
      expect(webRecord['record']['versionNo'], detail['version_no']);
      expect(
        webRecord['record']['status'] == 'rejected'
            ? 'returned'
            : webRecord['record']['status'],
        detail['record_status'],
      );

      final reviewer = Api(
        server,
        token: reviewerLogin['access_token'] as String,
      );
      addTearDown(reviewer.close);
      expect(
        (reviewerLogin['user']['permissions'] as List),
        isNot(contains('task:create')),
      );
      await expectLater(
        upload(reviewer, fields),
        throwsA(isA<ApiError>().having((e) => e.status, 'status', 403)),
      );
      await reviewer.logout();
      await api.logout();
      await expectLater(
        api.get('/auth/me'),
        throwsA(isA<ApiError>().having((e) => e.status, 'status', 401)),
      );
    },
    skip: server.isEmpty
        ? 'Provide WEB_TEST_URL for an isolated real backend'
        : false,
  );
}
