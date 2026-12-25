#!/usr/bin/env python3
"""Apply HekmatDesk branding and server config to the RustDesk source tree. Idempotent.

Run from the repository root after `git submodule update --init`:
    python hekmat/apply_branding.py
"""
import base64
import os
import re
import shutil
import sys
from pathlib import Path

APP_NAME = "HekmatDesk"  # exe, service, config dir, window title
COMPANY = "Hekmat"
BUNDLE_ID = "com.hekmat.hekmatdesk"
SERVER = "desk.aryatag.ir"  # hbbs (ID server), a name so it follows our DNS failover; relay is announced by hbbs (-r)
KEY = "J7f4tVKtuBaXjTx4s4N0IgIpqTG2YbXd+lZMflsliTs="
COPYRIGHT = f"{COMPANY}. Based on RustDesk (AGPL-3.0)."
UPDATE_HOST = "desk.aryatag.ir"
# ed25519 public key for update metadata; the seed is the UPDATE_SIGNING_SEED repo secret
UPDATE_PUBLIC_KEY = "uwTttpqLbFhlp+d2geL2CudgVGoerPnAwyffhdm3i2o="
RELEASES_PAGE = "https://github.com/hrg1998/hekmatdesk/releases"

ROOT = Path(__file__).resolve().parent.parent


def sub(path, pattern, repl, count=1, flags=0):
    p = ROOT / path
    text = p.read_text(encoding="utf-8")
    new, n = re.subn(pattern, lambda _m: _m.expand(repl), text, count=count, flags=flags)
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
# the project file sets the id per configuration, overriding AppInfo.xcconfig; RustDesk uses
# com.carriez.rustdesk, and sharing it mixes up the two apps' privacy permissions
# Android: own name and application id so it installs next to RustDesk; the Kotlin namespace
# (and the ffi JNI names) stay as they are
replace_all("flutter/android/app/build.gradle", 'applicationId "com.carriez.flutter_hbb"', f'applicationId "{BUNDLE_ID}"')
replace_all("flutter/android/app/src/main/AndroidManifest.xml", 'android:label="RustDesk"', f'android:label="{APP_NAME}"')
replace_all("flutter/android/app/src/main/AndroidManifest.xml", 'android:label="RustDesk Input"', f'android:label="{APP_NAME} Input"')
replace_all("flutter/android/app/src/main/res/values/strings.xml", "RustDesk", APP_NAME)
replace_all("flutter/android/app/src/main/kotlin/com/carriez/flutter_hbb/MainService.kt",
            'DEFAULT_NOTIFY_TITLE = "RustDesk"', f'DEFAULT_NOTIFY_TITLE = "{APP_NAME}"')
replace_all("flutter/macos/Runner.xcodeproj/project.pbxproj", "PRODUCT_BUNDLE_IDENTIFIER = com.carriez.rustdesk;",
            f"PRODUCT_BUNDLE_IDENTIFIER = {BUNDLE_ID};")
replace_all("flutter/macos/Runner/Base.lproj/MainMenu.xib", 'customModule="RustDesk"', f'customModule="{APP_NAME}"')
replace_all("build.py", "Release/RustDesk.app", f"Release/{APP_NAME}.app")

# --- Linux packages: everything is named hekmatdesk, so it installs next to RustDesk ---
# The app derives its service, process and .desktop names from the lower-case app name, so the
# packages have to use that name too. librustdesk.so keeps its name.
LINUX_NAME = APP_NAME.lower()


def linux_names(text):
    text = text.replace("rustdesk <info@rustdesk.com>", COMPANY).replace("https://rustdesk.com", f"https://{UPDATE_HOST}")
    return re.sub(r"(?<!lib)rustdesk", LINUX_NAME, text).replace("RustDesk", APP_NAME)


for name in ("rustdesk.service", "rustdesk.desktop", "rustdesk-link.desktop"):
    text = (ROOT / "res" / name).read_text(encoding="utf-8")
    (ROOT / "res" / linux_names(name)).write_text(linux_names(text), encoding="utf-8", newline="")
appimage = "appimage/AppImageBuilder-x86_64.yml"
for path in ("res/rpm-flutter.spec", "res/rpm-flutter-suse.spec", appimage,
             *(f"res/DEBIAN/{s}" for s in ("preinst", "postinst", "prerm", "postrm"))):
    p = ROOT / path
    p.write_text(linux_names(p.read_text(encoding="utf-8")), encoding="utf-8", newline="")
sub(appimage, r"(?m)^    name: \S+$", f"    name: {APP_NAME}")  # also the AppImage's file name
build_py = (ROOT / "build.py").read_text(encoding="utf-8")
for func in ("generate_control_file", "build_flutter_deb"):
    build_py, n = re.subn(rf"(?ms)^def {func}\(.*?(?=^(?:def |[A-Z_]+ = |# ))", lambda m: linux_names(m.group(0)), build_py)
    if n != 1:
        sys.exit(f"function not found in build.py: {func}")
(ROOT / "build.py").write_text(build_py, encoding="utf-8", newline="")
sub("flutter/linux/CMakeLists.txt", r'set\(BINARY_NAME "[^"]*"\)', f'set(BINARY_NAME "{LINUX_NAME}")')
gtk = "flutter/linux/my_application.cc"
sub(gtk, r'gtk_icon_theme_load_icon\(theme, "[^"]*"', f'gtk_icon_theme_load_icon(theme, "{LINUX_NAME}"')
sub(gtk, r'gtk_header_bar_set_title\(header_bar, "[^"]*"', f'gtk_header_bar_set_title(header_bar, "{APP_NAME}"')
sub(gtk, r'gtk_window_set_title\(window, "[^"]*"', f'gtk_window_set_title(window, "{APP_NAME}"')

