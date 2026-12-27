#!/bin/sh
# Run from the repository root on an isolated release worker after obfuscation.
set -eu
umask 077
: "${KEYSTORE:?}" "${STOREPASS:?}" "${SIGN_ALIAS:?}" "${RELEASE_SEED:?}"
[ "$#" -eq 4 ] || { echo "usage: sign-release.sh input.jar fresh-directory build minimum" >&2; exit 2; }
mkdir "$2"
jarsigner -keystore "$KEYSTORE" -storepass:env STOREPASS -digestalg SHA-256 \
  -signedjar "$2/client.jar" "$1" "$SIGN_ALIAS"
jarsigner -verify -strict -keystore "$KEYSTORE" -storepass:env STOREPASS "$2/client.jar" "$SIGN_ALIAS"
python3 -m server.release "$2/client.jar" "$3" "$4"
