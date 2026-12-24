#!/bin/bash
# Runs on the server every two minutes (playscore-update.timer). Fetches the
# latest code (master) and scores (site-data) from GitHub. If new code doesn't
# start, puts the previous version back and waits for the next commit.
set -euo pipefail

ROOT=${PLAYSCORE_ROOT:-/opt/playscore}
HEALTH_URL=${PLAYSCORE_HEALTH_URL:-http://127.0.0.1:8000/healthz}
APP=$ROOT/app

healthy() {
  curl -fsS --retry 10 --retry-delay 1 --retry-all-errors --max-time 5 -o /dev/null "$HEALTH_URL" 2>/dev/null
}

install_requirements() {  # from a commit, before switching to it
  git -C "$APP" show "$1:web/requirements.txt" > "$ROOT/requirements.txt"
  "$ROOT/venv/bin/pip" install -q --disable-pip-version-check -r "$ROOT/requirements.txt"
}

update_scores() {
  git -C "$APP" fetch -q --depth 1 origin site-data 2>/dev/null || return 0  # none published yet
  local new dir
  new=$(git -C "$APP" rev-parse FETCH_HEAD)
  dir=$ROOT/data/$new
  [ "$(readlink "$ROOT/data/current" || true)" = "$new" ] && return 0
  rm -rf "$dir" && mkdir -p "$dir"
  git -C "$APP" archive "$new" | tar -x -C "$dir"
  # Swap in one step, so no visitor sees half-copied files.
  ln -sfn "$new" "$ROOT/data/next" && mv -T "$ROOT/data/next" "$ROOT/data/current"
  find "$ROOT/data" -mindepth 1 -maxdepth 1 -type d ! -name "$new" -exec rm -rf {} +
  echo "Scores updated to $new"
}

update_code() {
  local old new
  git -C "$APP" fetch -q --depth 1 origin master
  old=$(git -C "$APP" rev-parse HEAD)
  new=$(git -C "$APP" rev-parse FETCH_HEAD)
  [ "$old" = "$new" ] && return 0
  [ "$(cat "$ROOT/bad-commit" 2>/dev/null || true)" = "$new" ] && return 0
  if git -C "$APP" diff --quiet "$old" "$new" -- web deploy; then
    git -C "$APP" reset -q --hard "$new"  # write-ups or scorer only: no restart needed
    echo "Files updated to $new"
    return 0
  fi
  install_requirements "$new"
  git -C "$APP" reset -q --hard "$new"
  if systemctl restart playscore && healthy; then
    echo "Site updated to $new"
    return 0
  fi
  echo "The site didn't start on $new; going back to $old" >&2
  echo "$new" > "$ROOT/bad-commit"
  install_requirements "$old"
  git -C "$APP" reset -q --hard "$old"
  systemctl restart playscore
  return 1
}

# In a function, so bash has read the whole script before git replaces this file.
main() {
  exec 9> "$ROOT/update.lock"
  flock -n 9 || exit 0
  update_scores
  update_code
}
main "$@"; exit
