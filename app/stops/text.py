"""Compare names whatever their spacing, capitals, accents or vowel lengths."""

import unicodedata

# People mix these up, and no two stations differ by them: कांजूर and कांजुर, Kanjoor and Kanjur
SAME = {"ँ": "ं", "़": "", "ी": "ि", "ू": "ु", "ई": "इ", "ऊ": "उ", "oo": "u", "ee": "i"}


def normalise(name: str) -> str:
    """Letters, vowel signs and digits only, so "Kanjur Marg" and "kanjurmarg" are the same."""
    text = unicodedata.normalize("NFKD", name.lower())
    for letters, same in SAME.items():
        text = text.replace(letters, same)
    return "".join(c for c in text if unicodedata.category(c)[0] in "LNM" and c != "\u0301")
