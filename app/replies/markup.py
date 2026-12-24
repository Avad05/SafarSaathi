"""Bold and italics that no user's words can fake or break. Each channel turns them into its own."""

import re
from html import escape

_BOLD, _ITALIC, _END = "\x01", "\x02", "\x03"
_LINK, _TO = "\x04", "\x05"
_MARKED = {
    tag: re.compile(f"{mark}([^{_BOLD}{_ITALIC}{_END}]*){_END}")
    for tag, mark in (("b", _BOLD), ("i", _ITALIC))
}
_LINKED = re.compile(f"{_LINK}([^{_LINK}{_TO}{_END}]*){_TO}([^{_LINK}{_TO}{_END}]*){_END}")
_LEFT_OVER = re.compile(f"[{_BOLD}{_ITALIC}{_END}{_LINK}{_TO}]")


def bold(text: str) -> str:
    return f"{_BOLD}{text}{_END}"


def italic(text: str) -> str:
    return f"{_ITALIC}{text}{_END}"


def link(text: str, url: str) -> str:
    """The address must be one we made, with no quotes in it."""
    return f"{_LINK}{text}{_TO}{url}{_END}"


def to_html(text: str) -> str:
    """For Telegram, which refuses the whole message if a tag is not closed."""
    text = escape(text, quote=False)
    text = _LINKED.sub(r'<a href="\2">\1</a>', text)
    for tag, marked in _MARKED.items():
        text = marked.sub(rf"<{tag}>\1</{tag}>", text)
    return plain(text)


def plain(text: str) -> str:
    return _LEFT_OVER.sub("", _LINKED.sub(r"\1", text))
