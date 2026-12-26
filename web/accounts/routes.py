"""The account pages, and who is logged in."""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from functools import wraps
from urllib.parse import urlencode

import click
from flask import (Blueprint, Flask, Response, abort, current_app, g, redirect, render_template,
                   request, url_for)

from web import wordfilter
from web.accounts import limits, passwords, pictures, store
from web.accounts.limits import HOUR, MINUTE
from web.accounts.settings import Settings

bp = Blueprint("accounts", __name__)
EMAIL = re.compile(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[a-z0-9-]+(\.[a-z0-9-]+)+")
USERNAME = re.compile(r"[A-Za-z0-9_]{3,20}")
RESERVED = ("admin", "moderator", "picklescores", "official")  # only an admin may use these
SAVED = {"username": "Your username is changed.", "picture": "Your picture is saved.",
         "no-picture": "Your picture is removed.",
         "password": "Your password is changed. Your other devices are logged out."}
TOO_MANY = "Too many tries. Wait a while, then try again."


def settings() -> Settings:
    return current_app.extensions["accounts"]


def db() -> sqlite3.Connection:
    if "accounts_db" not in g:
        g.accounts_db = store.connect(settings().database)
    return g.accounts_db


# Who is logged in

def _cookie() -> str:
    # Browsers only accept a __Host- cookie over HTTPS and from this exact site.
    return "__Host-session" if settings().https else "session"


def _log_in(user_id: int, target: str) -> Response:
    if old := request.cookies.get(_cookie()):
        store.end_session(db(), old)
    g.new_session = store.start_session(db(), user_id)
    return redirect(target, 303)


def _local(path: str | None) -> str | None:
    """Only paths on this site, so a link to our login can't send people elsewhere."""
    if path and re.fullmatch(r"/(?![/\\])[\x21-\x5b\x5d-\x7e]*", path):
        return path
    return None


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            back = request.full_path.rstrip("?") if request.method == "GET" else None
            return redirect(url_for("accounts.login", next=back), 303)
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @login_required
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user["role"] != "admin":
            abort(404)  # don't show that the page exists
        return view(*args, **kwargs)
    return wrapped


def _before():
    g.user = None
    if request.endpoint == "static" or request.endpoint == "healthz":
        return
    # Another site can make a visitor's browser send a form here, and the browser
    # would attach their login. Browsers say where a form came from, so refuse those.
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        came_from = request.headers.get("Sec-Fetch-Site")
        if came_from is not None:
            same = came_from == "same-origin"
        else:  # older browsers
            same = request.headers.get("Origin") == settings().site_url
        if not same:
            abort(403)
    if code := request.cookies.get(_cookie()):
        g.user, renewed = store.session_user(db(), code)
        if renewed:
            g.new_session = code


def _after(resp: Response) -> Response:
    if settings().https:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000"
    if code := g.get("new_session"):
        resp.set_cookie(_cookie(), code, max_age=store.SESSION_DAYS * store.DAY, path="/",
                        secure=settings().https, httponly=True, samesite="Lax")
    elif g.get("log_out"):
        resp.delete_cookie(_cookie(), path="/", secure=settings().https, httponly=True, samesite="Lax")
    if resp.mimetype == "text/html":  # every page shows who is logged in
        private = g.get("user") or request.blueprint == "accounts" or "Set-Cookie" in resp.headers
        resp.headers["Cache-Control"] = "no-store" if private else "no-cache"
    return resp


def _close(_error):
    if con := g.pop("accounts_db", None):
        con.close()


# Helpers for the pages

def _page(name: str, status: int = 200, **values):
    return render_template(f"accounts/{name}.html", **values), status


def _message(heading: str, *lines: str, status: int = 200):
    return _page("message", status, heading=heading, lines=lines)


def _email_field() -> str | None:
    email = request.form.get("email", "").strip().lower()
    return email if len(email) <= 254 and EMAIL.fullmatch(email) else None


def _username_problem(username: str, admin: bool = False) -> str | None:
    if not USERNAME.fullmatch(username):
        return "Usernames are 3 to 20 letters, numbers or underscores."
    if not admin and any(word in username.lower().replace("_", "") for word in RESERVED):
        return "That username is reserved. Pick another one."
    if wordfilter.bad_username(username):
        return "That username isn't allowed. Pick another one."
    return None


def _visitor() -> str:
    return limits.network(request.remote_addr)


def _may_email(email: str) -> bool:
    return limits.allow(db(), (f"mail:to:{email}", 3, HOUR), (f"mail:from:{_visitor()}", 10, HOUR),
                        ("mail:all", settings().emails_per_day, store.DAY))


def _link(endpoint: str, code: str) -> str:
    return f"{settings().site_url}{url_for(endpoint)}?{urlencode({'code': code})}"


def _password_changed(user) -> None:
    settings().mailer.send(
        user["email"], "Your Picklescores password was changed",
        f"Hi {user['username']},\n\nYour Picklescores password was just changed, and your other devices "
        "were logged out.\n\nIf this wasn't you, set a new password now:\n"
        f"{settings().site_url}{url_for('accounts.forgot')}\n")


def _confirmed(password: str) -> tuple[str, int] | None:
    """Asks for the password again before a big change. The problem, or None."""
    key = f"confirm:{g.user['id']}"
    if not limits.allow(db(), (key, 10, HOUR)):
        return TOO_MANY, 429
    if not passwords.matches(g.user["password_hash"], password):
        return "Your current password isn't right.", 400
    limits.clear(db(), key)
    return None


# Signing up. The email address is confirmed first and the account is made after,
# so nobody can sign up with, or hold on to, an address that isn't theirs.

@bp.route("/signup", methods=["GET", "POST"])
def signup():
    if g.user:
        return redirect(url_for("accounts.account"))
    if request.method == "GET":
        return _page("signup")
    email = _email_field()
    if email is None:
        return _page("signup", 400, error="That doesn't look like an email address.")
    if not _may_email(email):
        return _page("signup", 429, error=TOO_MANY)
    # The page is the same either way, so it doesn't reveal who has an account.
    if store.user_by_email(db(), email):
        settings().mailer.send(
            email, "You already have a Picklescores account",
            "Someone, probably you, tried to sign up with this address, but it already has an account.\n\n"
            f"Log in: {settings().site_url}{url_for('accounts.login')}\n"
            f"Forgot your password: {settings().site_url}{url_for('accounts.forgot')}\n\n"
            "If it wasn't you, you can ignore this email.\n")
    else:
        code = store.create_link(db(), "signup", email)
        settings().mailer.send(
            email, "Finish your Picklescores account",
            f"Open this link to pick your username and password:\n\n{_link('accounts.finish', code)}\n\n"
            "It works for 24 hours. If you didn't sign up, you can ignore this email.\n")
    return _message("Check your email", f"We sent a link to {email}. Open it to finish your account.",
                    "Nothing there after a few minutes? Look in your spam folder.")


def _dead_link(again: str):
    return _page("message", 400, heading="This link doesn't work anymore",
                 lines=["It was already used or it's too old."], action=(url_for(again), "Get a new link"))


@bp.route("/signup/finish", methods=["GET", "POST"])
def finish():
    code = request.values.get("code", "")
    email = store.link_email(db(), "signup", code)
    if email is None:
        return _dead_link("accounts.signup")
    if request.method == "GET":  # opening the link doesn't use it up: mail scanners open links too
        return _page("finish", code=code, email=email)
    username, password = request.form.get("username", "").strip(), request.form.get("password", "")
    error = _username_problem(username) or passwords.problem(password, username, email.split("@")[0])
    status = 400
    if not error and not limits.allow(db(), (f"finish:{_visitor()}", 20, HOUR)):
        error, status = TOO_MANY, 429
    if not error:
        try:
            user_id = store.finish_signup(db(), code, username, passwords.make_hash(password))
            if user_id is None:
                return _dead_link("accounts.signup")
            return _log_in(user_id, url_for("accounts.account"))
        except store.Taken as taken:
            if taken.args[0] == "email":
                return _dead_link("accounts.signup")
            error = "That username is taken. Pick another one."
    return _page("finish", status, code=code, email=email, username=username, error=error)


# Logging in and out

@bp.route("/login", methods=["GET", "POST"])
def login():
    after = _local(request.values.get("next"))
    if g.user:
        return redirect(after or url_for("accounts.account"))
    if request.method == "GET":
        return _page("login", next=after)
    email = request.form.get("email", "").strip().lower()[:254]
    password, visitor = request.form.get("password", ""), _visitor()
    # Few tries per visitor, and more in total, so a stranger's wrong guesses
    # rarely lock the owner out. A password reset always gets them back in.
    pair, everyone = f"login:{email}:{visitor}", f"login:{email}"
    if not limits.allow(db(), (pair, 5, 15 * MINUTE), (f"login:from:{visitor}", 30, 15 * MINUTE),
                        (everyone, 50, HOUR)):
        return _page("login", 429, next=after, email=email,
                     error="Too many tries. Wait 15 minutes, or reset your password.")
    user = store.user_by_email(db(), email)
    if not passwords.matches(user["password_hash"] if user else None, password):
        return _page("login", 400, next=after, email=email, error="That email and password don't match.")
    limits.clear(db(), pair, everyone)
    if passwords.outdated(user["password_hash"]):
        store.upgrade_hash(db(), user["id"], passwords.make_hash(password))
    return _log_in(user["id"], after or "/")


@bp.post("/logout")
def logout():
    if code := request.cookies.get(_cookie()):
        store.end_session(db(), code)
    g.user, g.new_session, g.log_out = None, None, True
    return redirect("/", 303)


# Forgotten passwords

@bp.route("/forgot", methods=["GET", "POST"])
def forgot():
    if request.method == "GET":
        return _page("forgot")
    email = _email_field()
    if email is None:
        return _page("forgot", 400, error="That doesn't look like an email address.")
    if not _may_email(email):
        return _page("forgot", 429, error=TOO_MANY)
    if store.user_by_email(db(), email):
        code = store.create_link(db(), "reset", email)
        settings().mailer.send(
            email, "Reset your Picklescores password",
            f"Open this link to set a new password:\n\n{_link('accounts.reset', code)}\n\n"
            "It works for 1 hour. If you didn't ask for it, you can ignore this email.\n")
    return _message("Check your email", f"If {email} has an account, we sent it a link to set a new password.",
                    "Nothing there after a few minutes? Look in your spam folder.")


@bp.route("/reset", methods=["GET", "POST"])
def reset():
    code = request.values.get("code", "")
    email = store.link_email(db(), "reset", code)
    user = email and store.user_by_email(db(), email)
    if not user:
        return _dead_link("accounts.forgot")
    if request.method == "GET":
        return _page("reset", code=code)
    password = request.form.get("password", "")
    if error := passwords.problem(password, user["username"], email.split("@")[0]):
        return _page("reset", 400, code=code, error=error)
    if not limits.allow(db(), (f"finish:{_visitor()}", 20, HOUR)):
        return _page("reset", 429, code=code, error=TOO_MANY)
    user = store.finish_reset(db(), code, passwords.make_hash(password))
    if not user:
        return _dead_link("accounts.forgot")
    limits.clear(db(), f"login:{email}", f"login:{email}:{_visitor()}")
    _password_changed(user)
    return _log_in(user["id"], url_for("accounts.account", saved="password"))


# Your account

def _account(error: str | None = None, status: int = 200):
    return _page("account", status, error=error, saved=SAVED.get(request.args.get("saved")))


def _saved(what: str):
    return redirect(url_for("accounts.account", saved=what), 303)


@bp.get("/account")
@login_required
def account():
    return _account()


@bp.post("/account/username")
@login_required
def change_username():
    username = request.form.get("username", "").strip()
    if error := _username_problem(username, admin=g.user["role"] == "admin"):
        return _account(error, 400)
    if not limits.allow(db(), (f"username:{g.user['id']}", 5, store.DAY)):
        return _account("You've changed your username a lot today. Try again tomorrow.", 429)
    try:
        store.set_username(db(), g.user["id"], username)
    except store.Taken:
        return _account("That username is taken. Pick another one.", 400)
    return _saved("username")


@bp.post("/account/picture")
@login_required
def change_picture():
    if "remove" in request.form:
        store.set_picture(db(), g.user["id"], None)
        return _saved("no-picture")
    upload = request.files.get("picture")
    if not upload:
        return _account("Choose a picture first.", 400)
    if not limits.allow(db(), (f"picture:{g.user['id']}", 20, HOUR)):
        return _account(TOO_MANY, 429)
    try:
        store.set_picture(db(), g.user["id"], pictures.shrink(upload.stream))
    except pictures.BadPicture as error:
        return _account(str(error), 400)
    return _saved("picture")


@bp.post("/account/password")
@login_required
def change_password():
    password = request.form.get("password", "")
    if bad := _confirmed(request.form.get("current", "")):
        return _account(*bad)
    if error := passwords.problem(password, g.user["username"], g.user["email"].split("@")[0]):
        return _account(error, 400)
    store.set_password(db(), g.user["id"], passwords.make_hash(password))
    _password_changed(g.user)
    return _log_in(g.user["id"], url_for("accounts.account", saved="password"))


@bp.post("/account/delete")
@login_required
def delete():
    if bad := _confirmed(request.form.get("current", "")):
        return _account(*bad)
    store.delete_user(db(), g.user["id"])
    g.user, g.new_session, g.log_out = None, None, True
    return _message("Your account is deleted", "Your email address, username and picture are gone from the site.",
                    "Forum posts you left up now show \"Deleted account\" instead of your name.")


@bp.get("/pictures/<key>")
def picture(key):
    data = store.picture(db(), key)
    if data is None:
        abort(404)
    return Response(data, mimetype="image/webp",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


# Admin

@bp.get("/admin/members")
@admin_required
def members():
    total, newest = store.members(db())
    return _page("members", total=total, members=newest)


@bp.cli.command("set-role")
@click.argument("email")
@click.argument("role", type=click.Choice(["admin", "user"]))
def set_role(email, role):
    """Make an account an admin, or an ordinary user again."""
    con = store.connect(settings().database)
    if not store.set_role(con, email.strip().lower(), role):
        raise click.ClickException("No account has that email address. Sign up on the site first.")
    click.echo(f"{email} now has the role: {role}")


@bp.cli.command("test-email")
@click.argument("email")
def test_email(email):
    """Send a test email, showing any problem."""
    try:
        settings().mailer.send_now(email, "Picklescores test email",
                                   "If you can read this, Picklescores can send email.\n")
    except Exception as error:
        raise click.ClickException(f"Not sent. {type(error).__name__}: {error}")
    click.echo("Sent. Check the inbox, and the spam folder.")


def register(app: Flask, config: Settings) -> None:
    store.prepare(config.database)
    app.extensions["accounts"] = config
    app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024
    app.before_request(_before)
    app.after_request(_after)
    app.teardown_appcontext(_close)
    app.context_processor(lambda: {"user": g.get("user")})
    app.jinja_env.filters["day"] = lambda at: f"{datetime.fromtimestamp(at, timezone.utc):%B %-d, %Y}"
    app.register_blueprint(bp)

    @app.errorhandler(403)
    def refused(_):
        return _message("That didn't go through", "Go back to the page, reload it and try again.", status=403)

    @app.errorhandler(413)
    def too_big(_):
        return _message("That file is too big", "Pick a picture smaller than 12 MB.", status=413)
