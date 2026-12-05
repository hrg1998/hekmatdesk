#!/bin/bash
# Sign the macOS app with our self-signed certificate (secret HEKMAT_MACOS_CERT_P12). macOS ties
# Screen Recording / Accessibility grants to the designated requirement; with a fixed certificate
# that is "identifier + certificate hash", so the grants survive updates. Ad-hoc signatures pin the
# exact build instead. No hardened runtime: without an Apple team id it makes dyld refuse the
# ad-hoc signed frameworks.
set -euo pipefail
APP="$1"
if [ -z "${HEKMAT_MACOS_CERT_P12:-}" ]; then
  echo "::warning::HEKMAT_MACOS_CERT_P12 is not set; signing ad-hoc, permissions will not survive updates"
  codesign --force -s - "$APP/Contents/MacOS/service"
  codesign --force --preserve-metadata=entitlements,requirements -s - "$APP"
else
  KC="$RUNNER_TEMP/hekmat-signing.keychain-db"
  KP="$(openssl rand -hex 16)"
  security create-keychain -p "$KP" "$KC"
  security set-keychain-settings -lut 3600 "$KC"
  security unlock-keychain -p "$KP" "$KC"
  printf '%s' "$HEKMAT_MACOS_CERT_P12" | base64 --decode > "$RUNNER_TEMP/hekmat-signing.p12"
  security import "$RUNNER_TEMP/hekmat-signing.p12" -k "$KC" -P "$HEKMAT_MACOS_CERT_PASSWORD" -T /usr/bin/codesign >/dev/null
  rm -f "$RUNNER_TEMP/hekmat-signing.p12"
  security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$KP" "$KC" >/dev/null
  # codesign only finds identities in the search list; the certificate need not be trusted
  security list-keychains -d user -s "$KC" $(security list-keychains -d user | tr -d '"')
  ID="$(security find-certificate -c "HekmatDesk Code Signing" -p "$KC" | openssl x509 -noout -fingerprint -sha1 | cut -d= -f2 | tr -d :)"
  codesign --force --keychain "$KC" -s "$ID" "$APP/Contents/MacOS/service"
  codesign --force --keychain "$KC" --preserve-metadata=entitlements -s "$ID" "$APP"
fi
codesign --verify --deep --strict "$APP"
codesign -d -r- "$APP"
