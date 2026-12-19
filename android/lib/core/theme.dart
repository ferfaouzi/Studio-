import 'package:material_ui/material_ui.dart';

const emerald = Color(0xFF10B981);
const emeraldDeep = Color(0xFF064E3B);

ThemeData studioTheme({required bool dark}) {
  final scheme = ColorScheme.fromSeed(
    seedColor: emerald,
    brightness: dark ? Brightness.dark : Brightness.light,
  ).copyWith(
    primary: emerald,
    surface: dark ? const Color(0xFF0B1512) : const Color(0xFFF7FBF9),
  );
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: scheme.surface,
    appBarTheme: AppBarTheme(
      backgroundColor: dark ? emeraldDeep : emerald,
      foregroundColor: Colors.white,
      elevation: 0,
    ),
    cardTheme: CardThemeData(
      elevation: 0,
      color: dark ? const Color(0xFF12211C) : Colors.white,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
    ),
    inputDecorationTheme: InputDecorationTheme(
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(14)),
      filled: true,
    ),
  );
}
