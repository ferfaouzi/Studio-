import 'dart:convert';
import 'dart:io';

import 'package:ai_studio/services/api_client.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ai_studio/services/local_db.dart';
import 'package:ai_studio/services/picker.dart';
import 'package:ai_studio/services/secrets.dart';
import 'package:ai_studio/state/app_state.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';

/// A fake backend speaking the real API's JSON and SSE formats, with a small in-memory
/// conversation so regenerate/edit/memory flows behave like the server.
class FakeBackend {
  bool up = true;
  final requests = <http.BaseRequest>[];
  final bodies = <String>[];
  String reply = 'Bonjour ! Comment puis-je aider ?';
  String title = 'Salut';
  bool deleted = false;
  String health = 'ok'; // ok | degraded | html
  int tokenFailures = 0;
  final downHosts = <String>{};
  String? discoveryAnswer;
  bool registerConflictOnce = false;
  final messages = <Map<String, dynamic>>[];
  final memories = <Map<String, dynamic>>[];
  int _ids = 0;

  String _id(String p) => '$p${++_ids}';

  Map<String, dynamic> _msg(String role, String content, {List attachments = const []}) => {
        'id': _id('m'), 'seq': messages.length + 1, 'role': role, 'content': content,
        'attachments': attachments, 'meta': {}, 'created_at': '2026-12-19T00:00:00Z',
      };

  http.StreamedResponse _sse(String userMsgId) {
    final words = reply.split(' ');
    final events = StringBuffer()
      ..write('event: meta\ndata: {"conversation_id": "c1", "user_message_id": "$userMsgId",'
          ' "context_dropped": 0}\n\n');
    for (var i = 0; i < words.length; i++) {
      final w = i < words.length - 1 ? '${words[i]} ' : words[i];
      events.write('event: delta\ndata: ${jsonEncode({'text': w})}\n\n');
    }
    final m = _msg('assistant', reply);
    messages.add(m);
    events.write('event: done\ndata: {"message_id": "${m['id']}", "output_tokens": 5}\n\n');
    return http.StreamedResponse(Stream.value(utf8.encode(events.toString())), 200,
        headers: {'content-type': 'text/event-stream'});
  }

