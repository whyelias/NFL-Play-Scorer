"""Checks what people write before anyone else sees it.

A post is either fine, held until an admin has read it, or refused for good.
Only things nobody needs to weigh up are refused: a wrong guess there costs
someone a post, while a wrong guess on a hold costs an admin a few seconds.
So anything with an innocent reading (Kiké Hernández, "we'll kill them Sunday")
is held at most, and real-world threats are held because a person should see them.

The lists below contain offensive words on purpose. Ordinary swearing is allowed."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

HATE = "Hate speech"
MINORS = "Sexual content about minors"
HARASSMENT = "Telling someone to hurt themselves"
THREAT = "Possible threat of violence"
SELF_HARM = "Someone may be at risk of hurting themselves"
SEXUAL = "Sexual content"
ILLEGAL = "Possibly selling something illegal"
STREAMS = "Possibly pirated streams"
PRIVATE = "Someone's private details"
SPAM = "Possible spam"
URGENT = (SELF_HARM, THREAT)  # first in the review queue

LOOKALIKES = str.maketrans("аеорсхуікѕј", "aeopcxyiksj")  # Cyrillic letters that look Latin
LEET = str.maketrans("013457@$!", "oieastasi")
SPACED = re.compile(r"\b(?:\w[\s._*-]{1,2}){2,}\w\b")  # s p a c e d or d.o.t.t.e.d
LINK = re.compile(r"https?://|\bwww\.|\b[a-z0-9-]+\.(?:com|net|org|io|tv|ru|xyz|info|gg|ly)\b")
OWN_SITE = re.compile(r"(?:https?://)?(?:www\.)?picklescores\.org\b")

KID = r"(?:child(?:ren)?|kids?|kiddie|minors?|preteens?|toddlers?|underage(?: (?:girls?|boys?|teens?))?|(?:[1-9]|1[0-7]) ?(?:yo|y o|year olds?))"
PORN = r"(?:porn\w*|nudes?|erotica|sex (?:videos?|pics?|tapes?))"
KID_PORN = rf"\b(?:{KID} {PORN}|{PORN} (?:of|with|from) (?:an? |some )?{KID})\b"
OFFER = r"\b(?:sell(?:ing)?|trad(?:e|ing)|buy(?:ing)?|send(?:ing)?|shar(?:e|ing)|want|got|links?|dm|looking for)\b"
WILL = r"\b(?:i|we|ill|im|id|were|well)\b(?: \w+){0,2} (?:will|gonna|going to|about to|want to|should|gotta) "
DRUGS = r"(?:cocaine|coke|meth|heroin|fentanyl|oxy\w*|xanax|adderall|percocets?|mdma|ecstasy|lsd|ketamine|steroids|weed|pills)"

REFUSE = [(reason, re.compile(pattern)) for reason, pattern in (
    (HATE, r"\bn+i+g{2,}e+r+s?\b|\bf+a+g{2,}[oi]+t+s?\b|\bwetbacks?\b|\bsand ?n+i+g{2,}\w+"),
    (HATE, r"\bgas the jews\b|\bsieg heil\b|\bheil hitler\b|\bhitler was right\b"),
    (HATE, r"\b(?:kill|exterminate|lynch|hang) (?:all )?(?:the )?(?:jews|blacks|muslims|gays|mexicans|immigrants)\b"),
    (HARASSMENT, r"\bkys\b|(?<!dont )(?<!not )(?<!never )\b(?:kill|hang|shoot) (?:yourself|yourselves|urself|ur self)\b"),
    (MINORS, rf"{OFFER}.{{0,40}}{KID_PORN}|{KID_PORN}.{{0,40}}{OFFER}|\bsex with (?:an? |some )?{KID}\b.{{0,20}}\b(?:is (?:fine|ok|good|great)|dm me)\b"),
    (SEXUAL, r"\b(?:ill|i will|im gonna|im going to|i am going to|gonna) rape (?:you|her|him|your)\b"),
)]
HOLD = [(reason, re.compile(pattern)) for reason, pattern in (
    (HATE, r"\bn+i+g{2,}a+[sz]?\b|\bfags?\b|\bkikes?\b|\bspics?\b|\bchinks?\b|\bgooks?\b|\bcoons?\b|\bbeaners?\b|"
           r"\bpakis?\b|\btowelheads?\b|\brag ?heads?\b|\btrann(?:y|ies)\b|(?<!van )\bdykes?\b|\bretard(?:s|ed)?\b"),
    (HATE, r"\bwhite (?:power|supremacy|genocide)\b|\bheil\b|\b(?:nazis?|hitler) (?:were|was|did)\b|\bgo back to (?:africa|mexico|china)\b"),
    (MINORS, KID_PORN + rf"|\bsex with (?:an? |some )?{KID}\b|\bjailbait\b|\bpedo\w*\b|\b{KID} sex(?:ual)?\b"),
    (SELF_HARM, r"\b(?:kill|hang|shoot|hurt|cut) (?:myself|yourself|himself|herself)\b|\bend (?:my life|it all)\b|"
                r"\bsuicid(?:e|al)\b|\bwant to die\b|\bwanna die\b"),
    (THREAT, WILL + r"(?:\w+ ){0,2}(?:kill|shoot|stab|murder|strangle|beat up|hurt) (?:you|u|him|her|your|his|that|this|the ref\w*)\b"),
    (THREAT, r"\b(?:shoot up|bomb|blow up|burn down) (?:\w+ ){0,3}(?:stadium|school|arena|church|mosque|synagogue|temple|house|building|facility)\b"),
    (THREAT, r"\bi know where (?:you|he|she|they) lives?\b|\bbullet in (?:your|his|her)\b|\b(?:deserves?|needs?|ought) to (?:die|be shot)\b|"
             r"\bhope (?:you|he|she|they) dies?\b|\bshould be (?:shot|killed|lynched)\b|\brape[sd]? (?:you|her|him)\b|\bdeath threats?\b"),
    (SEXUAL, r"\bporn\w*\b|\bonlyfans\b|\bxxx\b|\bnudes\b|\bescorts?\b|\bhookers?\b|\bblow ?jobs?\b|\bhentai\b|\bcamgirls?\b"),
    (ILLEGAL, rf"\b(?:buy|sell|selling|order|cheap|got|for sale)\b(?: \w+){{0,3}} {DRUGS}\b|\b{DRUGS} (?:for sale|delivered|dm me)\b|"
              r"\b(?:guns?|rifles?|pistols?|glocks?|ammo) for sale\b|\b(?:buy|sell|selling) (?:an? |my |some )?(?:guns?|glocks?|rifles?|pistols?)\b|"
              r"\bfullz\b|\bcvvs?\b|\bstolen (?:cards?|accounts?)\b|\bfake (?:ids?|passports?|tickets|jerseys)\b|\bcounterfeit\b"),
    (STREAMS, r"\bfree (?:\w+ ){0,2}streams?\b|\bstreams? (?:\w+ ){0,3}free\b|\breddit ?streams?\b|\bstream ?east\b|\bcrack ?streams?\b|\bmethstreams?\b|\biptv\b"),
    (SPAM, r"\bpromo codes?\b|\breferral (?:code|link)\b|\bguaranteed (?:locks?|picks?|wins?|profits?)\b|\b(?:whatsapp|telegram)\b|"
           r"\bmake \$?\d[\d,]* (?:a|per) (?:day|week|month)\b|\bcrypto (?:giveaway|investment)\b|\bviagra\b|\bcialis\b"),
)]
# These need the text as typed.
DETAILS = re.compile(r"\b\d{3}-\d{2}-\d{4}\b"  # a social security number
                     r"|(?<![\d-])(?:\+?1[ .-]?)?(?:\(\d{3}\) ?|\d{3}[.-])\d{3}[.-]\d{4}(?![\d-])"  # a phone number
                     r"|\b[\w.+-]+@[a-z0-9-]+\.[a-z]{2,}\b"
                     r"|\b\d{1,5} (?:[a-z]+ ){1,3}(?:street|avenue|boulevard|lane|drive|court|apt)\b(?!\s*\d)")
MANY_LINKS = 3


@dataclass(frozen=True)
class Verdict:
    refuse: tuple[str, ...] = ()
    hold: tuple[str, ...] = ()


def _plain(text: str) -> str:
    """Lower case, without accents, invisible characters or apostrophes."""
    text = unicodedata.normalize("NFKD", text).casefold().translate(LOOKALIKES)
    return "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf") and c not in "'’‘`")


def _versions(plain: str) -> list[str]:
    """The ways the text could be meant to read, with single spaces between words."""
    joined = SPACED.sub(lambda m: re.sub(r"[\s._*-]", "", m[0]), plain)
    found = {plain, joined, plain.translate(LEET), joined.translate(LEET)}
    return [re.sub(r"[\W_]+", " ", version) for version in found]


def links(text: str) -> int:
    return sum(1 for word in text.lower().split() if LINK.search(OWN_SITE.sub("", word)))


def check(text: str, trusted: bool = True) -> Verdict:
    """`trusted` is False for people who have hardly posted: their links are held."""
    plain = _plain(text)
    versions = _versions(plain)

    def matches(rules):
        return tuple(dict.fromkeys(reason for reason, rule in rules if any(rule.search(v) for v in versions)))

    refuse, hold = matches(REFUSE), matches(HOLD)
    if DETAILS.search(plain):
        hold += (PRIVATE,)
    if links(text) > (MANY_LINKS if trusted else 0) and SPAM not in hold:
        hold += (SPAM,)
    return Verdict(refuse, hold)


def bad_username(name: str) -> bool:
    """Usernames run words together, so the worst ones count anywhere in them."""
    verdict = check(name.replace("_", " "))
    squashed = _plain(name).replace("_", "").translate(LEET)
    return bool(verdict.refuse or HATE in verdict.hold or SEXUAL in verdict.hold
                or re.search(r"nigg(?:er|a(?!r))|faggot|hitler|rapist|pedophile", squashed))
