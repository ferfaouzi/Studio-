import 'dart:async';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter/foundation.dart';
import 'package:uuid/uuid.dart';

import '../services/api_client.dart';
import '../services/connection.dart';
import '../services/local_db.dart';
import '../services/picker.dart';
import '../services/secrets.dart';

enum Phase { starting, ready, failed }

/// App-wide state: settings, guest identity, connectivity.
class AppState extends ChangeNotifier {
  AppState({
    required this.db,
    required this.secrets,
    required this.api,
    this.watchNetwork = true,
    this.pickFiles = pickWithSystemDialog,
    this.discoveryEnabled = true,
  });

  final LocalDb db;
  final SecretStore secrets;
  final ApiClient api;
  final bool watchNetwork;
  final FilePickFn pickFiles;
  final bool discoveryEnabled;

  String lang = 'fr';
  bool dark = true;
  Phase phase = Phase.starting;
  String? userId;

  // -- connection (every field below comes from a real check) --
  ConnStatus status = ConnStatus.checking;
  String? statusDetail;
  int? latencyMs;
  String? serverVersion;
  DateTime? lastCheck;
  bool forcedOffline = false;
  int pendingDrafts = 0;
  bool get online => status == ConnStatus.online;
  String? get lastError => online ? null : statusDetail;

  Timer? _timer;
  StreamSubscription? _conn;
  Future<void>? _inFlight;
  int _failures = 0;

  /// The cloud server, built into release APKs by the deploy workflow
  /// (--dart-define=STUDIO_SERVER_URL=https://...). Debug builds on the emulator use the PC.
  static const defaultServer = String.fromEnvironment('STUDIO_SERVER_URL',
      defaultValue: kDebugMode ? 'http://10.0.2.2:8000' : '');

  /// True once the user typed an address; then the app never replaces it by itself.
  bool customServer = false;
  int? aiModels;
  bool _discoveryTried = false;
  static const _pingOnline = Duration(seconds: 20);

  /// Retry delay after failures: 3 s, 6 s, 12 s, 24 s, then every 60 s.
  static Duration backoff(int failures) =>
      Duration(seconds: failures <= 0 ? 3 : (3 << (failures - 1)).clamp(3, 60));

  Future<void> init() async {
    lang = await db.get('lang') ?? 'fr';
    dark = (await db.get('dark') ?? '1') == '1';
    forcedOffline = await db.get('forced_offline') == '1';
    final saved = await db.get('server');
    customServer = saved != null && saved != defaultServer;
    api.baseUrl = saved ?? defaultServer;
    api.onNetworkError = () => unawaited(checkConnection());
    // First launch: a random installation id, generated on the device.
    var installation = await secrets.read('installation_id');
    if (installation == null) {
      installation = const Uuid().v4().replaceAll('-', '');
      await secrets.write('installation_id', installation);
    }
    pendingDrafts = (await db.drafts()).length;
    phase = Phase.ready; // local features work even before the server answers
    notifyListeners();
    if (watchNetwork) {
      _conn = Connectivity().onConnectivityChanged.listen((_) {
        _failures = 0; // network changed: try again right away
        unawaited(checkConnection());
      });
    }
    await checkConnection();
  }

  /// Run the full check: network, server address, API health, guest device token.
  /// Concurrent calls share one check. Never throws.
  Future<void> checkConnection() => _inFlight ??= _check().whenComplete(() => _inFlight = null);

  Future<void> _check() async {
    final wasOnline = online;
    Probe p;
    if (forcedOffline) {
      p = Probe(ConnStatus.forcedOffline);
    } else if (watchNetwork && await _noNetwork()) {
      p = Probe(ConnStatus.noInternet);
    } else {
      p = await api.probe();
      if (p.status != ConnStatus.online && p.status != ConnStatus.noInternet) {
        p = await _tryDiscovery(p);
      }
      if (p.status == ConnStatus.online) {
        try {
          await ensureDevice();
        } on ApiException catch (e) {
          // A stale token or a server reset: start over with a fresh registration.
          if (e.status == 401 || e.status == 404) {
            await _forgetDevice();
            try {
              await ensureDevice();
            } catch (e2) {
              p = Probe(ConnStatus.deviceError, detail: '$e2');
            }
          } else {
            p = Probe(ConnStatus.deviceError, detail: e.message);
          }
        } catch (e) {
          p = Probe(ConnStatus.deviceError, detail: '$e');
        }
      }
    }
    status = p.status;
    statusDetail = p.detail;
    latencyMs = p.latencyMs;
    serverVersion = p.version ?? serverVersion;
    if (p.status == ConnStatus.online) aiModels = p.aiModels;
    lastCheck = DateTime.now();
    _failures = online || forcedOffline ? 0 : _failures + 1;
    notifyListeners();
    if (online && (!wasOnline || pendingDrafts > 0)) unawaited(flushDrafts());
    _schedule();
  }

