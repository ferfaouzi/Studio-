import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../services/api_client.dart';
import '../state/app_state.dart';
import 'task_screen.dart';
import 'widgets.dart';

class ProjectsScreen extends StatefulWidget {
  const ProjectsScreen({super.key});
  @override
  State<ProjectsScreen> createState() => _ProjectsScreenState();
}

class _ProjectsScreenState extends State<ProjectsScreen> {
  List<dynamic> items = [];
  String? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final app = context.read<AppState>();
    if (!app.online) return;
    try {
      final p = await app.api.projects();
      if (mounted) {
        setState(() {
          items = p;
          error = null;
        });
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => error = e.message);
    }
  }

  Future<void> _create() async {
    final name = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(context.tRead('new_project')),
        content: TextField(
            key: const Key('project-name'),
            controller: name,
            decoration: InputDecoration(labelText: context.tRead('project_name'))),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(context.tRead('cancel'))),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(context.tRead('create'))),
        ],
      ),
    );
    if (ok == true && name.text.trim().isNotEmpty && mounted) {
      await context.read<AppState>().api.createProject(name.text.trim());
      await _load();
    }
  }

  Future<void> _run(Map project, Map<String, dynamic> source) async {
    final api = context.read<AppState>().api;
    try {
      final task = await api.startExecution(project['id'] as String, source);
      if (!mounted) return;
      await Navigator.push(context,
          MaterialPageRoute(builder: (_) => TaskScreen(taskId: task['id'] as String)));
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.message)));
      }
    }
  }

  Future<void> _ai(Map project) async {
    final ctl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(context.tRead('build_ai')),
        content: TextField(
            controller: ctl,
            minLines: 3,
            maxLines: 8,
            decoration: InputDecoration(labelText: context.tRead('instruction'))),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: Text(context.tRead('cancel'))),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(context.tRead('create'))),
        ],
      ),
    );
    if (ok == true && ctl.text.trim().isNotEmpty) {
      await _run(project, {'type': 'ai', 'instruction': ctl.text.trim()});
    }
  }

  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    return Scaffold(
      floatingActionButton: app.online
          ? FloatingActionButton.extended(
              key: const Key('new-project'),
              onPressed: _create,
              icon: const Icon(Icons.add),
              label: Text(context.t('new_project')))
          : null,
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(padding: const EdgeInsets.all(12), children: [
          if (!app.online) ListTile(title: Text(context.t('unavailable_offline'))),
          if (error != null) ListTile(title: Text(error!)),
          if (app.online && items.isEmpty) ListTile(title: Text(context.t('no_projects'))),
          for (final p in items)
            Card(
              child: ExpansionTile(
                leading: const Icon(Icons.folder),
                title: Text(p['name'] as String),
                subtitle: Text(p['kind'] as String),
                children: [
                  ListTile(
                    leading: const Icon(Icons.play_arrow),
                    title: Text(context.t('build_demo')),
                    onTap: () => _run(p as Map,
                        {'type': 'template', 'template': 'python_cli', 'name': 'calc'}),
                  ),
                  ListTile(
                    leading: const Icon(Icons.auto_awesome),
                    title: Text(context.t('build_ai')),
                    onTap: () => _ai(p as Map),
                  ),
                ],
              ),
            ),
        ]),
      ),
    );
  }
}
