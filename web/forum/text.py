"""What people typed, as safe HTML. Posts are plain text: only paragraphs, line
breaks and links are added, so nothing someone writes can become a tag."""
from __future__ import annotations

import re
import time
import unicodedata
from datetime import datetime, timezone

from markupsafe import Markup, escape

LINK = re.compile(r"https?://[^\s<>\"]+", re.IGNORECASE)
# These flip the direction of the text around them, which can disguise a link.
DIRECTION = dict.fromkeys([*range(0x202A, 0x202F), *range(0x2066, 0x206A)])


def clean(text: str, one_line: bool = False) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").translate(DIRECTION)
    text = "".join(c for c in text if c == "\n" or unicodedata.category(c) != "Cc")
    if one_line:
        return " ".join(text.split())
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _with_links(line: str) -> str:
    out, end = [], 0
    for match in LINK.finditer(line):
        url = match[0].rstrip(".,;:!?'")
        if url.endswith(")") and "(" not in url:
            url = url[:-1]
        out += [escape(line[end:match.start()]),
                Markup('<a href="{0}" rel="nofollow ugc noopener">{0}</a>').format(url)]
        end = match.start() + len(url)
    return Markup("").join([*out, escape(line[end:])])


def render(text: str) -> Markup:
    return Markup("\n").join(
        Markup("<p>{}</p>").format(Markup("<br>").join(_with_links(line) for line in part.split("\n")))
        for part in re.split(r"\n{2,}", text) if part)


def ago(at: int) -> str:
    """Relative, so it's right in every time zone."""
    seconds = max(0, int(time.time()) - at)
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if n := seconds // size:
            if name == "day" and n > 6:
                return f"{datetime.fromtimestamp(at, timezone.utc):%b %-d, %Y}"
            return f"{n} {name}{'' if n == 1 else 's'} ago"
    return "just now"
