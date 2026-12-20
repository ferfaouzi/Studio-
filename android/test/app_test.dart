import 'package:ai_studio/main.dart';
import 'package:ai_studio/services/secrets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import 'helpers.dart';

void main() {
  testWidgets(
    'first launch registers a guest device and stores its secret securely',
    (tester) async {
      final backend = FakeBackend();
      final secrets = MemorySecretStore();
      final app = await tester.runAsync(
        () => makeApp(backend, secrets: secrets),
      );
      await tester.runAsync(app!.init);
      expect(secrets.values['installation_id'], hasLength(32));
      expect(secrets.values['device_secret'], 's3cret');
      expect(app.online, isTrue);
      expect(app.api.token, 'tok');
      final reg =
          backend.bodies[backend.requests.indexWhere(
            (r) => r.url.path.endsWith('/devices/register'),
          )];
      expect(reg, contains('"platform":"android"'));
      expect(reg, isNot(contains('s3cret')));

      // Second launch: no re-registration, the stored secret gets a fresh token.
      final again = await tester.runAsync(
        () => makeApp(backend, secrets: secrets),
      );
      await tester.runAsync(again!.init);
      expect(again.api.token, 'tok2');
    },
  );

  testWidgets('streams an assistant reply token by token', (tester) async {
    final backend = FakeBackend()..reply = 'Bonjour Faouzi, prêt à créer ?';
    final app = (await tester.runAsync(() => makeApp(backend)))!;
    await tester.runAsync(app.init);
    await tester.pumpWidget(StudioApp(app: app));
    await tester.tap(find.byIcon(Icons.chat_bubble_outline).last);
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('chat-input')), 'Salut');
    await tester.runAsync(() async {
      await tester.tap(find.byKey(const Key('chat-send')));
      await Future<void>.delayed(const Duration(milliseconds: 300));
    });
    await tester.pumpAndSettle();
    expect(find.text('Salut'), findsOneWidget);
    expect(find.text('Bonjour Faouzi, prêt à créer ?'), findsOneWidget);
    expect(find.text('Online'), findsNothing); // default language is French
    expect(find.text('En ligne'), findsOneWidget);
    await unmount(tester);
  });

  testWidgets(
    'offline: shows the state honestly and keeps the message as a draft',
    (tester) async {
      final backend = FakeBackend()..up = false;
      final app = (await tester.runAsync(() => makeApp(backend)))!;
      await tester.runAsync(app.init);
      expect(app.online, isFalse);
      await tester.pumpWidget(StudioApp(app: app));
      await tester.pumpAndSettle();
      expect(find.text('Hors ligne'), findsWidgets);
      await tester.tap(find.byIcon(Icons.chat_bubble_outline).last);
      await tester.pumpAndSettle();
      await tester.enterText(find.byKey(const Key('chat-input')), 'Garde-moi');
      await tester.runAsync(() async {
        await tester.tap(find.byKey(const Key('chat-send')));
        await Future<void>.delayed(const Duration(milliseconds: 100));
      });
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('chat-error')), findsOneWidget);
      final drafts = (await tester.runAsync(app.db.drafts))!;
      expect(drafts.single['text'], 'Garde-moi');

      // Back online: the draft is sent and removed.
      backend.up = true;
      await tester.runAsync(() async {
        await app.checkConnection();
        await Future<void>.delayed(const Duration(milliseconds: 300));
      });
      expect((await tester.runAsync(app.db.drafts))!, isEmpty);
      expect(backend.bodies.any((b) => b.contains('Garde-moi')), isTrue);
      await unmount(tester);
    },
  );

  testWidgets('Arabic switches the interface to right-to-left', (tester) async {
    final app = (await tester.runAsync(() => makeApp(FakeBackend())))!;
    await tester.runAsync(app.init);
    await tester.runAsync(() => app.setLang('ar'));
    await tester.pumpWidget(StudioApp(app: app));
    await tester.pumpAndSettle();
    final dir = Directionality.of(tester.element(find.byType(NavigationBar)));
    expect(dir, TextDirection.rtl);
    expect(find.text('المساعد'), findsWidgets);
    await unmount(tester);
  });

  testWidgets('studios not built yet say which phase brings them', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1080, 2400);
    addTearDown(tester.view.resetPhysicalSize);
    final app = (await tester.runAsync(() => makeApp(FakeBackend())))!;
    await tester.runAsync(app.init);
    await tester.pumpWidget(StudioApp(app: app));
    await tester.pumpAndSettle();
    await tester.tap(find.byIcon(Icons.menu));
    await tester.pumpAndSettle();
    // App Builder and Coding Studio
    expect(find.text('Bientôt · phase 7'), findsNWidgets(2));
    final tile = tester.widget<ListTile>(
      find.widgetWithText(ListTile, 'App Builder'),
    );
    expect(tile.enabled, isFalse);
    expect(
      tester
          .widget<ListTile>(
            find.descendant(
              of: find.byType(Drawer),
              matching: find.widgetWithText(ListTile, 'IA locale (hors ligne)'),
            ),
          )
          .enabled,
      isTrue,
    );
    await unmount(tester);
  });
}
