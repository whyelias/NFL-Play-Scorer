"""The admin's tools for plays: write-ups, pictures and hand scores.

  routes.py  the admin pages, the pictures, and the file tuning reads
  store.py   what is saved, in the accounts database (so backups include it)

How the scores reach the weights is in the README under "Hand scoring".
"""
from web.editor.routes import register, saved_for_week

__all__ = ["register", "saved_for_week"]
