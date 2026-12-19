import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../state/app_state.dart';
import '../state/chat_state.dart';
import 'widgets.dart';

class AssistantScreen extends StatefulWidget {
  const AssistantScreen({super.key});
  @override
  State<AssistantScreen> createState() => _AssistantScreenState();
}

class _AssistantScreenState extends State<AssistantScreen> {
  final input = TextEditingController();
  final scroll = ScrollController();

  @override
  void dispose() {
    input.dispose();
    scroll.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final text = input.text;
    input.clear();
    await context.read<ChatState>().send(text);
  }

  Future<void> _history() async {
    final app = context.read<AppState>();
    final chat = context.read<ChatState>();
    List<Map<String, Object?>> items = await app.db.conversations();
    if (app.online) {
      try {
        items = [
          for (final c in await app.api.conversations())
            {'id': c['id'], 'title': c['title'], 'updated_at': c['updated_at']}
        ];
      } catch (_) {}
    }
    if (!mounted) return;
    final picked = await showModalBottomSheet<String?>(
      context: context,
      builder: (ctx) => ListView(children: [
        ListTile(
          leading: const Icon(Icons.add),
          title: Text(context.tRead('new_chat')),
          onTap: () => Navigator.pop(ctx, ''),
        ),
        if (items.isEmpty) ListTile(title: Text(context.tRead('no_conversations'))),
        for (final c in items)
          ListTile(
            leading: const Icon(Icons.chat_bubble_outline),
            title: Text('${c['title']}'),
            onTap: () => Navigator.pop(ctx, c['id'] as String),
          ),
      ]),
    );
    if (picked != null) await chat.open(picked.isEmpty ? null : picked);
  }

  @override
  Widget build(BuildContext context) {
    final chat = context.watch<ChatState>();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && scroll.hasClients) scroll.jumpTo(scroll.position.maxScrollExtent);
    });
    return Column(children: [
      Align(
        alignment: AlignmentDirectional.centerEnd,
        child: TextButton.icon(
          onPressed: _history,
          icon: const Icon(Icons.history),
          label: Text(context.t('new_chat')),
        ),
      ),
      Expanded(
        child: ListView.builder(
          controller: scroll,
          padding: const EdgeInsets.symmetric(horizontal: 12),
          itemCount: chat.messages.length,
          itemBuilder: (_, i) => _Bubble(message: chat.messages[i]),
        ),
      ),
      if (chat.error != null)
        Padding(
          padding: const EdgeInsets.all(8),
          child: Text(
            chat.error == 'offline_queued' ? context.t('offline_queued') : chat.error!,
            key: const Key('chat-error'),
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        ),
      SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(8),
          child: Row(children: [
            Expanded(
              child: TextField(
                key: const Key('chat-input'),
                controller: input,
                minLines: 1,
                maxLines: 5,
                decoration: InputDecoration(hintText: context.t('prompt_hint')),
              ),
            ),
            const SizedBox(width: 8),
            chat.streaming
                ? IconButton.filled(
                    key: const Key('chat-stop'),
                    tooltip: context.t('stop'),
                    icon: const Icon(Icons.stop),
                    onPressed: chat.stop)
                : IconButton.filled(
                    key: const Key('chat-send'),
                    tooltip: context.t('send'),
                    icon: const Icon(Icons.send),
                    onPressed: _send),
          ]),
        ),
      ),
    ]);
  }
}

class _Bubble extends StatelessWidget {
  const _Bubble({required this.message});
  final ChatMessage message;

  @override
  Widget build(BuildContext context) {
    final mine = message.role == 'user';
    final scheme = Theme.of(context).colorScheme;
    // Each bubble picks its own direction from its text, so Arabic replies read RTL
    // even inside a French interface (and the reverse).
    final rtl = RegExp(r'[\u0600-\u06FF]').hasMatch(message.content);
    return Align(
      alignment: mine ? AlignmentDirectional.centerEnd : AlignmentDirectional.centerStart,
      child: GestureDetector(
        onLongPress: () {
          Clipboard.setData(ClipboardData(text: message.content));
          ScaffoldMessenger.of(context)
              .showSnackBar(SnackBar(content: Text(context.tRead('copied'))));
        },
        child: Container(
          margin: const EdgeInsets.symmetric(vertical: 4),
          padding: const EdgeInsets.all(12),
          constraints: const BoxConstraints(maxWidth: 560),
          decoration: BoxDecoration(
            color: mine ? scheme.primary.withValues(alpha: 0.85) : scheme.surfaceContainerHighest,
            borderRadius: BorderRadius.circular(16),
          ),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(
              message.content.isEmpty ? '…' : message.content,
              textDirection: rtl ? TextDirection.rtl : null,
              style: TextStyle(color: mine ? Colors.white : null),
            ),
            if (message.interrupted)
              const Padding(
                padding: EdgeInsets.only(top: 4),
                child: Icon(Icons.pause_circle_outline, size: 14),
              ),
          ]),
        ),
      ),
    );
  }
}
