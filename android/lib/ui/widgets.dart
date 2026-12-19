import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../core/strings.dart';
import '../state/app_state.dart';

extension Tr on BuildContext {
  String t(String key) => tr(watch<AppState>().lang, key);
  String tRead(String key) => tr(read<AppState>().lang, key);
}

class OnlineBadge extends StatelessWidget {
  const OnlineBadge({super.key});
  @override
  Widget build(BuildContext context) {
    final online = context.watch<AppState>().online;
    return Padding(
      padding: const EdgeInsetsDirectional.only(end: 12),
      child: Chip(
        key: const Key('online-badge'),
        avatar: Icon(online ? Icons.cloud_done : Icons.cloud_off,
            size: 16, color: online ? Colors.greenAccent : Colors.orangeAccent),
        label: Text(context.t(online ? 'online' : 'offline')),
        visualDensity: VisualDensity.compact,
      ),
    );
  }
}

class StepTile extends StatelessWidget {
  const StepTile({super.key, required this.step});
  final Map<String, dynamic> step;

  @override
  Widget build(BuildContext context) {
    final status = step['status'] as String;
    final (icon, color) = switch (status) {
      'succeeded' => (Icons.check_circle, Colors.green),
      'failed' => (Icons.cancel, Colors.red),
      'running' => (Icons.autorenew, Colors.amber),
      'unavailable' => (Icons.remove_circle_outline, Colors.grey),
      _ => (Icons.circle_outlined, Colors.grey),
    };
    final summary = step['summary'];
    return ListTile(
      dense: true,
      leading: Icon(icon, color: color),
      title: Text(context.t('step_${step['name']}')),
      subtitle: summary is Map && summary.isNotEmpty
          ? Text('✓ ${summary['passed']}  ✗ ${summary['failed']}')
          : (step['error'] != null ? Text('${step['error']}') : null),
      trailing: Text(status),
    );
  }
}
