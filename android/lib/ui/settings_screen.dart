import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../state/app_state.dart';
import '../state/chat_state.dart';
import 'memory_screen.dart';
import 'widgets.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});
  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  List<dynamic> models = [];
  bool _wasOnline = false;

  @override
  void initState() {
    super.initState();
    _loadModels();
  }

  Future<void> _loadModels() async {
    final app = context.read<AppState>();
    if (!app.online || app.api.token == null) return;
    try {
      final m = await app.api.models();
      if (mounted) setState(() => models = m);
    } catch (_) {}
  }

  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    final chat = context.watch<ChatState>();
    if (app.online && !_wasOnline) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _loadModels());
    }
    _wasOnline = app.online;
    return ListView(padding: const EdgeInsets.all(16), children: [
      const Card(child: ConnectionPanel()),
      ListTile(
        title: Text(context.t('language')),
        trailing: DropdownButton<String>(
          key: const Key('lang'),
          value: app.lang,
          items: const [
            DropdownMenuItem(value: 'fr', child: Text('Français')),
            DropdownMenuItem(value: 'en', child: Text('English')),
            DropdownMenuItem(value: 'ar', child: Text('العربية')),
            DropdownMenuItem(value: 'aeb', child: Text('تونسي')),
          ],
          onChanged: (v) => app.setLang(v!),
        ),
      ),
      SwitchListTile(
        title: Text(context.t('theme_dark')),
        value: app.dark,
        onChanged: app.setDark,
      ),
      const Divider(),
      Text(context.t('models'), style: Theme.of(context).textTheme.titleMedium),
      if (models.isEmpty) ListTile(title: Text(context.t('no_models'))),
      RadioGroup<String?>(
        groupValue: chat.modelId,
        onChanged: (v) => setState(() => chat.modelId = v),
        child: Column(children: [
          for (final m in models)
            RadioListTile<String?>(
              value: m['id'] as String,
              title: Text('${m['display_name']}'),
              subtitle: Text(
                  '${m['provider']}${m['is_local'] == true ? ' · local' : ''} · ${(m['capabilities'] as List).join(', ')}'),
            ),
        ]),
      ),
      const Divider(),
      ListTile(
        key: const Key('open-memory'),
        leading: const Icon(Icons.psychology_outlined),
        title: Text(context.t('memory')),
        subtitle: Text(context.t('memory_hint')),
        enabled: app.online,
        onTap: () => Navigator.of(context)
            .push(MaterialPageRoute<void>(builder: (_) => const MemoryScreen())),
      ),
      ListTile(
        leading: const Icon(Icons.person_outline),
        title: Text(context.t('guest_mode')),
        subtitle: Text(context.t('guest_notice')),
      ),
    ]);
  }
}
