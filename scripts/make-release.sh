#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Collect the update artifacts of one build, compress them and sign the checksums.
# Usage: make-release.sh <build-dir> <version> <release-dir> <gpg-key-id>
set -euo pipefail
build=$1 version=$2 out=$3 key=$4
mkdir -p "$out"
shopt -s nullglob
files=("$build/basement_$version.efi" "$build/basement_$version".usr-x86-64.*.raw "$build/basement_$version".usr-x86-64-verity.*.raw)
[ ${#files[@]} -eq 3 ] || { echo "expected 3 artifacts, found: ${files[*]}" >&2; exit 1; }
for f in "${files[@]}"; do
    xz -T0 "-${XZ_LEVEL:-6}" -c "$f" > "$out/$(basename "$f").xz"
done
cd "$out"
sha256sum -- *.xz > SHA256SUMS
gpg --batch --yes --local-user "$key" --output SHA256SUMS.gpg --detach-sign SHA256SUMS
