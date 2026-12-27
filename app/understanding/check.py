"""Did they really say this place? AI now and then names one that isn't in the message."""

from difflib import SequenceMatcher

from app.stops.bus_names import alike, sound, words
from app.stops.landmarks import telling
from app.stops.text import normalise
from app.understanding.schema import Query, Visit

PLACES = ("origin", "destination", "via")
ALIKE = 0.8  # "Antheri" is Andheri


def not_said(query: Query, text: str) -> list[str]:
    """Which of its places are not in the message, or in the question before it."""
    wrong = [end for end in PLACES if (place := getattr(query, end)) is not None
             and not said(place, text)]  # fmt: skip
    return wrong + (["stops"] if len(only_said(query, text)) < len(query.stops) else [])


def only_said(query: Query, text: str) -> list[Visit]:
    return [visit for visit in query.stops if said(visit.place, text)]


def said(place: str, text: str) -> bool:
    whole = normalise(place)
    if not whole:
        return False
    if len(whole) > 2 and whole in normalise(text):
        return True
    heard = {*text.lower().split(), *words(text)}
    wanted = telling(place) or words(place)
    found = sum(any(_same(word, other) for other in heard) for word in wanted)
    return found * 2 >= len(wanted)


def _same(word: str, heard: str) -> bool:
    """The same word, though endings and scripts may differ: कुर्ला, कुर्ल्याहून and Kurla."""
    a, b = normalise(word), normalise(heard)
    if a == b:
        return True
    if min(len(a), len(b)) > 2 and a.isascii() == b.isascii():
        if b.startswith(a[: max(3, len(a) - 1)]):
            return True
        return SequenceMatcher(None, a, b).ratio() >= ALIKE
    if alike(word, heard):
        return True
    # Hindi and Marathi add endings to a name: कुर्ल्याहून
    return not heard.isascii() and len(sound(word)) > 2 and sound(heard).startswith(sound(word))
