#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Install from a USB stick to an empty disk, then start from that disk without the stick.

Usage: mkosi --profile dev sandbox -- python3 tests/test_installer.py INSTALLER.img WORKDIR
"""
import sys
import time
from pathlib import Path

from vm import VM

image, work = Path(sys.argv[1]), Path(sys.argv[2])


def step(text):
    print(f"{time.monotonic() - START:5.0f} s  {text}", flush=True)


START = time.monotonic()
vm = VM(image, work, "40G", usb_stick=image)
try:
    vm.start()
    vm.expect(r"1\) /dev/vda", 90)
    vm.expect("searches again", 10)
    step("installer found the disk")
    vm.send("1")
    vm.expect("will be deleted", 10)
    vm.expect("continue: ", 10)
    vm.send("no")
    vm.expect(r"1\) /dev/vda", 20)
    vm.expect("searches again", 10)
    step("nothing happens without a confirmation")
    vm.send("1")
    vm.expect("continue: ", 10)
    vm.send("yes")
    vm.expect("press Enter to restart", 180)
    step("copied")
    vm.stop()
    vm.usb_stick = None
    vm.start()
    vm.login()
    step("started from the disk")
    vm.run("systemctl stop basement-haos-setup.service", check=False)
    layout = vm.run("lsblk -rno PARTLABEL,SIZE /dev/vda")
    assert "basement-data" in layout and layout.count("4G") == 2, layout
    vm.run("for i in $(seq 60); do systemctl is-active -q basement-health.service && break; sleep 1; done; "
           "systemctl is-active basement-agent.service basement-health.service")
    # Reservations in the router only work if the bridge has the address of the network card, not that of haos0.
    vm.run("card=$(basename $(dirname $(ls -d /sys/class/net/*/device | head -1))); "
           "cmp /sys/class/net/br0/address /sys/class/net/$card/address && "
           "grep ^fe: /sys/class/net/haos0/address")
    vm.run("! systemctl is-enabled systemd-sysupdate.timer systemd-sysupdate-reboot.timer")
    vm.run("ls /boot/EFI/Linux; ! ls /boot/EFI/Linux | grep -F +")
    assert "0 loaded units" in vm.run("systemctl --failed --no-pager")
    step("passed")
finally:
    vm.stop()
