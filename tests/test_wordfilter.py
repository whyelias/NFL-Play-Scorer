"""What the forum lets through, holds for an admin and refuses."""
import time

import pytest

from web import wordfilter as wf


@pytest.mark.parametrize("text", [
    "Kelce killed them on that route, what a damn play",
    "We're gonna kill the Bengals on Sunday",
    "The Chiefs will blow up that defense with the shotgun and a bomb to Worthy",
    "Fletcher Cox and Dick Butkus would sack anyone. Van Dyke missed the block.",
    "He shot through the gap for a 1,488 yard season. 3rd & 10, 555 yards, 28-3",
    "That was the worst fucking call I've seen all year",
    "He ran it 80 yards.Then they punted. Scunthorpe, raccoons, snickers, Nigeria",
    "See https://picklescores.org/2026/week/14 for the top 10",
    "Process 98.4, Result 97.1! Great call :) 4th&1 on 2026-12-20",
])
def test_football_talk_goes_straight_up(text):
    assert wf.check(text, trusted=False) == wf.Verdict()


@pytest.mark.parametrize("text, reason", [
    ("just kill yourself", wf.HARASSMENT),
    ("K Y S loser", wf.HARASSMENT),
    ("you f\u0430gg0t", wf.HATE),  # a Cyrillic letter and a zero
    ("f.a.g.g.o.t", wf.HATE),
    ("fag\u200bgot", wf.HATE),
    ("heil hitler", wf.HATE),
    ("selling child porn dm me", wf.MINORS),
])
def test_the_worst_is_refused(text, reason):
    assert reason in wf.check(text).refuse


@pytest.mark.parametrize("text, reason", [
    ("I'm going to kill you", wf.THREAT),
    ("someone should shoot up the stadium", wf.THREAT),
    ("that ref deserves to die", wf.THREAT),
    ("I want to kill myself", wf.SELF_HARM),
    ("don't kill yourself over a loss", wf.SELF_HARM),
    ("Kiké Hernández would play corner", wf.HATE),
    ("the coach was arrested over child porn", wf.MINORS),
    ("cheap oxycodone, message me", wf.ILLEGAL),
    ("Free NFL streams here", wf.STREAMS),
    ("his number is 555-867-5309", wf.PRIVATE),
    ("he lives at 12 Oak Tree Lane", wf.PRIVATE),
    ("use my promo code", wf.SPAM),
    ("a.com b.com c.com d.com", wf.SPAM),
])
def test_doubtful_posts_wait_for_a_person(text, reason):
    verdict = wf.check(text)
    assert reason in verdict.hold and not verdict.refuse


def test_links_from_new_members_wait():
    text = "highlights: https://www.example.com/video"
    assert wf.check(text).hold == () and wf.check(text, trusted=False).hold == (wf.SPAM,)
    assert wf.links("https://picklescores.org.evil.com/x") == 1


def test_usernames():
    assert all(wf.bad_username(n) for n in ("xXn1ggerXx", "Hitler_88", "big_fag"))
    assert not any(wf.bad_username(n) for n in ("Kit", "ChiefsFan15", "Dick_Butkus", "sack_master"))


@pytest.mark.parametrize("text", ["a " * 5000, "a.b" * 3300, "i will " * 1400, "n" * 10000, "buy the " * 1250,
                                  "1 oak " * 1600, "@" * 10000, "child " * 1600])
def test_long_posts_are_checked_quickly(text):
    start = time.perf_counter()
    wf.check(text)
    assert time.perf_counter() - start < 1
