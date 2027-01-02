# Basement OS

Basement OS is a minimal, immutable Linux host for Home Assistant. It runs the official Home Assistant container and Home Assistant apps with GPU support. An agent of our own takes the place of the Supervisor, so Home Assistant works as in Home Assistant OS.

> **Status: early development.** Installation, apps, backups and updates work in virtual machines, and an NVIDIA RTX 3090 works when passed through to one. Nobody has tested an installation directly on hardware or AMD and Intel GPUs yet.

Basement OS is an independent project. It is not affiliated with Home Assistant or the Open Home Foundation.

## What it does

- **Home Assistant without setup:** the host downloads the current version on its first start. Apps, backups, network storage, updates and repairs are on the usual pages of Home Assistant.
- **Existing apps, unchanged:** add any Home Assistant app repository and install its apps. They get the Supervisor API, ingress, discovery and MQTT access they expect.
- **GPUs for apps:** NVIDIA cards from the GTX 16 series on, AMD and Intel. [Our own apps](https://github.com/basement-os/apps) choose a suitable image for each vendor.
- **Homematic radio modules:** the drivers for HmIP-RFUSB, HB-RF-USB, HB-RF-USB-2 and HB-RF-ETH are part of the image, so apps such as OpenCCU can use them. They come from [piVCCU](https://github.com/alexreinert/piVCCU) (GPL). HmIP-RFUSB has not been tested yet.
- **Backups in the format of Home Assistant:** backups of Home Assistant OS can be restored here, and the other way round.
- **Network and disks:** fixed addresses, wireless networks, VLANs, Samba and NFS storage, and the data on a second disk.
- **Safe updates:** a new version goes to the second system partition. If it does not start three times in a row, the old version comes back.

## Requirements

- x86-64 processor and UEFI. Secure Boot has to be disabled.
- At least 4 GB of memory and a disk of 64 GB or more. Language models need considerably more of both.
- A wired network connection with DHCP for the installation.

## Installation

1. Download `basement-os-installer_VERSION.img.xz` from the [releases](https://github.com/basement-os/os/releases) and write it to a USB stick, for example with balenaEtcher.
2. Start the computer from the stick. Choose a disk and confirm. **The installer deletes everything on this disk.**
3. Remove the stick and restart. The screen shows the address and the progress.
4. Open the address of Home Assistant after a few minutes and create your account.

### Update from version 0.2 or older

These versions ran Home Assistant OS in a virtual machine. Nothing moves by itself:

1. Create a full backup in Home Assistant and download it. Apps that ran on the host have their own backups on the page **Basement**.
2. Install the update and restart. The host then has an empty Home Assistant under its own address.
3. Choose **Upload backup** on the start page.

The disk of the old virtual machine stays in `/var/lib/basement/haos`. Delete it when everything works.

## How it is built

| Partition | Content |
| --- | --- |
| `esp` | systemd-boot and one unified kernel image (UKI) per version |
| `usr` A and B | Read-only system (erofs), 4 GiB each, checked by dm-verity |
| `basement-data` | Writable root: `/var` with Home Assistant, containers and app data, and changes to `/etc` |

The image only contains slot A. On the first start, systemd-repart creates slot B and the data partition. `/etc` is an overlay: the defaults come from the image, local changes are stored on the data partition. `/var` is a normal directory, because Docker does not support overlayfs below its own layers.

```text
 Home network
      │
     br0 ────────────────┬───────────────────────┐
      │                  │                       │
 Host: agent      Home Assistant          published app ports
      │            (host network)                │
      └── hassio network (172.30.32.0/23): apps in Docker, GPUs through CDI
```

| Repository | Content |
| --- | --- |
| [os](https://github.com/basement-os/os) | Image, installer, updates |
| [agent](https://github.com/basement-os/agent) | Python service on the host, in place of the Supervisor |
| [integration](https://github.com/basement-os/integration) | Home Assistant integration: GPU per app, sensors, SSH keys |
| [apps](https://github.com/basement-os/apps) | Apps with GPU support |

## Security

- The Supervisor API is only available inside the host. Home Assistant and every app have a token of their own.
- Port 8125 shows a status page without secrets.
- SSH is off. Adding a public key in the options of the integration turns it on. Passwords are never accepted.
- Whoever has access to the keyboard can reset passwords of Home Assistant.
- Apps come from third parties. They run in containers, and only get full hardware access or access to Docker if their configuration asks for it and you switch off the protection mode.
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
| `tests/dev-vm.py` and `tests/e2e.py` | First start, Home Assistant account, apps, ingress and backups |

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
