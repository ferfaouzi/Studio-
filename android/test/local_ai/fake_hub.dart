import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';

/// A local stand-in for the model hub: serves the tree API and the file,
/// honours Range requests, and can stall or cut a transfer on demand.
class FakeHub {
  FakeHub(this.files);
  final Map<String, Uint8List> files; // "repo/file" -> bytes
  late HttpServer server;
  bool honourRange = true;
  String? corruptSha; // published hash override
  int? cutAfter; // close the connection after this many bytes
  Duration chunkDelay = Duration.zero;
  final requests = <String>[];

  String get base => 'http://${server.address.host}:${server.port}';

  Future<void> start() async {
    server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    server.listen(_handle);
  }

  Future<void> close() => server.close(force: true);

  Future<void> _handle(HttpRequest req) async {
    final path = req.uri.path;
    requests.add('${req.method} $path ${req.headers.value('range') ?? ''}');
    final tree = RegExp(r'^/api/models/(.+)/tree/main$').firstMatch(path);
    if (tree != null) {
      final repo = tree.group(1)!;
      final list = [
        for (final e in files.entries)
          if (e.key.startsWith('$repo/'))
            {
              'type': 'file',
              'path': e.key.substring(repo.length + 1),
              'size': e.value.length,
              'lfs': {
                'oid': corruptSha ?? sha256.convert(e.value).toString(),
                'size': e.value.length,
              },
            },
      ];
      req.response.headers.contentType = ContentType.json;
      req.response.write(jsonEncode(list));
      return req.response.close();
    }
    final res = RegExp(r'^/(.+)/resolve/main/(.+)$').firstMatch(path);
    final bytes = res == null ? null : files['${res.group(1)}/${res.group(2)}'];
    if (bytes == null) {
      req.response.statusCode = 404;
      return req.response.close();
    }
    var start = 0;
    final range = req.headers.value('range');
    if (honourRange && range != null) {
      start = int.parse(RegExp(r'bytes=(\d+)-').firstMatch(range)!.group(1)!);
      req.response.statusCode = 206;
      req.response.headers.set(
        'content-range',
        'bytes $start-${bytes.length - 1}/${bytes.length}',
      );
    }
    req.response.contentLength = bytes.length - start;
    var sent = 0;
    try {
      for (var i = start; i < bytes.length; i += 4096) {
        final end = i + 4096 > bytes.length ? bytes.length : i + 4096;
        if (cutAfter != null && sent >= cutAfter!) {
          // Stall like a dead mobile connection: data stops, socket stays open.
          cutAfter = null;
          await req.response.flush();
          return;
        }
        req.response.add(bytes.sublist(i, end));
        sent += end - i;
        if (chunkDelay > Duration.zero) {
          await req.response.flush();
          await Future<void>.delayed(chunkDelay);
        }
      }
      await req.response.close();
    } catch (_) {}
  }
}

Uint8List randomBytes(int n, [int seed = 1]) {
  final b = Uint8List(n);
  var x = seed;
  for (var i = 0; i < n; i++) {
    x = (x * 1103515245 + 12345) & 0x7fffffff;
    b[i] = x >> 16;
  }
  return b;
}
