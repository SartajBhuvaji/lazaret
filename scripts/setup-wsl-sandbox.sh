#!/usr/bin/env bash
# Set up the Lazaret sandbox on Ubuntu (WSL2 or a Linux server):
# Docker Engine from Docker's apt repo, gVisor (runsc) from gVisor's apt repo,
# and runsc registered as a Docker runtime.
#
# Run as your normal user; it asks for your sudo password. Safe to run again.
# On WSL, keep Docker Desktop's WSL integration off for this distro.

set -euo pipefail

if [ "$(ps -p 1 -o comm=)" != "systemd" ]; then
    echo "systemd is not running as PID 1; enable it in /etc/wsl.conf ([boot] systemd=true) and restart WSL" >&2
    exit 1
fi

echo "== Docker Engine"
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin
sudo systemctl enable --now docker

# Lets you run docker without sudo. Note: membership of the docker group is
# equivalent to root on this machine.
sudo usermod -aG docker "$USER"

echo "== gVisor"
curl -fsSL https://gvisor.dev/archive.key | sudo gpg --dearmor --yes -o /usr/share/keyrings/gvisor-archive-keyring.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/gvisor-archive-keyring.gpg] https://storage.googleapis.com/gvisor/releases release main" \
    | sudo tee /etc/apt/sources.list.d/gvisor.list >/dev/null
sudo apt-get update
sudo apt-get install -y runsc

# Lazaret needs release-20261130.0 or later: older releases have a published escape
# to host root. It checks the version, and refuses to run on an older one.
runsc --version

# Adds the "runsc" runtime to /etc/docker/daemon.json, with DirectFS off: files are opened
# through gVisor's gofer instead of directly by the sandbox, which removes one link of
# that escape. Lazaret refuses a runtime registered without it. Re-running this line (and
# the runsc-monitor one below) updates an existing install.
sudo runsc install -- --directfs=false

echo "== Monitoring"
# A second runtime, runsc-monitor, reports what happens inside each container
# (programs started, connections, file opens) to a socket Lazaret listens on.
# Containers on this runtime refuse to start if nothing is listening.
here="$(cd "$(dirname "$0")" && pwd)"
sudo install -d -m 0755 /etc/lazaret
sudo install -m 0644 "$here/gvisor-trace.json" /etc/lazaret/gvisor-trace.json
sudo install -d -m 0750 -o "$USER" -g "$(id -gn)" /var/lib/lazaret
sudo runsc install --runtime=runsc-monitor -- --directfs=false --pod-init-config=/etc/lazaret/gvisor-trace.json
sudo systemctl restart docker

echo "== Check"
sudo docker info --format '{{json .Runtimes}}' | grep -q '"runsc"' && echo "runsc runtime: registered"
sudo docker run --rm --runtime=runsc hello-world >/dev/null && echo "hello-world under gVisor: ok"
# Inside gVisor the kernel version ends in -gvisor, not the host kernel's.
echo "kernel inside the sandbox: $(sudo docker run --rm --runtime=runsc alpine uname -r)"
sudo docker info --format '{{json .Runtimes}}' | grep -q '"runsc-monitor"' && echo "runsc-monitor runtime: registered"

echo
echo "Done. Run 'wsl --shutdown' from Windows (or log out and back in) so the docker group applies."
