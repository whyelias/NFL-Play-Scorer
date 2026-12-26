"""The forum: topics, replies, reports and the admin's review queue.

  routes.py  the pages
  store.py   topics, posts, reports and suspensions, in the accounts database
  text.py    turns what people typed into safe HTML

What gets held or refused is decided in web/wordfilter.py. How moderation works
is in the README under "Forum".
"""
from web.forum.routes import register

__all__ = ["register"]
