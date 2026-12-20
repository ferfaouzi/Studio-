import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../core/strings.dart';
import '../services/connection.dart';
import '../state/app_state.dart';

extension Tr on BuildContext {
  String t(String key) => tr(watch<AppState>().lang, key);
  String tRead(String key) => tr(read<AppState>().lang, key);
}

String statusText(BuildContext context, ConnStatus s) => context.t('conn_${s.name}');

/// The Online/Offline button: shows the real state and opens the connection panel.
class OnlineBadge extends StatelessWidget {
  const OnlineBadge({super.key});
  @override
  Widget build(BuildContext context) {
    final app = context.watch<AppState>();
    final (icon, color) = switch (app.status) {
      ConnStatus.online => (Icons.cloud_done, Colors.greenAccent),
      ConnStatus.checking => (Icons.cloud_sync, Colors.amber),
      ConnStatus.forcedOffline => (Icons.cloud_off, Colors.grey),
      _ => (Icons.cloud_off, Colors.orangeAccent),
    };
    return Padding(
      padding: const EdgeInsetsDirectional.only(end: 12),
      child: ActionChip(
        key: const Key('online-badge'),
        avatar: Icon(icon, size: 16, color: color),
        label: Text(context.t(app.online ? 'online' : 'offline')),
        visualDensity: VisualDensity.compact,
        onPressed: () => showModalBottomSheet<void>(
          context: context,
          isScrollControlled: true,
          builder: (_) => const SafeArea(child: ConnectionPanel()),
        ),
      ),
    );
  }
}

/// Real connection state, server address, "test now", and the offline switch.
class ConnectionPanel extends StatefulWidget {
  const ConnectionPanel({super.key});
  @override
  State<ConnectionPanel> createState() => _ConnectionPanelState();
}

class _ConnectionPanelState extends State<ConnectionPanel> {
  late final AppState app = context.read<AppState>();
  late final server = TextEditingController(text: app.api.baseUrl);
  bool invalid = false;

  @override
  void dispose() {
    server.dispose();
    super.dispose();
  }

  Future<void> _test() async {
    final ok = await app.setServer(server.text);
    if (!mounted) return;
    setState(() => invalid = !ok);
    if (ok) server.text = app.api.baseUrl;
  }

  @override
  Widget build(BuildContext context) {
    final a = context.watch<AppState>();
    final t = a.lastCheck;
    return Padding(
      padding: EdgeInsets.fromLTRB(16, 16, 16, 16 + MediaQuery.viewInsetsOf(context).bottom),
      child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start,
          children: [
        Text(context.t('connection'), style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 8),
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: Icon(a.online ? Icons.check_circle : Icons.error_outline,
              color: a.online ? Colors.green : Colors.orange),
          title: Text(statusText(context, a.status), key: const Key('conn-status')),
          subtitle: Text([
            if (a.statusDetail != null) a.statusDetail!,
            if (t != null)
              '${context.t('last_check')} : ${t.hour.toString().padLeft(2, '0')}:'
                  '${t.minute.toString().padLeft(2, '0')}:${t.second.toString().padLeft(2, '0')}',
            if (a.online && a.latencyMs != null) '${context.t('latency')} : ${a.latencyMs} ms',
            if (a.online && a.serverVersion != null) 'API ${a.serverVersion}',
            if (!a.online && !a.forcedOffline && a.status != ConnStatus.notConfigured)
              context.t('retry_in'),
          ].join('\n')),
        ),
        if (a.pendingDrafts > 0)
          Text('${context.t('pending_drafts')} : ${a.pendingDrafts}',
              key: const Key('pending-drafts')),
        TextField(
          key: const Key('conn-server'),
          controller: server,
          keyboardType: TextInputType.url,
          autocorrect: false,
          decoration: InputDecoration(
            labelText: context.t('server_url'),
            hintText: context.t('server_hint'),
            errorText: invalid ? context.t('invalid_url') : null,
          ),
          onSubmitted: (_) => _test(),
        ),
        const SizedBox(height: 8),
        SwitchListTile(
          key: const Key('conn-offline'),
          contentPadding: EdgeInsets.zero,
          title: Text(context.t('work_offline')),
          value: a.forcedOffline,
          onChanged: a.setForcedOffline,
        ),
        Align(
          alignment: AlignmentDirectional.centerEnd,
          child: FilledButton.icon(
            key: const Key('conn-test'),
            onPressed: a.status == ConnStatus.checking ? null : _test,
            icon: const Icon(Icons.network_check),
            label: Text(context.t('test_now')),
          ),
        ),
      ]),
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
