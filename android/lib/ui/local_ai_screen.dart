import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../local_ai/catalog.dart';
import '../local_ai/local_ai_state.dart';
import 'widgets.dart';

String _mb(int bytes) => '${(bytes / (1024 * 1024)).toStringAsFixed(0)} Mo';

/// Offline AI: device check, model manager and an on-device chat.
class LocalAiScreen extends StatefulWidget {
  const LocalAiScreen({super.key});
  @override
  State<LocalAiScreen> createState() => _LocalAiScreenState();
}

class _LocalAiScreenState extends State<LocalAiScreen>
    with WidgetsBindingObserver {
  final input = TextEditingController();
  late final LocalAiState _ai = context.read<LocalAiState>();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState s) {
    if (s == AppLifecycleState.paused) _ai.onBackground();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    input.dispose();
    super.dispose();
  }

  void _send() {
    final text = input.text;
    input.clear();
    _ai.send(text);
  }

  @override
  Widget build(BuildContext context) {
    final ai = context.watch<LocalAiState>();
    return DefaultTabController(
      length: 2,
      child: Scaffold(
        appBar: AppBar(
          title: Text(context.t('local_ai')),
          bottom: TabBar(
            tabs: [
              Tab(key: const Key('tab-chat'), text: context.t('assistant')),
              Tab(key: const Key('tab-models'), text: context.t('models')),
            ],
          ),
        ),
        body: TabBarView(children: [_chat(context, ai), _models(context, ai)]),
      ),
    );
  }

  Widget _chat(BuildContext context, LocalAiState ai) {
    final active = ai.activeModel;
    return Column(
      children: [
        if (active != null)
          ListTile(
            dense: true,
            leading: const Icon(Icons.memory),
            title: Text(active.name),
            subtitle: ai.lastTokensPerSecond == null
                ? null
                : Text(
                    '${ai.lastTokensPerSecond!.toStringAsFixed(1)} ${context.t('tokens_per_s')}',
                  ),
            trailing: IconButton(
              tooltip: context.t('clear'),
              icon: const Icon(Icons.delete_sweep_outlined),
              onPressed: ai.generating ? null : ai.clearChat,
            ),
          ),
        Expanded(
          child: active == null
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(24),
                    child: Text(
                      ai.loading
                          ? context.t('model_loading')
                          : context.t('no_model_loaded'),
                      key: const Key('local-empty'),
                      textAlign: TextAlign.center,
                    ),
                  ),
                )
              : ListView.builder(
                  padding: const EdgeInsets.all(12),
                  itemCount: ai.messages.length,
                  itemBuilder: (_, i) {
                    final m = ai.messages[i];
                    final mine = m.role == 'user';
                    return Align(
                      alignment: mine
                          ? AlignmentDirectional.centerEnd
                          : AlignmentDirectional.centerStart,
                      child: GestureDetector(
                        onLongPress: () =>
                            Clipboard.setData(ClipboardData(text: m.text)),
                        child: Container(
                          margin: const EdgeInsets.symmetric(vertical: 4),
                          padding: const EdgeInsets.all(12),
                          decoration: BoxDecoration(
                            color: mine
                                ? Theme.of(context).colorScheme.primaryContainer
                                : Theme.of(context)
                                      .colorScheme
                                      .surfaceContainerHighest,
                            borderRadius: BorderRadius.circular(14),
                          ),
                          child: SelectableText(
                            m.text.isEmpty ? '…' : m.text,
                            key: Key('local-msg-$i'),
                          ),
                        ),
                      ),
                    );
                  },
                ),
        ),
        SafeArea(
          top: false,
          child: Padding(
            padding: const EdgeInsets.all(8),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    key: const Key('local-input'),
                    controller: input,
                    enabled: active != null,
                    minLines: 1,
                    maxLines: 5,
                    decoration: InputDecoration(
                      hintText: context.t('local_hint'),
                    ),
                  ),
                ),
                ai.generating
                    ? IconButton(
                        key: const Key('local-stop'),
                        tooltip: context.t('stop'),
                        icon: const Icon(Icons.stop_circle_outlined),
                        onPressed: ai.stop,
                      )
                    : IconButton(
                        key: const Key('local-send'),
                        tooltip: context.t('send'),
                        icon: const Icon(Icons.send),
                        onPressed: active == null ? null : _send,
                      ),
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _models(BuildContext context, LocalAiState ai) {
    final hw = ai.hardware;
    final rec = ai.recommended;
    return ListView(
      padding: const EdgeInsets.all(12),
      children: [
        Card(
          child: ListTile(
            key: const Key('hw-card'),
            leading: const Icon(Icons.phone_android),
            title: Text(context.t('device')),
            subtitle: Text(
              hw == null
                  ? '…'
                  : '${context.t('ram')} : ${hw.availableRamMb} / ${hw.totalRamMb} Mo\n'
                        '${context.t('storage_free')} : ${hw.freeStorageMb ?? '?'} Mo · '
                        '${context.t('cores')} : ${hw.cpuCores}',
            ),
            trailing: IconButton(
              icon: const Icon(Icons.refresh),
              onPressed: ai.refreshHardware,
            ),
          ),
        ),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
          child: Text(
            context.t('download_once'),
            style: Theme.of(context).textTheme.bodySmall,
          ),
        ),
        if (ai.loadError != null)
          Card(
            color: Theme.of(context).colorScheme.errorContainer,
            child: ListTile(
              key: const Key('load-error'),
              title: Text(ai.loadError!),
            ),
          ),
        for (final m in ai.catalog) _modelTile(context, ai, m, m.id == rec?.id),
      ],
    );
  }

  Widget _modelTile(
    BuildContext context,
    LocalAiState ai,
    ModelEntry m,
    bool recommended,
  ) {
    final s = ai.stateOf(m.id);
    final fit = ai.hardware == null ? Fit.ok : fitFor(m, ai.hardware!);
    final active = ai.activeModelId == m.id;
    final buttons = <Widget>[];
    switch (s.status) {
      case ModelStatus.absent || ModelStatus.failed || ModelStatus.partial:
        buttons.add(
          FilledButton.tonal(
            key: Key('dl-${m.id}'),
            onPressed: fit == Fit.notEnoughRam ? null : () => ai.download(m),
            child: Text(
              context.t(
                s.status == ModelStatus.partial ? 'resume' : 'download',
              ),
            ),
          ),
        );
      case ModelStatus.downloading:
        buttons.add(
          OutlinedButton(
            key: Key('pause-${m.id}'),
            onPressed: () => ai.pause(m),
            child: Text(context.t('pause')),
          ),
        );
      case ModelStatus.verifying:
        break;
      case ModelStatus.ready:
        buttons.add(
          active
              ? OutlinedButton(
                  onPressed: ai.unload,
                  child: Text(context.t('unload')),
                )
              : FilledButton(
                  key: Key('load-${m.id}'),
                  onPressed: ai.loading ? null : () => ai.load(m),
                  child: Text(context.t('load')),
                ),
        );
    }
    if (s.status != ModelStatus.absent && s.status != ModelStatus.downloading) {
      buttons.add(
        IconButton(
          key: Key('del-${m.id}'),
          tooltip: context.t('delete'),
          icon: const Icon(Icons.delete_outline),
          onPressed: () => ai.delete(m),
        ),
      );
    }
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    m.name,
                    style: Theme.of(context).textTheme.titleSmall,
                  ),
                ),
                if (active) Chip(label: Text(context.t('loaded'))),
                if (recommended && !active)
                  Chip(label: Text(context.t('recommended'))),
              ],
            ),
            Text(
              '~${m.approxSizeMb} Mo · ${m.note}',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            if (fit != Fit.ok)
              Text(
                context.t(
                  fit == Fit.notEnoughRam ? 'too_big_ram' : 'too_big_storage',
                ),
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            if (s.status == ModelStatus.downloading ||
                s.status == ModelStatus.partial) ...[
              const SizedBox(height: 6),
              LinearProgressIndicator(value: s.total == 0 ? null : s.progress),
              Text(
                s.total == 0
                    ? _mb(s.received)
                    : '${_mb(s.received)} / ${_mb(s.total)}',
                style: Theme.of(context).textTheme.labelSmall,
              ),
            ],
            if (s.status == ModelStatus.verifying) Text(context.t('verifying')),
            if (s.error != null)
              Text(
                s.error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            Wrap(spacing: 8, children: buttons),
          ],
        ),
      ),
    );
  }
}
