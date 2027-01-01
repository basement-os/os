#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run a dev image with nested KVM and open SSH for the given key. Runs until it is killed.

Usage: mkosi --profile dev sandbox -- python3 tests/dev-vm.py IMAGE WORKDIR PUBLIC_KEY
Ports on localhost: 10022 SSH, 18125 agent, 18123 Home Assistant (port 80 of the inner VM).
An existing disk in WORKDIR is reused.
"""
import signal
import sys
from pathlib import Path

from vm import VM

image, work, key = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]).read_text().strip()
vm = VM(image, work, "100G", reuse=True, memory="10G", cpus=6, network=(
    "user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:10022-10.0.2.15:22,hostfwd=tcp:127.0.0.1:18125-10.0.2.15:8125,"
    "hostfwd=tcp:127.0.0.1:18123-10.0.2.16:80"))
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
