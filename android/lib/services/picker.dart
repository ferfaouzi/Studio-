import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart';

typedef PickedFile = ({String name, Uint8List bytes});
typedef FilePickFn = Future<List<PickedFile>> Function();

/// Opens the system picker. Only types the backend accepts are offered; the server still
/// checks the bytes.
Future<List<PickedFile>> pickWithSystemDialog() async {
  final files = await FilePicker.pickFiles(
    type: FileType.custom,
    allowedExtensions: const ['png', 'jpg', 'jpeg', 'gif', 'webp', 'pdf', 'txt', 'md', 'csv', 'json'],
  );
  return [for (final f in files) (name: f.name, bytes: await f.readAsBytes())];
}
