"""The forum's pages. Anyone can read; posting and reporting need an account."""
from __future__ import annotations

from flask import (Blueprint, Flask, abort, current_app, g, redirect, render_template, request,
                   url_for)

from web import wordfilter
from web.accounts import admin_required, db, limits, login_required, store as accounts
from web.accounts.limits import HOUR, MINUTE
from web.accounts.store import DAY
from web.forum import store, text as writing

bp = Blueprint("forum", __name__)
CATEGORIES = {"plays": "Plays and ratings", "games": "Games", "nfl": "Around the NFL", "site": "About this site"}
REASONS = {"hate": "Hate speech or slurs", "threat": "Threats or violence", "harassment": "Harassment or bullying",
           "sexual": "Sexual content", "illegal": "Something illegal", "private": "Someone's private details",
           "spam": "Spam or scams", "other": "Something else"}
# The filter's reasons, as the closest one an admin can give the author.
CLOSEST = {wordfilter.HATE: "hate", wordfilter.THREAT: "threat", wordfilter.HARASSMENT: "harassment",
           wordfilter.SELF_HARM: "other", wordfilter.MINORS: "sexual", wordfilter.SEXUAL: "sexual",
           wordfilter.ILLEGAL: "illegal", wordfilter.STREAMS: "illegal", wordfilter.PRIVATE: "private",
           wordfilter.SPAM: "spam"}
SUSPENSIONS = {"1": "1 day", "7": "7 days", "30": "30 days", "forever": "Until you lift it"}
LONGEST_TITLE, LONGEST_POST, LONGEST_DETAILS = 120, 10_000, 500
NEW_MEMBER = 3  # visible posts before their links go up without a look
NOTICES = {"kept": "Done. The post is up.", "removed": "Done. The post is removed.",
           "changed": "That post changed while you were reading it, so nothing was decided. Here it is again.",
           "suspended": "They can't post for now.", "lifted": "They can post again.",
           "picture": "Their picture is removed.", "username": "Their username is reset."}


def _admin() -> bool:
    return g.user is not None and g.user["role"] == "admin"


def _me() -> int | None:
    return g.user["id"] if g.user else None


def _page_number() -> int:
    page = request.args.get("page", 1, type=int)
    return page if 1 <= page <= 100_000 else 1


def _likely_reason(post, reports) -> str:
    """What the remove form starts on."""
    return reports[0]["reason"] if reports else CLOSEST.get(post["reason"].split(", ")[0], "other")


def _notice() -> str | None:
    return NOTICES.get(request.args.get("done"))


# Reading

@bp.get("/forum")
def index():
    category = request.args.get("in")
    if category is not None and category not in CATEGORIES:
        abort(404)
    page = _page_number()
    topics, more = store.topics(db(), category, page)
    return render_template("forum/index.html", topics=topics, more=more, page=page, category=category)


def _topic(topic_id: int):
    """A topic this reader may see. Its author and admins also see one that's held or removed."""
    topic = store.topic(db(), topic_id)
    if topic is None or not (topic["open"] or _admin() or (
            topic["user_id"] is not None and topic["user_id"] == _me() and topic["state"] != "deleted")):
        abort(404)
    return topic


def _topic_page(topic, status: int = 200, **values):
    page = _page_number()
    posts, pages = store.posts(db(), topic["id"], _me(), _admin(), page)
    if not posts:
        abort(404)
    return render_template("forum/topic.html", topic=topic, posts=posts, page=page, pages=pages,
                           suspended=_suspended(), **values), status


@bp.get("/forum/<int:topic_id>")
def topic(topic_id):
    return _topic_page(_topic(topic_id))


def _to_post(post_id: int):
    post = store.post(db(), post_id)
    return redirect(url_for("forum.topic", topic_id=post["topic_id"],
                            page=store.page_of(db(), post, _me(), _admin()), _anchor=f"post-{post_id}"), 303)


