#!/usr/bin/env python3
"""Apply HekmatDesk branding and server config to the RustDesk source tree. Idempotent.

Run from the repository root after `git submodule update --init`:
    python hekmat/apply_branding.py
"""
import re
import shutil
import sys
from pathlib import Path

APP_NAME = "HekmatDesk"  # exe, service, config dir, window title
COMPANY = "Hekmat"
BUNDLE_ID = "com.hekmat.hekmatdesk"
SERVER = "185.129.199.67"  # hbbs (ID server); relay is announced by hbbs (-r)
KEY = "J7f4tVKtuBaXjTx4s4N0IgIpqTG2YbXd+lZMflsliTs="
COPYRIGHT = f"{COMPANY}. Based on RustDesk (AGPL-3.0)."

ROOT = Path(__file__).resolve().parent.parent


def sub(path, pattern, repl, count=1):
    p = ROOT / path
    text = p.read_text(encoding="utf-8")
    new, n = re.subn(pattern, lambda _m: _m.expand(repl), text, count=count)
    if n == 0:
        sys.exit(f"pattern not found in {path}: {pattern}")
    p.write_text(new, encoding="utf-8", newline="")


def replace_all(path, old, new):
    p = ROOT / path
    text = p.read_text(encoding="utf-8")
    if old not in text and new not in text:
        sys.exit(f"text not found in {path}: {old!r}")
    p.write_text(text.replace(old, new), encoding="utf-8", newline="")


# --- server, key, app name (hbb_common submodule) ---
cfg = "libs/hbb_common/src/config.rs"
sub(cfg, r'pub const RENDEZVOUS_SERVERS: &\[&str\] = &\[[^\]]*\];',
    f'pub const RENDEZVOUS_SERVERS: &[&str] = &["{SERVER}"];')
sub(cfg, r'pub const RS_PUB_KEY: &str = "[^"]*";', f'pub const RS_PUB_KEY: &str = "{KEY}";')
sub(cfg, r'APP_NAME: RwLock<String> = RwLock::new\("[^"]*"', f'APP_NAME: RwLock<String> = RwLock::new("{APP_NAME}"')
# ORG stays "com.carriez": the macOS install scripts hardcode com.carriez.<app> paths.

# --- Windows exe metadata ---
rc = "flutter/windows/runner/Runner.rc"
sub(rc, r'VALUE "CompanyName", "[^"]*"', f'VALUE "CompanyName", "{COMPANY}"')
sub(rc, r'VALUE "FileDescription", "[^"]*"', f'VALUE "FileDescription", "{APP_NAME} Remote Desktop"')
sub(rc, r'VALUE "InternalName", "[^"]*"', f'VALUE "InternalName", "{APP_NAME.lower()}"')
sub(rc, r'VALUE "LegalCopyright", "[^"]*"', f'VALUE "LegalCopyright", "{COPYRIGHT}"')
sub(rc, r'VALUE "OriginalFilename", "[^"]*"', f'VALUE "OriginalFilename", "{APP_NAME}.exe"')
sub(rc, r'VALUE "ProductName", "[^"]*"', f'VALUE "ProductName", "{APP_NAME}"')
for toml in ("Cargo.toml", "libs/portable/Cargo.toml"):
    sub(toml, r'LegalCopyright = "[^"]*"', f'LegalCopyright = "{COPYRIGHT}"')
    sub(toml, r'ProductName = "[^"]*"', f'ProductName = "{APP_NAME}"')
    sub(toml, r'FileDescription = "[^"]*"', f'FileDescription = "{APP_NAME} Remote Desktop"')
    sub(toml, r'OriginalFilename = "[^"]*"', f'OriginalFilename = "{APP_NAME}.exe"')

# --- macOS app bundle name / id ---
xc = "flutter/macos/Runner/Configs/AppInfo.xcconfig"
sub(xc, r'PRODUCT_NAME = .*', f'PRODUCT_NAME = {APP_NAME}')
sub(xc, r'PRODUCT_BUNDLE_IDENTIFIER = .*', f'PRODUCT_BUNDLE_IDENTIFIER = {BUNDLE_ID}')
sub(xc, r'PRODUCT_COPYRIGHT = .*', f'PRODUCT_COPYRIGHT = {COPYRIGHT}')
replace_all("flutter/macos/Runner/Base.lproj/MainMenu.xib", 'customModule="RustDesk"', f'customModule="{APP_NAME}"')
replace_all("build.py", "Release/RustDesk.app", f"Release/{APP_NAME}.app")

# --- icons and logos (pre-rendered by hekmat/make_icons.py) ---
overlay = ROOT / "hekmat" / "overlay"
n = 0
for src in overlay.rglob("*"):
    if src.is_file():
        dst = ROOT / src.relative_to(overlay)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        n += 1

print(f"{APP_NAME} branding applied ({n} asset files).")
