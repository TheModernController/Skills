#!/usr/bin/env bash
# Stores your Anthropic API key for one bot, or all of them, without showing it.
#   setup/enter-key.sh analyst        (or: all)
# The key is typed at a hidden prompt and written to state/<bot>/.env with
# permissions 600. It is never printed, logged or passed on the command line.
set -euo pipefail
target="${1:?usage: setup/enter-key.sh analyst|auditor|assistant|all}"
kit="$(cd "$(dirname "$0")/.." && pwd)"
case "$target" in
  all) bots=(analyst auditor assistant) ;;
  analyst|auditor|assistant) bots=("$target") ;;
  *) echo "unknown bot: $target" >&2; exit 1 ;;
esac
umask 077
printf 'Paste your Anthropic API key, then press Enter (nothing will appear): ' >&2
IFS= read -rs key; printf '\n' >&2
key="${key//[$'\t\r\n ']/}"
case "$key" in
  sk-ant-*) ;;
  *) echo "That doesn't look like an Anthropic API key (it should start with sk-ant-). Nothing was saved." >&2; exit 1 ;;
esac
save() {  # save <dir> <label>: replace the key line in <dir>/.env, keeping every other line
  local dir="$1" f="$1/.env" tmp
  tmp="$(mktemp "$dir/.env.XXXXXX")"
  if [ -f "$f" ]; then grep -v '^ANTHROPIC_API_KEY=' "$f" > "$tmp" || true; fi
  printf 'ANTHROPIC_API_KEY=%s\n' "$key" >> "$tmp"
  chmod 600 "$tmp"; mv "$tmp" "$f"
  echo "saved for $2 (permissions 600, ${#key} characters)" >&2
}
for bot in "${bots[@]}"; do
  dir="$kit/state/$bot"
  [ -d "$dir" ] || { echo "state/$bot doesn't exist yet: run setup/team.sh setup first" >&2; continue; }
  save "$dir" "$bot: state/$bot/.env"
  # Each bot also runs as a named Hermes profile (so the browser tab shows its name); it has its own .env.
  for p in "$dir"/profiles/*/; do
    [ -d "$p" ] && save "${p%/}" "$bot: state/$bot/profiles/$(basename "$p")/.env"
  done
done
unset key
