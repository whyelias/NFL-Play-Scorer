"""Accounts: sign-up, login, password reset, profiles and the admin role.

  settings.py   reads the configuration; accounts stay off until email is set up
  routes.py     the pages, and who is logged in
  store.py      the SQLite database
  passwords.py  password rules and hashing
  limits.py     limits on repeated tries
  mail.py       sends the emails
  pictures.py   turns an upload into a small, safe profile picture

How it hangs together is explained in the README under "Accounts".
"""
from web.accounts.routes import admin_required, db, login_required, register
from web.accounts.settings import Settings

__all__ = ["Settings", "admin_required", "db", "login_required", "register"]
