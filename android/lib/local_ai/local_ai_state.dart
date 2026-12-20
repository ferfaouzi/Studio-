import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';

import 'catalog.dart';
import 'downloader.dart';
import 'engine.dart';
import 'hardware.dart';

enum ModelStatus { absent, partial, downloading, verifying, ready, failed }

class ModelState {
  ModelStatus status = ModelStatus.absent;
  int received = 0;
  int total = 0;
  String? error;
  double get progress => total == 0 ? 0 : received / total;
}

const _systemPrompt =
    'Tu es un assistant de programmation qui fonctionne hors ligne sur le téléphone de '
    "l'utilisateur. Réponds dans la langue de l'utilisateur. Donne du code complet et correct, "
    'dans des blocs ```langage. Si tu ne sais pas, dis-le.';

/// System prompt + the most recent messages that fit in [budgetChars]
/// (about 3 characters per token). The last message is always kept.
List<LocalMessage> buildPrompt(
  List<LocalMessage> history, {
  required int budgetChars,
}) {
  final kept = <LocalMessage>[];
  var used = _systemPrompt.length;
  for (final m in history.reversed) {
    if (kept.isNotEmpty && used + m.text.length > budgetChars) break;
    kept.insert(0, m);
    used += m.text.length;
  }
  return [LocalMessage('system', _systemPrompt), ...kept];
}

/// Local, offline AI: hardware check, model download with resume and SHA-256
/// verification, one model loaded at a time, streaming chat with cancel.
class LocalAiState extends ChangeNotifier {
  LocalAiState({
    required this.modelsDir,
    LocalEngine? engine,
    HttpClient? http,
    this.hubBase = 'https://huggingface.co',
    HardwareProbe? probe,
    this.catalog = modelCatalog,
  }) : engine = engine ?? LlamaCppEngine(),
       _http = http ?? HttpClient(),
       _probe = probe ?? probeHardware;

  final Directory modelsDir;
  final LocalEngine engine;
  final String hubBase;
  final List<ModelEntry> catalog;
  final HttpClient _http;
  final HardwareProbe _probe;

  HardwareInfo? hardware;
  final Map<String, ModelState> models = {};
  final Map<String, CancelToken> _downloads = {};
  String? activeModelId;
  bool loading = false;
  String? loadError;
  final List<LocalMessage> messages = [];
  bool generating = false;
  double? lastTokensPerSecond;

  ModelEntry? get recommended =>
      hardware == null ? null : recommendedModel(hardware!, catalog);
  ModelEntry? get activeModel {
    for (final m in catalog) {
      if (m.id == activeModelId) return m;
    }
    return null;
  }

  ModelState stateOf(String id) => models.putIfAbsent(id, ModelState.new);
  File fileOf(ModelEntry m) => File('${modelsDir.path}/${m.id}.gguf');
  File _recordOf(ModelEntry m) => File('${modelsDir.path}/${m.id}.verified');

  Future<void> init() async {
    await modelsDir.create(recursive: true);
    hardware = await _probe(modelsDir.path);
    for (final m in catalog) {
      final s = stateOf(m.id);
      final f = fileOf(m), rec = _recordOf(m), part = File('${f.path}.part');
      if (await f.exists() && await rec.exists()) {
        // The record holds "size sha256" written after a successful check.
        final parts = (await rec.readAsString()).trim().split(' ');
        if (parts.length == 2 && int.tryParse(parts[0]) == await f.length()) {
          s.status = ModelStatus.ready;
          s.total = s.received = int.parse(parts[0]);
          continue;
        }
      }
      if (await part.exists()) {
        s.status = ModelStatus.partial;
        s.received = await part.length();
      }
    }
    notifyListeners();
  }

  Future<void> refreshHardware() async {
    hardware = await _probe(modelsDir.path);
    notifyListeners();
  }

