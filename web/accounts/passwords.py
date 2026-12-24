"""Password rules, and hashing with Argon2id.

A hash can't be turned back into the password. Argon2id is also slow and needs a
lot of memory on purpose, which makes guessing from a stolen database expensive.
Every hash has its own random salt, so equal passwords get different hashes."""
from __future__ import annotations

import re
import threading
import unicodedata

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

SHORTEST, LONGEST = 10, 128
# OWASP's recommended settings: 19 MiB of memory, 2 passes.
_hasher = PasswordHasher(memory_cost=19456, time_cost=2, parallelism=1)
_slots = threading.BoundedSemaphore(2)  # at most 2 at once: the server has 1 GiB
# Compared when there's no such account, so both cases take equally long.
_nobody = _hasher.hash("no account has this password")

# Still too common once digits and symbols are taken off, as in "football2026!".
COMMON = set("""
password passwords passw pass passwort qwerty qwertyuiop qwertyuio qwertyui qwertz asdfghjkl asdfgh asdf zxcvbnm zxcvbn
qazwsx qazwsxedc abc abcd abcde abcdef abcdefg abcdefgh abcdefghij letmein letmeinnow welcome welcomehome admin
administrator login iloveyou iloveu loveyou lovely monkey dragon master sunshine princess superman batman spiderman
pokemon starwars trustno trustnoone whatever computer internet secret changeme default football footballs baseball
basketball soccer hockey touchdown superbowl quarterback nfl nflfootball fantasyfootball picklescores pickle cowboys
dallascowboys steelers packers patriots eagles chiefs broncos raiders niners giants bears lions vikings ravens
bills dolphins jets browns bengals texans colts jaguars titans chargers seahawks cardinals rams saints falcons
panthers buccaneers commanders
""".split())


def _clean(password: str) -> str:
    # The same character typed on two keyboards can be encoded in two ways.
    return unicodedata.normalize("NFKC", password)


def problem(password: str, *personal: str) -> str | None:
    """Why the password isn't allowed, or None. No rules about capitals or
    symbols: length is what makes a password hard to guess."""
    password = _clean(password)
    if len(password) < SHORTEST:
        return f"Use at least {SHORTEST} characters for the password."
    if len(password) > LONGEST:
        return f"Use at most {LONGEST} characters for the password."
    lower = password.lower()
    if len(set(lower)) < 5 or re.sub(r"[\W\d_]", "", lower.replace("0", "o").replace("@", "a")) in COMMON \
            or re.sub(r"[\W\d_]", "", lower) in COMMON or lower.isdigit():
        return "That password is too easy to guess. Try a few unrelated words."
    if any(len(word) >= 4 and word.lower() in lower for word in personal):
        return "Don't use your username or email address in the password."
    return None


def make_hash(password: str) -> str:
    with _slots:
        return _hasher.hash(_clean(password))


def matches(password_hash: str | None, password: str) -> bool:
    if len(password) > LONGEST:
        return False
    try:
        with _slots:
            return _hasher.verify(password_hash or _nobody, _clean(password)) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def outdated(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)
