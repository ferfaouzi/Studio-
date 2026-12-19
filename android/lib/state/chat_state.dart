import 'dart:async';

import 'package:flutter/foundation.dart';

import '../services/api_client.dart';
import 'app_state.dart';

class ChatMessage {
  ChatMessage(this.role, this.content, {this.interrupted = false});
  final String role;
  String content;
  bool interrupted;
}

/// One conversation with streaming replies. Messages are cached in SQLite for offline reading.
class ChatState extends ChangeNotifier {
  ChatState(this.app) {
    app.onDraftFlush(_sendNow);
  }

  final AppState app;
  String? conversationId;
  final List<ChatMessage> messages = [];
  bool streaming = false;
  String? error;
  String? modelId;
  StreamSubscription? _sub;

  Future<void> open(String? id) async {
    await stop();
    conversationId = id;
    messages.clear();
    error = null;
    if (id != null) {
      for (final m in await app.db.messages(id)) {
        messages.add(ChatMessage(m['role'] as String, m['content'] as String));
      }
      notifyListeners();
      if (app.online) {
        try {
          final c = await app.api.conversation(id);
          messages
            ..clear()
            ..addAll((c['messages'] as List).map(
                (m) => ChatMessage(m['role'] as String, m['content'] as String,
                    interrupted: (m['meta']?['interrupted'] ?? false) as bool)));
          await _cache(c);
        } catch (_) {}
      }
    }
    notifyListeners();
  }

  Future<void> send(String text) async {
    text = text.trim();
    if (text.isEmpty || streaming) return;
    if (!app.online) {
      await app.db.addDraft(conversationId, text); // preserved, sent on reconnection
      error = 'offline_queued';
      notifyListeners();
      return;
    }
    await _sendNow(conversationId, text);
  }

  Future<void> _sendNow(String? convId, String text) {
    final done = Completer<void>();
    messages.add(ChatMessage('user', text));
    final reply = ChatMessage('assistant', '');
    messages.add(reply);
    streaming = true;
    error = null;
    notifyListeners();
    _sub = app.api.chatStream(text, conversationId: convId, modelId: modelId).listen(
      (ev) {
        switch (ev.event) {
          case 'meta':
            conversationId = ev.data['conversation_id'] as String;
          case 'delta':
            reply.content += ev.data['text'] as String;
          case 'error':
            error = ev.data['message'] as String;
            reply.interrupted = true;
        }
        notifyListeners();
      },
      onError: (Object e) {
        error = e is ApiException ? e.message : '$e';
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
    if (conversationId != null && app.online) {
      app.api.conversation(conversationId!).then(_cache).catchError((_) {});
    }
    if (!done.isCompleted) done.complete();
  }

  Future<void> _cache(Map<String, dynamic> c) async {
    await app.db.upsertConversation(c['id'] as String, c['title'] as String, c['updated_at'] as String);
    for (final m in c['messages'] as List) {
      await app.db.upsertMessage({
        'id': m['id'],
        'conversation_id': c['id'],
        'seq': m['seq'],
        'role': m['role'],
        'content': m['content'],
        'created_at': m['created_at'],
      });
    }
  }

  /// Stop generation: closing the stream makes the server keep the partial answer.
  Future<void> stop() async {
    await _sub?.cancel();
    _sub = null;
    if (streaming) {
      streaming = false;
      if (messages.isNotEmpty && messages.last.role == 'assistant') {
        messages.last.interrupted = true;
      }
      notifyListeners();
    }
  }
}
