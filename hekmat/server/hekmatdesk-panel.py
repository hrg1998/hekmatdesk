#!/usr/bin/env python3
"""HekmatDesk panel: which registered systems are online on our hbbs.

Runs on the RustDesk VM next to hbbs (stdlib only). Peers come from hbbs's own database; their
online state comes from hbbs itself through the same OnlineRequest the client uses for its
address book. hbbs keeps no history, so a poller here records when each ID was last seen online.
"""
import base64
import hmac
import json
import os
import socket
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HBBS_DB = os.environ.get("HBBS_DB", "/var/lib/rustdesk-server/db_v2.sqlite3")
HBBS_PORT = int(os.environ.get("HBBS_PORT", "21115"))
STATE = Path(os.environ.get("PANEL_STATE", "/var/lib/hekmatdesk-panel/state.json"))
LISTEN = (os.environ.get("PANEL_HOST", "0.0.0.0"), int(os.environ.get("PANEL_PORT", "8090")))
USER = os.environ.get("PANEL_USER", "admin")
PASSWORD = os.environ.get("PANEL_PASSWORD", "")
POLL_SECONDS = 15
CHUNK = 100

lock = threading.Lock()
state = {"last_seen": {}, "names": {}}
snapshot = {"peers": [], "checked_at": 0, "error": None}


# ---- hbbs wire format: BytesCodec framing + hand-encoded protobuf ----

def varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def field_bytes(num, data):
    return varint((num << 3) | 2) + varint(len(data)) + data


def read_varint(buf, i):
    shift = n = 0
    while True:
        b = buf[i]
        i += 1
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            return n, i
        shift += 7


def fields(buf):
    i = 0
    while i < len(buf):
        key, i = read_varint(buf, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            val, i = read_varint(buf, i)
        elif wt == 2:
            ln, i = read_varint(buf, i)
            val, i = buf[i:i + ln], i + ln
        elif wt == 5:
            val, i = buf[i:i + 4], i + 4
        elif wt == 1:
            val, i = buf[i:i + 8], i + 8
        else:
            raise ValueError("unsupported wire type")
        yield num, val


def frame(data):
    n = len(data)
    if n <= 0x3F:
        head = bytes([n << 2])
    elif n <= 0x3FFF:
        head = ((n << 2) | 1).to_bytes(2, "little")
    elif n <= 0x3FFFFF:
        head = ((n << 2) | 2).to_bytes(3, "little")
    else:
        head = ((n << 2) | 3).to_bytes(4, "little")
    return head + data


def recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("hbbs closed the connection")
        buf += chunk
    return buf


def recv_frame(sock):
    first = recv_exact(sock, 1)
    head_len = (first[0] & 3) + 1
    head = first + recv_exact(sock, head_len - 1)
    return recv_exact(sock, int.from_bytes(head, "little") >> 2)


def hbbs_host():
    # hbbs treats loopback connections on 21115 as its admin command channel, so reach it
    # through the VM's own LAN address instead (no packet is sent by a UDP connect).
    if os.environ.get("HBBS_HOST"):
        return os.environ["HBBS_HOST"]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]


def query_online(ids):
    """Return the set of IDs hbbs considers online (registered within its timeout)."""
    online = set()
    addr = (hbbs_host(), HBBS_PORT)
    for start in range(0, len(ids), CHUNK):
        part = ids[start:start + CHUNK]
        req = field_bytes(1, b"hekmatdesk-panel")
        for pid in part:
            req += field_bytes(2, pid.encode())
        msg = field_bytes(23, req)  # RendezvousMessage.online_request
        with socket.create_connection(addr, timeout=5) as s:
            s.sendall(frame(msg))
            states = None
            for _ in range(3):
                for num, val in fields(recv_frame(s)):
                    if num == 24:  # RendezvousMessage.online_response
                        states = b"".join(v for n, v in fields(val) if n == 1)
                if states is not None:
                    break
            if states is None:
                raise ConnectionError("no online response from hbbs")
        for i, pid in enumerate(part):
            if i // 8 < len(states) and states[i // 8] & (0x80 >> (i % 8)):
                online.add(pid)
    return online


def read_peers():
    con = sqlite3.connect(f"file:{HBBS_DB}?mode=ro", uri=True, timeout=5)
    try:
        rows = con.execute("select id, created_at, info from peer order by id").fetchall()
    finally:
        con.close()
    peers = []
    for pid, created, info in rows:
        try:
            ip = json.loads(info or "{}").get("ip", "")
        except ValueError:
            ip = ""
        peers.append({"id": pid, "created_at": created, "ip": ip})
    return peers


# ---- state ----

