# SPDX-License-Identifier: Apache-2.0
"""A/B update tests. Usage: test_update.py <good|broken|unsigned> <image> <release-dir> <pubring> <work-dir>

good      a signed update installs, boots and is confirmed
broken    a signed update whose /usr is corrupt falls back to the old version after three attempts
unsigned  an update signed with an unknown key is refused
"""
import functools
import http.server
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from vm import VM

OLD, NEW = "0.1.0", "0.2.0"
SYSUPDATE = "/usr/lib/systemd/systemd-sysupdate"


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def version(vm):
    return vm.run(". /usr/lib/os-release; echo $IMAGE_VERSION").strip()


def check(what, ok):
    print(f"{'ok  ' if ok else 'FAIL'} {what}", flush=True)
    if not ok:
        sys.exit(1)


def main():
    case, image, release, pubring, work = sys.argv[1], *map(Path, sys.argv[2:])
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Quiet, directory=str(release)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    vm = VM(image, work)
    vm.start()
    try:
        vm.login()
        check(f"{case}: starts with {OLD}", version(vm) == OLD)
        vm.run("systemctl mask --now basement-haos-setup.service", check=False)  # this test needs no Home Assistant
        vm.run("echo kept > /etc/test-marker; echo kept > /var/lib/test-marker")
        # Point the shipped update definitions at the local release server.
        url = f"http://10.0.2.2:{server.server_port}/"
        vm.run("mkdir -p /etc/sysupdate.d && cp /usr/lib/sysupdate.d/* /etc/sysupdate.d/ && "
               f"sed -i 's#^Path=https://.*#Path={url}#' /etc/sysupdate.d/*")
        server_root = Path(release)
        (server_root / f"pubring-{case}.gpg").write_bytes(pubring.read_bytes())
        vm.run(f"curl -sSf -o /etc/systemd/import-pubring.gpg {url}pubring-{case}.gpg")

        if case == "unsigned":
            out = vm.run(f"{SYSUPDATE} update; echo rc=$?", 120)
            check("unsigned: update refused", "rc=0" not in out)
            check("unsigned: reason is the signature", "ignature" in out)
            check("unsigned: slot B stays empty", vm.run("udevadm settle; lsblk -no PARTLABEL").count("_empty") == 2)
            return

        print(vm.run(f"{SYSUPDATE} update 2>&1 | tail -5", 240), flush=True)
        labels = vm.run("udevadm settle; lsblk -no PARTLABEL")
        check(f"{case}: {NEW} written to slot B", f"basement_{NEW}_verity" in labels and "_empty" not in labels)
        start = time.monotonic()
        vm.reboot()
        vm.login(400)
        print(f"     back at the login prompt after {time.monotonic() - start:.0f} s")
        vm.run("timeout 60 systemctl is-system-running --wait")
        entries = vm.run("ls /boot/EFI/Linux").split()
        print("     boot entries:", *entries)
        if case == "good":
            check(f"good: runs {NEW}", version(vm) == NEW)
            check("good: boot confirmed", f"basement_{NEW}.efi" in entries)
        else:
            check(f"broken: fell back to {OLD}", version(vm) == OLD)
            check("broken: all three attempts used", f"basement_{NEW}+0-3.efi" in entries)
        check(f"{case}: {OLD} still installed", f"basement_{OLD}.efi" in entries)
        check(f"{case}: /etc and /var survive", vm.run("cat /etc/test-marker /var/lib/test-marker").split() == ["kept"] * 2)
    finally:
        vm.stop()
        server.shutdown()


main()
