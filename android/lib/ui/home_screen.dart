import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../state/app_state.dart';
import '../state/chat_state.dart';
import 'local_ai_screen.dart';
import 'widgets.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key, required this.onNavigate});
  final void Function(String tab) onNavigate;
  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  final prompt = TextEditingController();
  List<dynamic> projects = [];
  late final AppState _app = context.read<AppState>();

  @override
  void initState() {
    super.initState();
    _load();
    _app.addListener(_load);
  }

  Future<void> _load() async {
    final app = _app;
    if (!app.online || app.api.token == null) return;
    try {
      final p = await app.api.projects();
      if (mounted) setState(() => projects = p);
    } catch (_) {}
  }

  @override
  void dispose() {
    _app.removeListener(_load);
    prompt.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final text = prompt.text;
    prompt.clear();
    final chat = context.read<ChatState>();
    await chat.open(null);
    widget.onNavigate('assistant');
    await chat.send(text);
  }

  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        TextField(
          key: const Key('home-prompt'),
          controller: prompt,
          minLines: 2,
          maxLines: 6,
          decoration: InputDecoration(
            hintText: context.t('prompt_hint'),
            suffixIcon: IconButton(
              key: const Key('home-send'),
              icon: const Icon(Icons.send),
              onPressed: _submit,
            ),
          ),
          onSubmitted: (_) => _submit(),
        ),
        const SizedBox(height: 12),
        Card(
          child: ListTile(
            key: const Key('local-ai-card'),
            leading: const Icon(Icons.memory),
            title: Text(context.t('local_ai')),
            subtitle: Text(context.t('local_ai_sub')),
            trailing: const Icon(Icons.chevron_right),
            onTap: () => Navigator.push(
              context,
              MaterialPageRoute<void>(builder: (_) => const LocalAiScreen()),
            ),
          ),
        ),
        if (!app.online)
          Card(
            child: ListTile(
              key: const Key('offline-card'),
              leading: const Icon(Icons.cloud_off),
              title: Text(statusText(context, app.status)),
              subtitle: Text(
                app.statusDetail ?? context.t('unavailable_offline'),
              ),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => showModalBottomSheet<void>(
                context: context,
                isScrollControlled: true,
                builder: (_) => const SafeArea(child: ConnectionPanel()),
              ),
            ),
          ),
        const SizedBox(height: 8),
        Text(
          context.t('recent_projects'),
          style: Theme.of(context).textTheme.titleMedium,
        ),
        if (projects.isEmpty)
          Padding(
            padding: const EdgeInsets.all(12),
            child: Text(context.t('no_projects')),
          )
        else
          for (final p in projects.take(5))
            Card(
              child: ListTile(
                leading: const Icon(Icons.folder),
                title: Text(p['name'] as String),
                subtitle: Text(p['kind'] as String),
                onTap: () => widget.onNavigate('projects'),
              ),
            ),
        const SizedBox(height: 16),
        Card(
          child: ListTile(
            leading: const Icon(Icons.info_outline),
            title: Text(context.t('guest_mode')),
            subtitle: Text(context.t('guest_notice')),
          ),
        ),
      ],
    );
  }
}