def load_state():
    global state
    try:
        loaded = json.loads(STATE.read_text())
        state = {"last_seen": loaded.get("last_seen", {}), "names": loaded.get("names", {})}
    except (OSError, ValueError):
        pass


def save_state():
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False))
    tmp.replace(STATE)


def poll_once():
    try:
        peers = read_peers()
        online = query_online([p["id"] for p in peers]) if peers else set()
        err = None
    except Exception as e:  # keep the last good list, show the error in the page
        print(f"poll failed: {e}", flush=True)
        with lock:
            snapshot["error"] = str(e)
        return
    now = int(time.time())
    with lock:
        for p in peers:
            p["online"] = p["id"] in online
            if p["online"]:
                state["last_seen"][p["id"]] = now
        snapshot.update(peers=peers, checked_at=now, error=err)
        save_state()


def poller():
    while True:
        poll_once()
        time.sleep(POLL_SECONDS)


# ---- HTTP ----

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def authorized(self):
        if not PASSWORD:
            return True
        want = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
        if hmac.compare_digest(self.headers.get("Authorization", ""), want):
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="HekmatDesk"')
        self.end_headers()
        return False

    def send(self, code, body, ctype):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.authorized():
            return
        if self.path == "/":
            self.send(200, PAGE, "text/html; charset=utf-8")
        elif self.path == "/api/peers":
            with lock:
                peers = [dict(p, last_seen=state["last_seen"].get(p["id"]),
                              name=state["names"].get(p["id"], "")) for p in snapshot["peers"]]
                body = {"peers": peers, "checked_at": snapshot["checked_at"],
                        "error": snapshot["error"], "poll_seconds": POLL_SECONDS}
            self.send(200, json.dumps(body, ensure_ascii=False), "application/json")
        else:
            self.send(404, "not found", "text/plain")

    def do_POST(self):
        if not self.authorized():
            return
        if self.path != "/api/name":
            self.send(404, "not found", "text/plain")
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(min(n, 4096)))
            pid, name = str(req["id"]), str(req.get("name", "")).strip()[:100]
        except (ValueError, KeyError, TypeError):
            self.send(400, "bad request", "text/plain")
            return
        with lock:
            if name:
                state["names"][pid] = name
            else:
                state["names"].pop(pid, None)
            save_state()
        self.send(200, "{}", "application/json")


