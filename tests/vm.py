# SPDX-License-Identifier: Apache-2.0
"""Boot a Basement OS image in QEMU and run commands over the serial console.

Needs QEMU and OVMF in PATH//usr, e.g. by running inside `mkosi sandbox`.
"""
import re
import shutil
import socket
import subprocess
import time
import uuid
from pathlib import Path

OVMF = Path("/usr/share/OVMF")


class VM:
    def __init__(self, image: Path, work: Path, disk_size: str = "16G", *, reuse: bool = False,
                 memory: str = "2G", cpus: int = 2, network: str = "user,model=virtio-net-pci",
                 usb_stick: Path | None = None, extra: tuple[str, ...] = ()):
        work.mkdir(parents=True, exist_ok=True)
        self.log_path = work / "serial.log"
        self.sock_path = work / "serial.sock"
        self.disk = work / "disk.raw"
        self.vars = work / "vars.fd"
        self.usb_stick = usb_stick  # the disk starts empty and the VM boots from this image
        self.memory, self.cpus, self.network, self.extra = memory, cpus, network, extra
        if not (reuse and self.disk.exists()):
            self.disk.unlink(missing_ok=True)
            if not usb_stick:
                subprocess.run(["cp", "--sparse=always", image, self.disk], check=True)
            subprocess.run(["truncate", "-s", disk_size, self.disk], check=True)
            shutil.copy(OVMF / "OVMF_VARS_4M.fd", self.vars)
        self.buf = ""
        self.proc = None

    def start(self):
        self.sock_path.unlink(missing_ok=True)
        stick = ["-device", "qemu-xhci", "-drive", f"if=none,id=stick,format=raw,snapshot=on,file={self.usb_stick}",
                 "-device", "usb-storage,drive=stick,removable=on,bootindex=0"] if self.usb_stick else []
        self.proc = subprocess.Popen([
            "qemu-system-x86_64", "-machine", "q35,accel=kvm", "-cpu", "host", "-smp", str(self.cpus), "-m", self.memory,
            "-display", "none", "-monitor", "none",
            "-drive", f"if=pflash,format=raw,readonly=on,file={OVMF}/OVMF_CODE_4M.fd",
            "-drive", f"if=pflash,format=raw,file={self.vars}",
            "-drive", f"if=virtio,format=raw,file={self.disk},discard=unmap",
            "-nic", self.network,
            "-device", "virtio-rng-pci",
            "-chardev", f"socket,id=s0,path={self.sock_path},server=on,wait=off,logfile={self.log_path}",
            "-serial", "chardev:s0", *stick, *self.extra,
        ])
        for _ in range(100):
            self.sock = socket.socket(socket.AF_UNIX)
            try:
                self.sock.connect(str(self.sock_path))
                break
            except OSError:  # QEMU does not listen yet
                self.sock.close()
                if self.proc.poll() is not None:
                    raise RuntimeError("QEMU did not start") from None
                time.sleep(0.1)
        self.sock.settimeout(0.5)

    def send(self, text: str):
        self.sock.sendall(f"{text}\n".encode())

    def expect(self, pattern: str, timeout: float) -> re.Match:
        end = time.monotonic() + timeout
        while True:
            if m := re.search(pattern, self.buf):
                self.buf = self.buf[m.end():]
                return m
            if time.monotonic() > end:
                raise TimeoutError(f"no match for {pattern!r}; last output:\n{self.buf[-3000:]}")
            try:
                data = self.sock.recv(65536)
            except TimeoutError:
                continue
            if not data:
                raise RuntimeError("QEMU exited")
            self.buf += data.decode(errors="replace")

    def drain(self):
        """Throw away output, so that the guest never waits for a reader."""
        try:
            self.sock.recv(65536)
        except TimeoutError:
            pass
        self.buf = ""

    def login(self, timeout: float = 120):
        self.expect(r"login: ", timeout)
        self.sock.sendall(b"root\n")
        self.expect(r"Password: ", 20)
        self.sock.sendall(b"basement\n")
        self.expect(r"# ", 20)
        self.run("stty -echo cols 500; bind 'set enable-bracketed-paste off'; PS1= PROMPT_COMMAND=; export PAGER=cat SYSTEMD_COLORS=0; dmesg -n 1")

    def run(self, cmd: str, timeout: float = 60, check: bool = True) -> str:
        tag = uuid.uuid4().hex
        self.sock.sendall(f"{cmd}\necho {tag[:16]}''{tag[16:]}:$?:\n".encode())
        m = self.expect(rf"(?s)(.*?){tag}:(\d+):", timeout)
        out = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)", "", m[1]).replace("\r", "")
        if check and m[2] != "0":
            raise RuntimeError(f"{cmd!r} failed with {m[2]}:\n{out}")
        return out

    def reboot(self):
        self.sock.sendall(b"systemctl reboot\n")

    def stop(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()
