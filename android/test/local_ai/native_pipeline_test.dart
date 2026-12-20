@Tags(['native'])
library;

import 'dart:io';

import 'package:ai_studio/local_ai/catalog.dart';
import 'package:ai_studio/local_ai/engine.dart';
import 'package:ai_studio/local_ai/hardware.dart';
import 'package:ai_studio/local_ai/local_ai_state.dart';
import 'package:flutter_test/flutter_test.dart';

import 'fake_hub.dart';

/// Full pipeline with the real llama.cpp runtime: hub metadata, download,
/// SHA-256 check, load, streamed generation and cancel. Needs a GGUF file in
/// STUDIO_TEST_GGUF (CI builds a tiny random-weight one: it proves the
/// pipeline, not answer quality).
void main() {
  final path = Platform.environment['STUDIO_TEST_GGUF'];
  test(
    'download -> verify -> llama.cpp load -> stream -> cancel',
    () async {
      final hub = FakeHub({
        'test/tiny-GGUF/tiny.gguf': File(path!).readAsBytesSync(),
      });
      await hub.start();
      final dir = await Directory.systemTemp.createTemp('native');
      const m = ModelEntry(
        id: 'tiny',
        name: 'Tiny',
        repo: 'test/tiny-GGUF',
        file: 'tiny.gguf',
        approxSizeMb: 1,
        minTotalRamMb: 100,
        contextSize: 2048,
        note: '',
      );
      final ai = LocalAiState(
        modelsDir: Directory('${dir.path}/models'),
        engine: LlamaCppEngine(ignoreEos: true),
        hubBase: hub.base,
        probe: probeHardware,
        catalog: const [m],
      );
      await ai.init();
      await ai.download(m);
      expect(
        ai.stateOf('tiny').status,
        ModelStatus.ready,
        reason: ai.stateOf('tiny').error,
      );
      await ai.load(m);
      expect(ai.loadError, isNull);
      expect(ai.activeModelId, 'tiny');

      await ai.send('def hello():', maxTokens: 16);
      final first = ai.messages.last.text;
      expect(first, isNotEmpty);
      expect(first, isNot(contains('Erreur du moteur local')));
      expect(first, isNot(contains('aucun texte')));

      final pending = ai.send('again', maxTokens: 100000);
      while (ai.messages.last.text.isEmpty) {
        await Future<void>.delayed(const Duration(milliseconds: 5));
      }
      await ai.stop();
      await pending;
      expect(ai.generating, isFalse);
      // Stopped long before the 1024-token cap.
      expect(ai.messages.last.text.runes.length, lessThan(300));

      await ai.unload();
      expect(ai.engine.isLoaded, isFalse);
      await hub.close();
      await dir.delete(recursive: true);
    },
    skip: path == null ? 'STUDIO_TEST_GGUF not set' : false,
    timeout: const Timeout(Duration(minutes: 5)),
  );
}