def _post(post_id: int):
    """A post this reader may see."""
    post = store.post(db(), post_id)
    if post is None:
        abort(404)
    _topic(post["topic_id"])
    mine = post["user_id"] is not None and post["user_id"] == _me() and post["state"] != "deleted"
    if not (post["state"] == "visible" or mine or _admin()):
        abort(404)
    return post


@bp.get("/forum/posts/<int:post_id>")
def show_post(post_id):
    return _to_post(_post(post_id)["id"])


@bp.get("/forum/rules")
def rules():
    return render_template("forum/rules.html", keep_days=store.KEEP_DAYS)


@bp.get("/forum/mine")
@login_required
def mine():
    return render_template("forum/mine.html", posts=store.posts_by(db(), g.user["id"]), suspended=_suspended())


# Writing

def _suspended() -> str | None:
    """Why this person can't post, or None."""
    row = store.suspension(db(), g.user["id"]) if g.user else None
    if row is None:
        return None
    return "An admin has paused your posting" + (
        f" until {current_app.jinja_env.filters['day'](row['until'])}." if row["until"] else ".")


def _check(words: str) -> wordfilter.Verdict:
    if _admin():
        return wordfilter.Verdict()  # they'd only be reviewing themselves
    return wordfilter.check(words, trusted=store.visible_count(db(), g.user["id"]) >= NEW_MEMBER)


def _outcome(verdict: wordfilter.Verdict) -> tuple[str, str, bool]:
    """(state, reason, urgent) for a new post."""
    reasons = verdict.refuse or verdict.hold
    state = "removed" if verdict.refuse else "held" if verdict.hold else "visible"
    return state, ", ".join(reasons), any(r in wordfilter.URGENT for r in reasons)


def _finish(post_id: int, state: str, reason: str):
    store.erase_old(db())
    if state == "removed":
        return render_template("forum/refused.html", reason=reason), 400
    if state == "held":
        _tell_admins()
    return _to_post(post_id)


def _tell_admins() -> None:
    """One email when something starts waiting, not one per post: sign-ups and
    password resets share the same daily allowance."""
    config = current_app.extensions["accounts"]
    if not limits.allow(db(), ("forum:told", 1, 6 * HOUR), ("mail:all", config.emails_per_day, DAY)):
        return
    for email in accounts.admin_emails(db()):
        config.mailer.send(email, "A Picklescores forum post needs your review",
                           f"Open the review queue to decide:\n\n{config.site_url}{url_for('forum.queue')}\n\n"
                           "You won't get another email about the forum for 6 hours, unless you clear the "
                           "queue first.\n")


def _written(with_title: bool) -> tuple[dict, str | None]:
    """(what was typed, the problem with it)"""
    values = {"text": writing.clean(request.form.get("text", ""))}
    error = None
    if with_title:
        values["title"] = writing.clean(request.form.get("title", ""), one_line=True)
        if not 3 <= len(values["title"]) <= LONGEST_TITLE:
            error = f"Give it a title of 3 to {LONGEST_TITLE} characters."
    if not error and not values["text"]:
        error = "Write something first."
    if not error and len(values["text"]) > LONGEST_POST:
        error = f"That's too long. Keep it under {LONGEST_POST:,} characters."
    return values, error


def _words(values: dict) -> str:
    return f"{values.get('title', '')}\n{values['text']}"


@bp.route("/forum/new", methods=["GET", "POST"])
@login_required
def new():
    values, error, status = {"category": request.args.get("in")}, _suspended(), 200
    if request.method == "POST":
        values, problem = _written(with_title=True)
        values["category"] = request.form.get("category")
        if not problem and values["category"] not in CATEGORIES:
            problem = "Pick where it belongs."
        error, status = error or problem, 403 if error else 400
        if not error:
            if again := store.just_posted(db(), g.user["id"], values["text"], values["title"], None):
                return _to_post(again["id"])
            me = g.user["id"]
            if not limits.allow(db(), (f"topic:{me}", 5, HOUR), (f"topic:day:{me}", 15, DAY)):
                error, status = "You've started a lot of topics. Wait a while, then try again.", 429
        if not error:
            state, reason, urgent = _outcome(_check(_words(values)))
            post_id = store.add_topic(db(), me, values["category"], values["title"], values["text"],
                                      state, reason, urgent)
            return _finish(post_id, state, reason)
    return render_template("forum/write.html", heading="New topic", values=values, error=error,
                           action=url_for("forum.new"), titled=True, categorised=True, button="Post topic"), status


