import 'dart:convert';

import 'package:ai_studio/core/sse.dart';
import 'package:ai_studio/core/strings.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('every string exists in French, English and Arabic', () {
    final keys = allStrings['fr']!.keys.toSet();
    for (final lang in ['en', 'ar']) {
      expect(allStrings[lang]!.keys.toSet(), keys, reason: lang);
    }
  });

  test('Tunisian overrides some words and falls back to Arabic', () {
    final ar = allStrings['ar']!.keys.toSet();
    expect(ar.containsAll(allStrings['aeb']!.keys), isTrue);
    expect(tr('aeb', 'send'), 'ابعث');
    expect(tr('aeb', 'logs'), tr('ar', 'logs'));
    expect(isRtl('aeb'), isTrue);
    expect(localeFor('aeb').countryCode, 'TN');
  });

  test('Arabic is right-to-left, others left-to-right', () {
    expect(isRtl('ar'), isTrue);
    expect(isRtl('fr'), isFalse);
    expect(tr('ar', 'send'), 'إرسال');
    expect(tr('xx', 'send'), 'Envoyer'); // unknown language falls back to French
  });

  test('SSE parser handles split chunks, unicode and multiple events', () async {
    final raw = 'event: delta\ndata: {"text": "مرح"}\n\nevent: delta\ndata: {"text": "با"}\n\n'
        'event: done\ndata: {"output_tokens": 2}\n\n';
    final bytes = utf8.encode(raw);
    final chunks = [bytes.sublist(0, 7), bytes.sublist(7, 30), bytes.sublist(30)];
    final events = await parseSse(Stream.fromIterable(chunks)).toList();
    expect(events.map((e) => e.event), ['delta', 'delta', 'done']);
    expect(events.take(2).map((e) => e.data['text']).join(), 'مرحبا');
  });
}