  /// Starts or resumes a download. Returns when it ends (done, paused, failed).
  Future<void> download(ModelEntry m) async {
    if (_downloads.containsKey(m.id)) return;
    final s = stateOf(m.id);
    final token = CancelToken();
    _downloads[m.id] = token;
    s
      ..status = ModelStatus.downloading
      ..error = null;
    notifyListeners();
    try {
      final remote = await fetchRemoteFile(
        _http,
        m.metadataUrl(hubBase),
        m.file,
      );
      final free = freeSpaceMb(modelsDir.path);
      final missingMb = (remote.size - s.received) ~/ (1024 * 1024);
      if (free != null && free < missingMb + 200) {
        throw DownloadFailed(
          'Stockage insuffisant : il faut ${missingMb + 200} Mo, $free Mo libres',
        );
      }
      s.total = remote.size;
      final f = await downloadVerified(
        client: _http,
        url: m.downloadUrl(hubBase),
        dest: fileOf(m),
        expected: remote,
        cancel: token,
        onProgress: (r, t) {
          s
            ..received = r
            ..total = t;
          notifyListeners();
        },
        onVerifying: () {
          s.status = ModelStatus.verifying;
          notifyListeners();
        },
      );
      await _recordOf(m).writeAsString('${await f.length()} ${remote.sha256}');
      s.status = ModelStatus.ready;
    } on DownloadCancelled {
      s.status = ModelStatus.partial;
    } catch (e) {
      final part = File('${fileOf(m).path}.part');
      s
        ..status = await part.exists()
            ? ModelStatus.partial
            : ModelStatus.failed
        ..received = await part.exists() ? await part.length() : 0
        ..error = e.toString();
    } finally {
      _downloads.remove(m.id);
      notifyListeners();
    }
  }

  void pause(ModelEntry m) => _downloads[m.id]?.cancel();

  Future<void> delete(ModelEntry m) async {
    pause(m);
    if (activeModelId == m.id) await unload();
    for (final f in [fileOf(m), _recordOf(m), File('${fileOf(m).path}.part')]) {
      if (await f.exists()) await f.delete();
    }
    models[m.id] = ModelState();
    notifyListeners();
  }

  /// Loads [m], unloading any other model first (one large model at a time).
  Future<void> load(ModelEntry m) async {
    if (stateOf(m.id).status != ModelStatus.ready || loading) return;
    loading = true;
    loadError = null;
    notifyListeners();
    try {
      await unload();
      await refreshHardware();
      final hw = hardware!;
      if (hw.availableRamMb > 0 && hw.availableRamMb < m.loadRamMb) {
        throw StateError(
          'Mémoire libre insuffisante : ${hw.availableRamMb} Mo, il en faut ~${m.loadRamMb}. '
          'Fermez d’autres applications ou choisissez un modèle plus petit.',
        );
      }
      await engine.load(
        fileOf(m).path,
        contextSize: m.contextSize,
        threads: hw.inferenceThreads,
      );
      activeModelId = m.id;
    } catch (e) {
      loadError = e is StateError ? e.message : 'Échec du chargement : $e';
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  Future<void> unload() async {
    await stop();
    await engine.unload();
    activeModelId = null;
    notifyListeners();
  }

  /// Sends [text] and streams the model's reply into [messages].
  Future<void> send(String text, {int maxTokens = 1024}) async {
    text = text.trim();
    if (text.isEmpty || generating || activeModelId == null) return;
    messages.add(LocalMessage('user', text));
    final reply = LocalMessage('assistant', '');
    messages.add(reply);
    generating = true;
    notifyListeners();
    final watch = Stopwatch()..start();
    var pieces = 0;
    var stopped = false;
    _stopRequested = () => stopped = true;
    try {
      final ctx = activeModel!.contextSize;
      maxTokens = maxTokens.clamp(16, ctx ~/ 2);
      final prompt = buildPrompt(
        messages.where((m) => m != reply).toList(),
        budgetChars: (ctx - maxTokens) * 3,
      );
      await for (final piece in engine.generate(prompt, maxTokens: maxTokens)) {
        reply.text += piece;
        pieces++;
        notifyListeners();
      }
      if (reply.text.trim().isEmpty && !stopped) {
        reply.text = '[Le modèle n’a produit aucun texte.]';
      }
    } catch (e) {
      reply.text += '\n\n[Erreur du moteur local : $e]';
    } finally {
      _stopRequested = null;
      generating = false;
      final secs = watch.elapsedMilliseconds / 1000;
      lastTokensPerSecond = secs > 0 && pieces > 0 ? pieces / secs : null;
      notifyListeners();
    }
  }

  void Function()? _stopRequested;

  Future<void> stop() async {
    if (!generating) return;
    _stopRequested?.call();
    await engine.cancel();
  }

  void clearChat() {
    if (generating) return;
    messages.clear();
    notifyListeners();
  }

  /// Called when the app goes to the background: stop generating to spare the
  /// battery and avoid being killed by Android while the CPU is busy.
  Future<void> onBackground() => stop();

  @override
  void dispose() {
    for (final t in _downloads.values) {
      t.cancel();
    }
    unawaited(engine.unload());
    _http.close(force: true);
    super.dispose();
  }
}
