import 'dart:convert';
import 'dart:io';

import 'package:ai_studio/services/api_client.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:ai_studio/services/local_db.dart';
import 'package:ai_studio/services/secrets.dart';
import 'package:ai_studio/state/app_state.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';

/// A fake backend speaking the real API's JSON and SSE formats.
class FakeBackend {
  bool up = true;
  final requests = <http.BaseRequest>[];
  final bodies = <String>[];
  String reply = 'Bonjour ! Comment puis-je aider ?';

  http.Client get client => MockClient.streaming((req, body) async {
        requests.add(req);
        final text = await body.bytesToString();
        bodies.add(text);
        if (!up) throw http.ClientException('connection refused');
        final path = req.url.path;
        http.StreamedResponse json(Object o, [int status = 200]) => http.StreamedResponse(
            Stream.value(utf8.encode(jsonEncode(o))), status,
            headers: {'content-type': 'application/json'});
        if (path.endsWith('/admin/health')) {
          return json({'status': 'ok', 'checks': {'database': {'status': 'ok'}}});
        }
        if (path.endsWith('/devices/register')) {
          return json({
            'user_id': 'u1', 'device_id': 'd1', 'device_secret': 's3cret',
            'access_token': 'tok', 'guest': true, 'notice': '...'
          }, 201);
        }
        if (path.endsWith('/devices/token')) return json({'access_token': 'tok2'});
        if (path.endsWith('/assistant/stream')) {
          final words = reply.split(' ');
          final events = StringBuffer()
            ..write('event: meta\ndata: {"conversation_id": "c1", "user_message_id": "m1"}\n\n');
          for (var i = 0; i < words.length; i++) {
            final w = i < words.length - 1 ? '${words[i]} ' : words[i];
            events.write('event: delta\ndata: ${jsonEncode({'text': w})}\n\n');
          }
          events.write('event: done\ndata: {"message_id": "m2", "output_tokens": 5}\n\n');
          return http.StreamedResponse(Stream.value(utf8.encode(events.toString())), 200,
              headers: {'content-type': 'text/event-stream'});
        }
        if (path.endsWith('/assistant/conversations/c1')) {
          return json({
            'id': 'c1', 'title': 'Salut', 'project_id': null,
            'created_at': '2026-12-19T00:00:00Z', 'updated_at': '2026-12-19T00:00:00Z',
            'messages': [
              {'id': 'm1', 'seq': 1, 'role': 'user', 'content': 'Salut', 'meta': {},
               'created_at': '2026-12-19T00:00:00Z'},
              {'id': 'm2', 'seq': 2, 'role': 'assistant', 'content': reply, 'meta': {},
               'created_at': '2026-12-19T00:00:01Z'},
            ]
          });
        }
        if (path.endsWith('/projects')) return json({'items': [], 'total': 0});
        if (path.endsWith('/models')) return json([]);
        if (path.endsWith('/tasks')) return json({'items': [], 'total': 0});
        return json({'detail': 'not found'}, 404);
      });
}

Future<AppState> makeApp(FakeBackend backend, {MemorySecretStore? secrets}) async {
  sqfliteFfiInit();
  // A fresh file per app: sqflite shares one in-memory database across opens.
  final dir = Directory.systemTemp.createTempSync('studio-test-');
  final db = await LocalDb.open(path: '${dir.path}/t.db', factory: databaseFactoryFfiNoIsolate);
  return AppState(
    db: db,
    secrets: secrets ?? MemorySecretStore(),
    api: ApiClient(baseUrl: 'http://server', client: backend.client),
    watchNetwork: false,
  );
}

/// Unmount the app and let request timeouts (30 s) expire inside the fake clock.
Future<void> unmount(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  await tester.pump(const Duration(seconds: 31));
}
