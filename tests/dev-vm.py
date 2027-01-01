#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run a dev image and open SSH for the given key. Runs until it is killed.

Usage: mkosi --profile dev sandbox -- python3 tests/dev-vm.py IMAGE WORKDIR PUBLIC_KEY
Ports on localhost: 10022 SSH, 18125 agent, 18123 Home Assistant.
An existing disk in WORKDIR is reused. The VM has an empty second disk and a sound card.
"""
import signal
import subprocess
import sys
from pathlib import Path

from vm import VM

image, work, key = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]).read_text().strip()
second = work / "second.raw"
work.mkdir(parents=True, exist_ok=True)
if not (work / "disk.raw").exists():
    second.unlink(missing_ok=True)
subprocess.run(["truncate", "-s", "60G", second], check=True)
vm = VM(image, work, "60G", reuse=True, memory="8G", cpus=6, extra=(
    "-drive", f"if=none,id=second,format=raw,file={second},discard=unmap", "-device", "virtio-blk-pci,drive=second,serial=SECOND",
    "-audiodev", "none,id=sound", "-device", "intel-hda", "-device", "hda-duplex,audiodev=sound"), network=(
    "user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:10022-10.0.2.15:22,hostfwd=tcp:127.0.0.1:18125-10.0.2.15:8125,"
    "hostfwd=tcp:127.0.0.1:18123-10.0.2.15:80"))
signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # also stops QEMU
vm.start()
try:
    vm.login()
    vm.run(f"mkdir -pm700 /root/.ssh; echo '{key}' > /root/.ssh/authorized_keys; systemctl enable --now ssh.service")
    print("ready", flush=True)
    while vm.proc.poll() is None:
        vm.drain()
finally:
    vm.stop()
