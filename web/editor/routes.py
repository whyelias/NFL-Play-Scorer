"""The admin's pages for plays, and what they add to the public ones."""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from flask import (Blueprint, Flask, Response, abort, current_app, redirect, render_template,
                   request, url_for)

from web import content
from web.accounts import admin_required, db, pictures
from web.accounts.store import transaction
from web.editor import store

bp = Blueprint("editor", __name__)
PLAY_KEY = re.compile(r"(\d{4})_(\d{2})_[A-Z]{2,3}_[A-Z]{2,3}_\d+")
LONGEST_WRITEUP, LONGEST_NOTE, LONGEST_CAPTION, MOST_PICTURES = 20_000, 1_000, 200, 4


def _folders() -> dict[str, Path]:
    return current_app.extensions["editor"]


def _prefix(season: int, week: int) -> str:
    return f"{season}_{week:02d}_"


def saved_for_week(season: int, week: int) -> dict:
    """What the public week pages show from here."""
    prefix = _prefix(season, week)
    return {"writeups": {key: content.render(text, line_breaks=True)
                         for key, text in store.writeups(db(), prefix).items()},
            "pictures": store.pictures(db(), prefix),
            "hand_scores": store.scores(db(), prefix)}


def _listed(season: int, week: int):
    """(output, list, play) for the week's lists. The detailed lists come first."""
    for output in content.OUTPUTS:
        for name in content.LISTS:
            page = content.plays(_folders()["data"], output, season, week, name) or {}
            for play in page.get("plays", ()):
                yield output, name, play


def _find(play_key: str) -> tuple[dict, list[tuple[str, str]]]:
    """The play, and the (output, list) pairs it's in. 404 if it isn't in any
    list or hand-scoring batch."""
    match = PLAY_KEY.fullmatch(play_key)
    if not match:
        abort(404)
    season, week = int(match[1]), int(match[2])
    found, places = None, []
    for output, name, play in _listed(season, week):
        if play["play_key"] == play_key:
            found = found or play
            places.append((output, name))
    if not found:
        batch = content.batch(_folders()["labels"], season, week)
        found = next((p for p in batch if p["play_key"] == play_key), None)
    if not found:
        abort(404)
    return found | {"season": season, "week": week}, places


def _number(text: str) -> float | None:
    """A score from 0 to 100, or None if the box is empty."""
    text = text.strip().replace(",", ".")
    if not text:
        return None
    if not re.fullmatch(r"\d{1,3}(\.\d*)?|\.\d+", text) or float(text) > 100:
        raise ValueError
    return round(float(text), 1)


def _lines(text: str) -> str:
    return text.replace("\r\n", "\n").strip()


# One play: its write-up, pictures and score

@bp.route("/admin/plays/<play_key>", methods=["GET", "POST"])
@admin_required
def edit(play_key):
    play, places = _find(play_key)
    shown = store.pictures(db(), play_key).get(play_key, [])
    text = store.writeup(db(), play_key)
    if text is None:  # nothing saved here yet: start from the file in the repo
        text = content.writeup_sources(_folders()["writeups"], play["season"], play["week"]).get(play_key, "")
    if request.method == "GET":
        saved = store.score(db(), play_key)
        return _edit_page(play, places, shown, {
            "text": text, "notes": saved["notes"] if saved else "",
            "score": "" if saved is None or saved["my_score"] is None else saved["my_score"]})

    form = request.form
    values = {"text": _lines(form.get("text", "")), "score": form.get("score", ""),
              "notes": _lines(form.get("notes", "")), "caption": form.get("caption", "").strip()}
    upload, new = request.files.get("picture"), None
    kept = [p for p in shown if f"remove-{p['id']}" not in form]
    error = None
    try:
        my_score = _number(values["score"])
    except ValueError:
        error = "Your score needs to be a number from 0 to 100."
    if len(values["text"]) > LONGEST_WRITEUP:
        error = f"The write-up is too long. Keep it under {LONGEST_WRITEUP:,} characters."
    if not error and upload:
        if len(kept) >= MOST_PICTURES:
            error = f"A play can have {MOST_PICTURES} pictures. Remove one first."
        else:
            try:
                new = pictures.fit_within(upload.stream)
            except pictures.BadPicture as bad:
                error = str(bad)
    if error:
        return _edit_page(play, places, shown, values, error), 400

    con = db()
    with transaction(con):  # all of it or none of it
        if values["text"] != text:  # so saving only a score doesn't take over from the file
            store.set_writeup(con, play_key, values["text"])
        store.set_score(con, play_key, my_score, play["play_score"], values["notes"][:LONGEST_NOTE])
        for picture in shown:
            if picture not in kept:
                store.remove_picture(con, picture["id"])
            elif f"caption-{picture['id']}" in form:
                store.set_caption(con, picture["id"], form[f"caption-{picture['id']}"].strip()[:LONGEST_CAPTION])
        if new:
            store.add_picture(con, play_key, new, values["caption"][:LONGEST_CAPTION])
    return redirect(url_for("editor.edit", play_key=play_key, saved=1), 303)


