import 'dart:async';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../state/app_state.dart';
import 'widgets.dart';

/// Real-time execution dashboard: every line and status comes from the server's task stream.
class TaskScreen extends StatefulWidget {
  const TaskScreen({super.key, required this.taskId});
  final String taskId;
  @override
  State<TaskScreen> createState() => _TaskScreenState();
}

class _TaskScreenState extends State<TaskScreen> {
  final logs = <Map<String, dynamic>>[];
  List<dynamic> steps = [];
  String status = 'queued';
  String? error;
  List<dynamic> artifacts = [];
  StreamSubscription? sub;

  @override
  void initState() {
    super.initState();
    _listen();
  }

  void _listen() {
    final api = context.read<AppState>().api;
    sub = api.taskStream(widget.taskId).listen((ev) {
      setState(() {
        if (ev.event == 'log') logs.add(ev.data);
        if (ev.event == 'status') {
          status = ev.data['status'] as String;
          steps = ev.data['steps'] as List;
          error = ev.data['error'] as String?;
        }
      });
      if (ev.event == 'end') _loadArtifacts();
    }, onError: (Object e) => setState(() => error = '$e'));
  }

  Future<void> _loadArtifacts() async {
    final api = context.read<AppState>().api;
    final t = await api.task(widget.taskId);
    final a = await api.artifacts(t['project_id'] as String);
    if (mounted) {
      setState(() => artifacts = a.where((x) => x['task_id'] == widget.taskId).toList());
    }
  }

  @override
  void dispose() {
    sub?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final api = context.read<AppState>().api;
    final active = status == 'queued' || status == 'running';
    return Scaffold(
      appBar: AppBar(title: Text('${context.t('task_status')} : $status')),
      body: Column(children: [
        for (final s in steps) StepTile(step: Map<String, dynamic>.from(s as Map)),
        if (error != null)
          Padding(
            padding: const EdgeInsets.all(8),
            child: Text(error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ),
        for (final a in artifacts)
          ListTile(
            leading: Icon(a['verified'] == true ? Icons.verified : Icons.warning),
            title: Text('${context.t('artifact')} · ${a['artifact_type']}'),
            trailing: IconButton(
              icon: const Icon(Icons.link),
              tooltip: context.t('download'),
              onPressed: () => Clipboard.setData(ClipboardData(text: api.fileUrl(a['file_id']))),
            ),
          ),
        const Divider(),
        Expanded(
          child: Container(
            color: Colors.black,
            width: double.infinity,
            child: ListView.builder(
              padding: const EdgeInsets.all(8),
              itemCount: logs.length,
              itemBuilder: (_, i) {
                final l = logs[i];
                return Text(
                  '${l['message']}',
                  textDirection: TextDirection.ltr,
                  style: TextStyle(
                    fontFamily: 'monospace',
                    fontSize: 12,
                    color: switch (l['stream']) {
                      'stderr' => Colors.orangeAccent,
                      'command' => Colors.lightGreenAccent,
                      _ => Colors.white70,
                    },
                  ),
                );
              },
            ),
          ),
        ),
        SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(8),
            child: active
                ? FilledButton.icon(
                    onPressed: () => api.cancelTask(widget.taskId),
                    icon: const Icon(Icons.stop),
                    label: Text(context.t('stop_task')))
                : (status == 'failed' || status == 'canceled')
                    ? OutlinedButton.icon(
                        onPressed: () async {
                          final t = await api.retryTask(widget.taskId);
                          if (context.mounted) {
                            Navigator.pushReplacement(context, MaterialPageRoute(
                                builder: (_) => TaskScreen(taskId: t['id'] as String)));
                          }
                        },
                        icon: const Icon(Icons.refresh),
                        label: Text(context.t('retry')))
                    : const SizedBox.shrink(),
          ),
        ),
      ]),
    );
  }
}
