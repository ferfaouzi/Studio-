import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../state/app_state.dart';
import 'task_screen.dart';
import 'widgets.dart';

class TasksScreen extends StatefulWidget {
  const TasksScreen({super.key});
  @override
  State<TasksScreen> createState() => _TasksScreenState();
}

class _TasksScreenState extends State<TasksScreen> {
  List<dynamic> items = [];

  Future<void> _load() async {
    final app = context.read<AppState>();
    if (!app.online) return;
    try {
      final t = await app.api.tasks();
      if (mounted) setState(() => items = t);
    } catch (_) {}
  }

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(padding: const EdgeInsets.all(12), children: [
        if (!app.online) ListTile(title: Text(context.t('unavailable_offline'))),
        for (final t in items)
          Card(
            child: ListTile(
              leading: Icon(switch (t['status']) {
                'succeeded' => Icons.check_circle,
                'failed' => Icons.error,
                'running' => Icons.autorenew,
                'canceled' => Icons.block,
                _ => Icons.schedule,
              }),
              title: Text('${t['kind']} · ${t['status']}'),
              subtitle: Text('${t['created_at']}'.substring(0, 19).replaceAll('T', ' ')),
              onTap: () => Navigator.push(context,
                  MaterialPageRoute(builder: (_) => TaskScreen(taskId: t['id'] as String))),
            ),
          ),
      ]),
    );
  }
}
