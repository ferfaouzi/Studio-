import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';

class CancelToken {
  bool _cancelled = false;
  final _listeners = <void Function()>[];
  bool get isCancelled => _cancelled;
  void cancel() {
    if (_cancelled) return;
    _cancelled = true;
    for (final l in List.of(_listeners)) {
      l();
    }
  }

  void _onCancel(void Function() f) => _listeners.add(f);
}

class DownloadCancelled implements Exception {
  @override
  String toString() => 'Téléchargement mis en pause';
}

class DownloadFailed implements Exception {
  DownloadFailed(this.message);
  final String message;
  @override
  String toString() => message;
}

/// Size and SHA-256 published by the model hub for one file.
class RemoteFile {
  const RemoteFile({required this.size, required this.sha256});
  final int size;
  final String sha256;
}

/// Reads `lfs.size` and `lfs.oid` (the SHA-256 of the file) from the
/// Hugging Face tree API.
Future<RemoteFile> fetchRemoteFile(
  HttpClient client,
  Uri treeUrl,
  String file,
) async {
  final req = await client.getUrl(treeUrl);
  final res = await req.close();
  final body = await res.transform(utf8.decoder).join();
  if (res.statusCode != 200) {
    throw DownloadFailed('Le dépôt de modèles a répondu ${res.statusCode}');
  }
  final list = jsonDecode(body);
  if (list is! List) {
    throw DownloadFailed('Réponse inattendue du dépôt de modèles');
  }
  for (final item in list) {
    if (item is Map && item['path'] == file) {
      final lfs = item['lfs'];
      if (lfs is Map && lfs['oid'] is String && lfs['size'] is int) {
        final oid = (lfs['oid'] as String).toLowerCase();
        if (!RegExp(r'^[0-9a-f]{64}$').hasMatch(oid)) break;
        return RemoteFile(size: lfs['size'] as int, sha256: oid);
      }
    }
  }
  throw DownloadFailed(
    'Fichier $file introuvable (ou sans empreinte SHA-256) dans le dépôt',
  );
}

Future<String> sha256OfFile(File f) async =>
    (await sha256.bind(f.openRead()).first).toString();

typedef Progress = void Function(int received, int total);

/// Downloads [url] to [dest] through `dest.part`, resuming with an HTTP Range
/// request when a partial file exists. The file only gets its final name once
/// its size and SHA-256 match [expected]; a mismatch deletes it.
Future<File> downloadVerified({
  required HttpClient client,
  required Uri url,
  required File dest,
  required RemoteFile expected,
  Progress? onProgress,
  void Function()? onVerifying,
  CancelToken? cancel,
  Duration idleTimeout = const Duration(seconds: 45),
}) async {
  final part = File('${dest.path}.part');
  await dest.parent.create(recursive: true);
  var have = await part.exists() ? await part.length() : 0;
  if (have > expected.size) {
    await part.delete();
    have = 0;
  }
  if (have < expected.size) {
    if (cancel?.isCancelled ?? false) throw DownloadCancelled();
    final req = await client.getUrl(url);
    if (have > 0) req.headers.set(HttpHeaders.rangeHeader, 'bytes=$have-');
    final res = await req.close();
    if (res.statusCode == 200) {
      have = 0; // server ignored Range: start again
    } else if (res.statusCode != 206) {
      await res.drain<void>();
      throw DownloadFailed('Le serveur a répondu ${res.statusCode}');
    }
    final sink = part.openWrite(
      mode: have == 0 ? FileMode.write : FileMode.append,
    );
    final done = Completer<void>();
    late StreamSubscription<List<int>> sub;
    var received = have;
    cancel?._onCancel(() async {
      await sub.cancel();
      if (!done.isCompleted) done.completeError(DownloadCancelled());
    });
    sub = res
        .timeout(idleTimeout)
        .listen(
          (chunk) {
            sink.add(chunk);
            received += chunk.length;
            onProgress?.call(received, expected.size);
          },
          onError: (Object e) {
            final why = e is TimeoutException
                ? 'plus de données depuis ${idleTimeout.inSeconds} s'
                : '$e';
            if (!done.isCompleted) {
              done.completeError(DownloadFailed('Réseau : $why'));
            }
          },
          onDone: () {
            if (!done.isCompleted) done.complete();
          },
          cancelOnError: true,
        );
    try {
      await done.future;
    } finally {
      await sink.flush();
      await sink.close();
    }
    have = await part.length();
    if (have < expected.size) {
      throw DownloadFailed(
        'Connexion coupée à $have/${expected.size} octets : reprise possible',
      );
    }
  }
  onVerifying?.call();
  final size = await part.length();
  final hash = await sha256OfFile(part);
  if (size != expected.size || hash != expected.sha256) {
    await part.delete();
    throw DownloadFailed(
      'Fichier corrompu (SHA-256 différent) : supprimé, à retélécharger',
    );
  }
  if (await dest.exists()) await dest.delete();
  return part.rename(dest.path);
}
