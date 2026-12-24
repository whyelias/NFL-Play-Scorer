"""Limits on repeated tries, counted in the database so a restart doesn't reset them."""
from __future__ import annotations

import ipaddress
import time

from web.accounts.store import DAY, transaction

MINUTE, HOUR = 60, 3600


def allow(con, *rules: tuple[str, int, int]) -> bool:
    """Each rule is (key, most tries, seconds). Counts this try against all of
    them, or refuses it (uncounted) if any is used up. Tries are counted before
    the password is checked, so many at once can't slip through."""
    now = time.time()
    with transaction(con):
        con.execute("DELETE FROM tries WHERE at < ?", (now - DAY,))
        for key, most, seconds in rules:
            used = con.execute("SELECT COUNT(*) FROM tries WHERE key = ? AND at > ?",
                               (key, now - seconds)).fetchone()[0]
            if used >= most:
                return False
        con.executemany("INSERT INTO tries VALUES (?, ?)", [(key, now) for key, _, _ in rules])
    return True


def clear(con, *keys: str) -> None:
    con.executemany("DELETE FROM tries WHERE key = ?", [(key,) for key in keys])


def network(address: str | None) -> str:
    """One home usually has a whole IPv6 /64, so that counts as one visitor."""
    try:
        ip = ipaddress.ip_address(address or "")
    except ValueError:
        return "unknown"
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)
