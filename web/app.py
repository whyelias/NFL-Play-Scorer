"""The website.

  flask --app web.app run --debug        # local preview at http://localhost:5000

Reads results/web/ and writeups/ unless PLAYSCORE_DATA and PLAYSCORE_WRITEUPS
point elsewhere (they do on the server)."""
from __future__ import annotations

import os
from pathlib import Path

from flask import Flask, abort, redirect, render_template, request, url_for

from web import content

ROOT = Path(__file__).resolve().parent.parent
# The two outputs are scored separately and never mixed on one page.
OUTPUTS = {"no_ftn": "Without FTN", "with_ftn": "With FTN"}
DEFAULT_OUTPUT = "no_ftn"  # covers every week; FTN charting arrives later


def ordinal(n) -> str:
    return {1: "1st", 2: "2nd", 3: "3rd", 4: "4th"}.get(n, "")


def down_distance(play) -> str:
    if play["down"] is None:
        return ""
    return f"{ordinal(play['down'])} & {play['distance']}"


def game_state(play) -> str:
    d = play["score_diff"]
    return "tied" if d == 0 else f"{'up' if d > 0 else 'down'} {abs(d)}"


def create_app(data_dir=None, writeups_dir=None) -> Flask:
    app = Flask(__name__)
    data = Path(data_dir or os.environ.get("PLAYSCORE_DATA") or ROOT / "results" / "web")
    notes = Path(writeups_dir or os.environ.get("PLAYSCORE_WRITEUPS") or ROOT / "writeups")
    app.jinja_env.filters.update(down_distance=down_distance, game_state=game_state)

    @app.get("/")
    def home():
        available = content.weeks(data)
        if not available:
            return render_template("empty.html"), 503
        season = next(iter(available))
        return redirect(url_for("top10", season=season, week=available[season][0]))

    def week_page(template: str, top: int, season: int, week: int):
        output = request.args.get("data", DEFAULT_OUTPUT)
        available = content.weeks(data)
        if output not in OUTPUTS or week not in available.get(season, []):
            abort(404)
        return render_template(
            template, season=season, week=week, weeks=available[season], output=output,
            outputs=OUTPUTS, default_output=DEFAULT_OUTPUT,
            page=content.plays(data, output, season, week, top),
            writeups=content.writeups(notes, season, week) if top == 10 else {})

    @app.get("/<int:season>/week/<int:week>")
    def top10(season, week):
        return week_page("top10.html", 10, season, week)

    @app.get("/<int:season>/week/<int:week>/top100")
    def top100(season, week):
        return week_page("top100.html", 100, season, week)

    @app.get("/healthz")
    def healthz():
        return "ok\n", 200, {"Content-Type": "text/plain"}

    @app.errorhandler(404)
    def not_found(_):
        return render_template("404.html"), 404

    @app.after_request
    def headers(resp):
        resp.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return resp

    return app