  /// The built-in server did not answer: ask the published release where the server is now
  /// (it may have moved). Only for the built-in address, once per launch, HTTPS only.
  Future<Probe> _tryDiscovery(Probe failed) async {
    if (customServer || _discoveryTried || !discoveryEnabled) return failed;
    _discoveryTried = true;
    final found = await api.discover();
    if (found == null || found == api.baseUrl) return failed;
    final old = api.baseUrl;
    api.baseUrl = found;
    final p = await api.probe();
    if (p.status != ConnStatus.online) {
      api.baseUrl = old;
      return failed;
    }
    await db.set('server', found);
    await _forgetDevice(); // registered on the old server, if at all
    return p;
  }

  Future<bool> _noNetwork() async {
    try {
      final r = await Connectivity().checkConnectivity();
      return r.every((c) => c == ConnectivityResult.none);
    } catch (_) {
      return false; // unknown: let the real server check decide
    }
  }

  void _schedule() {
    _timer?.cancel();
    if (!watchNetwork || forcedOffline) return;
    _timer = Timer(online ? _pingOnline : backoff(_failures), () => unawaited(checkConnection()));
  }

  /// The Online/Offline switch. Going online runs a real check; it never pretends.
  Future<void> setForcedOffline(bool v) async {
    forcedOffline = v;
    await db.set('forced_offline', v ? '1' : '0');
    _failures = 0;
    await checkConnection();
  }

  Future<void> _forgetDevice() async {
    api.token = null;
    userId = null;
    for (final k in ['device_id', 'device_secret', 'user_id']) {
      await secrets.delete(k);
    }
  }

  Future<void> ensureDevice() async {
    final deviceId = await secrets.read('device_id');
    final secret = await secrets.read('device_secret');
    if (deviceId != null && secret != null) {
      api.token ??= await api.refreshToken(deviceId, secret);
      userId ??= await secrets.read('user_id');
      return;
    }
    var installation = (await secrets.read('installation_id'))!;
    Map<String, dynamic> r;
    try {
      r = await api.registerDevice(installation, lang);
    } on ApiException catch (e) {
      if (e.status != 409) rethrow;
      // This installation id is already registered but its secret is gone (data cleared):
      // start a new guest identity instead of failing forever.
      installation = const Uuid().v4().replaceAll('-', '');
      await secrets.write('installation_id', installation);
      r = await api.registerDevice(installation, lang);
    }
    await secrets.write('device_id', r['device_id'] as String);
    await secrets.write('device_secret', r['device_secret'] as String);
    await secrets.write('user_id', r['user_id'] as String);
    userId = r['user_id'] as String;
    api.token = r['access_token'] as String;
  }

  /// Drafts written offline, sent once the server is reachable again.
  final _draftSenders = <Future<void> Function(String? conversationId, String text)>[];
  void onDraftFlush(Future<void> Function(String?, String) sender) => _draftSenders.add(sender);

  bool _flushing = false;

  Future<void> flushDrafts() async {
    if (_draftSenders.isEmpty || _flushing) return;
    _flushing = true;
    try {
      for (final d in await db.drafts()) {
        if (!online) break;
        try {
          await _draftSenders.first(d['conversation_id'] as String?, d['text'] as String);
          await db.deleteDraft(d['id'] as int);
        } catch (_) {
          break; // keep it for the next reconnection
        }
      }
    } finally {
      _flushing = false;
      pendingDrafts = (await db.drafts()).length;
      notifyListeners();
    }
  }

  Future<void> addDraft(String? conversationId, String text) async {
    await db.addDraft(conversationId, text);
    pendingDrafts = (await db.drafts()).length;
    notifyListeners();
  }

  Future<void> setLang(String v) async {
    lang = v;
    await db.set('lang', v);
    notifyListeners();
  }

  Future<void> setDark(bool v) async {
    dark = v;
    await db.set('dark', v ? '1' : '0');
    notifyListeners();
  }

  /// Returns false when the address cannot be parsed.
  Future<bool> setServer(String url) async {
    final n = url.trim().isEmpty ? '' : normaliseServer(url);
    if (n == null) return false;
    if (n != api.baseUrl) {
      await _forgetDevice(); // a device registered on another server means nothing here
    }
    api.baseUrl = n.isEmpty ? defaultServer : n;
    customServer = n.isNotEmpty && n != defaultServer;
    await db.set('server', api.baseUrl);
    status = ConnStatus.checking;
    _failures = 0;
    notifyListeners();
    await checkConnection();
    return true;
  }

  @override
  void dispose() {
    _timer?.cancel();
    _conn?.cancel();
    super.dispose();
  }
}
