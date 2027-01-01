# Basement OS

Basement OS is a minimal, immutable Linux host based on Debian 13. It is being built to run Home Assistant OS in a virtual machine and GPU-accelerated apps in containers next to it.

> **Status: early development.** The base image with A/B updates exists. The virtual machine, containers, GPU support and the agent do not exist yet.

Basement OS is an independent project. It is not affiliated with Home Assistant or the Open Home Foundation.

## Design

| Partition | Content |
|---|---|
| `esp` | systemd-boot and one unified kernel image (UKI) per version |
| `usr` A and B | Read-only system (erofs), 4 GiB each, checked by dm-verity |
| `basement-data` | Writable root: `/var`, changes to `/etc`, later VM and container data |

The image only contains slot A. On first boot, systemd-repart creates slot B and the data partition, which takes the rest of the disk. `/etc` is an overlay: the defaults come from the image, local changes are stored on the data partition.

**Updates** systemd-sysupdate writes a new version to the inactive slot. It only accepts releases with a valid signature on `SHA256SUMS`. systemd-boot tries a new version three times. If it never finishes booting, the previous version starts again.

## Requirements

- Target: x86-64 with UEFI, a disk of at least 16 GB. Secure Boot has to be disabled.
- Build: Linux with [mkosi](https://github.com/systemd/mkosi) 27 or later and the `debian-archive-keyring` package. The update tests also need KVM, `gpg` and `xz`.

## Build and test

```sh
mkosi build                        # release image in mkosi.output/
mkosi --profile dev build          # with root password "basement", for development only
tests/run-update-tests.sh          # update, rollback and signature check in QEMU
```

The release image has no password and no login yet. Use the `dev` profile to look around.

## Release

```sh
scripts/make-release.sh mkosi.output 0.1.0 release/ <gpg-key-id>
```

The project has no signing key yet. Until its public key ships in the image as `/usr/lib/systemd/import-pubring.gpg`, installed systems refuse every update.

## License

Apache 2.0, see [LICENSE](LICENSE).
