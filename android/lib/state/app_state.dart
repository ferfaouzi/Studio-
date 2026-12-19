import 'dart:async';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter/foundation.dart';
import 'package:uuid/uuid.dart';

import '../services/api_client.dart';
import '../services/local_db.dart';
import '../services/secrets.dart';

enum Phase { starting, ready, failed }

/// App-wide state: settings, guest identity, connectivity.
class AppState extends ChangeNotifier {
  AppState({required this.db, required this.secrets, required this.api, this.watchNetwork = true});

  final LocalDb db;
  final SecretStore secrets;
  final ApiClient api;
  final bool watchNetwork;

  String lang = 'fr';
  bool dark = true;
  bool online = false;
  Phase phase = Phase.starting;
  String? lastError;
  String? userId;
  Timer? _ping;
  StreamSubscription? _conn;

  static const defaultServer = 'http://10.0.2.2:8000'; // host machine from the emulator

  Future<void> init() async {
    lang = await db.get('lang') ?? 'fr';
    dark = (await db.get('dark') ?? '1') == '1';
    api.baseUrl = await db.get('server') ?? defaultServer;
    // First launch: a random installation id, generated on the device.
    var installation = await secrets.read('installation_id');
    if (installation == null) {
      installation = const Uuid().v4().replaceAll('-', '');
      await secrets.write('installation_id', installation);
    }
    phase = Phase.ready; // local features work even before the server answers
    notifyListeners();
    await checkConnection();
    if (watchNetwork) {
      _conn = Connectivity().onConnectivityChanged.listen((_) => checkConnection());
      _ping = Timer.periodic(const Duration(seconds: 20), (_) => checkConnection());
    }
  }

  /// Online means the backend really answered its health check, not just "has Wi-Fi".
  Future<void> checkConnection() async {
    final ok = await api.health();
    if (ok) {
      try {
        await ensureDevice();
        lastError = null;
      } catch (e) {
        lastError = '$e';
      }
    }
    if (ok != online) {
      online = ok;
      notifyListeners();
      if (ok) unawaited(flushDrafts());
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
    final installation = (await secrets.read('installation_id'))!;
    final r = await api.registerDevice(installation, lang);
    await secrets.write('device_id', r['device_id'] as String);
    await secrets.write('device_secret', r['device_secret'] as String);
    await secrets.write('user_id', r['user_id'] as String);
    userId = r['user_id'] as String;
    api.token = r['access_token'] as String;
  }

  /// Drafts written offline, sent once the server is reachable again.
  final _draftSenders = <Future<void> Function(String? conversationId, String text)>[];
  void onDraftFlush(Future<void> Function(String?, String) sender) => _draftSenders.add(sender);

  Future<void> flushDrafts() async {
    if (_draftSenders.isEmpty) return;
    for (final d in await db.drafts()) {
      try {
        await _draftSenders.first(d['conversation_id'] as String?, d['text'] as String);
        await db.deleteDraft(d['id'] as int);
      } catch (_) {
        return; // keep it for the next reconnection
      }
    }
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

  Future<void> setServer(String url) async {
    api.baseUrl = url.trim();
    api.token = null;
    await db.set('server', api.baseUrl);
    online = false;
    notifyListeners();
    await checkConnection();
  }

  @override
  void dispose() {
    _ping?.cancel();
    _conn?.cancel();
    super.dispose();
  }
}
