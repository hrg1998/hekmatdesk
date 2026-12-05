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
    (r"\.apk$", "اندروید"),
    (r"\.deb$", "لینوکس (deb)"),
    (r"\.rpm$", "لینوکس (rpm)"),
    (r"\.AppImage$", "لینوکس (AppImage)"),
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


def section(title, note, tag):
    from html import escape
    rows = []
    for f in sorted((RELEASES / tag).iterdir()):
        if f.name.startswith("rustdesk-update"):
            continue
        label = next((l for pat, l in LABELS if re.search(pat, f.name)), f.name)
        url = f"/rustdesk/rustdesk/releases/download/{tag}/{f.name}"
        rows.append(f'<a class="dl" href="{escape(url)}"><b>{escape(label)}</b>'
                    f'<span>{escape(f.name)} · {f.stat().st_size / 1e6:.1f} MB</span></a>')
    return (f'<section><h2>{title} <small>{escape(tag)}</small></h2><p>{note}</p>'
            + "".join(rows) + "</section>")


def write_page(latest, pre):
    parts = []
    if latest:
        parts.append(section("نسخه‌ی پایدار", "برای نصب روی همه‌ی سیستم‌ها.", latest))
    if pre:
        parts.append(section("نسخه‌ی آزمایشی", "فقط برای تست؛ هنوز به‌صورت خودکار برای کلاینت‌ها ارسال نمی‌شود.", pre))
    if not parts:
        parts.append("<p>هنوز نسخه‌ای منتشر نشده است.</p>")
    html = f"""<!DOCTYPE html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>دانلود HekmatDesk</title>
<style>
body{{font-family:Vazirmatn,Tahoma,sans-serif;background:#f4f7fb;color:#0B2A6F;margin:0;padding:32px 16px}}
main{{max-width:640px;margin:auto}}
h1{{margin:0 0 4px}} h2 small{{color:#14B8C8;font-weight:normal}}
section{{background:#fff;border-radius:12px;padding:16px 20px;margin:20px 0;box-shadow:0 1px 4px #0001}}
.dl{{display:flex;justify-content:space-between;gap:12px;padding:12px;margin:8px 0;border:1px solid #dde5f2;
border-radius:8px;text-decoration:none;color:inherit}} .dl:hover{{border-color:#1450B8;background:#f0f5ff}}
.dl span{{color:#667;font-size:13px;direction:ltr}} footer{{color:#667;font-size:13px}}
</style></head><body><main>
<h1>HekmatDesk</h1><p>نرم‌افزار ریموت دسکتاپ هکمت</p>
{''.join(parts)}
<footer>ویندوز: اگر SmartScreen هشدار داد، More info ← Run anyway.<br>
مک: بعد از نصب، روی برنامه راست‌کلیک ← Open.</footer>
</main></body></html>
"""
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
        if tag and not (RELEASES / tag / "rustdesk-update.json").exists():
            mirror(rel, tag)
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
