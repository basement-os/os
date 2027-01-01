# Basement OS

Basement OS is a minimal, immutable Linux host for Home Assistant. It runs Home Assistant OS in a virtual machine and Home Assistant apps with GPU support in containers next to it. You manage everything from Home Assistant.

> **Status: early development.** Installation, pairing, apps and updates work in virtual machines. Nobody has tested the system on real hardware with NVIDIA, AMD or Intel GPUs yet. There is no signed release so far.

Basement OS is an independent project. It is not affiliated with Home Assistant or the Open Home Foundation.

## What it does

- **Home Assistant OS without setup:** the host downloads the current version on its first start, checks it, and runs it in QEMU with UEFI. The VM has its own address in your network.
- **Existing apps, unchanged:** add any Home Assistant app repository and install its apps on the host. They get the Supervisor API, ingress, discovery and MQTT access they expect.
- **GPUs for apps:** NVIDIA cards from the GTX 16 series on, AMD and Intel. [Our own apps](https://github.com/basement-os/apps) choose a suitable image for each vendor.
- **USB radio sticks:** Zigbee, Z-Wave, Thread and Bluetooth adapters are passed to Home Assistant automatically, also after reconnecting.
- **Safe updates:** a new version goes to the second system partition. If it does not start three times in a row, the old version comes back.

## Requirements

- x86-64 processor with virtualization (Intel VT-x or AMD-V) and UEFI. Secure Boot has to be disabled.
- At least 4 GB of memory and a disk of 64 GB or more. Language models need considerably more of both.
- A wired network connection with DHCP.

## Installation

1. Download `basement-os-installer_VERSION.img.xz` from the [releases](https://github.com/basement-os/os/releases) and write it to a USB stick, for example with balenaEtcher. As long as there is no release, build the image yourself as described below.
2. Start the computer from the stick. Choose a disk and confirm. **The installer deletes everything on this disk.**
3. Remove the stick and restart. The screen shows the address and the progress.
4. Open the address of Home Assistant after a few minutes and create your account.
5. Home Assistant reports the host under **Settings > Devices & services**. Confirm it. The sidebar then shows the entry **Basement**.

## How it is built

| Partition | Content |
| --- | --- |
| `esp` | systemd-boot and one unified kernel image (UKI) per version |
| `usr` A and B | Read-only system (erofs), 4 GiB each, checked by dm-verity |
| `basement-data` | Writable root: `/var` with containers, app data and the VM disk, and changes to `/etc` |

The image only contains slot A. On the first start, systemd-repart creates slot B and the data partition. `/etc` is an overlay: the defaults come from the image, local changes are stored on the data partition. `/var` is a normal directory, because Docker does not support overlayfs below its own layers.

```text
 Home network
      │
     br0 ───────────────┬──────────────────────────┐
      │                 │                          │
 Host: agent      Home Assistant OS (QEMU)    published app ports
      │                 │
      └── hassio network (172.30.32.0/23): apps in Docker, GPUs through CDI
```

| Repository | Content |
| --- | --- |
| [os](https://github.com/basement-os/os) | Image, installer, updates |
| [agent](https://github.com/basement-os/agent) | Python service on the host |
| [integration](https://github.com/basement-os/integration) | Home Assistant integration with the panel |
| [apps](https://github.com/basement-os/apps) | Apps with GPU support |

## Security

- The agent API on port 8125 needs a token from the pairing. Traffic between Home Assistant and the host is not encrypted. Use the host in a network you trust.
- The first pairing belongs to whoever comes first, like the first start of Home Assistant. The Home Assistant that the host installs receives a one-time secret and needs no code.
- SSH is off. Adding a public key in the panel turns it on. Passwords are never accepted.
- Apps come from third parties. They run in containers, without full hardware access and without access to Docker.
- Hosts only accept updates with a valid signature.

## Build and test

You need Linux with [mkosi](https://github.com/systemd/mkosi) 27 or later, `mtools` and the `debian-archive-keyring` package. The tests also need KVM, `gpg` and `xz`.

```sh
git clone --recurse-submodules https://github.com/basement-os/os && cd os
mkosi build                        # release image in mkosi.output/
mkosi --profile dev build          # with root password "basement", for development only
scripts/make-installer.sh mkosi.output/basement_0.1.0.raw installer.img
```

| Test | Content |
| --- | --- |
| `tests/run-update-tests.sh` | Update, rollback and signature check in three virtual machines |
| `tests/test_installer.py` | Installation from a USB stick to an empty disk |
| `tests/dev-vm.py` and `tests/e2e.py` | First start, Home Assistant account, pairing, apps and ingress. Needs nested virtualization |

## Release

Updates need a signing key. Create it once on your own computer and keep the backup safe: whoever has it can install software on every host.

```sh
scripts/create-signing-key.sh ~/basement-update-key.asc
git add mkosi.extra/usr/lib/systemd/import-pubring.gpg && git commit -m "Add update key"
git tag v0.1.0 && git push --follow-tags origin main v0.1.0
```

GitHub Actions builds and signs the release and creates a draft. Hosts see it as soon as you publish it.

## Licence

Apache 2.0, see [LICENSE](LICENSE). The image contains software under other licences, including the proprietary NVIDIA user space libraries.