@bp.post("/forum/<int:topic_id>/reply")
@login_required
def reply(topic_id):
    topic = _topic(topic_id)
    values, problem = _written(with_title=False)
    if not topic["open"] or (topic["locked"] and not _admin()):
        return _topic_page(topic, 403, error="This topic is closed to new replies.", draft=values["text"])
    if error := _suspended() or problem:
        return _topic_page(topic, 400, error=error, draft=values["text"])
    me = g.user["id"]
    if again := store.just_posted(db(), me, values["text"], None, topic_id):
        return _to_post(again["id"])
    if not limits.allow(db(), (f"reply:{me}", 10, 10 * MINUTE), (f"reply:day:{me}", 150, DAY)):
        return _topic_page(topic, 429, error="You're posting very quickly. Wait a few minutes, then try again.",
                           draft=values["text"])
    state, reason, urgent = _outcome(_check(_words(values)))
    return _finish(store.add_reply(db(), topic_id, me, values["text"], state, reason, urgent), state, reason)


def _own(post_id: int):
    post = store.post(db(), post_id)
    if post is None or post["user_id"] != g.user["id"] or post["state"] not in ("visible", "held"):
        abort(404)
    return post


@bp.route("/forum/posts/<int:post_id>/edit", methods=["GET", "POST"])
@login_required
def edit(post_id):
    post = _own(post_id)
    titled = bool(post["opening"])
    values, error, status = {"title": post["title"], "text": post["text"]}, _suspended(), 200
    if request.method == "POST":
        values, problem = _written(titled)
        error, status = error or problem, 403 if error else 400
        if not error and not limits.allow(db(), (f"edit:{g.user['id']}", 30, HOUR)):
            error, status = "You've made a lot of edits. Wait a while, then try again.", 429
        if not error:
            verdict = _check(_words(values))
            if verdict.refuse:  # the version that's up stays up
                error = f"That edit wasn't saved. It breaks the forum rules: {', '.join(verdict.refuse).lower()}."
            else:
                _, reason, urgent = _outcome(verdict)
                if not store.edit(db(), post, values.get("title"), values["text"], reason, urgent):
                    abort(404)
                if reason:
                    _tell_admins()
                return _to_post(post_id)
    return render_template("forum/write.html", heading="Edit your post", values=values, error=error, post=post,
                           action=url_for("forum.edit", post_id=post_id), titled=titled, button="Save"), status


@bp.post("/forum/posts/<int:post_id>/delete")
@login_required
def delete(post_id):
    post = _own(post_id)
    store.delete(db(), post_id)
    topic = store.topic(db(), post["topic_id"])
    if topic["open"]:
        return redirect(url_for("forum.topic", topic_id=topic["id"]), 303)
    return redirect(url_for("forum.index"), 303)


@bp.route("/forum/posts/<int:post_id>/report", methods=["GET", "POST"])
@login_required
def report(post_id):
    post = _post(post_id)
    if post["state"] != "visible" or post["user_id"] == g.user["id"]:
        abort(404)
    error, status = None, 200
    details = writing.clean(request.form.get("details", ""))[:LONGEST_DETAILS]
    if request.method == "POST":
        reason = request.form.get("reason")
        if reason not in REASONS:
            error, status = "Pick what's wrong with it.", 400
        elif not limits.allow(db(), (f"report:{g.user['id']}", 20, DAY)):
            error, status = "You've sent a lot of reports today. Try again tomorrow.", 429
        else:
            store.report(db(), post, g.user["id"], reason, details)
            _tell_admins()
            return render_template("forum/reported.html", post=post)
    return render_template("forum/report.html", post=post, error=error, details=details), status


