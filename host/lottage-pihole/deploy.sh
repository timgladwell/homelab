#!/bin/bash
# Copies pihole.toml and site.conf to Lottage's Pi-hole, tests and restarts it.
# Lottage is hand-managed (docs/current-state/host-state.md): nothing else
# deploys these files.
#
#   host/lottage-pihole/deploy.sh [[user@]host]
#
# The target defaults to 10.2.1.2, with the user from your ssh config or your
# local username.
set -euo pipefail

target="${1:-10.2.1.2}"
dir="$(dirname "$0")"

scp "$dir/pihole.toml" "$dir/site.conf" "$target:/tmp/"

# -t gives sudo a terminal to ask for its password on; a file piped over ssh's
# stdin would be read as the password instead.
#
# site.conf is tested before pihole.toml is touched, because FTL reloads
# pihole.toml as soon as it changes, rereading site.conf with it: a bad
# site.conf would take Lottage's DNS down. On failure the live copy goes back.
# The backup sits in /tmp, not beside the file: dnsmasq reads every file in
# /etc/dnsmasq.d/, a .bak included. cp onto an existing file keeps its owner
# and mode.
ssh -t "$target" '
set -e
sudo cp /etc/dnsmasq.d/site.conf /tmp/site.conf.live
sudo cp /tmp/site.conf /etc/dnsmasq.d/site.conf
if ! sudo pihole-FTL --test; then
  sudo cp /tmp/site.conf.live /etc/dnsmasq.d/site.conf
  echo "site.conf failed the test: the live copy is restored, nothing restarted" >&2
  exit 1
fi
sudo cp /tmp/pihole.toml /etc/pihole/pihole.toml
sudo systemctl restart pihole-FTL
rm -f /tmp/site.conf /tmp/pihole.toml
echo "Deployed; pihole-FTL is $(systemctl is-active pihole-FTL)"
'
