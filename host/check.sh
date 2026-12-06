#!/usr/bin/env bash
# Phase 0 checks, run on a box after setup.sh, direct-link.sh and a reboot.
echo "cmdline:   $(grep -oE '(amd_iommu|amdgpu\.gttsize|ttm\.pages_limit)=[^ ]+' /proc/cmdline | tr '\n' ' ')"
pages=$(cat /sys/module/ttm/parameters/pages_limit 2>/dev/null || echo 0)
echo "ttm limit: $(( pages * 4 / 1024 / 1024 )) GiB GPU-addressable"
for d in /dev/kfd /dev/dri/renderD*; do
  [[ -e "$d" ]] && echo "device:    $d $(stat -c %A "$d")" || echo "device:    $d missing"
done
for h in castor-link pollux-link; do
  if ping -c1 -W1 "$h" >/dev/null 2>&1; then echo "link:      $h ok"; else echo "link:      $h unreachable"; fi
done
kdump=$(systemctl is-enabled kdump-tools 2>/dev/null) || true
echo "on crash:  reboot after $(cat /proc/sys/kernel/panic)s (want 10), kdump ${kdump:-absent}, crashkernel $(grep -q crashkernel= /proc/cmdline && echo reserved || echo none)"
echo "watchdog:  $(cat /sys/class/watchdog/watchdog0/identity 2>/dev/null || echo none) $(cat /sys/class/watchdog/watchdog0/state 2>/dev/null) (want active), timeout $(cat /sys/class/watchdog/watchdog0/timeout 2>/dev/null)s"
echo "oom first: llm container oom_score_adj=$(docker inspect llm --format '{{.HostConfig.OomScoreAdj}}' 2>/dev/null || echo '?') (want 1000)"
if tailscale status >/dev/null 2>&1; then echo "tailscale: up"; else echo "tailscale: not up"; fi
