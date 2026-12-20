import 'dart:io';

import 'package:path_provider/path_provider.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import 'core/strings.dart';
import 'core/theme.dart';
import 'local_ai/local_ai_state.dart';
import 'services/api_client.dart';
import 'services/local_db.dart';
import 'services/secrets.dart';
import 'state/app_state.dart';
import 'state/chat_state.dart';
import 'ui/home_shell.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final db = await LocalDb.open();
  final support = await getApplicationSupportDirectory();
  final localAi = LocalAiState(modelsDir: Directory('${support.path}/models'));
  final app = AppState(
    db: db,
    secrets: KeystoreSecretStore(),
    api: ApiClient(baseUrl: AppState.defaultServer),
  );
  runApp(StudioApp(app: app, localAi: localAi));
  await Future.wait([app.init(), localAi.init()]);
}

class StudioApp extends StatelessWidget {
  const StudioApp({super.key, required this.app, this.localAi});
  final AppState app;
  final LocalAiState? localAi;

  @override
  Widget build(BuildContext context) {
    return MultiProvider(
      providers: [
        ChangeNotifierProvider.value(value: app),
        ChangeNotifierProvider(create: (_) => ChatState(app)),
        if (localAi != null)
          ChangeNotifierProvider.value(value: localAi!)
        else
          ChangeNotifierProvider(
            create: (_) => LocalAiState(
              modelsDir: Directory('${Directory.systemTemp.path}/models'),
            ),
          ),
      ],
      child: Consumer<AppState>(
        builder: (_, s, _) => MaterialApp(
          title: 'ALL-IN-ONE AI STUDIO',
          debugShowCheckedModeBanner: false,
          theme: studioTheme(dark: false),
          darkTheme: studioTheme(dark: true),
          themeMode: s.dark ? ThemeMode.dark : ThemeMode.light,
          locale: localeFor(s.lang),
          supportedLocales: supportedLocales,
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: const HomeShell(),
        ),
      ),
    );
  }
}