def _edit_page(play, places, shown, values, error=None):
    detailed = [(output, name) for output, name in places if name != "top100"]
    batch = content.batch(_folders()["labels"], play["season"], play["week"])
    return render_template(
        "editor/edit.html", play=play, places=places, detailed=detailed, shown=shown, values=values,
        error=error, saved="saved" in request.args and not error, most=MOST_PICTURES,
        in_batch=any(p["play_key"] == play["play_key"] for p in batch),
        outputs=content.OUTPUTS, lists=content.LISTS, default_output=content.DEFAULT_OUTPUT)


# The week's plays to score

@bp.get("/admin/review")
@admin_required
def latest_review():
    weeks = content.batches(_folders()["labels"])
    if not weeks:
        return render_template("editor/review.html", weeks=[], plays=[])
    return redirect(url_for("editor.review", season=weeks[-1][0], week=weeks[-1][1]))


@bp.route("/admin/review/<int:season>/<int:week>", methods=["GET", "POST"])
@admin_required
def review(season, week):
    plays = content.batch(_folders()["labels"], season, week)
    if not plays:
        abort(404)
    con, prefix = db(), _prefix(season, week)
    saved = store.scores(con, prefix)
    values, wrong = {}, set()
    for play in plays:
        key, old = play["play_key"], saved.get(play["play_key"])
        if request.method == "POST":
            values[key] = {"score": request.form.get(f"score-{key}", ""),
                           "notes": _lines(request.form.get(f"notes-{key}", ""))[:LONGEST_NOTE]}
            try:
                values[key]["number"] = _number(values[key]["score"])
            except ValueError:
                wrong.add(key)
        elif old:
            values[key] = {"score": "" if old["my_score"] is None else old["my_score"], "notes": old["notes"]}
        else:  # not scored yet: start from the program's score
            values[key] = {"score": play["play_score"], "notes": ""}
    if request.method == "POST" and not wrong:
        with transaction(con):
            for play in plays:
                v = values[play["play_key"]]
                store.set_score(con, play["play_key"], v["number"], play["play_score"], v["notes"])
        return redirect(url_for("editor.review", season=season, week=week, saved=1), 303)

    in_batch = {p["play_key"] for p in plays}
    listed = {play["play_key"]: play for _, _, play in _listed(season, week)}
    # Lists shift as the season goes on, so a scored play can have left them all.
    others = [listed[key] | {"my_score": row["my_score"]} for key, row in saved.items()
              if key in listed and key not in in_batch and row["my_score"] is not None]
    page = render_template(
        "editor/review.html", season=season, week=week, weeks=content.batches(_folders()["labels"]),
        plays=plays, values=values, wrong=wrong, others=others,
        done=sum(1 for key in in_batch if key in saved and saved[key]["my_score"] is not None),
        total=sum(1 for row in store.scores(con).values() if row["my_score"] is not None),
        saved="saved" in request.args and not wrong)
    return page, 400 if wrong else 200


# For everyone

@bp.get("/plays/pictures/<key>")
def picture(key):
    data = store.picture_data(db(), key)
    if data is None:
        abort(404)
    return Response(data, mimetype="image/webp",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


@bp.get("/hand-scores.csv")
def hand_scores():
    """The scoring run on GitHub reads this to tune the weights (score.yml). It's
    open so that no password has to be kept there; the notes are left out."""
    out = io.StringIO()
    rows = csv.writer(out, lineterminator="\n")
    rows.writerow(["play_key", "week", "program_score", "my_score"])
    for key, row in store.scores(db()).items():
        if row["my_score"] is not None:
            rows.writerow([key, int(key.split("_")[1]), row["program_score"], row["my_score"]])
    return Response(out.getvalue(), mimetype="text/csv", headers={"Cache-Control": "no-store"})


def register(app: Flask, data: Path, writeups: Path, labels: Path) -> None:
    app.extensions["editor"] = {"data": data, "writeups": writeups, "labels": labels}
    app.register_blueprint(bp)
