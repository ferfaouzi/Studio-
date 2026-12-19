import 'dart:async';
import 'dart:convert';

class SseEvent {
  SseEvent(this.event, this.data);
  final String event;
  final Map<String, dynamic> data;
}

/// Parses a text/event-stream byte stream into events (event: + data: blocks).
Stream<SseEvent> parseSse(Stream<List<int>> bytes) async* {
  String event = 'message';
  final data = StringBuffer();
  await for (final line
      in bytes.transform(utf8.decoder).transform(const LineSplitter())) {
    if (line.isEmpty) {
      if (data.isNotEmpty) {
        final decoded = jsonDecode(data.toString());
        yield SseEvent(event,
            decoded is Map<String, dynamic> ? decoded : {'value': decoded});
      }
      event = 'message';
      data.clear();
    } else if (line.startsWith('event:')) {
      event = line.substring(6).trim();
    } else if (line.startsWith('data:')) {
      if (data.isNotEmpty) data.write('\n');
      data.write(line.substring(5).trimLeft());
    }
  }
}
