"""Configuration, from environment variables. On the server they come from
/etc/playscore.env, which is never in git."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from web.accounts.mail import ConsoleMailer, SmtpMailer

ROOT = Path(__file__).resolve().parents[2]
REQUIRED = ("PLAYSCORE_SITE_URL", "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM")
log = logging.getLogger(__name__)


@dataclass
class Settings:
    site_url: str  # such as https://example.com; links in emails start with it
    database: Path
    mailer: object
    emails_per_day: int = 90  # below Resend's free limit of 100

    @property
    def https(self) -> bool:
        return self.site_url.startswith("https://")


def from_env(debug: bool) -> Settings | None:
    """None means accounts are off."""
    # systemd sets STATE_DIRECTORY to /var/lib/playscore.
    database = Path(os.environ.get("STATE_DIRECTORY") or ROOT / "data") / "accounts.db"
    values = {name: os.environ.get(name, "").strip() for name in REQUIRED}
    missing = [name for name, value in values.items() if not value]
    if not missing:
        url = values["PLAYSCORE_SITE_URL"].rstrip("/")
        if not debug and not url.startswith("https://"):
            log.warning("Accounts are off: PLAYSCORE_SITE_URL must start with https://")
            return None
        mailer = SmtpMailer(values["SMTP_HOST"], int(os.environ.get("SMTP_PORT") or 587),
                            values["SMTP_USER"], values["SMTP_PASSWORD"], values["MAIL_FROM"])
        return Settings(url, database, mailer, int(os.environ.get("EMAILS_PER_DAY") or 90))
    if debug:  # local preview: emails are printed in the terminal
        return Settings(values["PLAYSCORE_SITE_URL"].rstrip("/") or "http://localhost:5000",
                        database, ConsoleMailer())
    log.warning("Accounts are off until these are set: %s", ", ".join(missing))
    return None
