import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

import '../core/sse.dart';
import 'connection.dart';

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

  /// Called when a request fails at the network level, so the app re-checks the server.
  void Function()? onNetworkError;

  Future<http.StreamedResponse> _go(http.BaseRequest req, Duration timeout) async {
    if (!cleartextAllowed(req.url)) {
      throw ApiException(0, 'insecure', 'HTTPS required for ${req.url.host}');
    }
    try {
      return await _http.send(req).timeout(timeout);
    } on ApiException {
      rethrow;
    } catch (e) {
      onNetworkError?.call();
      throw ApiException(0, 'network', '$e');
    }
  }

  Future<Probe> probe() => probeServer(_http, baseUrl);

  Future<String?> discover() => discoverServer(_http);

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
    final res =
        await http.Response.fromStream(await _go(req, timeout ?? const Duration(seconds: 30)));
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


  Future<Map<String, dynamic>> registerDevice(String installationId, String locale) async =>
      Map<String, dynamic>.from(await _send('POST', '/devices/register', body: {
        'installation_id': installationId,
        'platform': 'android',
        'locale': locale,
        'app_version': '0.7.0',
      }));

  Future<String> refreshToken(String deviceId, String secret) async {
    final d = await _send('POST', '/devices/token',
        body: {'device_id': deviceId, 'device_secret': secret});
    return d['access_token'] as String;
  }

  Future<List<dynamic>> models() async => await _send('GET', '/models') as List;

  Future<List<dynamic>> conversations({String? q}) async =>
      (await _send('GET', '/assistant/conversations', query: {'q': ?q, 'limit': '100'}))['items']
          as List;

  Future<void> renameConversation(String id, String title) =>
      _send('PATCH', '/assistant/conversations/$id', body: {'title': title});

  Future<void> archiveConversation(String id) =>
      _send('PATCH', '/assistant/conversations/$id', body: {'is_archived': true});

  Future<void> deleteConversation(String id) => _send('DELETE', '/assistant/conversations/$id');

  /// Markdown export, produced by the server from the stored conversation.
  Future<String> exportConversation(String id) async {
    final req = http.Request('GET', _u('/assistant/conversations/$id/export', {'format': 'md'}))
      ..headers.addAll(_headers);
    final res = await http.Response.fromStream(await _go(req, const Duration(seconds: 30)));
    if (res.statusCode >= 400) throw ApiException(res.statusCode, 'export', 'export failed');
    return utf8.decode(res.bodyBytes);
  }

  Future<List<dynamic>> searchMessages(String q) async =>
      (await _send('GET', '/assistant/search', query: {'q': q, 'limit': '50'}))['items'] as List;

  Future<List<dynamic>> memories() async => await _send('GET', '/memories') as List;

  Future<Map<String, dynamic>> addMemory(String content, {String? sourceMessageId}) async =>
      Map<String, dynamic>.from(await _send('POST', '/memories',
          body: {'content': content, 'source_message_id': ?sourceMessageId}));

  Future<void> setMemoryEnabled(String id, bool enabled) =>
      _send('PATCH', '/memories/$id', body: {'enabled': enabled});

  Future<void> deleteMemory(String id) => _send('DELETE', '/memories/$id');

  /// Multipart upload. The server decides the type from the bytes and may refuse the file.
  Future<Map<String, dynamic>> uploadFile(String name, Uint8List bytes) async {
    final req = http.MultipartRequest('POST', _u('/files/upload'))
      ..headers.addAll({if (token != null) 'authorization': 'Bearer $token'})
      ..files.add(http.MultipartFile.fromBytes('file', bytes, filename: name));
    final res = await http.Response.fromStream(await _go(req, const Duration(seconds: 120)));
    final text = utf8.decode(res.bodyBytes);
    if (res.statusCode >= 400) {
      Object? detail;
      try {
        detail = jsonDecode(text)['detail'];
      } catch (_) {}
      throw ApiException(res.statusCode, 'upload', '${detail ?? text}');
    }
    return Map<String, dynamic>.from(jsonDecode(text));
  }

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
  Stream<SseEvent> chatStream(String message,
          {String? conversationId, String? modelId, List<String> attachments = const []}) =>
      _stream('POST', '/assistant/stream', {
        'message': message,
        'conversation_id': ?conversationId,
        'model_id': ?modelId,
        if (attachments.isNotEmpty) 'attachments': attachments,
      });

  Stream<SseEvent> regenerateStream(String conversationId, {String? modelId}) =>
      _stream('POST', '/assistant/conversations/$conversationId/regenerate',
          {'model_id': ?modelId});

  Stream<SseEvent> editStream(String messageId, String message, {String? modelId}) =>
      _stream('POST', '/assistant/messages/$messageId/edit',
          {'message': message, 'model_id': ?modelId});

  Stream<SseEvent> taskStream(String taskId) => _stream('GET', '/tasks/$taskId/stream', null);

  Stream<SseEvent> _stream(String method, String path, Map<String, dynamic>? body) async* {
    final req = http.Request(method, _u(path))
      ..headers.addAll(_headers)
      ..headers['accept'] = 'text/event-stream';
    if (body != null) req.body = jsonEncode(body);
    final res = await _go(req, const Duration(seconds: 30)); // time to first byte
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
