#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Create the key that signs updates. Run it once, on your own computer, before the first release.
#
# The public half goes into the image. The private half is stored as a secret of the GitHub repository and in a backup
# file. Whoever has it can install software on every Basement OS host. Without it, existing hosts get no more updates.
set -euo pipefail
cd "$(dirname "$0")/.."
public=mkosi.extra/usr/lib/systemd/import-pubring.gpg
backup=${1:?Usage: create-signing-key.sh BACKUP-FILE (outside of this repository)}
[ ! -e "$public" ] || { echo "$public exists already. Replacing it would lock out existing hosts." >&2; exit 1; }
[ ! -e "$backup" ] || { echo "$backup exists already." >&2; exit 1; }
case "$(realpath -m "$backup")" in "$(realpath .)"/*) echo "Keep the backup outside of this repository." >&2; exit 1;; esac
GNUPGHOME=$(mktemp -d); export GNUPGHOME
trap 'gpgconf --kill all; rm -rf "$GNUPGHOME"' EXIT
gpg --batch --quiet --passphrase '' --quick-gen-key "Basement OS updates" ed25519 sign never
(umask 077; gpg --batch --armor --export-secret-keys > "$backup")
gh secret set UPDATE_SIGNING_KEY < "$backup"
gpg --export > "$public"
echo "Done. Store $backup in a safe place, delete it here, and commit $public."