# --- release version (set by the workflow's "version" input) ---
version = os.environ.get("HEKMAT_VERSION", "").strip()
if version:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        sys.exit(f"HEKMAT_VERSION must look like 1.5.5, got {version!r}")
    for toml in ("Cargo.toml", "libs/portable/Cargo.toml"):
        sub(toml, r'(?m)^version = "[^"]*"', f'version = "{version}"')
    for pkg in ("rustdesk", "rustdesk-portable-packer"):
        sub("Cargo.lock", rf'(name = "{pkg}"\nversion = )"[^"]*"', rf'\g<1>"{version}"')
    for spec in ("res/rpm-flutter.spec", "res/rpm-flutter-suse.spec"):
        sub(spec, r"(?m)^(Version: +)\S+", rf"\g<1>{version}")
    sub(appimage, r"(?m)^    version: \S+$", f"    version: {version}")
    sub("flutter/pubspec.yaml", r'(?m)^version: [0-9.]+\+', f'version: {version}+')

# --- auto-update from our own server instead of api.rustdesk.com / GitHub rustdesk ---
# Server layout (hekmat/server/hekmatdesk-sync.py): /version/latest and
# /rustdesk/rustdesk/releases/{download,tag}/<version>/..., i.e. upstream's GitHub paths on our host,
# so upstream's URL checks only need the host swapped.
sub("libs/hbb_common/src/lib.rs", r'"https://api\.rustdesk\.com/version/latest"',
    f'"https://{UPDATE_HOST}/version/latest"')
sub("src/common.rs", r'url\.host_str\(\) != Some\("github\.com"\)', f'url.host_str() != Some("{UPDATE_HOST}")')
sub("src/updater/artifact.rs", r'"https://github\.com/rustdesk/rustdesk/releases/download/',
    f'"https://{UPDATE_HOST}/rustdesk/rustdesk/releases/download/')
sub("src/updater/artifact.rs", r'url\.starts_with\("https://github\.com/"\)', f'url.starts_with("https://{UPDATE_HOST}/")')
sub("src/updater/artifact.rs", r'parsed\.host_str\(\) != Some\("github\.com"\)', f'parsed.host_str() != Some("{UPDATE_HOST}")')
pub_bytes = ", ".join(str(b) for b in base64.b64decode(UPDATE_PUBLIC_KEY))
sub("src/update_metadata.rs", r'(TRUSTED_UPDATE_KEYS: &\[TrustedUpdateKey\] = &\[TrustedUpdateKey \{.*?public_key: \[)[^\]]*\]',
    rf'\g<1>{pub_bytes}]', flags=re.S)
# upstream skips updates for custom clients; ours come from our server, signed with our key
sub("src/common.rs", r'pub fn check_software_update\(\) \{\n    if is_custom_client\(\) \{\n        return;\n    \}\n',
    'pub fn check_software_update() {\n')
sub("src/updater.rs", r'\n    if crate::is_custom_client\(\) \{\n        log::info!\("\[root-update\] Custom client detected, skipping stock update\."\);\n        return Ok\(false\);\n    \}', '')
sub("libs/hbb_common/src/config.rs",
    r'pub static ref DEFAULT_SETTINGS: RwLock<HashMap<String, String>> = Default::default\(\);',
    'pub static ref DEFAULT_SETTINGS: RwLock<HashMap<String, String>> = '
    'RwLock::new(HashMap::from([("allow-auto-update".to_owned(), "Y".to_owned())]));')
sub("flutter/lib/common.dart", r'    if \(!bind\.isCustomClient\(\)\) \{\n(      platformFFI\.registerEventHandler\(\n          kCheckSoftwareUpdateFinish)',
    r'    {\n\g<1>')
home = "flutter/lib/desktop/pages/desktop_home_page.dart"
sub(home, r"if \(!bind\.isCustomClient\(\) &&\n(\s*)updateUrl\.isNotEmpty &&\n\s*!isCardClosed &&\n\s*bind\.mainUriPrefixSync\(\)\.contains\('rustdesk'\)\) \{",
    r"if (updateUrl.isNotEmpty &&\n\g<1>!isCardClosed) {")
sub(home, r"Uri\.parse\('https://rustdesk\.com/download'\)", f"Uri.parse('{RELEASES_PAGE}/latest')")
sub(home, r"'https://github\.com/rustdesk/rustdesk/releases/tag/\$\{bind\.mainGetNewVersion\(\)\}'",
    f"'{RELEASES_PAGE}/tag/${{bind.mainGetNewVersion()}}'")
settings = "flutter/lib/desktop/pages/desktop_setting_page.dart"
sub(settings, r"bind\.mainIsInstalledDaemon\(prompt: false\) && !bind\.isCustomClient\(\)\);",
    "bind.mainIsInstalledDaemon(prompt: false));")
sub(settings, r"if \(!isWeb && !bind\.isCustomClient\(\)\)\n(\s*_OptionCheckBox\(\n\s*context,\n\s*'Check for software update on startup')",
    r"if (!isWeb)\n\g<1>")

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
