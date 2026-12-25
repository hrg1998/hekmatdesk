# HekmatDesk

RustDesk client with HekmatDesk branding and our self-hosted server baked in.
Upstream source stays untouched; branding is applied at build time.

| File | Purpose |
|---|---|
| `apply_branding.py` | Sets app name, server `desk.aryatag.ir`, server key, exe/app metadata, copies `overlay/` over the tree |
| `assets/*.svg` | Logo sources (Hekmat "H" mark, wordmark) |
| `make_icons.py` | Renders `assets/` into `overlay/` (all icon sizes for Windows, macOS, Linux, Android). Run on macOS with `rsvg-convert` + Pillow |
| `make_workflow.py` | Generates `.github/workflows/hekmat-build.yml` from upstream `flutter-build.yml` |

## Build

https://github.com/hrg1998/hekmatdesk/actions → **HekmatDesk build** → Run workflow, tick the platforms.
Installers land in the `nightly` release of this repo (and as run artifacts).

## Release an update (auto-update)

1. Actions → **HekmatDesk build** → Run workflow, set **version** higher than the last release (e.g. `1.5.6`).
   The installers and the signed `rustdesk-update.json` land in a *pre-release* with that tag.
2. Test the pre-release installers.
3. On the release page: Edit → untick *pre-release*, tick **Set as the latest release** → Update.

Within 10 minutes the RustDesk VM (`hekmatdesk-sync.timer`) mirrors it to `https://desk.aryatag.ir`,
after checking the signature and every installer's sha256. Installed clients check daily (and on
startup) and update silently when idle; "Auto update" is on by default.

Signing key: public key in `apply_branding.py` / `server/hekmatdesk-sync.py`, seed in the
`UPDATE_SIGNING_SEED` repo secret (backup kept offline). Server files: `server/`.

## Online systems panel

`server/hekmatdesk-panel.py` (+ `.service`) runs on the RustDesk VM at `http://192.168.10.198:8090`
(LAN only; port 8090 is not forwarded). It lists every ID registered in hbbs's database and asks hbbs
which are online, the same way the client's address book does. It records "last online" itself and
lets you give each ID a name. Login: `admin`, password in `/etc/hekmatdesk-panel.env` on the VM.

## Linux

Built from the `stable` branch: tick only **linux** and set **version** to an existing release (e.g. `1.5.6`)
to add the x64 deb, rpm (Fedora, openSUSE) and AppImage to it; the signed update metadata is left alone.
Packages, service and binary are named `hekmatdesk`, so they install next to RustDesk. They reach the
release only after `test_linux.sh` installed and started them. The site picks up files added to a release
within 10 minutes. There is no auto-update on Linux.

## Update from upstream

```bash
git fetch upstream && git merge upstream/master
python3 hekmat/make_workflow.py
git commit -am "Sync upstream" && git push
```

## Change server

Edit `SERVER` / `KEY` in `apply_branding.py`. The key is `/var/lib/rustdesk-server/id_ed25519.pub` on the server.
