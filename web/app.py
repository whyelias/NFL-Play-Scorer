"""The website.

  flask --app web.app run --debug        # local preview at http://localhost:5000

Reads results/web/ and writeups/ unless PLAYSCORE_DATA and PLAYSCORE_WRITEUPS
point elsewhere (they do on the server)."""
from __future__ import annotations

import os
from pathlib import Path

from flask import Flask, abort, redirect, render_template, request, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from web import accounts, content, field, playtext, teams
from web.accounts.settings import from_env

ROOT = Path(__file__).resolve().parent.parent
# The two outputs are scored separately and never mixed on one page.
OUTPUTS = {"no_ftn": "Without FTN", "with_ftn": "With FTN"}
DEFAULT_OUTPUT = "no_ftn"  # covers every week; FTN charting arrives later
LISTS = {"top10": "Top 10", "worst10": "Worst 10", "top100": "Top 100"}


def ordinal(n) -> str:
    return {1: "1st", 2: "2nd", 3: "3rd", 4: "4th"}.get(n, "")


def down_distance(play) -> str:
    if play["down"] is None:
        return ""
    goal = play.get("yardline_100") is not None and play["yardline_100"] <= play["distance"]
    return f"{ordinal(play['down'])} & {'goal' if goal else play['distance']}"


def game_state(play) -> str:
    d = play["score_diff"]
    return "tied" if d == 0 else f"{'up' if d > 0 else 'down'} {abs(d)}"


def create_app(data_dir=None, writeups_dir=None, account_settings=None) -> Flask:
    app = Flask(__name__)
    if not app.debug:  # Caddy passes on each visitor's address; the limits on login tries need it
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    app.jinja_env.trim_blocks = app.jinja_env.lstrip_blocks = True
    data = Path(data_dir or os.environ.get("PLAYSCORE_DATA") or ROOT / "results" / "web")
    notes = Path(writeups_dir or os.environ.get("PLAYSCORE_WRITEUPS") or ROOT / "writeups")
    logos = {p.stem for p in Path(app.static_folder, "logos").glob("*.png")}
    app.jinja_env.filters.update(down_distance=down_distance, game_state=game_state,
                                 headline=playtext.headline, field=field.drawing)
    app.jinja_env.globals.update(team_names=teams.NAMES, logos=logos)

    account_settings = account_settings or from_env(app.debug)
    app.jinja_env.globals["accounts_on"] = account_settings is not None
    if account_settings:
        accounts.register(app, account_settings)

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
        return render_template(
            template, season=season, week=week, weeks=sorted(available[season]), output=output,
            outputs=OUTPUTS, default_output=DEFAULT_OUTPUT, lists=LISTS, list_name=name, page=page,
            # Scored in this output, but this list isn't out yet: a new list starts
            # to appear at the next scoring run.
            scored=page or content.plays(data, output, season, week, "top10"),
            writeups=content.writeups(notes, season, week))

    @app.get("/<int:season>/week/<int:week>")
    def top10(season, week):
        return week_page("plays.html", "top10", season, week)

    @app.get("/<int:season>/week/<int:week>/worst10")
    def worst10(season, week):
        return week_page("plays.html", "worst10", season, week)

    @app.get("/<int:season>/week/<int:week>/top100")
    def top100(season, week):
        return week_page("top100.html", "top100", season, week)

    @app.get("/how-it-works")
    def how_it_works():
        available = content.weeks(data)
        weights = None
        if available:
            season = next(iter(available))
            latest = content.plays(data, DEFAULT_OUTPUT, season, available[season][0], "top10")
            weights = (latest or {}).get("weights")
        return render_template("how_it_works.html", weights=weights)

    for path, endpoint in (("/about", "about"), ("/contact", "contact"),
                           ("/forum", "forum"), ("/scores", "scores")):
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
