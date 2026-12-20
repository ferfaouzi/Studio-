import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

/// Why the app is (or is not) online. Every value comes from a real check.
enum ConnStatus {
  checking,
  online,
  forcedOffline, // the user chose offline mode
  notConfigured, // no server address yet
  noInternet, // the phone has no network at all
  insecureBlocked, // http:// to a public host is refused (use https://)
  serverUnreachable, // DNS failure, connection refused, timeout
  tlsError, // HTTPS certificate problem
  notOurServer, // something answered, but not the AI Studio API
  serverDegraded, // the API answered but its database/Redis check failed
  deviceError, // the API is up but guest registration/token failed
}

class Probe {
  Probe(this.status, {this.detail, this.latencyMs, this.version});
  final ConnStatus status;
  final String? detail;
  final int? latencyMs;
  final String? version;
}

final _private = [
  RegExp(r'^10\.'),
  RegExp(r'^192\.168\.'),
  RegExp(r'^172\.(1[6-9]|2\d|3[01])\.'),
  RegExp(r'^127\.'),
  RegExp(r'^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.'), // carrier-grade NAT / Tailscale
];

/// Cleartext HTTP is only allowed to the local network (a PC on the same Wi-Fi, the
/// emulator host). Anything on the Internet must use HTTPS.
bool cleartextAllowed(Uri u) {
  if (u.scheme != 'http') return true;
  final h = u.host.toLowerCase();
  return h == 'localhost' || h.endsWith('.local') || _private.any((r) => r.hasMatch(h));
}

/// Parse and normalise what the user typed ("192.168.1.10:8000" -> "http://192.168.1.10:8000").
String? normaliseServer(String input) {
  var s = input.trim().replaceAll(RegExp(r'/+$'), '');
  if (s.isEmpty) return null;
  if (!s.contains('://')) {
    final host = s.split(':').first.split('/').first;
    s = cleartextAllowed(Uri(scheme: 'http', host: host)) ? 'http://$s' : 'https://$s';
  }
  final u = Uri.tryParse(s);
  if (u == null || u.host.isEmpty || !(u.scheme == 'http' || u.scheme == 'https')) return null;
  return s;
}

/// GET /api/v1/admin/health and classify the outcome precisely.
Future<Probe> probeServer(http.Client client, String baseUrl,
    {Duration timeout = const Duration(seconds: 6)}) async {
  if (baseUrl.trim().isEmpty) return Probe(ConnStatus.notConfigured);
  final base = Uri.tryParse(baseUrl);
  if (base == null || base.host.isEmpty) {
    return Probe(ConnStatus.notConfigured, detail: baseUrl);
  }
  if (!cleartextAllowed(base)) return Probe(ConnStatus.insecureBlocked, detail: base.host);
  final url = Uri.parse('${baseUrl.replaceAll(RegExp(r'/+$'), '')}/api/v1/admin/health');
  final sw = Stopwatch()..start();
  try {
    final res = await client.get(url).timeout(timeout);
    final ms = sw.elapsedMilliseconds;
    Object? data;
    try {
      data = jsonDecode(utf8.decode(res.bodyBytes));
    } catch (_) {}
    if (data is! Map || data['checks'] is! Map) {
      return Probe(ConnStatus.notOurServer, detail: 'HTTP ${res.statusCode}', latencyMs: ms);
    }
    final version = data['version']?.toString();
    if (res.statusCode != 200 || data['status'] != 'ok') {
      final bad = (data['checks'] as Map)
          .entries
          .where((e) => e.value is Map && e.value['status'] != 'ok')
          .map((e) => e.key)
          .join(', ');
      return Probe(ConnStatus.serverDegraded, detail: bad, latencyMs: ms, version: version);
    }
    return Probe(ConnStatus.online, latencyMs: ms, version: version);
  } on TimeoutException {
    return Probe(ConnStatus.serverUnreachable, detail: 'timeout');
  } on HandshakeException catch (e) {
    return Probe(ConnStatus.tlsError, detail: e.message);
  } on SocketException catch (e) {
    return Probe(ConnStatus.serverUnreachable, detail: e.osError?.message ?? e.message);
  } on http.ClientException catch (e) {
    return Probe(ConnStatus.serverUnreachable, detail: e.message);
  }
}
