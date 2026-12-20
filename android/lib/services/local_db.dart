import 'package:path/path.dart' as p;
import 'package:sqflite/sqflite.dart';

/// Offline store: settings, cached conversations/messages, drafts and the sync queue.
class LocalDb {
  LocalDb(this.db);
  final Database db;

  static const _schema = [
    'CREATE TABLE kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)',
    'CREATE TABLE conversations (id TEXT PRIMARY KEY, title TEXT NOT NULL, updated_at TEXT NOT NULL)',
    'CREATE TABLE messages (id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, seq INTEGER NOT NULL, '
        'role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL)',
    'CREATE INDEX ix_messages_conv ON messages (conversation_id, seq)',
    'CREATE TABLE drafts (id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT, '
        'text TEXT NOT NULL, created_at TEXT NOT NULL)',
  ];

  static Future<LocalDb> open({String? path, DatabaseFactory? factory}) async {
    final f = factory ?? databaseFactory;
    final dbPath = path ?? p.join(await f.getDatabasesPath(), 'ai_studio.db');
    final db = await f.openDatabase(dbPath,
        options: OpenDatabaseOptions(
          version: 1,
          onCreate: (db, _) async {
            for (final s in _schema) {
              await db.execute(s);
            }
          },
        ));
    return LocalDb(db);
  }

  Future<String?> get(String k) async {
    final r = await db.query('kv', where: 'k = ?', whereArgs: [k]);
    return r.isEmpty ? null : r.first['v'] as String;
  }

  Future<void> set(String k, String v) =>
      db.insert('kv', {'k': k, 'v': v}, conflictAlgorithm: ConflictAlgorithm.replace);

  Future<void> upsertConversation(String id, String title, String updatedAt) =>
      db.insert('conversations', {'id': id, 'title': title, 'updated_at': updatedAt},
          conflictAlgorithm: ConflictAlgorithm.replace);

  Future<List<Map<String, Object?>>> conversations() =>
      db.query('conversations', orderBy: 'updated_at DESC');

  Future<void> upsertMessage(Map<String, Object?> m) =>
      db.insert('messages', m, conflictAlgorithm: ConflictAlgorithm.replace);

  /// Replace the cached copy of a conversation (regenerate/edit can remove turns).
  Future<void> replaceMessages(String conversationId, List<Map<String, Object?>> rows) =>
      db.transaction((t) async {
        await t.delete('messages', where: 'conversation_id = ?', whereArgs: [conversationId]);
        for (final r in rows) {
          await t.insert('messages', r, conflictAlgorithm: ConflictAlgorithm.replace);
        }
      });

  Future<void> deleteConversation(String id) => db.transaction((t) async {
        await t.delete('messages', where: 'conversation_id = ?', whereArgs: [id]);
        await t.delete('conversations', where: 'id = ?', whereArgs: [id]);
      });

  Future<List<Map<String, Object?>>> messages(String conversationId) => db.query('messages',
      where: 'conversation_id = ?', whereArgs: [conversationId], orderBy: 'seq');

  Future<int> addDraft(String? conversationId, String text) => db.insert('drafts', {
        'conversation_id': conversationId,
        'text': text,
        'created_at': DateTime.now().toUtc().toIso8601String(),
      });

  Future<List<Map<String, Object?>>> drafts() => db.query('drafts', orderBy: 'id');

  Future<void> deleteDraft(int id) => db.delete('drafts', where: 'id = ?', whereArgs: [id]);
}
