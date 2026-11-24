import 'dart:convert';
import 'dart:io';

import 'package:balance_mobile/src/api.dart';
import 'package:balance_mobile/src/collection_draft.dart';
import 'package:balance_mobile/src/session.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

class QueueTestApi extends Api {
  QueueTestApi() : super('http://127.0.0.1:8770');
  final sent = <String>[];
  bool offline = true;

  @override
  Future<Json> upload({
    required File file,
    required String filename,
    required Json fields,
    required CancelToken cancelToken,
    required void Function(int, int) onProgress,
  }) async {
    sent.add(fields['client_request_id'] as String);
    if (offline) {
      throw const ApiError('暂时无法连接电脑', code: 'connection_unavailable');
    }
    onProgress(1, 1);
    return {'task_id': 'server-${fields['client_request_id']}'};
  }
}

class QueueTestSession extends Session {
  @override
  final QueueTestApi api = QueueTestApi();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test(
    'offline queue survives reopening and retries the same request only after reconnect',
    () async {
      final session = QueueTestSession()
        ..user = {
          'id': 'operator-a',
          'permissions': ['task:create'],
        };
      final directory = await Directory.systemTemp.createTemp(
        'capture_queue_test',
      );
      addTearDown(() async {
        await directory.delete(recursive: true);
        session.api.close();
      });
      final legacy = await File(
        '${directory.path}/legacy.mp4',
      ).writeAsBytes([1]);
      final first = await File('${directory.path}/one.mp4').writeAsBytes([2]);
      final second = await File('${directory.path}/two.mp4').writeAsBytes([3]);
      SharedPreferences.setMockInitialValues({
        collectionDraftKey(session): jsonEncode({'path': legacy.path}),
      });

      final initial = CollectionQueue(session);
      final payload = {
        'fields': {'client_request_id': 'unchanged-first'},
        'id': 'one',
        'path': first.path,
        'filename': 'one.mp4',
      };
      await initial.store.update('one', payload);
      await initial.store.update('two', {
        'fields': {'client_request_id': 'second-task'},
        'id': 'two',
        'path': second.path,
        'filename': 'two.mp4',
      });
      await initial.drain();
      expect(session.api.sent, ['unchanged-first']);
      expect(await first.exists(), isTrue);
      expect(await second.exists(), isTrue);
      initial.dispose();

      final restarted = CollectionQueue(session);
      addTearDown(restarted.dispose);
      expect((await restarted.store.read()).map((item) => item['id']), [
        'legacy',
        'one',
        'two',
      ]);
      final anotherAccount = Session()..user = {'id': 'operator-b'};
      expect(await CollectionStore(anotherAccount).read(), isEmpty);

      session.api.offline = false;
      await restarted.drain();
      expect(session.api.sent, [
        'unchanged-first',
        'unchanged-first',
        'second-task',
      ]);
      expect(await first.exists(), isFalse);
      expect(await second.exists(), isFalse);
      expect(await legacy.exists(), isTrue);
      expect((await restarted.store.read()).single['id'], 'legacy');
    },
  );
}
