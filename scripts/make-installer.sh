#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Turn a built image into the image for the USB stick: same content, but it starts the installer.
# Usage: make-installer.sh <basement_VERSION.raw> <installer.img>      Needs mtools.
#
# The extra boot entry exists on the stick only. A second profile inside the kernel image would be simpler, but
# systemd-boot 257 cannot tell profiles apart while it counts boot attempts.
set -euo pipefail
[ $# = 2 ] || { echo "Usage: $0 <basement_VERSION.raw> <installer.img>" >&2; exit 1; }
image=$2
cp --sparse=always "$1" "$image"
# First sector of the first partition, the ESP: an entry of the partition table in sector 2
start=$(od -An -t u8 -j $((2 * 512 + 32)) -N 8 "$image" | tr -d " ")
esp=$image@@$((start * 512))
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
kernel=$(mdir -b -i "$esp" ::/EFI/Linux | tr -d '\r' | grep -m1 '\.efi$'); kernel=${kernel##*/}
mcopy -i "$esp" "::/EFI/Linux/$kernel" "$work/kernel.efi"
# The options of an entry replace those in the kernel image, so repeat them. They name the system partition.
options=$(grep -aoE -m1 'usrhash=[0-9a-f]{64}[ -~]*' "$work/kernel.efi")
cat > "$work/entry" <<END
title Install Basement OS
efi /EFI/Linux/$kernel
options $options root=tmpfs rd.systemd.mask=systemd-repart.service systemd.mask=systemd-repart.service systemd.unit=basement-install.target
END
printf 'timeout 5\ndefault basement-install.conf\n' > "$work/loader.conf"
mmd -D s -i "$esp" ::/loader/entries 2> /dev/null || true
mcopy -o -i "$esp" "$work/entry" ::/loader/entries/basement-install.conf
mcopy -o -i "$esp" "$work/loader.conf" ::/loader/loader.conf
