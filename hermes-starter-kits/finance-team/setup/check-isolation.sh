#!/usr/bin/env bash
# Checks that this distro and a running bot container are isolated as the kit intends.
#   bash setup/check-isolation.sh [container-name]     (default: <KIT_PROJECT_NAME>-analyst-1, from docker/.env)
kit="$(cd "$(dirname "$0")/.." && pwd)"
project="$(grep -s '^KIT_PROJECT_NAME=' "$kit/docker/.env" | cut -d= -f2)"
c="${1:-${project:-hermes-finance}-analyst-1}"
pass=0; fail=0
ok()  { echo "PASS  $1"; pass=$((pass+1)); }
bad() { echo "FAIL  $1"; fail=$((fail+1)); }

echo "== This distro"
if findmnt -t 9p,drvfs -n -o TARGET | grep -q '^/mnt/'; then bad "a Windows drive is mounted under /mnt"; else ok "no Windows drives mounted"; fi
grep -A2 '^\[interop\]' /etc/wsl.conf | grep -q 'enabled=false' && ok "Windows-program launching switched off in /etc/wsl.conf" || bad "interop not switched off in /etc/wsl.conf"
systemctl is-active --quiet docker && ok "Docker is running" || bad "Docker is not running"

echo "== Container $c"
if ! docker inspect "$c" >/dev/null 2>&1; then echo "container not found; start it first (docker compose up -d analyst)"; exit 1; fi
[ "$(docker inspect "$c" --format '{{.HostConfig.Privileged}}')" = false ] && ok "not privileged" || bad "privileged"
# The only published port is the bot's Webapp, and only on 127.0.0.1 (this PC). Nothing on 0.0.0.0.
binds="$(docker inspect "$c" --format '{{range $p, $b := .HostConfig.PortBindings}}{{range $b}}{{.HostIp}} {{end}}{{end}}')"
if [ -z "$binds" ]; then ok "no published ports"
elif ! echo "$binds" | tr ' ' '\n' | grep -v '^$' | grep -qv '^127\.0\.0\.1$'; then ok "Webapp published on 127.0.0.1 only (this PC)"
else bad "a port is published beyond 127.0.0.1: $binds"; fi
root="$(docker inspect "$c" --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^HERMES_DASHBOARD_FILES_ROOT=' | cut -d= -f2)"
case "$root" in /workspace/*) ok "Webapp file browser locked to $root (not the folder holding the key)" ;; *) bad "Webapp file browser not locked to the bot's work folder" ;; esac
docker inspect "$c" --format '{{range .Mounts}}{{.Source}}{{println}}{{end}}' | grep -q 'docker.sock' && bad "Docker socket mounted" || ok "no Docker socket"
docker inspect "$c" --format '{{.HostConfig.SecurityOpt}}' | grep -q 'no-new-privileges' && ok "no-new-privileges set" || bad "no-new-privileges missing"
docker exec -u hermes "$c" sh -c 'for p in /mnt/c /root/.claude /opt/data/home/.claude /var/run/docker.sock; do [ -e "$p" ] && exit 1; done; exit 0' && ok "no Windows paths, login folders or socket inside" || bad "something unexpected is visible inside"
[ "$(docker exec -u hermes "$c" sh -c 'grep CapEff /proc/self/status | cut -f2')" = 0000000000000000 ] && ok "bot process has no Linux capabilities" || bad "bot process has capabilities"
for d in /workspace/company /workspace/approvals /workspace/kit/scripts /workspace/team; do
  docker exec -u hermes "$c" sh -c "[ -d $d ]" 2>/dev/null || continue
  docker exec -u hermes "$c" sh -c "touch $d/.w 2>/dev/null" && { bad "$d is writable"; docker exec -u hermes "$c" rm -f "$d/.w"; } || ok "$d is read-only"
done
bot="$(docker inspect "$c" --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^FAS_BOT=' | cut -d= -f2)"
if [ -n "$bot" ]; then
  docker exec -u hermes "$c" sh -c "echo x >> /workspace/$bot/AGENTS.md 2>/dev/null || rm -f /workspace/$bot/AGENTS.md 2>/dev/null" \
    && bad "the bot can change its own starting context (AGENTS.md)" || ok "the bot's starting context (AGENTS.md) is read-only to it"
  docker exec -u hermes "$c" sh -c '[ -e /run/fas-secrets ] || ls /workspace/team 2>/dev/null | grep -q google' \
    && bad "the Google credential is visible to the bot" || ok "no Google credential visible to the bot"
fi
k="${project:-hermes-finance}-keeper-1"
if docker inspect "$k" >/dev/null 2>&1 && [ "$(docker inspect -f '{{.State.Running}}' "$k")" = true ]; then
  echo "== Keeper $k"
  [ -z "$(docker inspect "$k" --format '{{range $p, $b := .HostConfig.PortBindings}}{{$p}}{{end}}')" ] && ok "keeper publishes no ports" || bad "keeper publishes a port"
  docker exec "$k" sh -c 'env | grep -q ANTHROPIC || grep -rqs "sk-ant-" /workspace/team /run/fas-secrets' \
    && bad "an Anthropic key is visible to the keeper" || ok "no Anthropic key in the keeper"
  [ "$(docker inspect "$k" --format '{{.HostConfig.ReadonlyRootfs}}')" = true ] && ok "keeper's own filesystem is read-only" || bad "keeper's filesystem is writable"
  for d in /workspace/company /workspace/approvals /workspace/inbox /workspace/review/analyst; do
    docker exec "$k" sh -c "touch $d/.w 2>/dev/null" && { bad "keeper can write $d"; docker exec "$k" rm -f "$d/.w"; } || ok "keeper reads $d only"
  done
fi
docker exec -u hermes "$c" sh -c '[ -e /workspace/answer-key ] || [ -e /answer-key ]' && bad "answer key visible to the bot" || ok "answer key not visible to the bot"
v=$(docker exec -u hermes "$c" hermes config get auth.adopt_external_logins 2>/dev/null | tail -1)
[ "$v" = false ] && ok "Hermes won't borrow other tools' logins" || bad "auth.adopt_external_logins is '$v'"
echo "== $pass passed, $fail failed"
[ "$fail" = 0 ]
