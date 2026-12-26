"""The playoff bracket, worked out from the schedule: who is seeded where, and which
game feeds which. Matchups appear as nflverse lists them; the rest stays open.

The NFL reseeds: the top seed plays the lowest seed left after the Wild Card round. So the
lines from the Wild Card to the Divisional Round are only known once those matchups are."""
from __future__ import annotations

from collections import defaultdict

from web import games

CONFERENCES = {
    "AFC": [("BUF", "MIA", "NE", "NYJ"), ("BAL", "CIN", "CLE", "PIT"), ("HOU", "IND", "JAX", "TEN"), ("DEN", "KC", "LAC", "LV")],
    "NFC": [("DAL", "NYG", "PHI", "WAS"), ("CHI", "DET", "GB", "MIN"), ("ATL", "CAR", "NO", "TB"), ("ARI", "LA", "SEA", "SF")],
}
CONFERENCE = {team: name for name, divisions in CONFERENCES.items() for d in divisions for team in d}
WILD_CARD, DIVISIONAL, CHAMPIONSHIP, SUPER_BOWL = sorted(games.PLAYOFFS)
SEED_OF_VISITOR = {2: 7, 3: 6, 4: 5}  # who the 2, 3 and 4 seeds host in the Wild Card round


def _results(schedule: list[dict]) -> dict[str, list[tuple[str, float]]]:
    """{team: [(opponent, 1 for a win, 0.5 for a tie, 0 for a loss)]} in the regular season."""
    found = defaultdict(list)
    for g in schedule:
        if g["week"] < WILD_CARD and g["away_score"] is not None:
            won = 0.5 if g["away_score"] == g["home_score"] else float(g["away_score"] > g["home_score"])
            found[g["away"]].append((g["home"], won))
            found[g["home"]].append((g["away"], 1 - won))
    return found


def _pct(won: list[float]) -> float:
    return round(sum(won) / len(won), 6) if won else 0.0


def _best_record(teams: list[str], results: dict) -> str | None:
    """The best of these division winners by record and then the league's tiebreakers.
    None if they're still level after strength of schedule, the last one worked out here."""
    record = {t: _pct([w for _, w in played]) for t, played in results.items()}

    def head_to_head(t):  # with three or more teams, only counts if one beat all the others
        met = {o: w for o, w in results[t] if o in teams}
        if len(teams) == 2:
            return _pct(list(met.values()))
        swept = len(met) == len(teams) - 1 and all(w == 1 for w in met.values())
        return float(swept)

    def common_games(t):
        common = set.intersection(*({o for o, _ in results[x]} for x in teams))
        played = {x: [w for o, w in results[x] if o in common] for x in teams}
        return _pct(played[t]) if min(map(len, played.values())) >= 4 else 0.0

    def strength(t, beaten_only):
        return _pct([w for o, won in results[t] if won == 1 or not beaten_only for _, w in results[o]])

    for rule in (lambda t: record.get(t, 0.0), head_to_head,
                 lambda t: _pct([w for o, w in results[t] if CONFERENCE[o] == CONFERENCE[t]]),
                 common_games, lambda t: strength(t, True), lambda t: strength(t, False)):
        values = {t: rule(t) for t in teams}
        level = [t for t in teams if values[t] == max(values.values())]
        if len(level) == 1:
            return level[0]
        if len(level) < len(teams):
            return _best_record(level, results)  # the league starts over with the teams left
    return None


def seeds(schedule: list[dict], conference: str) -> dict[str, int]:
    """{team: seed}. Empty until all three Wild Card games are listed. Teams whose
    place can't be worked out are left out rather than guessed."""
    wild = {g["home"]: g["away"] for g in schedule
            if g["week"] == WILD_CARD and CONFERENCE.get(g["home"]) == conference}
    if len(wild) != 3:
        return {}
    results, found, hosts = _results(schedule), {}, list(wild)
    # The top seed is the winner of the one division that isn't hosting.
    division = next((d for d in CONFERENCES[conference] if not set(d) & set(wild)), ())
    if top := _best_in_division([t for t in division if t not in wild.values()], schedule, results):
        found[top] = 1
    for seed in (2, 3, 4):
        host = hosts[0] if len(hosts) == 1 else _best_record(hosts, results)
        if host is None:
            break
        found |= {host: seed, wild[host]: SEED_OF_VISITOR[seed]}
        hosts.remove(host)
    return found


