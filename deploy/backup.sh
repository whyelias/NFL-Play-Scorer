#!/bin/bash
# Runs nightly on the server (playscore-backup.timer). Copies the accounts
# database, encrypts it and uploads it to Azure Blob Storage. The server only
# holds the public key and may only add files, so someone who breaks in can't
# read or delete older backups.
set -euo pipefail

DATABASE=${PLAYSCORE_DATABASE:-/var/lib/playscore/accounts.db}

main() {
  if [ -z "${BACKUP_PUBLIC_KEY:-}" ] || [ -z "${BACKUP_URL:-}" ]; then
    echo "Backups are off until /etc/playscore-backup.env is filled in."
    exit 0
  fi
  [ -f "$DATABASE" ] || { echo "No accounts yet, so nothing to back up."; exit 0; }
  umask 077
  work=$(mktemp -d)  # global, so the trap still sees it
  trap 'rm -rf "$work"' EXIT
  # SQLite's own backup, so a write in the middle can't damage the copy.
  python3 -I - "$DATABASE" "$work/accounts.db" <<'PY'
import sqlite3, sys
source, copy = (sqlite3.connect(path) for path in sys.argv[1:])
source.backup(copy)
assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
copy.close()
PY
  age -r "$BACKUP_PUBLIC_KEY" -o "$work/accounts.db.age" "$work/accounts.db"
  local name
  name=accounts-$(date -u +%Y-%m-%dT%H%M%SZ).db.age
  # The URL is a secret, so it goes in through a pipe and not the command line.
  printf 'url = "%s"\n' "${BACKUP_URL%%\?*}/$name?${BACKUP_URL#*\?}" |
    curl -fsS --retry 3 -K - -T "$work/accounts.db.age" -H "x-ms-blob-type: BlockBlob"
  echo "Uploaded $name"
}
main "$@"
