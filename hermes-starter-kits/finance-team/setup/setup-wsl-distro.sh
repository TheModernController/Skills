#!/usr/bin/env bash
# One-time setup of a dedicated WSL distro for the finance team. Run as root, inside the NEW distro:
#   bash setup/setup-wsl-distro.sh [username]        (default username: finance)
# It creates a normal user, installs Docker Engine from Docker's official apt repository,
# copies this kit to /home/<user>/finance-team, and switches off Windows access for this distro
# (no Windows drives, no launching Windows programs). Restart the distro afterwards.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run as root: wsl -d <distro> -u root -- bash $0" >&2; exit 1; }
user="${1:-finance}"
kit_src="$(cd "$(dirname "$0")/.." && pwd)"

id "$user" >/dev/null 2>&1 || useradd -m -s /bin/bash "$user"

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y ca-certificates curl
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
. /etc/os-release
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" > /etc/apt/sources.list.d/docker.list
apt-get update -y
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
usermod -aG docker "$user"   # note: Docker access is root-equivalent inside this distro

dest="/home/$user/finance-team"
if [ ! -d "$dest" ]; then
  cp -r "$kit_src" "$dest"
  chown -R "$user:$user" "$dest"
fi

cat > /etc/wsl.conf <<CONF
[boot]
systemd=true

[user]
default=$user

[automount]
enabled=false
mountFsTab=false

[interop]
enabled=false
appendWindowsPath=false
CONF

echo
echo "Done: $(docker --version)"
echo "Kit copied to $dest"
echo "Now restart this distro from PowerShell:  wsl --terminate <distro-name>"
