import 'dart:convert';
import 'dart:io';
import 'package:shared_preferences/shared_preferences.dart';
import 'api.dart';
import 'session.dart';

String collectionDraftKey(Session session) =>
    'upload:${session.server}:${session.user?['id']}';

Future<Json?> readCollectionDraft(Session session) async {
  final prefs = await SharedPreferences.getInstance();
  final value = prefs.getString(collectionDraftKey(session));
  if (value == null) return null;
  final draft = asJson(jsonDecode(value));
  final path = draft['path'];
  if (path is! String || !await File(path).exists()) return null;
  return draft;
}
