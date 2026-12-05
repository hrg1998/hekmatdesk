# HekmatDesk

RustDesk client with HekmatDesk branding and our self-hosted server baked in.
Upstream source stays untouched; branding is applied at build time.

| File | Purpose |
|---|---|
| `apply_branding.py` | Sets app name, server `185.129.199.67`, server key, exe/app metadata, copies `overlay/` over the tree |
| `assets/*.svg` | Logo sources (Hekmat "H" mark, wordmark) |
| `make_icons.py` | Renders `assets/` into `overlay/` (all icon sizes for Windows, macOS, Linux, Android). Run on macOS with `rsvg-convert` + Pillow |
| `make_workflow.py` | Generates `.github/workflows/hekmat-build.yml` from upstream `flutter-build.yml` |

## Build

https://github.com/hrg1998/hekmatdesk/actions → **HekmatDesk build** → Run workflow, tick the platforms.
Installers land in the `nightly` release of this repo (and as run artifacts).

## Update from upstream

```bash
git fetch upstream && git merge upstream/master
python3 hekmat/make_workflow.py
git commit -am "Sync upstream" && git push
```

## Change server

Edit `SERVER` / `KEY` in `apply_branding.py`. The key is `/var/lib/rustdesk-server/id_ed25519.pub` on the server.
