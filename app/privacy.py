"""What we tell people about their data, and deleting it. Every channel uses this."""

import re

from app.sessions.reminders import reminders
from app.sessions.store import Session

# Recognised here, so that these work without sending anything to an AI, for people who are not
# testers, and when somebody has reached their limit. Any other wording goes through Gemini
WORDS = {
    ("privacy", None): ("/privacy", "privacy", "privacy policy"),
    ("privacy", "hi"): ("गोपनीयता", "प्राइवेसी"),
    ("delete", None): ("/delete",),
    ("delete", "en"): (
        "delete my data", "delete all my data", "delete data", "erase my data", "forget me",
    ),
    ("delete", "hi"): (
        "मेरा डेटा हटाएँ", "मेरा डेटा हटाएं", "मेरा डेटा हटाओ", "मेरा डेटा हटा दो",
        "मेरा डेटा डिलीट करो", "मेरा डेटा डिलीट करें", "mera data delete karo", "mera data hatao",
    ),
    ("delete", "mr"): (
        "माझा डेटा हटवा", "माझा डेटा काढून टाका", "माझा डेटा डिलीट करा", "maza data delete kara",
        "majha data delete kara",
    ),
}  # fmt: skip
_KNOWN = {words: wish for wish, ways in WORDS.items() for words in ways}


def wish(text: str) -> tuple[str, str | None] | None:
    """ "privacy" or "delete", and the language if the words show it."""
    text = " ".join(re.sub(r"[.!?।,]", " ", text.lower()).split())
    if text.startswith("/"):
        text = text.split()[0].split("@")[0]  # "/privacy@SomeBot"
    return _KNOWN.get(text)


def erase(session: Session) -> None:
    """Everything we hold about this chat, except how much it asked today: see limits.py."""
    if session.chat is not None:
        reminders.forget(session.chat)
    session.clear()
