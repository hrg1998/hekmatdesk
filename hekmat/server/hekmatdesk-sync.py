#!/usr/bin/env python3
"""Mirror the latest HekmatDesk GitHub release to the update server.

Runs from hekmatdesk-sync.timer on the RustDesk VM. Only the release marked "Latest" on GitHub
is served. Its signed rustdesk-update.json is verified with our public key and every installer
is checked against the signed sha256/size before clients can see it.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

REPO = "hrg1998/hekmatdesk"
HOST = "desk.aryatag.ir"
PUBLIC_KEY = "uwTttpqLbFhlp+d2geL2CudgVGoerPnAwyffhdm3i2o="
KEY_ID = "2026-ed25519-main"
CONTEXT = b"RustDesk update metadata v1\n"
ROOT = Path(os.environ.get("HEKMATDESK_WWW", "/var/www/hekmatdesk"))
RELEASES = ROOT / "rustdesk/rustdesk/releases/download"
MANIFEST = ".assets.json"  # what a mirrored release was made from


def log(msg):
    print(msg, flush=True)


def get(url, dest=None):
    req = urllib.request.Request(url, headers={"User-Agent": "hekmatdesk-sync",
                                               "Accept": "application/octet-stream"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        if dest is None:
            return resp.read()
        with open(dest, "wb") as f:
            shutil.copyfileobj(resp, f, 1 << 20)


def latest_release():
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                 headers={"User-Agent": "hekmatdesk-sync",
                                          "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def publish_pointer(tag):
    body = json.dumps({"url": f"https://{HOST}/rustdesk/rustdesk/releases/tag/{tag}"}).encode()
    target = ROOT / "version/latest"
    if not target.exists() or target.read_bytes() != body:
        write_atomic(target, body)
        log(f"clients now see {tag}")


def asset_list(rel):
    """Name -> digest of every release file; changes when one is added or replaced on GitHub."""
    return {a["name"]: a.get("digest") or a.get("updated_at") for a in rel.get("assets", [])}


def is_mirrored(rel, tag):
    try:
        return json.loads((RELEASES / tag / MANIFEST).read_text()) == asset_list(rel)
    except (OSError, ValueError):
        return False


def mirror(rel, tag):
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
    if "rustdesk-update.json" not in assets or "rustdesk-update.json.sig" not in assets:
        raise RuntimeError(f"release {tag} has no signed update metadata")
    meta_bytes = get(assets["rustdesk-update.json"])
    sig = json.loads(get(assets["rustdesk-update.json.sig"]))
    if sig.get("key_id") != KEY_ID or sig.get("algorithm") != "ed25519":
        raise RuntimeError("unexpected signature key")
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY)).verify(
            base64.b64decode(sig["signature"], validate=True), CONTEXT + meta_bytes)
    except (InvalidSignature, ValueError) as e:
        raise RuntimeError(f"bad metadata signature: {e}")
    meta = json.loads(meta_bytes)
    if meta.get("version") != tag or meta.get("release_id") != tag:
        raise RuntimeError("metadata version does not match the release tag")

    RELEASES.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{tag}-", dir=RELEASES))
    try:
        for art in meta["artifacts"]:
            name = art["file_name"]
            if art["url"] != f"https://{HOST}/rustdesk/rustdesk/releases/download/{tag}/{name}":
                raise RuntimeError(f"unexpected artifact URL {art['url']}")
            if name not in assets:
                raise RuntimeError(f"release is missing {name}")
            log(f"downloading {name}")
            get(assets[name], staging / name)
            if (staging / name).stat().st_size != art["size"] or sha256(staging / name) != art["sha256"]:
                raise RuntimeError(f"{name} does not match the signed size/sha256")
        # download-page extras (e.g. the MSI) are not in the signed metadata; check GitHub's digest
        signed = {a["file_name"] for a in meta["artifacts"]}
        for a in rel.get("assets", []):
            name, digest = a["name"], a.get("digest") or ""
            if name in signed or not re.fullmatch(rf"HekmatDesk-{re.escape(tag)}-[A-Za-z0-9_.-]+", name):
                continue
            if not digest.startswith("sha256:"):
                log(f"skipping {name}: GitHub gives no sha256 digest")
                continue
            log(f"downloading {name}")
            get(a["browser_download_url"], staging / name)
            if sha256(staging / name) != digest[len("sha256:"):]:
                raise RuntimeError(f"{name} does not match GitHub's sha256")
        (staging / "rustdesk-update.json").write_bytes(meta_bytes)
        (staging / "rustdesk-update.json.sig").write_bytes(get(assets["rustdesk-update.json.sig"]))
        (staging / MANIFEST).write_text(json.dumps(asset_list(rel)))
        for p in staging.iterdir():
            os.chmod(p, 0o644)
        os.chmod(staging, 0o755)
        dest = RELEASES / tag
        if dest.exists():
            shutil.rmtree(dest)
        os.replace(staging, dest)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


VERSION_TAG = r"[0-9]+\.[0-9]+\.[0-9]+"
LABELS = [
    (r"-x86_64\.exe$", "ویندوز ۶۴ بیتی"),
    (r"-x86_64\.msi$", "ویندوز ۶۴ بیتی (MSI)"),
    (r"-aarch64\.dmg$", "مک (Apple Silicon)"),
    (r"-x86_64\.dmg$", "مک (Intel)"),
    (r"-universal.*\.apk$", "اندروید (همه‌ی گوشی‌ها)"),
    (r"-aarch64.*\.apk$", "اندروید ۶۴ بیتی (arm64)"),
    (r"-armv7.*\.apk$", "اندروید ۳۲ بیتی (armv7)"),
    (r"-x86_64.*\.apk$", "اندروید x86_64"),
    (r"\.apk$", "اندروید"),
    (r"\.deb$", "لینوکس: اوبونتو و دبیان (deb)"),
    (r"(?<!-suse)\.rpm$", "لینوکس: فدورا و RHEL (rpm)"),
    (r"-suse\.rpm$", "لینوکس: openSUSE (rpm)"),
    (r"\.AppImage$", "لینوکس: بدون نصب (AppImage)"),
]


def vkey(tag):
    return tuple(int(x) for x in tag.split("."))


def releases():
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases?per_page=20",
                                 headers={"User-Agent": "hekmatdesk-sync",
                                          "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def cleanup(keep):
    for d in RELEASES.iterdir():
        if d.is_dir() and re.fullmatch(VERSION_TAG, d.name) and d.name not in keep:
            shutil.rmtree(d)
            log(f"removed old release {d.name}")
    for d in RELEASES.glob(".*-*"):
        shutil.rmtree(d, ignore_errors=True)


OS_OF = [(r"\.dmg$", "mac"), (r"\.(exe|msi)$", "win"), (r"\.apk$", "android"),
         (r"\.(deb|rpm|AppImage)$", "linux")]
ICONS = {
    "mac": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">'
           '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M1 20h22"/></svg>',
    "win": '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M3 5.5l7.5-1v7H3zM11.5 4.3L21 3v8.5h-9.5z'
           'M3 12.5h7.5v7L3 18.5zM11.5 12.5H21V21l-9.5-1.3z"/></svg>',
    "android": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="6" y="2" '
               'width="12" height="20" rx="2"/><path d="M11 18h2"/></svg>',
    "linux": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">'
             '<path d="M4 17l6-5-6-5M12 19h8"/></svg>',
}
PAGE = Path(__file__).with_name("hekmatdesk-page.html")


def section(title, note, tag, pre=False):
    from html import escape
    cards = []
    rank = lambda f: (next((i for i, (pat, _) in enumerate(LABELS) if re.search(pat, f.name)), len(LABELS)), f.name)
    for f in sorted((RELEASES / tag).iterdir(), key=rank):
        if f.name.startswith(("rustdesk-update", ".")):
            continue
        label = next((l for pat, l in LABELS if re.search(pat, f.name)), f.name)
        os_ = next((o for pat, o in OS_OF if re.search(pat, f.name)), "")
        url = f"/rustdesk/rustdesk/releases/download/{tag}/{f.name}"
        cards.append(f'<a class="card" data-os="{os_}" href="{escape(url)}">'
                     f'<span class="ico">{ICONS.get(os_, ICONS["linux"])}</span>'
                     f'<span class="txt"><b>{escape(label)}</b>'
                     f'<small>{escape(f.name)} · {f.stat().st_size / 1e6:.1f} MB</small></span>'
                     f'<span class="go">↓</span></a>')
    return (f'<section class="panel"><div class="rel-head"><h2>{title}</h2>'
            f'<span class="tag">v{escape(tag)}</span></div>'
            + (f'<p class="note{" pre" if pre else ""}">{note}</p>' if note else '<div style="height:16px"></div>')
            + f'<div class="grid">{"".join(cards)}</div></section>')


def write_page(latest, pre):
    parts = []
    if latest:
        parts.append(section("نسخه‌ی پایدار", "برای نصب روی همه‌ی سیستم‌ها.", latest))
    if pre:
        parts.append(section("نسخه‌ی آزمایشی", "", pre, pre=True))
    if not parts:
        parts.append('<section class="panel"><p>هنوز نسخه‌ای منتشر نشده است.</p></section>')
    html = PAGE.read_text(encoding="utf-8").replace("__SECTIONS__", "\n".join(parts))
    write_atomic(ROOT / "index.html", html.encode())


def main():
    try:
        latest_rel = latest_release()
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        latest_rel = None
    latest = latest_rel["tag_name"] if latest_rel else None
    if latest and not re.fullmatch(VERSION_TAG, latest):
        log(f"latest release {latest!r} is not a version tag, ignoring it")
        latest_rel, latest = None, None

    # newest signed pre-release above the latest one, for the download page only
    pre_rel = None
    for r in releases():
        names = {a["name"] for a in r.get("assets", [])}
        if (r.get("prerelease") and not r.get("draft") and re.fullmatch(VERSION_TAG, r["tag_name"])
                and "rustdesk-update.json.sig" in names
                and (not latest or vkey(r["tag_name"]) > vkey(latest))
                and (not pre_rel or vkey(r["tag_name"]) > vkey(pre_rel["tag_name"]))):
            pre_rel = r
    pre = pre_rel["tag_name"] if pre_rel else None

    RELEASES.mkdir(parents=True, exist_ok=True)
    for rel, tag in ((latest_rel, latest), (pre_rel, pre)):
        if tag and not is_mirrored(rel, tag):
            try:
                mirror(rel, tag)
            except Exception as e:
                # keep serving the copy we have, e.g. while a build is still uploading files
                if not (RELEASES / tag / "rustdesk-update.json").exists():
                    raise
                log(f"could not refresh {tag}, keeping the current copy: {e}")
    if latest:
        publish_pointer(latest)
    else:
        log("no release is marked latest yet")
    write_page(latest, pre)
    cleanup({t for t in (latest, pre) if t})


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"sync failed: {e}")
        sys.exit(1)
