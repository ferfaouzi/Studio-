import 'dart:async';
import 'dart:io';

import 'package:ai_studio/local_ai/catalog.dart';
import 'package:ai_studio/local_ai/downloader.dart';
import 'package:ai_studio/local_ai/engine.dart';
import 'package:ai_studio/local_ai/hardware.dart';
import 'package:ai_studio/local_ai/local_ai_state.dart';
import 'package:crypto/crypto.dart';
import 'package:flutter_test/flutter_test.dart';

import 'fake_hub.dart';

const tinyModel = ModelEntry(
  id: 'tiny',
  name: 'Tiny',
  repo: 'test/tiny-GGUF',
  file: 'tiny.gguf',
  approxSizeMb: 1,
  minTotalRamMb: 100,
  contextSize: 2048,
  note: 'test',
);

HardwareInfo hw({int total = 7400, int avail = 3500, int? free = 50000}) =>
    HardwareInfo(
      totalRamMb: total,
      availableRamMb: avail,
      cpuCores: 8,
      freeStorageMb: free,
    );

class FakeEngine implements LocalEngine {
  String? loadedPath;
  int? threads;
  bool cancelled = false;
  List<String> reply = ['Bon', 'jour', ' !'];
  Completer<void>? gate;
  List<LocalMessage>? lastPrompt;

  @override
  bool get isLoaded => loadedPath != null;
  @override
  Future<void> load(
    String path, {
    required int contextSize,
    required int threads,
  }) async {
    loadedPath = path;
    this.threads = threads;
  }

  @override
  Stream<String> generate(
    List<LocalMessage> messages, {
    int maxTokens = 1024,
  }) async* {
    lastPrompt = List.of(messages);
    cancelled = false;
    for (final p in reply) {
      if (gate != null) await gate!.future;
      if (cancelled) return;
      yield p;
    }
  }

  @override
  Future<void> cancel() async {
    cancelled = true;
    if (gate != null && !gate!.isCompleted) gate!.complete();
  }

  @override
  Future<void> unload() async => loadedPath = null;
}

