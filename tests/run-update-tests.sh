#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Build 0.1.0 and 0.2.0 with the dev profile and run all A/B update scenarios in parallel VMs.
# Usage: run-update-tests.sh [work-dir]     MKOSI=/path/to/mkosi overrides the mkosi binary.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mkdir -p "${1:-mkosi.output/test}" && realpath "${1:-mkosi.output/test}")
mkosi=${MKOSI:-mkosi}

build() {
    mkdir -p "$work/$1"
    "$mkosi" --profile dev --image-version "$1" --output-directory "$work/$1" -f build > "$work/build-$1.log" 2>&1 ||
        { tail -n 20 "$work/build-$1.log"; return 1; }
}
build 0.1.0
build 0.2.0

# Throwaway signing keys
for k in good other; do
    export GNUPGHOME=$work/gpg-$k
    rm -rf "$GNUPGHOME"; mkdir -m700 "$GNUPGHOME"
    gpg --batch --quiet --passphrase '' --quick-gen-key "$k@test.invalid" ed25519 sign never
    gpg --export > "$work/$k.pub"
done

# "broken" is the same version with a damaged /usr partition.
rm -rf "$work"/rel-* "$work/broken"; mkdir "$work/broken"
cp "$work"/0.2.0/basement_0.2.0{.efi,.usr-x86-64*.*.raw} "$work/broken/"
usr=$(find "$work/broken" -name 'basement_0.2.0.usr-x86-64.*.raw')
dd if=/dev/urandom of="$usr" bs=4096 count=64 conv=notrunc status=none

export XZ_LEVEL=0
GNUPGHOME=$work/gpg-good  scripts/make-release.sh "$work/0.2.0"  0.2.0 "$work/rel-good"     good@test.invalid
GNUPGHOME=$work/gpg-good  scripts/make-release.sh "$work/broken" 0.2.0 "$work/rel-broken"   good@test.invalid
GNUPGHOME=$work/gpg-other scripts/make-release.sh "$work/0.2.0"  0.2.0 "$work/rel-unsigned" other@test.invalid

declare -A pids
for c in good broken unsigned; do
    timeout 500 "$mkosi" --profile dev sandbox -- python3 tests/test_update.py "$c" \
        "$work/0.1.0/basement_0.1.0.raw" "$work/rel-$c" "$work/good.pub" "$work/vm-$c" > "$work/test-$c.log" 2>&1 &
    pids[$c]=$!
done
rc=0
for c in "${!pids[@]}"; do
    wait "${pids[$c]}" || rc=1
    echo "== $c"; grep -vE '^‣' "$work/test-$c.log" || true
done
exit $rc
