import 'dart:async';

import 'package:llamadart/llamadart.dart';

class LocalMessage {
  LocalMessage(this.role, this.text);
  final String role; // system | user | assistant
  String text;
}

/// One model loaded at a time, generating on the device.
abstract class LocalEngine {
  bool get isLoaded;
  Future<void> load(
    String path, {
    required int contextSize,
    required int threads,
  });
  Stream<String> generate(List<LocalMessage> messages, {int maxTokens = 1024});
  Future<void> cancel();
  Future<void> unload();
}

/// llama.cpp through llamadart (FFI, CPU on phones).
class LlamaCppEngine implements LocalEngine {
  /// [ignoreEos] is for pipeline tests with random-weight models only.
  LlamaCppEngine({this.ignoreEos = false});
  final bool ignoreEos;
  LlamaEngine? _engine;
  ChatGenerationTask? _task;

  @override
  bool get isLoaded => _engine != null;

  @override
  Future<void> load(
    String path, {
    required int contextSize,
    required int threads,
  }) async {
    await unload();
    _engine = await LlamaEngine.load(
      LlamaModel(ModelSource.path(path)),
      params: ModelParams(
        contextSize: contextSize,
        gpuLayers: 0,
        numberOfThreads: threads,
        numberOfThreadsBatch: threads,
      ),
    );
  }

  @override
  Stream<String> generate(
    List<LocalMessage> messages, {
    int maxTokens = 1024,
  }) async* {
    final engine = _engine;
    if (engine == null) throw StateError('Aucun modèle chargé');
    final task = engine.createTask(
      [
        for (final m in messages)
          LlamaChatMessage.fromText(
            role: switch (m.role) {
              'system' => LlamaChatRole.system,
              'assistant' => LlamaChatRole.assistant,
              _ => LlamaChatRole.user,
            },
            text: m.text,
          ),
      ],
      params: GenerationParams(maxTokens: maxTokens, ignoreEos: ignoreEos),
      enableThinking: false,
    );
    _task = task;
    try {
      await for (final chunk in task.events) {
        if (chunk.text.isNotEmpty) yield chunk.text;
      }
    } finally {
      if (identical(_task, task)) _task = null;
    }
  }

  @override
  Future<void> cancel() async {
    final task = _task;
    if (task == null) return;
    task.cancel();
    try {
      await task.done;
    } catch (_) {}
  }

  @override
  Future<void> unload() async {
    await cancel();
    final e = _engine;
    _engine = null;
    await e?.dispose();
  }
}
