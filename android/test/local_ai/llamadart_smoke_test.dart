@Tags(['native'])
library;

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:llamadart/llamadart.dart';

void main() {
  final path = Platform.environment['STUDIO_TEST_GGUF'];
  test(
    'llamadart loads a GGUF and streams tokens',
    () async {
      final engine = await LlamaEngine.load(
        LlamaModel(ModelSource.path(path!)),
        params: const ModelParams(contextSize: 256, gpuLayers: 0),
      );
      final chunks = <String>[];
      await for (final c in engine.create([
        LlamaChatMessage.fromText(role: LlamaChatRole.user, text: 'hello'),
      ], params: const GenerationParams(maxTokens: 8))) {
        chunks.add(c.text);
      }
      // ignore: avoid_print
      print('chunks=${chunks.length} text=${chunks.join()}');
      expect(chunks, isNotEmpty);
      await engine.dispose();
    },
    skip: path == null ? 'STUDIO_TEST_GGUF not set' : false,
    timeout: const Timeout(Duration(minutes: 5)),
  );
}
