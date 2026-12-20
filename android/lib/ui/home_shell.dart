import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../state/app_state.dart';
import 'assistant_screen.dart';
import 'home_screen.dart';
import 'local_ai_screen.dart';
import 'projects_screen.dart';
import 'settings_screen.dart';
import 'tasks_screen.dart';
import 'widgets.dart';

/// The 14 sections of the specification. Only implemented ones open a screen; the others
/// say which phase brings them instead of pretending to work.
const studios = <(String, IconData, int?)>[
  ('home', Icons.home, null),
  ('assistant', Icons.chat_bubble_outline, null),
  ('local_ai', Icons.memory, null),
  ('App Builder', Icons.build_circle_outlined, 7),
  ('Coding Studio', Icons.code, 7),
  ('Image Studio', Icons.image_outlined, 8),
  ('Video Studio', Icons.movie_outlined, 8),
  ('Music Studio', Icons.music_note_outlined, 8),
  ('Document Studio', Icons.description_outlined, 8),
  ('Engineering Studio', Icons.engineering_outlined, 9),
  ('Research Studio', Icons.travel_explore, 9),
  ('AI Agents', Icons.smart_toy_outlined, 9),
  ('projects', Icons.folder_outlined, null),
  ('File Library', Icons.photo_library_outlined, 6),
  ('settings', Icons.settings_outlined, null),
];

class HomeShell extends StatefulWidget {
  const HomeShell({super.key});
  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int index = 0;
  static const tabs = ['home', 'assistant', 'projects', 'tasks', 'settings'];

  void go(String tab) => setState(() => index = tabs.indexOf(tab));

  @override
  Widget build(BuildContext context) {
    final pages = [
      HomeScreen(onNavigate: go),
      const AssistantScreen(),
      const ProjectsScreen(),
      const TasksScreen(),
      const SettingsScreen(),
    ];
    return Scaffold(
      appBar: AppBar(
        title: Text(context.t(tabs[index] == 'home' ? 'app' : tabs[index])),
        actions: const [OnlineBadge()],
      ),
      drawer: Drawer(
        child: ListView(
          children: [
            DrawerHeader(
              child: Align(
                alignment: AlignmentDirectional.bottomStart,
                child: Text(
                  'ALL-IN-ONE AI STUDIO 2027',
                  style: Theme.of(context).textTheme.titleMedium,
                ),
              ),
            ),
            for (final (name, icon, phase) in studios)
              ListTile(
                leading: Icon(icon),
                title: Text(context.t(name)),
                enabled: phase == null,
                trailing: phase == null
                    ? null
                    : Text(
                        '${context.t('coming_soon')} · phase $phase',
                        style: Theme.of(context).textTheme.labelSmall,
                      ),
                onTap: phase == null
                    ? () {
                        Navigator.pop(context);
                        if (name == 'local_ai') {
                          Navigator.push(
                            context,
                            MaterialPageRoute<void>(
                              builder: (_) => const LocalAiScreen(),
                            ),
                          );
                          return;
                        }
                        go(tabs.contains(name) ? name : 'home');
                      }
                    : null,
              ),
          ],
        ),
      ),
      body: context.watch<AppState>().phase == Phase.starting
          ? const Center(child: CircularProgressIndicator())
          : IndexedStack(index: index, children: pages),
      bottomNavigationBar: NavigationBar(
        selectedIndex: index,
        onDestinationSelected: (i) => setState(() => index = i),
        destinations: [
          NavigationDestination(
            icon: const Icon(Icons.home_outlined),
            label: context.t('home'),
          ),
          NavigationDestination(
            icon: const Icon(Icons.chat_bubble_outline),
            label: context.t('assistant'),
          ),
          NavigationDestination(
            icon: const Icon(Icons.folder_outlined),
            label: context.t('projects'),
          ),
          NavigationDestination(
            icon: const Icon(Icons.bolt_outlined),
            label: context.t('tasks'),
          ),
          NavigationDestination(
            icon: const Icon(Icons.settings_outlined),
            label: context.t('settings'),
          ),
        ],
      ),
    );
  }
}
