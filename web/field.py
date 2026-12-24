"""The field drawing on each play: where the ball was snapped, how far it was
thrown and where it ended up. The offense always moves left to right.

It is drawn only from the numbers in the play-by-play, so it shows the ball and
not the players' routes. Left, middle and right come from the play text."""
from __future__ import annotations

import re

WIDTH, HEIGHT, MARGIN = 400, 132, 8  # drawing units; MARGIN is yards around the play
MIN_YARDS = 40
SIDE = re.compile(r"\b(left|middle|right)\b")
LANE = {"left": 34, "middle": 66, "right": 98}


def drawing(play: dict) -> dict | None:
    if play.get("yardline_100") is None or play["result"]["yards"] is None:
        return None
    start = 100 - play["yardline_100"]  # yards from the offense's own goal line
    gained, outcome = play["result"]["yards"], play.get("outcome") or ""
    text = play["description"].rsplit("REVERSED.", 1)[-1]
    air = play["execution"]["air_yards"]
    intercepted = "INTERCEPTED" in text
    caught = air is not None and not intercepted and "pass incomplete" not in text
    end = min(start + gained, 100)
    target = None if air is None else max(-9, min(start + air, 109))
    # A touchdown catch in the end zone ends where it was caught.
    if caught and target > end and end == 100:
        end = target
    first = start + play["distance"] if play["down"] else None
    if first is not None and first >= 100:
        first = None  # goal to go

    points = [p for p in (start, first, end, target) if p is not None]
    low, high = min(points) - MARGIN, max(points) + MARGIN
    if high - low < MIN_YARDS:
        extra = (MIN_YARDS - (high - low)) / 2
        low, high = low - extra, high + extra
    # Slide, then clip, so the window stays on the field and its end zones.
    if high > 110:
        low, high = low - (high - 110), 110
    if low < -10:
        low, high = -10, min(110, high + (-10 - low))

    def x(yard):
        return round((yard - low) / (high - low) * WIDTH, 1)

    side = SIDE.search(text)
    y0, y1 = LANE["middle"], LANE[side[1]] if side else LANE["middle"]
    d = {
        "width": WIDTH, "height": HEIGHT, "y0": y0, "y1": y1,
        "start": x(start), "first": None if first is None else x(first),
        "lines": [{"x": x(y), "label": min(y, 100 - y)} for y in range(0, 101, 5) if low < y < high],
        "own_goal": x(0) if low < 0 else None, "goal": x(100) if high > 100 else None,
        "throw": None, "run": None, "lost": bool(re.search("intercept|fumble", outcome)) or intercepted,
        "incomplete": air is not None and not caught and not intercepted,
    }
    if target is not None:
        tx, bend = x(target), 26 if y1 >= y0 else -26
        d["throw"] = f"M{d['start']} {y0}Q{round((d['start'] + tx) / 2, 1)} {(y0 + y1) / 2 - abs(bend)} {tx} {y1}"
        d["end"] = (tx, y1)
        if caught and end != target:
            d["run"], d["end"] = f"M{tx} {y1}H{x(end)}", (x(end), y1)
    else:
        d["run"], d["end"] = f"M{d['start']} {y0}L{x(end)} {y1}", (x(end), y1)
    d["caption"] = _caption(play, caught, intercepted, air, gained)
    return d


def _yards(n) -> str:
    n = int(n)
    return f"{n} yard" + ("" if abs(n) == 1 else "s")


def spot(play: dict) -> str:
    yard = int(play["yardline_100"])
    if yard == 50:
        return "midfield"
    return f"the {play['opponent']} {yard}" if yard < 50 else f"the {play['team']} {100 - yard}"


def _caption(play, caught, intercepted, air, gained) -> str:
    if caught:
        after = int(gained - air)
        if air < 0:
            what = f"caught {_yards(-air)} behind the line, {_yards(after)} after the catch"
        else:
            what = f"{_yards(air)} in the air, {_yards(after)} after the catch"
    elif air is not None:
        kind = "intercepted" if intercepted else "incomplete"
        what = f"{kind}, thrown {_yards(abs(air))} {'behind the line' if air < 0 else 'downfield'}"
    elif gained:
        what = f"{'gain' if gained > 0 else 'loss'} of {_yards(abs(gained))}"
    else:
        what = "no gain"
    return f"From {spot(play)}: {what}"
