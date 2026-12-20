import 'dart:async';

import 'package:flutter/foundation.dart';

import '../core/sse.dart';
import '../services/api_client.dart';
import 'app_state.dart';

class ChatMessage {
  ChatMessage(this.role, this.content,
      {this.id, this.interrupted = false, this.attachments = const []});
  final String role;
  String content;
  String? id;
  bool interrupted;
  final List<String> attachments; // file names, for display
}

/// A file picked by the user, uploaded before the message is sent.
class PendingFile {
  PendingFile(this.name, this.bytes);
  final String name;
  final Uint8List bytes;
}

/// One conversation with streaming replies. Messages are cached in SQLite for offline reading.
class ChatState extends ChangeNotifier {
  ChatState(this.app) {
    app.onDraftFlush((conv, text) => _send(conv, text, const []));
  }

  final AppState app;
  String? conversationId;
  final List<ChatMessage> messages = [];
  final List<PendingFile> pending = [];
  bool streaming = false;
  bool contextDropped = false;
  String? error;
  String? modelId;
  StreamSubscription? _sub;

  ChatMessage? get lastAssistant =>
      messages.isNotEmpty && messages.last.role == 'assistant' ? messages.last : null;

  Future<void> open(String? id) async {
    await stop();
    conversationId = id;
    messages.clear();
    pending.clear();
    error = null;
    contextDropped = false;
    if (id != null) {
      for (final m in await app.db.messages(id)) {
        messages.add(ChatMessage(m['role'] as String, m['content'] as String,
            id: m['id'] as String?));
      }
      notifyListeners();
      if (app.online) await _reload();
    }
    notifyListeners();
  }

  Future<void> _reload() async {
    if (conversationId == null) return;
    try {
      final c = await app.api.conversation(conversationId!);
      messages
        ..clear()
        ..addAll((c['messages'] as List).map((m) => ChatMessage(
              m['role'] as String,
              m['content'] as String,
              id: m['id'] as String,
              interrupted: (m['meta']?['interrupted'] ?? false) as bool,
              attachments: [for (final a in (m['attachments'] ?? []) as List) '${a['name']}'],
            )));
      await _cache(c);
      notifyListeners();
    } catch (_) {}
  }

  void addPending(PendingFile f) {
    pending.add(f);
    notifyListeners();
  }

  void removePending(PendingFile f) {
    pending.remove(f);
    notifyListeners();
  }

  Future<void> send(String text) async {
    text = text.trim();
    if ((text.isEmpty && pending.isEmpty) || streaming) return;
    if (!app.online) {
      if (text.isNotEmpty) await app.addDraft(conversationId, text); // sent on reconnection
      error = pending.isEmpty ? 'offline_queued' : 'online_only';
      notifyListeners();
      return;
    }
    final files = List.of(pending);
    final ids = <String>[];
    try {
      for (final f in files) {
        ids.add((await app.api.uploadFile(f.name, f.bytes))['id'] as String);
      }
    } on ApiException catch (e) {
      error = e.message;
      notifyListeners();
      return;
    }
    pending.clear();
    await _send(conversationId, text, ids, names: [for (final f in files) f.name]);
  }

  Future<void> _send(String? convId, String text, List<String> fileIds,
      {List<String> names = const []}) {
    messages.add(ChatMessage('user', text, attachments: names));
    return _run(
        app.api.chatStream(text, conversationId: convId, modelId: modelId, attachments: fileIds),
        draft: fileIds.isEmpty ? (convId, text) : null);
  }

  /// Ask again for the latest answer; the server keeps the previous one in history.
  Future<void> regenerate() async {
    if (streaming || conversationId == null || !app.online) return;
    if (lastAssistant != null) messages.removeLast();
    await _run(app.api.regenerateStream(conversationId!, modelId: modelId));
  }

  /// Edit one of your messages: later turns are replaced by a new answer.
  Future<void> edit(ChatMessage m, String text) async {
    text = text.trim();
    if (streaming || m.id == null || text.isEmpty || !app.online) return;
    final i = messages.indexOf(m);
    if (i < 0) return;
    messages.removeRange(i, messages.length);
    messages.add(ChatMessage('user', text, attachments: m.attachments));
    await _run(app.api.editStream(m.id!, text, modelId: modelId));
  }

  Future<void> remember(ChatMessage m) async {
    await app.api.addMemory(m.content.length > 2000 ? m.content.substring(0, 2000) : m.content,
        sourceMessageId: m.id);
  }

  /// [draft]: if the request never reaches the server, the text is kept as a draft.
  Future<void> _run(Stream<SseEvent> events, {(String?, String)? draft}) {
    final done = Completer<void>();
    final reply = ChatMessage('assistant', '');
    messages.add(reply);
    streaming = true;
    error = null;
    notifyListeners();
    _sub = events.listen(
      (ev) {
        switch (ev.event) {
          case 'meta':
            conversationId = ev.data['conversation_id'] as String;
            contextDropped = ((ev.data['context_dropped'] ?? 0) as int) > 0;
          case 'delta':
            reply.content += ev.data['text'] as String;
          case 'done':
            reply.id = ev.data['message_id'] as String?;
          case 'error':
            error = ev.data['message'] as String;
            reply.interrupted = true;
        }
        notifyListeners();
      },
      onError: (Object e) async {
        final network = e is ApiException && (e.code == 'network' || e.status == 0);
        if (network && draft != null && reply.content.isEmpty) {
          await app.addDraft(draft.$1, draft.$2);
          error = 'offline_queued';
        } else {
          error = e is ApiException ? e.message : '$e';
        }
        if (reply.content.isEmpty) messages.remove(reply);
        _finish(done);
      },
      onDone: () => _finish(done),
      cancelOnError: true,
    );
    return done.future;
  }

  void _finish(Completer<void> done) {
    streaming = false;
    notifyListeners();
    // The server is the source of truth for ids and for which turns are active.
    if (app.online) _reload();
    if (!done.isCompleted) done.complete();
  }

  Future<void> _cache(Map<String, dynamic> c) async {
    await app.db
        .upsertConversation(c['id'] as String, c['title'] as String, c['updated_at'] as String);
    await app.db.replaceMessages(c['id'] as String, [
      for (final m in c['messages'] as List)
        {
          'id': m['id'],
          'conversation_id': c['id'],
          'seq': m['seq'],
          'role': m['role'],
          'content': m['content'],
          'created_at': m['created_at'],
        }
    ]);
  }

  /// Stop generation: closing the stream makes the server keep the partial answer.
  Future<void> stop() async {
    await _sub?.cancel();
    _sub = null;
    if (streaming) {
      streaming = false;
      if (lastAssistant != null) lastAssistant!.interrupted = true;
      notifyListeners();
    }
  }

  /// The open conversation was deleted elsewhere in the UI.
  Future<void> forget(String id) async {
    await app.db.deleteConversation(id);
    if (conversationId == id) await open(null);
  }
}
