"""Lightweight language detection for the assistant: ar, aeb (Tunisian Arabic), fr, en.

Tunisian is often written in Arabic script and also in Latin script with digits
("Arabizi": 3 = ع, 7 = ح, 9 = ق). Detection uses marker words; it only steers the
reply language and is never used for anything security-related.
"""

import re

_WORD = re.compile(r"[\w']+", re.UNICODE)
_ARABIC = re.compile(r"[\u0600-\u06FF]")

TUNISIAN_AR = {
    "برشا",
    "برشة",
    "شنوة",
    "شنوا",
    "شنية",
    "باهي",
    "توا",
    "تو",
    "نحب",
    "فما",
    "موش",
    "مش",
    "يعيشك",
    "عسلامة",
    "كيفاش",
    "علاش",
    "ياسر",
    "بربي",
    "وقتاش",
    "قداش",
    "نجم",
    "تنجم",
    "شبيك",
    "بالحق",
    "زادة",
    "هكا",
    "هاذي",
    "هاذا",
    "ماو",
    "يزي",
    "خاطر",
    "نعرفش",
}
TUNISIAN_LATIN = {
    "chnowa",
    "chnoua",
    "chnouwa",
    "chniya",
    "3aslema",
    "aslema",
    "brabi",
    "barcha",
    "barsha",
    "yesser",
    "yasser",
    "fama",
    "famma",
    "mouch",
    "moch",
    "behi",
    "bahi",
    "nheb",
    "n7eb",
    "taw",
    "tawa",
    "chbik",
    "ya3tik",
    "sahbi",
    "kifech",
    "kifeh",
    "3lech",
    "winek",
    "na3ref",
    "najjem",
    "nejem",
    "tnajjem",
    "9adech",
    "9adeh",
    "wa9tech",
    "zeda",
    "haka",
    "yezzi",
    "5ater",
    "khater",
    "ma3neha",
    "inti",
    "enti",
    "ena",
    "a3tini",
    "3andi",
    "mte3",
}
FRENCH = {
    "le",
    "la",
    "les",
    "est",
    "je",
    "vous",
    "pour",
    "avec",
    "une",
    "des",
    "que",
    "pas",
    "et",
    "dans",
    "sur",
    "mon",
    "ma",
    "bonjour",
    "merci",
    "comment",
    "quoi",
    "pourquoi",
    "fais",
    "peux",
    "tu",
    "il",
    "elle",
    "c'est",
    "qu'est",
    "ce",
    "du",
    "au",
}
ENGLISH = {
    "the",
    "is",
    "and",
    "you",
    "to",
    "of",
    "what",
    "how",
    "why",
    "can",
    "please",
    "hello",
    "thanks",
    "this",
    "that",
    "with",
    "for",
    "are",
    "my",
    "me",
    "do",
    "does",
    "it",
}

NAMES = {
    "ar": "Modern Standard Arabic",
    "aeb": "Tunisian Arabic (Derja), in the same script the user writes in",
    "fr": "French",
    "en": "English",
}


def detect(text: str) -> str | None:
    words = [w.lower() for w in _WORD.findall(text)]
    if not words:
        return None
    arabic_chars = len(_ARABIC.findall(text))
    letters = sum(c.isalpha() for c in text) or 1
    if arabic_chars / letters > 0.5:
        return "aeb" if any(w in TUNISIAN_AR for w in words) else "ar"
    tn = sum(w in TUNISIAN_LATIN for w in words)
    # Arabizi digits inside words (3, 5, 7, 9) are a strong Tunisian signal.
    arabizi = sum(bool(re.fullmatch(r"[a-z]*[3579][a-z]+|[a-z]+[3579][a-z]*", w)) for w in words)
    if tn >= 1 and tn + arabizi >= 2 or tn >= 2:
        return "aeb"
    fr = sum(w in FRENCH for w in words)
    en = sum(w in ENGLISH for w in words)
    if fr == en == 0:
        return "aeb" if tn else None
    return "fr" if fr >= en else "en"
