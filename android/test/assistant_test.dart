import 'dart:typed_data';

import 'package:ai_studio/main.dart';
import 'package:ai_studio/ui/settings_screen.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import 'helpers.dart';

Future<void> openAssistant(WidgetTester tester) async {
  await tester.tap(find.byIcon(Icons.chat_bubble_outline).last);
  await tester.pumpAndSettle();
}

/// Run real async work (HTTP fake, SQLite) and then let the UI settle.
Future<void> settle(WidgetTester tester, [Future<void> Function()? action]) async {
  await tester.runAsync(() async {
    await action?.call();
    await Future<void>.delayed(const Duration(milliseconds: 300));
  });
  await tester.pumpAndSettle();
}

Future<void> sendText(WidgetTester tester, String text) async {
  await tester.enterText(find.byKey(const Key('chat-input')), text);
  await settle(tester, () async => tester.tap(find.byKey(const Key('chat-send'))));
}

bool called(FakeBackend b, String suffix, [String method = 'POST']) =>
    b.requests.any((r) => r.method == method && r.url.path.endsWith(suffix));

void main() {
  testWidgets('regenerate replaces the latest answer', (tester) async {
    final backend = FakeBackend()..reply = 'Première réponse';
    final app = (await tester.runAsync(() => makeApp(backend)))!;
    await tester.runAsync(app.init);
    await tester.pumpWidget(StudioApp(app: app));
    await openAssistant(tester);
    await sendText(tester, 'Salut');
    expect(find.text('Première réponse'), findsOneWidget);

    backend.reply = 'Deuxième réponse';
    await tester.longPress(find.text('Première réponse'));
    await tester.pumpAndSettle();
    await settle(tester, () async => tester.tap(find.byKey(const Key('act-regenerate'))));
    expect(called(backend, '/assistant/conversations/c1/regenerate'), isTrue);
    expect(find.text('Première réponse'), findsNothing);
    expect(find.text('Deuxième réponse'), findsOneWidget);
    await unmount(tester);
  });

  testWidgets('editing a message sends the new text and replaces later turns', (tester) async {
    final backend = FakeBackend()..reply = 'Quatre';
    final app = (await tester.runAsync(() => makeApp(backend)))!;
    await tester.runAsync(app.init);
    await tester.pumpWidget(StudioApp(app: app));
    await openAssistant(tester);
    await sendText(tester, '2+2 ?');
    backend.reply = 'Cinq';
    await tester.longPress(find.text('2+2 ?'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('act-edit')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('dialog-input')), '2+3 ?');
    await settle(tester, () async => tester.tap(find.byKey(const Key('dialog-ok'))));
    final i = backend.requests.indexWhere((r) => r.url.path.endsWith('/edit'));
    expect(i, greaterThanOrEqualTo(0));
    expect(backend.bodies[i], contains('2+3 ?'));
    expect(find.text('2+2 ?'), findsNothing);
    expect(find.text('Quatre'), findsNothing);
    expect(find.text('2+3 ?'), findsOneWidget);
    expect(find.text('Cinq'), findsOneWidget);
    await unmount(tester);
  });

  testWidgets('attachments are uploaded, then referenced by the message', (tester) async {
    final backend = FakeBackend()..reply = 'Je vois un logo.';
    final png = Uint8List.fromList([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    final app = (await tester.runAsync(
        () => makeApp(backend, pick: () async => [(name: 'logo.png', bytes: png)])))!;
    await tester.runAsync(app.init);
    await tester.pumpWidget(StudioApp(app: app));
    await openAssistant(tester);
    await settle(tester, () async => tester.tap(find.byKey(const Key('chat-attach'))));
    expect(find.byKey(const Key('pending-logo.png')), findsOneWidget);
    await sendText(tester, 'Décris');
    final upload = backend.requests.indexWhere((r) => r.url.path.endsWith('/files/upload'));
    final stream = backend.requests.indexWhere((r) => r.url.path.endsWith('/assistant/stream'));
    expect(upload, greaterThanOrEqualTo(0));
    expect(upload, lessThan(stream)); // uploaded first
    expect(backend.bodies[stream], contains('"attachments":["f-logo.png"]'));
    expect(find.byKey(const Key('pending-logo.png')), findsNothing);
    expect(find.text('Je vois un logo.'), findsOneWidget);
    await unmount(tester);
  });

  testWidgets('history: rename, then delete only after confirmation', (tester) async {
    final backend = FakeBackend();
    final app = (await tester.runAsync(() => makeApp(backend)))!;
    await tester.runAsync(app.init);
    await tester.pumpWidget(StudioApp(app: app));
    await openAssistant(tester);
    await sendText(tester, 'Salut');
    await settle(tester, () async => tester.tap(find.byKey(const Key('open-history'))));
    await tester.tap(find.byKey(const Key('conv-menu-c1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('menu-rename')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('rename-input')), 'Moteur diesel');
    await settle(tester, () async => tester.tap(find.byKey(const Key('rename-ok'))));
    expect(find.text('Moteur diesel'), findsOneWidget);

    await tester.tap(find.byKey(const Key('conv-menu-c1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('menu-delete')));
    await tester.pumpAndSettle();
    expect(called(backend, '/assistant/conversations/c1', 'DELETE'), isFalse); // not yet
    await settle(tester, () async => tester.tap(find.byKey(const Key('delete-ok'))));
    expect(called(backend, '/assistant/conversations/c1', 'DELETE'), isTrue);
    await settle(tester);
    expect(find.byKey(const Key('conv-c1')), findsNothing);
    expect((await tester.runAsync(app.db.conversations))!, isEmpty);
    await unmount(tester);
  });

  testWidgets('memory screen: add, switch off and delete', (tester) async {
    final backend = FakeBackend();
    final app = (await tester.runAsync(() => makeApp(backend)))!;
    await tester.runAsync(app.init);
    await tester.pumpWidget(StudioApp(app: app));
    await tester.tap(find.byIcon(Icons.settings_outlined).last);
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(find.byKey(const Key('open-memory')), 300,
        scrollable: find
            .descendant(of: find.byType(SettingsScreen), matching: find.byType(Scrollable))
            .first);
    await tester.pumpAndSettle();
    await settle(tester, () async => tester.tap(find.byKey(const Key('open-memory'))));
    expect(find.text('La mémoire est vide.'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('memory-input')), 'Je travaille à Sfax');
    await settle(tester, () async => tester.tap(find.byKey(const Key('memory-add'))));
    expect(find.text('Je travaille à Sfax'), findsOneWidget);
    await settle(tester, () async => tester.tap(find.byType(Switch)));
    expect(backend.memories.single['enabled'], isFalse);
    await settle(tester, () async => tester.tap(find.byIcon(Icons.delete_outline)));
    expect(backend.memories, isEmpty);
    expect(find.text('La mémoire est vide.'), findsOneWidget);
    await unmount(tester);
  });

  testWidgets('Tunisian interface is right-to-left with Tunisian words', (tester) async {
    final app = (await tester.runAsync(() => makeApp(FakeBackend())))!;
    await tester.runAsync(app.init);
    await tester.runAsync(() => app.setLang('aeb'));
    await tester.pumpWidget(StudioApp(app: app));
    await tester.pumpAndSettle();
    final dir = Directionality.of(tester.element(find.byType(NavigationBar)));
    expect(dir, TextDirection.rtl);
    expect(find.text('الدار'), findsWidgets); // Tunisian "home"
    await openAssistant(tester);
    expect(find.text('حكاية جديدة'), findsOneWidget);
    await unmount(tester);
  });
}
