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
KEEP = 2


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


def cleanup(current):
    dirs = [d for d in RELEASES.iterdir() if d.is_dir() and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", d.name)]
    dirs.sort(key=lambda d: tuple(int(x) for x in d.name.split(".")), reverse=True)
    for d in dirs[KEEP:]:
        if d.name != current:
            shutil.rmtree(d)
            log(f"removed old release {d.name}")
    for d in RELEASES.glob(".*-*"):
        shutil.rmtree(d, ignore_errors=True)


def main():
    try:
        rel = latest_release()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            log("no release is marked latest yet, nothing to do")
            return
        raise
    tag = rel["tag_name"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", tag):
        log(f"latest release {tag!r} is not a version tag, nothing to do")
        return
    if not (RELEASES / tag / "rustdesk-update.json").exists():
        mirror(rel, tag)
    publish_pointer(tag)
    cleanup(tag)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"sync failed: {e}")
        sys.exit(1)
