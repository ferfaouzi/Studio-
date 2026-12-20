import 'dart:io';

import 'package:ai_studio/local_ai/local_ai_state.dart';
import 'package:ai_studio/main.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../helpers.dart';
import 'fake_hub.dart';
import 'local_ai_test.dart' show FakeEngine, hw, tinyModel;

void main() {
  testWidgets('home card opens local AI: download, load, chat offline', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1080, 2400);
    addTearDown(tester.view.resetPhysicalSize);
    final hub = FakeHub({'test/tiny-GGUF/tiny.gguf': randomBytes(32 * 1024)});
    final dir = (await tester.runAsync(() async {
      await hub.start();
      return Directory.systemTemp.createTemp('ui');
    }))!;
    final engine = FakeEngine();
    // The test binding fakes every HttpClient (HTTP 400); this test talks to a
    // real local server, so it uses a real client.
    final saved = HttpOverrides.current;
    HttpOverrides.global = null;
    final http = HttpClient();
    HttpOverrides.global = saved;
    final ai = LocalAiState(
      http: http,
      modelsDir: Directory('${dir.path}/m'),
      engine: engine,
      hubBase: hub.base,
      probe: (_) async => hw(),
      catalog: const [tinyModel],
    );
    final app = (await tester.runAsync(() => makeApp(FakeBackend())))!;
    await tester.runAsync(() => Future.wait([app.init(), ai.init()]));
    await tester.pumpWidget(StudioApp(app: app, localAi: ai));
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('local-ai-card')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('local-empty')), findsOneWidget);
    expect(find.byKey(const Key('local-send')), findsOneWidget);

    await tester.tap(find.byKey(const Key('tab-models')));
    await tester.pumpAndSettle();
    expect(find.textContaining('7400 Mo'), findsOneWidget);
    expect(find.text('Recommandé'), findsOneWidget);

    // Real socket I/O must run outside the fake clock: start it like the button does.
    expect(find.byKey(const Key('dl-tiny')), findsOneWidget);
    await tester.runAsync(() => ai.download(tinyModel));
    expect(ai.stateOf('tiny').status, ModelStatus.ready);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('load-tiny')));
    await tester.pump();
    await tester.pumpAndSettle();
    expect(find.text('Chargé'), findsOneWidget);

    await tester.tap(find.byKey(const Key('tab-chat')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('local-input')), 'print hello');
    await tester.tap(find.byKey(const Key('local-send')));
    await tester.pump();
    await tester.pumpAndSettle();
    expect(ai.messages.map((m) => m.text).toList(), [
      'print hello',
      'Bonjour !',
    ]);
    expect(ai.generating, isFalse);
    expect(
      tester.widget<SelectableText>(find.byKey(const Key('local-msg-0'))).data,
      'print hello',
    );
    expect(
      tester.widget<SelectableText>(find.byKey(const Key('local-msg-1'))).data,
      'Bonjour !',
    );

    await tester.pumpWidget(const SizedBox());
    await tester.runAsync(() async {
      await hub.close();
      await dir.delete(recursive: true);
    });
  });
}
