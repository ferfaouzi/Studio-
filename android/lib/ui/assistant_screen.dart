import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../core/strings.dart';
import '../services/api_client.dart';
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

  void _toast(String key) =>
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.tRead(key))));

  Future<void> _send() async {
    final text = input.text;
    input.clear();
    await context.read<ChatState>().send(text);
  }

  Future<void> _attach() async {
    final chat = context.read<ChatState>();
    for (final f in await context.read<AppState>().pickFiles()) {
      chat.addPending(PendingFile(f.name, f.bytes));
    }
  }

  Future<String?> _ask(String titleKey, String initial) {
    final c = TextEditingController(text: initial);
    return showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(context.tRead(titleKey)),
        content: TextField(key: const Key('dialog-input'), controller: c, maxLines: null),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: Text(context.tRead('cancel'))),
          FilledButton(
              key: const Key('dialog-ok'),
              onPressed: () => Navigator.pop(ctx, c.text),
              child: Text(context.tRead('save'))),
        ],
      ),
    ); // the controller is left to the GC: the dialog still animates out after pop
  }

  Future<void> _actions(ChatMessage m) async {
    final chat = context.read<ChatState>();
    final online = context.read<AppState>().online;
    final canEdit = online && m.role == 'user' && m.id != null && !chat.streaming;
    final canRegen = online && identical(m, chat.lastAssistant) && !chat.streaming;
    final action = await showModalBottomSheet<String>(
      context: context,
      builder: (ctx) => SafeArea(
        child: Wrap(children: [
          ListTile(
              key: const Key('act-copy'),
              leading: const Icon(Icons.copy),
              title: Text(context.tRead('copy')),
              onTap: () => Navigator.pop(ctx, 'copy')),
          if (canEdit)
            ListTile(
                key: const Key('act-edit'),
                leading: const Icon(Icons.edit),
                title: Text(context.tRead('edit')),
                onTap: () => Navigator.pop(ctx, 'edit')),
          if (canRegen)
            ListTile(
                key: const Key('act-regenerate'),
                leading: const Icon(Icons.refresh),
                title: Text(context.tRead('regenerate')),
                onTap: () => Navigator.pop(ctx, 'regenerate')),
          if (online && m.id != null && m.content.isNotEmpty)
            ListTile(
                key: const Key('act-remember'),
                leading: const Icon(Icons.bookmark_add_outlined),
                title: Text(context.tRead('remember')),
                onTap: () => Navigator.pop(ctx, 'remember')),
        ]),
      ),
    );
    if (!mounted) return;
    switch (action) {
      case 'copy':
        await Clipboard.setData(ClipboardData(text: m.content));
        _toast('copied');
      case 'edit':
        final text = await _ask('edit_message', m.content);
        if (text != null) await chat.edit(m, text);
      case 'regenerate':
        await chat.regenerate();
      case 'remember':
        try {
          await chat.remember(m);
          if (mounted) _toast('remembered');
        } on ApiException catch (e) {
          if (mounted) {
            ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.message)));
          }
        }
    }
  }

  Future<void> _history() async {
    final picked = await showModalBottomSheet<String?>(
      context: context,
      isScrollControlled: true,
      builder: (_) => const FractionallySizedBox(heightFactor: 0.85, child: HistorySheet()),
    );
    if (picked != null && mounted) {
      await context.read<ChatState>().open(picked.isEmpty ? null : picked);
    }
  }

  @override
  Widget build(BuildContext context) {
    final chat = context.watch<ChatState>();
    final online = context.watch<AppState>().online;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && scroll.hasClients) scroll.jumpTo(scroll.position.maxScrollExtent);
    });
    return Column(children: [
      Align(
        alignment: AlignmentDirectional.centerEnd,
        child: TextButton.icon(
          key: const Key('open-history'),
          onPressed: _history,
          icon: const Icon(Icons.history),
          label: Text(context.t('new_chat')),
        ),
      ),
      if (chat.contextDropped)
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12),
          child: Text(context.t('context_dropped'),
              key: const Key('context-dropped'), style: Theme.of(context).textTheme.bodySmall),
        ),
      Expanded(
        child: ListView.builder(
          controller: scroll,
          padding: const EdgeInsets.symmetric(horizontal: 12),
          itemCount: chat.messages.length,
          itemBuilder: (_, i) =>
              _Bubble(message: chat.messages[i], onActions: () => _actions(chat.messages[i])),
        ),
      ),
      if (chat.error != null)
        Padding(
          padding: const EdgeInsets.all(8),
          child: Text(
            switch (chat.error) {
              'offline_queued' => context.t('offline_queued'),
              'online_only' => context.t('online_only'),
              _ => chat.error!,
            },
            key: const Key('chat-error'),
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        ),
      if (chat.pending.isNotEmpty)
        SizedBox(
          height: 48,
          child: ListView(scrollDirection: Axis.horizontal, children: [
            for (final f in chat.pending)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: 4),
                child: InputChip(
                  key: Key('pending-${f.name}'),
                  avatar: const Icon(Icons.attach_file, size: 16),
                  label: Text(f.name),
                  onDeleted: () => chat.removePending(f),
                ),
              ),
          ]),
        ),
      SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(8),
          child: Row(children: [
            IconButton(
              key: const Key('chat-attach'),
              tooltip: online ? context.t('attach') : context.t('online_only'),
              icon: const Icon(Icons.attach_file),
              onPressed: online && !chat.streaming ? _attach : null,
            ),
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
  const _Bubble({required this.message, required this.onActions});
  final ChatMessage message;
  final VoidCallback onActions;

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
        onLongPress: onActions,
        child: Container(
          margin: const EdgeInsets.symmetric(vertical: 4),
          padding: const EdgeInsets.all(12),
          constraints: const BoxConstraints(maxWidth: 560),
          decoration: BoxDecoration(
            color: mine ? scheme.primary.withValues(alpha: 0.85) : scheme.surfaceContainerHighest,
            borderRadius: BorderRadius.circular(16),
          ),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            for (final a in message.attachments)
              Row(mainAxisSize: MainAxisSize.min, children: [
                Icon(Icons.attach_file, size: 14, color: mine ? Colors.white : null),
                Flexible(
                    child: Text(a,
                        style: TextStyle(fontSize: 12, color: mine ? Colors.white : null))),
              ]),
            Text(
              message.content.isEmpty && message.attachments.isEmpty ? '…' : message.content,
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

/// Conversation history: search (server-side when online, titles of the local cache when
/// offline), open, rename, export, archive, delete with confirmation.
class HistorySheet extends StatefulWidget {
  const HistorySheet({super.key});
  @override
  State<HistorySheet> createState() => _HistorySheetState();
}

class _HistorySheetState extends State<HistorySheet> {
  final q = TextEditingController();
  List<Map<String, Object?>> items = [];
  late final AppState app = context.read<AppState>();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    q.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final query = q.text.trim();
    List<Map<String, Object?>> out = [
      for (final c in await app.db.conversations())
        if (query.isEmpty || '${c['title']}'.toLowerCase().contains(query.toLowerCase())) c
    ];
    if (app.online) {
      try {
        out = [
          for (final c in await app.api.conversations(q: query.isEmpty ? null : query))
            {'id': c['id'], 'title': c['title'], 'updated_at': c['updated_at']}
        ];
      } catch (_) {}
    }
    if (mounted) setState(() => items = out);
  }

  Future<void> _menu(Map<String, Object?> c, String action) async {
    final id = c['id'] as String;
    final chat = context.read<ChatState>();
    final messenger = ScaffoldMessenger.of(context);
    try {
      switch (action) {
        case 'rename':
          final ctl = TextEditingController(text: '${c['title']}');
          final title = await showDialog<String>(
            context: context,
            builder: (ctx) => AlertDialog(
              title: Text(context.tRead('rename')),
              content: TextField(key: const Key('rename-input'), controller: ctl),
              actions: [
                TextButton(
                    onPressed: () => Navigator.pop(ctx), child: Text(context.tRead('cancel'))),
                FilledButton(
                    key: const Key('rename-ok'),
                    onPressed: () => Navigator.pop(ctx, ctl.text),
                    child: Text(context.tRead('save'))),
              ],
            ),
          );
          if (title != null && title.trim().isNotEmpty) {
            await app.api.renameConversation(id, title.trim());
          }
        case 'export':
          await Clipboard.setData(ClipboardData(text: await app.api.exportConversation(id)));
          messenger.showSnackBar(SnackBar(content: Text(tr(app.lang, 'exported'))));
        case 'archive':
          await app.api.archiveConversation(id);
          await chat.forget(id);
        case 'delete':
          final ok = await showDialog<bool>(
            context: context,
            builder: (ctx) => AlertDialog(
              content: Text(context.tRead('delete_confirm')),
              actions: [
                TextButton(
                    onPressed: () => Navigator.pop(ctx, false),
                    child: Text(context.tRead('cancel'))),
                FilledButton(
                    key: const Key('delete-ok'),
                    onPressed: () => Navigator.pop(ctx, true),
                    child: Text(context.tRead('delete'))),
              ],
            ),
          );
          if (ok != true) return;
          await app.api.deleteConversation(id);
          await chat.forget(id);
      }
    } on ApiException catch (e) {
      messenger.showSnackBar(SnackBar(content: Text(e.message)));
    }
    await _load();
  }

  @override
  Widget build(BuildContext context) {
    final online = context.watch<AppState>().online;
    return Column(children: [
      Padding(
        padding: const EdgeInsets.all(12),
        child: TextField(
          key: const Key('history-search'),
          controller: q,
          decoration: InputDecoration(
              prefixIcon: const Icon(Icons.search), hintText: context.t('search_hint')),
          onSubmitted: (_) => _load(),
        ),
      ),
      ListTile(
        leading: const Icon(Icons.add),
        title: Text(context.t('new_chat')),
        onTap: () => Navigator.pop(context, ''),
      ),
      if (items.isEmpty) ListTile(title: Text(context.t('no_conversations'))),
      Expanded(
        child: ListView(children: [
          for (final c in items)
            ListTile(
              key: Key('conv-${c['id']}'),
              leading: const Icon(Icons.chat_bubble_outline),
              title: Text('${c['title']}'),
              onTap: () => Navigator.pop(context, c['id'] as String),
              trailing: online
                  ? PopupMenuButton<String>(
                      key: Key('conv-menu-${c['id']}'),
                      onSelected: (a) => _menu(c, a),
                      itemBuilder: (_) => [
                        for (final a in ['rename', 'export', 'archive', 'delete'])
                          PopupMenuItem(
                              key: Key('menu-$a'), value: a, child: Text(context.tRead(a))),
                      ],
                    )
                  : null,
            ),
        ]),
      ),
    ]);
  }
}
