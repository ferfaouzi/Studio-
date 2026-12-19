import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../state/app_state.dart';
import '../state/chat_state.dart';
import 'widgets.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});
  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  late final server = TextEditingController(text: context.read<AppState>().api.baseUrl);
  List<dynamic> models = [];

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
    return ListView(padding: const EdgeInsets.all(16), children: [
      TextField(
        key: const Key('server-url'),
        controller: server,
        keyboardType: TextInputType.url,
        decoration: InputDecoration(labelText: context.t('server_url')),
      ),
      Align(
        alignment: AlignmentDirectional.centerEnd,
        child: TextButton(
          onPressed: () async {
            await app.setServer(server.text);
            await _loadModels();
          },
          child: Text(context.t('save')),
        ),
      ),
      ListTile(
        title: Text(context.t('language')),
        trailing: DropdownButton<String>(
          key: const Key('lang'),
          value: app.lang,
          items: const [
            DropdownMenuItem(value: 'fr', child: Text('Français')),
            DropdownMenuItem(value: 'en', child: Text('English')),
            DropdownMenuItem(value: 'ar', child: Text('العربية')),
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
        leading: const Icon(Icons.person_outline),
        title: Text(context.t('guest_mode')),
        subtitle: Text(context.t('guest_notice')),
      ),
    ]);
  }
}
