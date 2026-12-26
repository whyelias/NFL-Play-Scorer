"""The website.

  flask --app web.app run --debug        # local preview at http://localhost:5000

Reads results/web/, writeups/ and labels/ unless PLAYSCORE_DATA, PLAYSCORE_WRITEUPS
and PLAYSCORE_LABELS point elsewhere (the first does on the server)."""
from __future__ import annotations

import os
from pathlib import Path

from flask import Flask, abort, redirect, render_template, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from web import accounts, content, editor, field, games, playoffs, playtext, teams
from web.accounts.settings import from_env
from web.content import DEFAULT_OUTPUT, LISTS, OUTPUTS
from web.forum import register as register_forum

ROOT = Path(__file__).resolve().parent.parent


def ordinal(n) -> str:
    return {1: "1st", 2: "2nd", 3: "3rd", 4: "4th"}.get(n, "")


def down_distance(play) -> str:
    if play["down"] is None:
        return ""
    goal = play.get("yardline_100") is not None and play["yardline_100"] <= play["distance"]
    return f"{ordinal(play['down'])} & {'goal' if goal else play['distance']}"


def game_state(play) -> str:
    d = play["score_diff"]
    if d is None:
        return ""
    return "tied" if d == 0 else f"{'up' if d > 0 else 'down'} {abs(d)}"


def create_app(data_dir=None, writeups_dir=None, account_settings=None, labels_dir=None) -> Flask:
    app = Flask(__name__)
    if not app.debug:  # Caddy passes on each visitor's address; the limits on login tries need it
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    app.jinja_env.trim_blocks = app.jinja_env.lstrip_blocks = True
    data = Path(data_dir or os.environ.get("PLAYSCORE_DATA") or ROOT / "results" / "web")
    notes = Path(writeups_dir or os.environ.get("PLAYSCORE_WRITEUPS") or ROOT / "writeups")
    labels = Path(labels_dir or os.environ.get("PLAYSCORE_LABELS") or ROOT / "labels")
    logos = {p.stem for p in Path(app.static_folder, "logos").glob("*.png")}
    app.jinja_env.filters.update(down_distance=down_distance, game_state=game_state,
                                 headline=playtext.headline, field=field.drawing,
                                 week_name=games.week_name, week_short=games.week_short, short_date=games.short_date)
    app.jinja_env.globals.update(team_names=teams.NAMES, logos=logos, outputs=OUTPUTS,
                                 default_output=DEFAULT_OUTPUT)

    account_settings = account_settings or from_env(app.debug)
    app.jinja_env.globals["accounts_on"] = account_settings is not None
    if account_settings:
        accounts.register(app, account_settings)
        editor.register(app, data, notes, labels)  # needs to know who the admin is
        register_forum(app)

    @app.get("/")
    def home():
        available = content.weeks(data)
        if not available:
            return render_template("empty.html"), 503
        season = next(iter(available))
        return redirect(url_for("top10", season=season, week=available[season][0]))

    def week_page(template: str, name: str, season: int, week: int):
        output = request.args.get("data", DEFAULT_OUTPUT)
        available = content.weeks(data)
        if output not in OUTPUTS or week not in available.get(season, []):
            abort(404)
        page = content.plays(data, output, season, week, name)
        saved = editor.saved_for_week(season, week) if account_settings else {}
        return render_template(
            template, season=season, week=week, weeks=sorted(available[season]), output=output,
            lists=LISTS, list_name=name, page=page,
            # Scored in this output, but this list isn't out yet: a new list starts
            # to appear at the next scoring run.
            scored=page or content.plays(data, output, season, week, "top10"),
            # What's saved on the site wins over the file, even when it's empty.
            writeups=content.writeups(notes, season, week) | saved.get("writeups", {}),
            pictures=saved.get("pictures", {}), hand_scores=saved.get("hand_scores", {}))

    @app.get("/<int:season>/week/<int:week>")
    def top10(season, week):
        return week_page("plays.html", "top10", season, week)

    @app.get("/<int:season>/week/<int:week>/worst10")
    def worst10(season, week):
        return week_page("plays.html", "worst10", season, week)

    @app.get("/<int:season>/week/<int:week>/top100")
    def top100(season, week):
        return week_page("top100.html", "top100", season, week)

    @app.get("/scores")
    def scores():
        found = content.schedule(data)
        if not found:
            return render_template("scores_empty.html")
        season, schedule = found
        week = games.current_week(schedule)
        if week in games.PLAYOFFS:
            return redirect(url_for("playoffs", season=season))
        return redirect(url_for("scores_week", season=season, week=week))

    def season_games(season: int) -> tuple[str, list[dict]]:
        output = request.args.get("data", DEFAULT_OUTPUT)
        found = content.schedule(data, season)
        if output not in OUTPUTS or not found:
            abort(404)
        return output, found[1]

    def regular_weeks(schedule: list[dict]) -> list[int]:
        return sorted({g["week"] for g in schedule} - set(games.PLAYOFFS))

    @app.get("/scores/<int:season>/playoffs", endpoint="playoffs")
    def playoffs_page(season):
        output, schedule = season_games(season)
        view = "list" if request.args.get("view") == "list" else "bracket"
        return render_template("playoffs.html", season=season, week="playoffs", weeks=regular_weeks(schedule),
                               output=output, view=view, bracket=playoffs.bracket(schedule),
                               rounds=playoffs.by_round(schedule),
                               averages=content.game_averages(data, output, season))

    @app.get("/scores/<int:season>/week/<int:week>")
    def scores_week(season, week):
        output, schedule = season_games(season)
        if week in games.PLAYOFFS:
            return redirect(url_for("playoffs", season=season, view="list", data=request.args.get("data")))
        weeks = regular_weeks(schedule)
        if week not in weeks:
            abort(404)
        return render_template("scores.html", season=season, week=week, weeks=weeks, output=output,
                               days=games.by_day(schedule, week),
                               averages=content.game_averages(data, output, season))

    @app.get("/scores/<int:season>/<game_id>")
    def game(season, game_id):
        output, schedule = season_games(season)
        found = next((g for g in schedule if g["game_id"] == game_id), None)
        if not found:
            abort(404)
        plays = content.game_plays(data, output, game_id)
        best, worst = games.best_and_worst(plays)
        return render_template(
            "game.html", season=season, week=found["week"], output=output, game=games.with_state(found),
            day=games.day_name(found["date"]), periods=games.periods(plays), best=best, worst=worst,
            averages=content.game_averages(data, output, season).get(game_id, {}),
            # Rated in this output, or only in the one that covers every game?
            rated=bool(plays) or bool(content.game_plays(data, DEFAULT_OUTPUT, game_id)))

    @app.get("/how-it-works")
    def how_it_works():
        available = content.weeks(data)
        weights = None
        if available:
            season = next(iter(available))
            latest = content.plays(data, DEFAULT_OUTPUT, season, available[season][0], "top10")
            weights = (latest or {}).get("weights")
        return render_template("how_it_works.html", weights=weights)

    pages = [("/about", "about"), ("/contact", "contact")]
    if not account_settings:  # posting needs an account, so there's only a "not open yet" page
        pages.append(("/forum", "forum"))
    for path, endpoint in pages:
        app.add_url_rule(path, endpoint, lambda t=f"{endpoint}.html": render_template(t))

    @app.get("/healthz")
    def healthz():
        return "ok\n", 200, {"Content-Type": "text/plain"}

    @app.errorhandler(404)
    def not_found(_):
        return render_template("404.html"), 404

    @app.after_request
    def headers(resp):
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return resp

    return app
