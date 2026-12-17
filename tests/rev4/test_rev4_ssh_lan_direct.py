"""R9 S1: the ``lan_direct`` socat relay on the hub only accepts the SSH client's address.

The remote command runs under ``/bin/sh`` with a fake ``socat`` that prints its arguments, so
the shell logic that picks the allowed address is tested as the hub would run it.
"""
from __future__ import annotations

import stat
import subprocess
from pathlib import Path

import pytest

from unihome.transports.central_mips.ssh_bridge import lan_direct_command


def _run(tmp_path: Path, ssh_client: str | None) -> subprocess.CompletedProcess[str]:
    fake = tmp_path / "socat"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin"}
    if ssh_client is not None:
        env["SSH_CLIENT"] = ssh_client
    return subprocess.run(["/bin/sh", "-c", lan_direct_command(18889, 1883)],
                          env=env, capture_output=True, text=True, timeout=10)


@pytest.mark.parametrize(("client", "allowed"), [
    ("10.0.0.5 52344 22", "10.0.0.5/32"),
    ("::ffff:10.0.0.5 52344 22", "10.0.0.5/32"),        # IPv4 client on a dual-stack sshd
    ("fd00::5 52344 22", "[fd00::5]/128"),
])
def test_relay_listens_only_for_the_ssh_client(tmp_path, client, allowed):
    res = _run(tmp_path, client)
    assert res.returncode == 0, res.stderr
    proto = "TCP6-LISTEN" if allowed.startswith("[") else "TCP-LISTEN"
    assert res.stdout.splitlines() == [
        f"{proto}:18889,reuseaddr,fork,nodelay,range={allowed}",
        "TCP:127.0.0.1:1883,nodelay",
    ]


@pytest.mark.parametrize("client", [None, ""])
def test_no_client_address_means_no_relay(tmp_path, client):
    res = _run(tmp_path, client)
    assert res.returncode == 97 and res.stdout == ""


def test_relay_ports_are_validated():
    with pytest.raises(ValueError):
        lan_direct_command(0, 1883)
    with pytest.raises(ValueError):
        lan_direct_command(18889, 70000)