  http.Client get client => MockClient.streaming((req, body) async {
        requests.add(req);
        final text = utf8.decode(await body.toBytes(), allowMalformed: true);
        bodies.add(text);
        if (!up || downHosts.contains(req.url.host)) {
          throw http.ClientException('connection refused');
        }
        final path = req.url.path;
        final method = req.method;
        http.StreamedResponse json(Object? o, [int status = 200]) => http.StreamedResponse(
            Stream.value(o == null ? <int>[] : utf8.encode(jsonEncode(o))), status,
            headers: {'content-type': 'application/json'});
        Map<String, dynamic> b() => text.isEmpty ? {} : jsonDecode(text) as Map<String, dynamic>;
        if (path.endsWith('/server.json')) {
          return discoveryAnswer == null
              ? json({'detail': 'not found'}, 404)
              : json({'url': discoveryAnswer});
        }
        if (path.endsWith('/admin/health')) {
          if (health == 'html') {
            return http.StreamedResponse(Stream.value(utf8.encode('<html>router</html>')), 200);
          }
          if (health == 'degraded') {
            return json({
              'status': 'degraded', 'version': '0.5.0',
              'checks': {'database': {'status': 'error'}, 'redis': {'status': 'ok'}}
            }, 503);
          }
          return json({
            'status': 'ok', 'version': '0.6.0', 'ai': {'models_available': 3},
            'checks': {'database': {'status': 'ok'}}
          });
        }
        if (path.endsWith('/devices/register')) {
          if (registerConflictOnce) {
            registerConflictOnce = false;
            return json({'detail': 'installation already registered'}, 409);
          }
          return json({
            'user_id': 'u1', 'device_id': 'd1', 'device_secret': 's3cret',
            'access_token': 'tok', 'guest': true, 'notice': '...'
          }, 201);
        }
        if (path.endsWith('/devices/token')) {
          if (tokenFailures > 0) {
            tokenFailures--;
            return json({'detail': 'invalid device credentials'}, 401);
          }
          return json({'access_token': 'tok2'});
        }
        if (path.endsWith('/files/upload')) {
          final name = RegExp(r'filename="([^"]+)"').firstMatch(text)?.group(1) ?? 'f';
          return json({'id': 'f-$name', 'path': 'uploads/$name', 'mime_type': 'image/png'}, 201);
        }
        if (path.endsWith('/assistant/stream')) {
          final names = [for (final a in (b()['attachments'] ?? []) as List) {'name': '$a'}];
          final u = _msg('user', b()['message'] as String, attachments: names);
          messages.add(u);
          return _sse(u['id'] as String);
        }
        if (path.endsWith('/regenerate')) {
          if (messages.isNotEmpty && messages.last['role'] == 'assistant') messages.removeLast();
          return _sse(messages.last['id'] as String);
        }
        final edit = RegExp(r'/assistant/messages/([^/]+)/edit$').firstMatch(path);
        if (edit != null) {
          final i = messages.indexWhere((m) => m['id'] == edit.group(1));
          if (i < 0) return json({'detail': 'not found'}, 404);
          messages.removeRange(i, messages.length);
          final u = _msg('user', b()['message'] as String);
          messages.add(u);
          return _sse(u['id'] as String);
        }
        if (path.endsWith('/assistant/conversations/c1')) {
          if (method == 'DELETE') {
            deleted = true;
            return json(null, 204);
          }
          if (method == 'PATCH') {
            title = (b()['title'] ?? title) as String;
            return json({'id': 'c1', 'title': title});
          }
          return json({
            'id': 'c1', 'title': title, 'project_id': null,
            'created_at': '2026-12-19T00:00:00Z', 'updated_at': '2026-12-19T00:00:00Z',
            'messages': messages,
          });
        }
        if (path.endsWith('/assistant/conversations')) {
          return json({
            'items': [
              if (!deleted && messages.isNotEmpty)
                {'id': 'c1', 'title': title, 'updated_at': '2026-12-19T00:00:00Z'}
            ],
            'total': 1
          });
        }
        if (path.endsWith('/memories') && method == 'POST') {
          final m = {'id': _id('mem'), 'content': b()['content'], 'enabled': true};
          memories.add(m);
          return json(m, 201);
        }
        if (path.endsWith('/memories')) return json(memories);
        final mem = RegExp(r'/memories/([^/]+)$').firstMatch(path);
        if (mem != null) {
          final m = memories.firstWhere((x) => x['id'] == mem.group(1));
          if (method == 'DELETE') {
            memories.remove(m);
            return json(null, 204);
          }
          m.addAll(b());
          return json(m);
        }
        if (path.endsWith('/projects')) return json({'items': [], 'total': 0});
        if (path.endsWith('/models')) return json([]);
        if (path.endsWith('/tasks')) return json({'items': [], 'total': 0});
        return json({'detail': 'not found'}, 404);
      });
}

Future<AppState> makeApp(FakeBackend backend,
    {MemorySecretStore? secrets, FilePickFn? pick, bool discovery = false}) async {
  sqfliteFfiInit();
  // A fresh file per app: sqflite shares one in-memory database across opens.
  final dir = Directory.systemTemp.createTempSync('studio-test-');
  final db = await LocalDb.open(path: '${dir.path}/t.db', factory: databaseFactoryFfiNoIsolate);
  return AppState(
    db: db,
    secrets: secrets ?? MemorySecretStore(),
    api: ApiClient(baseUrl: 'http://server', client: backend.client),
    watchNetwork: false,
    pickFiles: pick ?? () async => [],
    discoveryEnabled: discovery,
  );
}

/// Unmount the app and let request timeouts (30 s) expire inside the fake clock.
Future<void> unmount(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  await tester.pump(const Duration(seconds: 31));
}