PAGE = """<!DOCTYPE html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>HekmatDesk — سیستم‌ها</title>
<style>
:root { --bg:#f6f7f9; --card:#fff; --ink:#1d2330; --mute:#6b7280; --line:#e5e7eb;
        --on:#16a34a; --off:#9ca3af; --acc:#2563eb; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#111418; --card:#1a1f26; --ink:#e7eaee; --mute:#9aa3ae; --line:#2a313b; --off:#5b6470; }
}
* { box-sizing:border-box; }
body { margin:0; font-family: Vazirmatn, Tahoma, "Segoe UI", sans-serif; background:var(--bg); color:var(--ink); }
main { max-width:1000px; margin:0 auto; padding:24px 16px; }
h1 { font-size:20px; margin:0 0 16px; }
.stats { display:flex; gap:12px; margin-bottom:16px; flex-wrap:wrap; }
.stat { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:12px 16px; min-width:140px; }
.stat b { display:block; font-size:24px; }
.stat span { color:var(--mute); font-size:13px; }
.bar { display:flex; gap:8px; margin-bottom:12px; flex-wrap:wrap; align-items:center; }
input[type=search] { flex:1; min-width:200px; padding:8px 10px; border:1px solid var(--line); border-radius:8px; background:var(--card); color:var(--ink); }
label { color:var(--mute); font-size:14px; }
table { width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--line); border-radius:10px; overflow:hidden; }
th, td { padding:10px 12px; text-align:right; border-bottom:1px solid var(--line); font-size:14px; }
th { color:var(--mute); font-weight:600; font-size:13px; }
tr:last-child td { border-bottom:none; }
.id { font-family: ui-monospace, Menlo, Consolas, monospace; direction:ltr; unicode-bidi:embed; }
.dot { display:inline-block; width:9px; height:9px; border-radius:50%; margin-left:6px; background:var(--off); }
.dot.on { background:var(--on); }
.name { border:1px solid transparent; background:transparent; color:var(--ink); padding:4px 6px; border-radius:6px; width:100%; font:inherit; }
.name:hover, .name:focus { border-color:var(--line); outline:none; }
.mute { color:var(--mute); }
.err { background:#fee2e2; color:#991b1b; padding:8px 12px; border-radius:8px; margin-bottom:12px; display:none; }
.empty { text-align:center; color:var(--mute); padding:32px; }
</style>
</head>
<body>
<main>
  <h1>سیستم‌های HekmatDesk</h1>
  <div class="err" id="err"></div>
  <div class="stats">
    <div class="stat"><b id="sOn">–</b><span>آنلاین</span></div>
    <div class="stat"><b id="sAll">–</b><span>کل سیستم‌ها</span></div>
    <div class="stat"><b id="sAt" style="font-size:16px">–</b><span>آخرین بررسی</span></div>
  </div>
  <div class="bar">
    <input type="search" id="q" placeholder="جستجو در شناسه، نام یا IP">
    <label><input type="checkbox" id="onlyOn"> فقط آنلاین‌ها</label>
  </div>
  <table>
    <thead><tr><th>وضعیت</th><th>شناسه</th><th>نام</th><th>IP</th><th>آخرین آنلاین</th><th>ثبت</th></tr></thead>
    <tbody id="rows"><tr><td colspan="6" class="empty">در حال بارگذاری…</td></tr></tbody>
  </table>
</main>
<script>
let data = {peers: []};
const fmt = new Intl.DateTimeFormat('fa-IR', {dateStyle: 'short', timeStyle: 'short'});
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function ago(t) {
  if (!t) return '<span class="mute">هرگز</span>';
  const s = Math.floor(Date.now() / 1000) - t;
  if (s < 60) return 'همین الان';
  if (s < 3600) return Math.floor(s / 60) + ' دقیقه پیش';
  if (s < 86400) return Math.floor(s / 3600) + ' ساعت پیش';
  return fmt.format(new Date(t * 1000));
}
function render() {
  const q = document.getElementById('q').value.trim().toLowerCase();
  const onlyOn = document.getElementById('onlyOn').checked;
  const list = data.peers
    .filter(p => !onlyOn || p.online)
    .filter(p => !q || [p.id, p.name, p.ip].some(v => (v || '').toLowerCase().includes(q)))
    .sort((a, b) => (b.online - a.online) || ((b.last_seen || 0) - (a.last_seen || 0)) || a.id.localeCompare(b.id));
  document.getElementById('sOn').textContent = data.peers.filter(p => p.online).length.toLocaleString('fa-IR');
  document.getElementById('sAll').textContent = data.peers.length.toLocaleString('fa-IR');
  document.getElementById('sAt').textContent = data.checked_at ? fmt.format(new Date(data.checked_at * 1000)) : '–';
  const err = document.getElementById('err');
  err.style.display = data.error ? 'block' : 'none';
  err.textContent = data.error ? 'خطا در ارتباط با سرور: ' + data.error : '';
  const rows = document.getElementById('rows');
  if (document.activeElement && document.activeElement.classList.contains('name')) return;
  rows.innerHTML = list.length ? list.map(p => `<tr>
      <td><span class="dot ${p.online ? 'on' : ''}"></span>${p.online ? 'آنلاین' : '<span class="mute">آفلاین</span>'}</td>
      <td class="id">${esc(p.id)}</td>
      <td><input class="name" data-id="${esc(p.id)}" value="${esc(p.name)}" placeholder="—"></td>
      <td class="id">${esc(p.ip.replace(/^::ffff:/, ''))}</td>
      <td>${p.online ? 'همین الان' : ago(p.last_seen)}</td>
      <td class="mute">${esc((p.created_at || '').slice(0, 10))}</td>
    </tr>`).join('') : '<tr><td colspan="6" class="empty">سیستمی پیدا نشد</td></tr>';
}
async function load() {
  try {
    data = await (await fetch('/api/peers')).json();
  } catch (e) {
    data.error = 'پنل در دسترس نیست';
  }
  render();
}
document.getElementById('q').addEventListener('input', render);
document.getElementById('onlyOn').addEventListener('change', render);
document.getElementById('rows').addEventListener('change', async e => {
  if (!e.target.classList.contains('name')) return;
  const id = e.target.dataset.id, name = e.target.value;
  await fetch('/api/name', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id, name})});
  const p = data.peers.find(p => p.id === id); if (p) p.name = name;
  e.target.blur(); render();
});
document.getElementById('rows').addEventListener('keydown', e => {
  if (e.key === 'Enter' && e.target.classList.contains('name')) e.target.blur();
});
load();
setInterval(load, 10000);
</script>
</body>
</html>
"""


def main():
    STATE.parent.mkdir(parents=True, exist_ok=True)
    load_state()
    threading.Thread(target=poller, daemon=True).start()
    print(f"listening on {LISTEN[0]}:{LISTEN[1]}", flush=True)
    ThreadingHTTPServer(LISTEN, Handler).serve_forever()


if __name__ == "__main__":
    main()