def _best_in_division(teams: list[str], schedule: list[dict], results: dict) -> str | None:
    """The team with the bye: named by the Divisional Round once that's listed, before
    then the one with the best record. Runners-up that good are in the Wild Card round."""
    listed = [t for t in teams if any(t in (g["away"], g["home"]) for g in schedule if g["week"] > WILD_CARD)]
    if listed:
        return listed[0]
    record = {t: _pct([w for _, w in results[t]]) for t in teams}
    best = [t for t in teams if record[t] == max(record.values())]
    return best[0] if len(best) == 1 else None


def _match(game: dict, seed: dict[str, int]) -> dict:
    game = games.with_state(game)
    sides = [{"team": game[at], "score": game[f"{at}_score"], "seed": seed.get(game[at])} for at in ("away", "home")]
    return {"kind": "game", "game": game, "sides": sides}


def _open(*known: dict) -> dict:
    """A matchup that isn't set, with any side already known."""
    return {"kind": "open", "sides": [*known, *[None] * (2 - len(known))]}


def _feeds(before: dict, after: dict) -> bool:
    teams = {s["team"] for s in after["sides"] if s}
    return any(s and s["team"] in teams for s in before["sides"])


def _conference(schedule: list[dict], name: str) -> dict:
    seed = seeds(schedule, name)
    rounds = {week: [_match(g, seed) for g in schedule if g["week"] == week and CONFERENCE.get(g["home"]) == name]
              for week in (WILD_CARD, DIVISIONAL, CHAMPIONSHIP)}
    top = next((t for t, n in seed.items() if n == 1), None)
    bye = {"kind": "bye", "sides": [{"team": top, "score": None, "seed": 1} if top else None]}
    wild = sorted(rounds[WILD_CARD], key=lambda m: m["sides"][1]["seed"] or 9)
    divisional = rounds[DIVISIONAL]
    # The bye team's game goes on top, then each Wild Card game beside the one it leads to.
    divisional.sort(key=lambda m: not _feeds(bye, m) if top else 0)
    linked = bool(top) and len(wild) == 3 and len(divisional) == 2 and _feeds(bye, divisional[0])
    if linked:
        wild.sort(key=lambda m: not _feeds(m, divisional[0]))
    known = bye["sides"] if top else []
    if not divisional:
        divisional = [_open(*known), _open()]
    elif len(divisional) == 1:
        divisional = [divisional[0], _open()] if not top or _feeds(bye, divisional[0]) else [_open(*known), divisional[0]]
    return {"name": name, "linked": linked, "rounds": [
        [bye, *wild, *[_open() for _ in range(3 - len(wild))]],
        divisional,
        rounds[CHAMPIONSHIP] or [_open()]]}


def bracket(schedule: list[dict]) -> dict:
    sides = [_conference(schedule, name) for name in CONFERENCES]
    seed = {team: n for name in CONFERENCES for team, n in seeds(schedule, name).items()}
    final = next((_match(g, seed) for g in schedule if g["week"] == SUPER_BOWL), None)
    if final:
        final["sides"].sort(key=lambda s: CONFERENCE.get(s["team"], ""))  # AFC on the left, as in the bracket
    return {"conferences": sides, "final": final or _open()}


def by_round(schedule: list[dict]) -> list[tuple[str, list[tuple[str, list[dict]]]]]:
    """[(round, its games by day)], with an empty list for a round that isn't set."""
    return [(name, games.by_day(schedule, week)) for week, (name, _) in games.PLAYOFFS.items()]
