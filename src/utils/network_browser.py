# -*- coding: utf-8 -*-
from __future__ import annotations

import subprocess


def enumerate_network_hosts(timeout_sec: int = 2) -> list[str]:
    """Best-effort parse of `net view` host list."""
    try:
        cp = subprocess.run(
            ["cmd", "/c", "net view"],
            capture_output=True,
            text=True,
            timeout=max(1, int(timeout_sec)),
            encoding="utf-8",
            errors="ignore",
        )
    except Exception:
        return []
    lines = (cp.stdout or "").splitlines()
    hosts: list[str] = []
    for line in lines:
        s = line.strip()
        if not s.startswith("\\\\"):
            continue
        token = s.split()[0].strip()
        if token and token not in hosts:
            hosts.append(token)
    return hosts[:128]


def enumerate_network_shares(host_unc: str, timeout_sec: int = 2) -> list[str]:
    """List shares from a UNC host path like `\\\\MACHINE`."""
    host_unc = (host_unc or "").strip()
    if not host_unc.startswith("\\\\"):
        return []
    try:
        cp = subprocess.run(
            ["cmd", "/c", "net view", host_unc],
            capture_output=True,
            text=True,
            timeout=max(1, int(timeout_sec)),
            encoding="utf-8",
            errors="ignore",
        )
    except Exception:
        return []
    lines = (cp.stdout or "").splitlines()
    shares: list[str] = []
    for line in lines:
        s = line.strip()
        if not s or s.startswith("---") or s.startswith("共享名") or s.startswith("Share name"):
            continue
        parts = s.split()
        if not parts:
            continue
        name = parts[0].strip()
        if not name or name in ("命令", "The", "注释"):
            continue
        unc = host_unc.rstrip("\\") + "\\" + name
        if unc not in shares:
            shares.append(unc)
    return shares[:256]

