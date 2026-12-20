import 'package:ai_studio/main.dart';
import 'package:ai_studio/services/connection.dart';
import 'package:ai_studio/services/secrets.dart';
import 'package:ai_studio/state/app_state.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import 'helpers.dart';

void main() {
  test('HTTP only to the local network, HTTPS everywhere else', () {
    expect(cleartextAllowed(Uri.parse('http://192.168.1.10:8000')), isTrue);
    expect(cleartextAllowed(Uri.parse('http://10.0.2.2:8000')), isTrue);
    expect(cleartextAllowed(Uri.parse('http://172.20.0.5')), isTrue);
    expect(cleartextAllowed(Uri.parse('http://studio.local:8000')), isTrue);
    expect(cleartextAllowed(Uri.parse('http://172.32.0.5')), isFalse);
    expect(cleartextAllowed(Uri.parse('http://example.com')), isFalse);
    expect(cleartextAllowed(Uri.parse('https://example.com')), isTrue);
    expect(normaliseServer('192.168.1.10:8000/'), 'http://192.168.1.10:8000');
    expect(normaliseServer('studio.example.com'), 'https://studio.example.com');
    expect(normaliseServer('ftp://x'), isNull);
    expect(normaliseServer('   '), isNull);
  });

  test('reconnection backoff grows to one minute', () {
    expect([for (var i = 0; i <= 6; i++) AppState.backoff(i).inSeconds],
        [3, 3, 6, 12, 24, 48, 60]);
  });

  test('every failure is classified from the real answer', () async {
    final b = FakeBackend();
    Future<ConnStatus> probe([String url = 'http://10.0.2.2:8000']) async =>
        (await probeServer(b.client, url)).status;
    expect(await probe(), ConnStatus.online);
    expect(await probe(''), ConnStatus.notConfigured);
    expect(await probe('http://example.com'), ConnStatus.insecureBlocked);
    b.health = 'degraded';
    final d = await probeServer(b.client, 'http://10.0.2.2:8000');
    expect(d.status, ConnStatus.serverDegraded);
    expect(d.detail, 'database');
    b.health = 'html'; // a captive portal or another web server
    expect(await probe(), ConnStatus.notOurServer);
    b
      ..health = 'ok'
      ..up = false;
    expect(await probe(), ConnStatus.serverUnreachable);
  });

  test('a typed server address is validated and normalised', () async {
    final b = FakeBackend();
    final app = await makeApp(b);
    await app.init();
    expect(await app.setServer('ftp://nope'), isFalse);
    expect(await app.setServer('server'), isTrue); // normalised to https://server
    expect(app.api.baseUrl, 'https://server');
    expect(app.online, isTrue);
  });

  test('built-in server moved: the published server.json is used (HTTPS only)', () async {
    final b = FakeBackend()
      ..downHosts.add('10.0.2.2')
      ..discoveryAnswer = 'https://cloud.example';
    final app = await makeApp(b, discovery: true);
    await app.init();
    expect(app.online, isTrue);
    expect(app.api.baseUrl, 'https://cloud.example');
    expect(app.aiModels, 3);
    expect(await app.db.get('server'), 'https://cloud.example');

    final insecure = FakeBackend()
      ..downHosts.add('10.0.2.2')
      ..discoveryAnswer = 'http://cloud.example';
    final app2 = await makeApp(insecure, discovery: true);
    await app2.init();
    expect(app2.online, isFalse); // never follows a discovery answer to plain HTTP
  });

  test('an address typed by the user is never replaced by discovery', () async {
    final b = FakeBackend()..discoveryAnswer = 'https://cloud.example';
    final app = await makeApp(b, discovery: true);
    await app.init();
    b.downHosts.add('192.168.1.50');
    await app.setServer('192.168.1.50:8000');
    expect(app.online, isFalse);
    expect(app.api.baseUrl, 'http://192.168.1.50:8000');
  });

  test('a lost device secret starts a new guest identity instead of failing', () async {
    final b = FakeBackend();
    final secrets = MemorySecretStore();
    await (await makeApp(b, secrets: secrets)).init();
    secrets.values.remove('device_secret'); // e.g. keystore cleared
    secrets.values.remove('device_id');
    b.registerConflictOnce = true;
    final again = await makeApp(b, secrets: secrets);
    await again.init();
    expect(again.online, isTrue);
  });

  test('a rejected device token triggers a fresh guest registration', () async {
    final b = FakeBackend();
    final secrets = MemorySecretStore();
    await (await makeApp(b, secrets: secrets)).init(); // registers
    b.tokenFailures = 1; // e.g. the server database was reset
    final again = await makeApp(b, secrets: secrets);
    await again.init();
    expect(again.online, isTrue);
    expect(again.api.token, 'tok');
    expect(b.requests.where((r) => r.url.path.endsWith('/devices/register')), hasLength(2));
  });

  test('offline switch: no network traffic, drafts kept, sent when back online', () async {
    final b = FakeBackend();
    final app = await makeApp(b);
    await app.init();
    expect(app.online, isTrue);
    await app.setForcedOffline(true);
    expect(app.status, ConnStatus.forcedOffline);
    final before = b.requests.length;
    await app.checkConnection();
    expect(b.requests.length, before); // offline really means no calls
    await app.addDraft(null, 'à envoyer plus tard');
    expect(app.pendingDrafts, 1);
    var sent = <String>[];
    app.onDraftFlush((_, text) async => sent.add(text));
    await app.setForcedOffline(false);
    await Future<void>.delayed(const Duration(milliseconds: 50));
    expect(app.online, isTrue);
    expect(sent, ['à envoyer plus tard']);
    expect(app.pendingDrafts, 0);
  });

  test('a network error during use re-checks the server immediately', () async {
    final b = FakeBackend();
    final app = await makeApp(b);
    await app.init();
    expect(app.online, isTrue);
    b.up = false;
    await expectLater(app.api.projects(), throwsA(anything));
    await Future<void>.delayed(const Duration(milliseconds: 50));
    expect(app.status, ConnStatus.serverUnreachable);
    b.up = true;
    await app.checkConnection();
    expect(app.online, isTrue);
  });

  testWidgets('the Online/Offline button opens the real connection panel', (tester) async {
    final b = FakeBackend()..up = false;
    final app = (await tester.runAsync(() => makeApp(b)))!;
    await tester.runAsync(app.init);
    await tester.pumpWidget(StudioApp(app: app));
    await tester.pumpAndSettle();
    expect(find.text('Serveur injoignable'), findsOneWidget); // home card shows the reason
    await tester.tap(find.byKey(const Key('online-badge')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('conn-status')), findsOneWidget);
    b.up = true;
    await tester.runAsync(() async {
      await tester.tap(find.byKey(const Key('conn-test')));
      await Future<void>.delayed(const Duration(milliseconds: 300));
    });
    await tester.pumpAndSettle();
    expect(app.online, isTrue);
    expect(find.text('Connecté au serveur'), findsOneWidget);
    expect(find.textContaining('API 0.6.0'), findsOneWidget);
    await tester.runAsync(() async {
      await tester.tap(find.byKey(const Key('conn-offline')));
      await Future<void>.delayed(const Duration(milliseconds: 100));
    });
    await tester.pumpAndSettle();
    expect(app.status, ConnStatus.forcedOffline);
    expect(find.text('Mode hors ligne choisi'), findsWidgets);
    await unmount(tester);
  });
}
