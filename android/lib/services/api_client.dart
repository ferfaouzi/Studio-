import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import '../core/sse.dart';

class ApiException implements Exception {
  ApiException(this.status, this.code, this.message);
  final int status;
  final String code;
  final String message;
  @override
  String toString() => message;
}

/// Thin client for the backend REST API (/api/v1). Holds no provider keys: only the
/// device token issued by the server.
class ApiClient {
  ApiClient({required this.baseUrl, http.Client? client}) : _http = client ?? http.Client();

  String baseUrl;
  String? token;
  final http.Client _http;

  Uri _u(String path, [Map<String, String>? q]) =>
      Uri.parse('${baseUrl.replaceAll(RegExp(r'/+$'), '')}/api/v1$path')
          .replace(queryParameters: q);

  Map<String, String> get _headers => {
        'content-type': 'application/json',
        if (token != null) 'authorization': 'Bearer $token',
      };

  Future<dynamic> _send(String method, String path,
      {Object? body, Map<String, String>? query, Duration? timeout}) async {
    final req = http.Request(method, _u(path, query))..headers.addAll(_headers);
    if (body != null) req.body = jsonEncode(body);
    final res = await http.Response.fromStream(
        await _http.send(req).timeout(timeout ?? const Duration(seconds: 30)));
    final text = utf8.decode(res.bodyBytes);
    final data = text.isEmpty ? null : jsonDecode(text);
    if (res.statusCode >= 400) {
      final detail = data is Map ? data['detail'] : null;
      if (detail is Map) {
        throw ApiException(res.statusCode, '${detail['code']}', '${detail['message']}');
      }
      throw ApiException(res.statusCode, 'http_${res.statusCode}', '${detail ?? text}');
    }
    return data;
  }

  Future<bool> health() async {
    try {
      final d = await _send('GET', '/admin/health', timeout: const Duration(seconds: 5));
      return d is Map && d['checks']?['database']?['status'] == 'ok';
    } catch (_) {
      return false;
    }
  }

  Future<Map<String, dynamic>> registerDevice(String installationId, String locale) async =>
      Map<String, dynamic>.from(await _send('POST', '/devices/register', body: {
        'installation_id': installationId,
        'platform': 'android',
        'locale': locale,
        'app_version': '0.4.0',
      }));

  Future<String> refreshToken(String deviceId, String secret) async {
    final d = await _send('POST', '/devices/token',
        body: {'device_id': deviceId, 'device_secret': secret});
    return d['access_token'] as String;
  }

  Future<List<dynamic>> models() async => await _send('GET', '/models') as List;

  Future<List<dynamic>> conversations() async =>
      (await _send('GET', '/assistant/conversations'))['items'] as List;

  Future<Map<String, dynamic>> conversation(String id) async =>
      Map<String, dynamic>.from(await _send('GET', '/assistant/conversations/$id'));

  Future<List<dynamic>> projects() async => (await _send('GET', '/projects'))['items'] as List;

  Future<Map<String, dynamic>> createProject(String name) async =>
      Map<String, dynamic>.from(await _send('POST', '/projects', body: {'name': name}));

  Future<Map<String, dynamic>> startExecution(String projectId, Map<String, dynamic> source) async =>
      Map<String, dynamic>.from(await _send('POST', '/execution/start',
          body: {'project_id': projectId, 'source': source}));

  Future<List<dynamic>> tasks() async => (await _send('GET', '/tasks'))['items'] as List;

  Future<Map<String, dynamic>> task(String id) async =>
      Map<String, dynamic>.from(await _send('GET', '/tasks/$id'));

  Future<void> cancelTask(String id) => _send('POST', '/tasks/$id/cancel');

  Future<Map<String, dynamic>> retryTask(String id) async =>
      Map<String, dynamic>.from(await _send('POST', '/tasks/$id/retry'));

  Future<List<dynamic>> artifacts(String projectId) async =>
      await _send('GET', '/projects/$projectId/artifacts') as List;

  String fileUrl(String fileId) => _u('/files/$fileId').toString();

  /// POST /assistant/stream. Cancel the subscription to stop generation.
  Stream<SseEvent> chatStream(String message, {String? conversationId, String? modelId}) =>
      _stream('POST', '/assistant/stream', {
        'message': message,
        'conversation_id': ?conversationId,
        'model_id': ?modelId,
      });

  Stream<SseEvent> taskStream(String taskId) => _stream('GET', '/tasks/$taskId/stream', null);

  Stream<SseEvent> _stream(String method, String path, Map<String, dynamic>? body) async* {
    final req = http.Request(method, _u(path))
      ..headers.addAll(_headers)
      ..headers['accept'] = 'text/event-stream';
    if (body != null) req.body = jsonEncode(body);
    final res = await _http.send(req);
    if (res.statusCode >= 400) {
      final text = await res.stream.bytesToString();
      Object? detail;
      try {
        detail = jsonDecode(text)['detail'];
      } catch (_) {}
      if (detail is Map) {
        throw ApiException(res.statusCode, '${detail['code']}', '${detail['message']}');
      }
      throw ApiException(res.statusCode, 'http_${res.statusCode}', '${detail ?? text}');
    }
    yield* parseSse(res.stream);
  }
}
