/// End-to-end check against a REAL backend (no fake HTTP client). Skipped unless
/// STUDIO_LIVE_URL is set, e.g.:
///   STUDIO_LIVE_URL=http://127.0.0.1:8000 flutter test test/live_backend_test.dart
/// STUDIO_LIVE_CONTROL (optional) is a file the test writes "stop"/"start" into so a
/// helper script can stop and restart the server to test automatic reconnection.
library;

import 'dart:io';

import 'package:ai_studio/services/api_client.dart';
import 'package:ai_studio/services/connection.dart';
import 'package:ai_studio/services/local_db.dart';
import 'package:ai_studio/services/secrets.dart';
import 'package:ai_studio/state/app_state.dart';
import 'package:ai_studio/state/chat_state.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:sqflite_common_ffi/sqflite_ffi.dart';

final url = Platform.environment['STUDIO_LIVE_URL'];
final control = Platform.environment['STUDIO_LIVE_CONTROL'];

Future<AppState> liveApp(MemorySecretStore secrets) async {
  sqfliteFfiInit();
  final dir = Directory.systemTemp.createTempSync('studio-live-');
  final db = await LocalDb.open(path: '${dir.path}/t.db', factory: databaseFactoryFfiNoIsolate);
  await db.set('server', url!);
  return AppState(
    db: db,
    secrets: secrets,
    api: ApiClient(baseUrl: url!, client: http.Client()),
    watchNetwork: false,
  );
}

Future<void> waitFor(bool Function() ok, {int seconds = 30}) async {
  for (var i = 0; i < seconds * 10 && !ok(); i++) {
    await Future<void>.delayed(const Duration(milliseconds: 100));
  }
}

void main() {
  final skip = url == null ? 'set STUDIO_LIVE_URL to run against a real backend' : null;

  test('connects to the real backend, registers, and stores a message', () async {
    final secrets = MemorySecretStore();
    final app = await liveApp(secrets);
    await app.init();
    expect(app.status, ConnStatus.online, reason: '${app.statusDetail}');
    expect(app.serverVersion, isNotNull);
    expect(app.latencyMs, isNotNull);
    expect(app.api.token, isNotNull);
    expect(secrets.values['device_secret'], isNotNull);

    // Real conversation round trip. With a model on the server the answer must be real
    // text; without one the backend keeps the message and says so clearly.
    final chat = ChatState(app);
    await chat.send('Réponds en un mot : capitale de la Tunisie ?');
    expect(chat.conversationId, isNotNull);
    final conv = await app.api.conversation(chat.conversationId!);
    final msgs = conv['messages'] as List;
    expect(msgs.first['content'], 'Réponds en un mot : capitale de la Tunisie ?');
    if ((app.aiModels ?? 0) > 0) {
      expect(chat.error, isNull);
      expect(msgs.last['role'], 'assistant');
      expect((msgs.last['content'] as String).trim(), isNotEmpty);
      // ignore: avoid_print
      print('AI reply: ${msgs.last['content']} (${msgs.last['meta']?['served_model']})');
    } else {
      expect(chat.error, isNotNull); // e.g. "no AI model is configured or reachable"
    }

    // A second launch reuses the stored device secret for a fresh token.
    final again = await liveApp(secrets);
    await again.init();
    expect(again.online, isTrue);
  }, skip: skip);

  test('server stops: offline + draft; server back: reconnects and sends the draft', () async {
    final app = await liveApp(MemorySecretStore());
    await app.init();
    expect(app.online, isTrue);
    final chat = ChatState(app);

    File(control!).writeAsStringSync('stop');
    await waitFor(() => File(control!).readAsStringSync() == 'stopped');
    final sw = Stopwatch()..start();
    await app.checkConnection();
    expect(app.status, ConnStatus.serverUnreachable, reason: '${app.statusDetail}');
    expect(sw.elapsed, lessThan(const Duration(seconds: 8))); // never blocks the app
    await chat.send('Message écrit pendant la coupure');
    expect(chat.error, 'offline_queued');
    expect(app.pendingDrafts, 1);

    File(control!).writeAsStringSync('start');
    await waitFor(() => File(control!).readAsStringSync() == 'started');
    // What the reconnect timer does in the app: check again until the server answers.
    await waitFor(() => app.online, seconds: 1);
    for (var i = 0; i < 20 && !app.online; i++) {
      await app.checkConnection();
      await Future<void>.delayed(const Duration(milliseconds: 500));
    }
    expect(app.online, isTrue);
    await waitFor(() => app.pendingDrafts == 0, seconds: 15);
    expect(app.pendingDrafts, 0);
    final hits = await app.api.searchMessages('pendant la coupure');
    expect(hits, isNotEmpty); // the draft really reached the server
  }, skip: skip ?? (control == null ? 'set STUDIO_LIVE_CONTROL' : null),
      timeout: const Timeout(Duration(minutes: 3)));
}