# Admin

@bp.post("/admin/forum/topics/<int:topic_id>")
@admin_required
def manage_topic(topic_id):
    topic = _topic(topic_id)
    now = {"pinned": bool(topic["pinned"]), "locked": bool(topic["locked"])}
    flip = request.form.get("flip")
    if flip not in now:
        abort(404)
    store.set_topic(db(), topic_id, **now | {flip: not now[flip]})
    return redirect(url_for("forum.topic", topic_id=topic_id), 303)


@bp.get("/admin/forum")
@admin_required
def queue():
    store.erase_old(db())
    return render_template("forum/queue.html", waiting=store.queue(db()), total=store.waiting(db()),
                           removed=store.removed(db()), notice=_notice(), keep_days=store.KEEP_DAYS)


@bp.get("/admin/forum/posts/<int:post_id>")
@admin_required
def judge(post_id):
    """The same decision, for a post nobody reported."""
    post = store.post(db(), post_id)
    if post is None:
        abort(404)
    reports = next((found for row, found in store.queue(db(), -1) if row["id"] == post_id), [])
    return render_template("forum/judge.html", post=post, reports=reports, notice=_notice())


@bp.post("/admin/forum/posts/<int:post_id>")
@admin_required
def decide(post_id):
    form, con = request.form, db()
    post = store.post(con, post_id)
    decision, reason = form.get("decision"), form.get("reason", "other")
    if post is None or decision not in ("keep", "remove") or reason not in REASONS:
        abort(404)
    done = store.decide(con, post_id, keep=decision == "keep", reason=REASONS[reason],
                        admin=g.user["username"], revision=form.get("revision", 0, type=int),
                        last_report=form.get("last_report", 0, type=int))
    if not done:
        return redirect(url_for("forum.judge", post_id=post_id, done="changed"), 303)
    if decision == "remove" and post["user_id"] is not None:
        _suspend(post["user_id"], form.get("suspend"))
    if not store.waiting(con):
        limits.clear(con, "forum:told")  # so the next one sends an email right away
    return redirect(url_for("forum.queue", done="kept" if decision == "keep" else "removed"), 303)


def _suspend(user_id: int, length: str | None) -> bool:
    who = accounts.user_by_id(db(), user_id)
    if length not in SUSPENSIONS or who is None or who["role"] == "admin":
        return False
    store.suspend(db(), user_id, None if length == "forever" else int(length))
    return True


@bp.route("/admin/forum/members/<int:user_id>", methods=["GET", "POST"])
@admin_required
def member(user_id):
    con, who = db(), accounts.user_by_id(db(), user_id)
    if who is None:
        abort(404)
    if request.method == "GET":
        return render_template("forum/member.html", member=who, posts=store.posts_by(con, user_id),
                               suspension=store.suspension(con, user_id), notice=_notice())
    action = request.form.get("action")
    if who["role"] == "admin":
        abort(404)
    if action == "suspend" and _suspend(user_id, request.form.get("suspend")):
        done = "suspended"
    elif action == "lift":
        store.lift(con, user_id)
        done = "lifted"
    elif action == "picture":
        accounts.set_picture(con, user_id, None)
        done = "picture"
    elif action == "username":
        accounts.set_username(con, user_id, f"member_{user_id}")
        done = "username"
    else:
        abort(404)
    return redirect(url_for("forum.member", user_id=user_id, done=done), 303)


def register(app: Flask) -> None:
    app.jinja_env.filters.update(ago=writing.ago, post_html=writing.render)
    # Only called for admins, in the menu.
    app.jinja_env.globals.update(forum_waiting=lambda: store.waiting(db()), forum_categories=CATEGORIES,
                                 forum_reasons=REASONS, forum_likely=_likely_reason,
                                 forum_suspensions=SUSPENSIONS,
                                 forum_longest={"title": LONGEST_TITLE, "post": LONGEST_POST,
                                                "details": LONGEST_DETAILS})
    app.register_blueprint(bp)
