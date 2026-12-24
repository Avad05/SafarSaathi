"""Match a spoken or typed bus stop name to the feed's English names.

The bus feed has no Hindi or Marathi names, so those are compared by sound: "जुहू बीच" and
"Juhu Beach" both become "jh bc".
"""

import re
from collections import defaultdict
from difflib import SequenceMatcher, get_close_matches

# Common words whose spelling and sound differ too much
WORDS = {
    "स्टेशन": "station", "स्थानक": "station", "बस": "bus", "डेपो": "depot", "आगार": "depot",
    "चौक": "chowk", "नाका": "naka", "नगर": "nagar", "मार्ग": "marg", "रोड": "road",
    "हॉस्पिटल": "hospital", "अस्पताल": "hospital", "रुग्णालय": "hospital", "मार्केट": "market",
    "कॉलेज": "college", "स्कूल": "school", "शाळा": "school", "पूर्व": "e", "पश्चिम": "w",
    "वेस्ट": "w", "ईस्ट": "e", "बीच": "beach", "चौपाटी": "chowpatty", "बीकेसी": "bkc", "सीएसएमटी": "csmt", "सीएसटी": "csmt",
    "गार्डन": "garden", "कॉलनी": "colony", "कॉलोनी": "colony", "लाइन्स": "lines", "गामदेवी": "gaondevi",
    "पायधुनी": "pydhonie", "वरळी": "worli", "वरली": "worli", "गेटवे": "gateway", "ऑफ": "of",
    "इंडिया": "india",
    "जुहू": "juhu", "पवई": "powai", "सायन": "sion", "शीव": "sion", "आयआयटी": "iit", "आईआईटी": "iit",
}  # fmt: skip
SAME = {"stn": "station", "west": "w", "east": "e", "rd": "road", "hosp": "hospital"}
IGNORED = {"station", "bus", "stop", "the", "of", "and", "near"}
LETTERS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "ch", "ज": "j", "झ": "jh",
    "ञ": "n", "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d",
    "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "र": "r", "ल": "l",
    "ळ": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h",
}  # fmt: skip
LETTERS = {letter: text + "a" for letter, text in LETTERS.items()}
VOWELS = {
    "अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ए": "e", "ऐ": "ai", "ओ": "o",
    "औ": "au", "ऑ": "o", "ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "े": "e", "ै": "ai",
    "ो": "o", "ौ": "au", "ॉ": "o", "ं": "n", "ँ": "n", "ृ": "ri", "ऋ": "ri", "ॅ": "a", "ॲ": "a",
    "ऍ": "a",
}  # fmt: skip
SOUNDS = [
    ("ph", "f"), ("sh", "s"), ("ch", "1"), ("th", "t"), ("dh", "d"), ("bh", "b"), ("kh", "k"),
    ("gh", "g"), ("jh", "j"), ("ck", "k"), ("c", "k"), ("q", "k"), ("z", "j"), ("w", "v"),
    ("m", "n"), ("1", "c"),
]  # fmt: skip
# On 343 real names and 1,525 invented ones, 0.6 found 160 and wrongly matched 129. This: 155 and 39
ALIKE = 0.75
MOST_NAMES = 25  # a word found in more names than this, such as "nagar", says too little


def words(name: str) -> list[str]:
    # "I.I.T.Main Gate" is iit, main, gate
    text = re.sub(r"\b(?:[a-z]\.){2,}", lambda m: m[0].replace(".", "") + " ", name.lower())
    found = re.findall(r"[a-z0-9]+|[\u0900-\u097f]+", text)
    return [WORDS.get(w, SAME.get(w, w)) for w in found]


def latin(word: str) -> str:
    """Rough English letters for a Hindi or Marathi word. English words stay as they are."""
    # Each consonant gets its "a", so that ज + ह is never read as झ
    text = "".join(LETTERS.get(c, VOWELS.get(c, c if c.isascii() else "")) for c in word)
    return re.sub(r"a([aeiou])", r"\1", text)


def sound(word: str) -> str:
    """The consonants, with similar ones made the same."""
    word = latin(word)
    for letters, same in SOUNDS:
        word = word.replace(letters, same)
    word = re.sub(r"[aeiouy]", "", word)
    return re.sub(r"(.)\1+", r"\1", word)


def alike(a: str, b: str) -> bool:
    """Same consonants, and nearly the same vowels: कुलाबा is Colaba, not Club."""
    return sound(a) == sound(b) and SequenceMatcher(None, _spoken(a), _spoken(b)).ratio() >= ALIKE


def _spoken(word: str) -> str:
    """Rough letters, with spellings that are said the same way made the same."""
    word = re.sub(r"(.)\1+", r"\1", latin(word).replace("oo", "u").replace("ee", "i"))
    return word.replace("c", "k").replace("w", "v").removesuffix("a")


class BusNames:
    def __init__(self, stops: list[tuple[str, str]]):
        self._stops = defaultdict(list)  # name -> stop IDs
        for stop, name in stops:
            self._stops[name].append(stop)
        self._words = {name: set(words(name)) for name in self._stops}
        self._sounds = {n: {sound(w) for w in ws} for n, ws in self._words.items()}
        self._joined, self._heard = {}, {}
        for name in self._stops:
            for part in (name, re.sub(r"\(.*?\)", "", name), *name.split(";")):
                joined = "".join(words(part))
                self._joined.setdefault(joined, []).append(name)
                self._heard.setdefault(sound(joined), []).append((name, joined))

    def find(self, name: str) -> list[str]:
        """The stop IDs, or nothing if no name is close or too many are."""
        asked = words(name)
        names = self._joined.get("".join(asked)) or self._containing(asked)
        heard = sound("".join(asked))
        if not names and len(heard) > 3:
            names = [n for n, said in self._heard.get(heard, []) if alike("".join(asked), said)]
        if not names and (close := get_close_matches("".join(asked), self._joined, 1, 0.85)):
            names = self._joined[close[0]]
        return [stop for n in dict.fromkeys(names or []) for stop in self._stops[n]]

    def _containing(self, asked: list[str]) -> list[str]:
        asked = [w for w in asked if w not in IGNORED]
        if not asked:
            return []
        wanted, by_word = set(asked), self._words
        found = [name for name, known in by_word.items() if wanted <= known]
        if not found:
            heard = {sound(w) for w in asked}
            if sum(map(len, heard)) < 3:
                return []
            found = [
                name
                for name, known in self._sounds.items()
                if heard <= known
                and all(any(alike(w, k) for k in self._words[name]) for w in asked)
            ]
        return found if len(found) <= MOST_NAMES else []


def side(name: str) -> str | None:
    """ "e" or "w" when a name says east or west."""
    sides = {"e", "w"} & set(words(name))
    return sides.pop() if len(sides) == 1 else None
