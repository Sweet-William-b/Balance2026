import 'dart:convert';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'api.dart';
import 'session.dart';

String collectionDraftKey(Session session) =>
    'upload:${session.server}:${session.user?['id']}';

class CollectionStore {
  CollectionStore(Session session) : key = collectionDraftKey(session);
  final String key;

  List<Json> _read(SharedPreferences prefs) {
    final raw = prefs.getString(key);
    if (raw == null) return [];
    final data = jsonDecode(raw);
    if (data is Map) {
      return [
        {...asJson(data), 'id': 'legacy'},
      ];
    }
    return (data as List).map(asJson).toList();
  }

  Future<List<Json>> read() async =>
      _read(await SharedPreferences.getInstance());

  Future<void> update(String id, Json? item) async {
    final prefs = await SharedPreferences.getInstance();
    final all = _read(prefs);
    final index = all.indexWhere((value) => value['id'] == id);
    if (item == null) {
      if (index >= 0) all.removeAt(index);
    } else if (index >= 0) {
      all[index] = item;
    } else {
      all.add(item);
    }
    if (!await prefs.setString(key, jsonEncode(all))) {
      throw const ApiError('暂存失败，请检查手机存储空间');
    }
  }

  Future<List<Json>?> catalog() async {
    final raw = (await SharedPreferences.getInstance()).getString(
      '$key:catalog',
    );
    if (raw == null) return null;
    return (jsonDecode(raw) as List).map(asJson).toList();
  }

  Future<void> loadCatalog(Api api) async {
    final data = await Future.wait([
      api.get('/balances'),
      api.get('/weight-sets'),
      api.get('/upload-policy'),
    ]);
    final saved = await (await SharedPreferences.getInstance()).setString(
      '$key:catalog',
      jsonEncode(data),
    );
    if (!saved) throw const ApiError('无法缓存台账，请检查手机存储空间');
  }

  Future<Json?> pendingPicker() async {
    final raw = (await SharedPreferences.getInstance()).getString(
      '$key:picker',
    );
    return raw == null ? null : asJson(jsonDecode(raw));
  }

  Future<void> savePicker(Json? item) async {
    final prefs = await SharedPreferences.getInstance();
    final ok = item == null
        ? await prefs.remove('$key:picker')
        : await prefs.setString('$key:picker', jsonEncode(item));
    if (!ok) throw const ApiError('无法保存拍摄准备，请重试');
  }
}

class CollectionQueue extends ChangeNotifier {
  CollectionQueue(this.session) : store = CollectionStore(session);
  final Session session;
  final CollectionStore store;
  List<Json> entries = [];
  String? editing, active;
  double? progress;
  String? message;
  CancelToken? _cancel;
  bool _disposed = false;

  bool get validSession =>
      !_disposed &&
      session.canUpload &&
      collectionDraftKey(session) == store.key;

  void _changed() {
    if (!_disposed) notifyListeners();
  }

  Future<void> refresh() async {
    entries = await store.read();
    _changed();
  }

  Future<String?> send(String id, {bool manual = false}) async {
    if (!validSession || active != null || (!manual && editing == id)) {
      return null;
    }
    active = id;
    progress = 0;
    message = null;
    final cancel = _cancel = CancelToken();
    _changed();
    Json? entry;
    try {
      entry = (await store.read())
          .where((item) => item['id'] == id)
          .firstOrNull;
      if (!validSession || entry == null || entry['fields'] == null) {
        return null;
      }
      final file = File(entry['path'] as String);
      if (!await file.exists()) {
        throw const ApiError('本机视频已找不到，请重新选择', status: 422);
      }
      if (!validSession) return null;
      final result = await session.api.upload(
        file: file,
        filename: entry['filename'] as String,
        fields: asJson(entry['fields']),
        cancelToken: cancel,
        onProgress: (sent, total) {
          progress = total > 0 ? sent / total : null;
          _changed();
        },
      );
      final task = result['task_id'];
      if (task is! String || task.isEmpty) throw const ApiError('电脑未返回任务编号');
      await store.update(id, null);
      try {
        await file.delete();
      } on FileSystemException {
        // The task was accepted and the queue entry was already removed.
      }
      return task;
    } on ApiError catch (error) {
      message = error.message;
      final status = error.status;
      if (entry != null &&
          status != null &&
          status >= 400 &&
          status < 500 &&
          ![401, 408, 429].contains(status)) {
        await store.update(id, {...entry, 'issue': error.message});
      }
      if (manual) rethrow;
      return null;
    } finally {
      active = null;
      _cancel = null;
      await refresh();
    }
  }

  Future<void> drain() async {
    if (active != null || !validSession) return;
    try {
      await refresh();
      for (final item in List<Json>.of(entries)) {
        if (active != null || !validSession) return;
        if (item['fields'] != null &&
            item['issue'] == null &&
            item['id'] != editing) {
          final id = item['id'] as String;
          final sent = await send(id);
          if (sent == null &&
              message != null &&
              !entries.any(
                (entry) => entry['id'] == id && entry['issue'] != null,
              )) {
            return;
          }
        }
      }
    } catch (_) {
      message = '待上传列表暂时无法读取，请重试';
      _changed();
    }
  }

  void cancel() => _cancel?.cancel();

  @override
  void dispose() {
    _disposed = true;
    cancel();
    super.dispose();
  }
}
