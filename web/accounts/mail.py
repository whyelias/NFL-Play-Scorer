"""Sends email through a provider's SMTP server, in the background, so a page
never waits for it and its timing doesn't reveal whether an account exists."""
from __future__ import annotations

import logging
import smtplib
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage

log = logging.getLogger(__name__)
TRIES, PAUSE = 3, 5  # seconds between tries


class SmtpMailer:
    def __init__(self, host: str, port: int, user: str, password: str, sender: str):
        self.host, self.port, self.user, self.password, self.sender = host, port, user, password, sender
        self._queue = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mail")

    def send(self, to: str, subject: str, body: str) -> None:
        self._queue.submit(self._deliver, to, subject, body)

    def _deliver(self, to: str, subject: str, body: str) -> None:
        for attempt in range(1, TRIES + 1):
            try:
                return self.send_now(to, subject, body)
            except Exception as error:
                # Only the kind of error: the full text can include the address.
                log.error("Email not sent (try %d of %d): %s", attempt, TRIES, type(error).__name__)
                if attempt < TRIES:
                    time.sleep(PAUSE)

    def send_now(self, to: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = self.sender, to, subject
        message.set_content(body)
        secure = ssl.create_default_context()
        if self.port in (465, 2465):  # encrypted from the start
            server = smtplib.SMTP_SSL(self.host, self.port, timeout=20, context=secure)
        else:
            server = smtplib.SMTP(self.host, self.port, timeout=20)
        with server:
            if not isinstance(server, smtplib.SMTP_SSL):
                server.starttls(context=secure)  # raises if the server can't encrypt
            server.login(self.user, self.password)
            server.send_message(message)


class ConsoleMailer:
    """For the local preview."""

    def send(self, to: str, subject: str, body: str) -> None:
        print(f"\n--- email to {to} ---\nSubject: {subject}\n\n{body}\n---\n", flush=True)

    send_now = send
