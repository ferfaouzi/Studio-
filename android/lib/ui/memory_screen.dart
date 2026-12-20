import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../services/api_client.dart';
import '../state/app_state.dart';
import 'widgets.dart';

/// User-controlled memory: everything the assistant remembers is listed here and can be
/// switched off or deleted.
class MemoryScreen extends StatefulWidget {
  const MemoryScreen({super.key});
  @override
  State<MemoryScreen> createState() => _MemoryScreenState();
}

class _MemoryScreenState extends State<MemoryScreen> {
  late final AppState app = context.read<AppState>();
  final input = TextEditingController();
  List<dynamic> items = [];
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    input.dispose();
    super.dispose();
  }

  Future<void> _do(Future<void> Function() op) async {
    try {
      await op();
      error = null;
    } on ApiException catch (e) {
      error = e.message;
    } catch (e) {
      error = '$e';
    }
    await _load();
  }

  Future<void> _load() async {
    try {
      final list = await app.api.memories();
      if (mounted) setState(() => items = list);
    } catch (e) {
      if (mounted) setState(() => error = '$e');
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(context.t('memory'))),
      body: Column(children: [
        Padding(
          padding: const EdgeInsets.all(12),
          child: Row(children: [
            Expanded(
              child: TextField(
                key: const Key('memory-input'),
                controller: input,
                decoration: InputDecoration(hintText: context.t('memory_hint')),
              ),
            ),
            const SizedBox(width: 8),
            FilledButton(
              key: const Key('memory-add'),
              onPressed: () {
                final text = input.text.trim();
                if (text.isEmpty) return;
                input.clear();
                _do(() => app.api.addMemory(text));
              },
              child: Text(context.t('memory_add')),
            ),
          ]),
        ),
        if (error != null)
          Text(error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
        if (items.isEmpty) ListTile(title: Text(context.t('memory_empty'))),
        Expanded(
          child: ListView(children: [
            for (final m in items)
              ListTile(
                key: Key('memory-${m['id']}'),
                leading: Switch(
                  value: m['enabled'] as bool,
                  onChanged: (v) => _do(() => app.api.setMemoryEnabled(m['id'] as String, v)),
                ),
                title: Text('${m['content']}'),
                trailing: IconButton(
                  key: Key('memory-delete-${m['id']}'),
                  tooltip: context.t('delete'),
                  icon: const Icon(Icons.delete_outline),
                  onPressed: () => _do(() => app.api.deleteMemory(m['id'] as String)),
                ),
              ),
          ]),
        ),
      ]),
    );
  }
}