void main() {
  group('hardware and catalog', () {
    test('meminfo is parsed in MB', () {
      final m = parseMeminfo(
        'MemTotal:        7578216 kB\nMemFree: 1 kB\nMemAvailable:    3145728 kB\n',
      );
      expect(m!.totalMb, 7400);
      expect(m.availableMb, 3072);
    });

    test('real /proc/meminfo and free space are read here', () async {
      final info = await probeHardware(Directory.systemTemp.path);
      expect(info.totalRamMb, greaterThan(0));
      expect(info.freeStorageMb, isNotNull);
      expect(info.cpuCores, greaterThan(0));
    });

    test('Galaxy A15 (8 GB) gets the 3B model, 4 threads', () {
      expect(recommendedModel(hw())!.id, 'qwen2.5-coder-3b-q4km');
      expect(hw().inferenceThreads, 4);
    });

    test('smaller phones and full storage get smaller models', () {
      expect(recommendedModel(hw(total: 3800))!.id, 'qwen2.5-coder-0.5b-q4km');
      expect(recommendedModel(hw(total: 5500))!.id, 'qwen2.5-coder-1.5b-q4km');
      expect(recommendedModel(hw(free: 1500))!.id, 'qwen2.5-coder-1.5b-q4km');
      expect(recommendedModel(hw(total: 2000)), isNull);
      expect(fitFor(modelCatalog.last, hw()), Fit.notEnoughRam);
    });
  });

  test('prompt keeps the newest messages that fit the context', () {
    final h = [
      for (var i = 0; i < 10; i++)
        LocalMessage(i.isEven ? 'user' : 'assistant', 'x' * 100 + '$i'),
    ];
    final p = buildPrompt(h, budgetChars: 700);
    expect(p.first.role, 'system');
    expect(p.last.text, endsWith('9'));
    expect(p.length, lessThan(11));
    expect(
      buildPrompt([LocalMessage('user', 'y' * 5000)], budgetChars: 10).length,
      2,
    );
  });

  group('verified download', () {
    late FakeHub hub;
    late Directory dir;
    final bytes = randomBytes(300 * 1024);
    final sha = sha256.convert(bytes).toString();

    setUp(() async {
      hub = FakeHub({'test/tiny-GGUF/tiny.gguf': bytes});
      await hub.start();
      dir = await Directory.systemTemp.createTemp('dl');
    });
    tearDown(() async {
      await hub.close();
      await dir.delete(recursive: true);
    });

    test('reads size and SHA-256 from the hub tree API', () async {
      final r = await fetchRemoteFile(
        HttpClient(),
        tinyModel.metadataUrl(hub.base),
        'tiny.gguf',
      );
      expect(r.size, bytes.length);
      expect(r.sha256, sha);
      expect(
        () => fetchRemoteFile(
          HttpClient(),
          tinyModel.metadataUrl(hub.base),
          'missing.gguf',
        ),
        throwsA(isA<DownloadFailed>()),
      );
    });

    test('a stalled connection resumes with Range and ends verified', () async {
      final dest = File('${dir.path}/tiny.gguf');
      final expected = RemoteFile(size: bytes.length, sha256: sha);
      hub.cutAfter = 100 * 1024;
      await expectLater(
        downloadVerified(
          client: HttpClient(),
          url: tinyModel.downloadUrl(hub.base),
          dest: dest,
          expected: expected,
          idleTimeout: const Duration(milliseconds: 500),
        ),
        throwsA(
          isA<DownloadFailed>().having(
            (e) => e.message,
            'm',
            contains('plus de données'),
          ),
        ),
      );
      final partial = await File('${dest.path}.part').length();
      expect(partial, greaterThan(0));
      expect(partial, lessThan(bytes.length));
      expect(await dest.exists(), isFalse);

      final f = await downloadVerified(
        client: HttpClient(),
        url: tinyModel.downloadUrl(hub.base),
        dest: dest,
        expected: expected,
      );
      expect(hub.requests.last, contains('bytes=$partial-'));
      expect(await f.readAsBytes(), bytes);
      expect(await File('${dest.path}.part').exists(), isFalse);
    });

    test(
      'pause keeps the partial file; a server ignoring Range restarts cleanly',
      () async {
        final dest = File('${dir.path}/tiny.gguf');
        final expected = RemoteFile(size: bytes.length, sha256: sha);
        hub.chunkDelay = const Duration(milliseconds: 5);
        final token = CancelToken();
        final run = downloadVerified(
          client: HttpClient(),
          url: tinyModel.downloadUrl(hub.base),
          dest: dest,
          expected: expected,
          cancel: token,
          onProgress: (r, _) {
            if (r > 50 * 1024) token.cancel();
          },
        );
        await expectLater(run, throwsA(isA<DownloadCancelled>()));
        expect(await File('${dest.path}.part').length(), greaterThan(0));
        hub
          ..chunkDelay = Duration.zero
          ..honourRange = false;
        final f = await downloadVerified(
          client: HttpClient(),
          url: tinyModel.downloadUrl(hub.base),
          dest: dest,
          expected: expected,
        );
        expect(await f.readAsBytes(), bytes);
      },
    );

    test('a wrong SHA-256 deletes the file instead of keeping it', () async {
      final dest = File('${dir.path}/tiny.gguf');
      await expectLater(
        downloadVerified(
          client: HttpClient(),
          url: tinyModel.downloadUrl(hub.base),
          dest: dest,
          expected: RemoteFile(size: bytes.length, sha256: '0' * 64),
        ),
        throwsA(
          isA<DownloadFailed>().having(
            (e) => e.message,
            'message',
            contains('SHA-256'),
          ),
        ),
      );
      expect(await dest.exists(), isFalse);
      expect(await File('${dest.path}.part').exists(), isFalse);
    });
  });

  group('LocalAiState', () {
    late FakeHub hub;
    late Directory dir;
    late FakeEngine engine;
    final bytes = randomBytes(64 * 1024, 7);

    LocalAiState make({HardwareInfo? info}) => LocalAiState(
      modelsDir: Directory('${dir.path}/models'),
      engine: engine,
      hubBase: hub.base,
      probe: (_) async => info ?? hw(),
      catalog: const [tinyModel],
    );

    setUp(() async {
      hub = FakeHub({'test/tiny-GGUF/tiny.gguf': bytes});
      await hub.start();
      dir = await Directory.systemTemp.createTemp('ai');
      engine = FakeEngine();
    });
    tearDown(() async {
      await hub.close();
      await dir.delete(recursive: true);
    });

    test('download, verify, survive a restart, load, chat, stop', () async {
      final ai = make();
      await ai.init();
      expect(ai.stateOf('tiny').status, ModelStatus.absent);
      await ai.download(tinyModel);
      expect(
        ai.stateOf('tiny').status,
        ModelStatus.ready,
        reason: ai.stateOf('tiny').error,
      );

      final again = make();
      await again.init();
      expect(again.stateOf('tiny').status, ModelStatus.ready);

      await again.load(tinyModel);
      expect(again.activeModelId, 'tiny');
      expect(engine.threads, 4);
      expect(engine.loadedPath, endsWith('tiny.gguf'));

      await again.send('Écris hello world en Python');
      expect(again.messages.last.text, 'Bonjour !');
      expect(engine.lastPrompt!.first.role, 'system');
      expect(engine.lastPrompt!.last.text, 'Écris hello world en Python');

      engine.gate = Completer<void>();
      final pending = again.send('encore');
      await Future<void>.delayed(Duration.zero);
      expect(again.generating, isTrue);
      await again.stop();
      await pending;
      expect(again.generating, isFalse);
      expect(
        again.messages.last.text,
        isEmpty,
        reason: 'a stopped reply is not replaced',
      );

      await again.delete(tinyModel);
      expect(again.activeModelId, isNull);
      expect(again.stateOf('tiny').status, ModelStatus.absent);
      expect(await again.fileOf(tinyModel).exists(), isFalse);
    });

    test('a corrupt hub file never becomes loadable', () async {
      hub.corruptSha = 'f' * 64;
      final ai = make();
      await ai.init();
      await ai.download(tinyModel);
      expect(ai.stateOf('tiny').status, ModelStatus.failed);
      expect(ai.stateOf('tiny').error, contains('SHA-256'));
      await ai.load(tinyModel);
      expect(engine.loadedPath, isNull);
    });

    test('loading is refused when free RAM is too low', () async {
      final ai = make(info: hw(avail: 50));
      await ai.init();
      await ai.download(tinyModel);
      await ai.load(tinyModel);
      expect(ai.activeModelId, isNull);
      expect(ai.loadError, contains('Mémoire libre insuffisante'));
      expect(engine.loadedPath, isNull);
    });
  });
}
