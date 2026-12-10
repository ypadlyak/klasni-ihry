#!/usr/bin/env python3
# © 2026 Юрій Падляк (Yuriy Padlyak). «Класні ігри».
# Ліцензія CC BY-NC-SA 4.0 (див. LICENSE). Продаж або платне поширення лише за окремою ліцензією автора.
"""Класний сервер для гри «Пульт властивостей» (6 клас, змінювання значень властивостей обʼєкта в програмі).

Запуск на вчительському ноутбуці:
    python3 vlastyvosti-server.py            # порт 8000
    python3 vlastyvosti-server.py 8080       # інший порт
    python3 vlastyvosti-server.py --reset    # почати рейтинг з нуля

При першому запуску сервер сам завантажить редактор Скретч (близько 25 МБ), потрібен інтернет.
Бібліотеці спрайтів і тл інтернет потрібен і на уроці: малюнки приходять з сайту Скретч.

Дві підгрупи підряд: між ними натисніть «Новий клас» на проєкторі.
Підсумок першої підгрупи збережеться і буде видно на табло для порівняння.

Учні відкривають  http://<IP ноутбука>:8000
Проєктор:         http://localhost:8000/board
Лише стандартна бібліотека Python, нічого не треба встановлювати.
"""
import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "vlastyvosti.html")
BOARD = os.path.join(HERE, "vlastyvosti-board.html")
DATA = os.path.join(HERE, "vlastyvosti-scores.json")
CERT_DIR = os.path.join(HERE, ".house-cert")
https_on = False
tls_ctx = None
HEAD = ('<!doctype html><html lang="uk"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">\n')

lock = threading.Lock()
players = {}
ceremony = None  # frozen top-3 while prizes are being handed out
round_ = None  # class timer: {"id", "minutes", "ends" (epoch ms)}
session = ""  # class session id; browsers from an older session forget their state
prev = None  # summary of the previous group (other subgroup), shown on the board


def new_session():
    return os.urandom(6).hex()


def load():
    global players, session, prev
    try:
        with open(DATA, encoding="utf-8") as f:
            d = json.load(f)
        players, session, prev = d["players"], d["session"], d.get("prev")
    except (OSError, ValueError, TypeError, KeyError):
        players, session, prev = {}, new_session(), None


def persist():
    tmp = DATA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"session": session, "players": players, "prev": prev}, f, ensure_ascii=False)
    os.replace(tmp, DATA)


# ---------- archive: every attempt of every class is kept, for formative assessment ----------
# One file per class (session) in klas/results/: <day>-<game>-<session>.json. «Новий клас» and --reset
# start a new file and never delete the old one. It holds students' names: do not publish it.
RESULTS = os.path.join(HERE, "results")
APP_ID = os.path.splitext(os.path.basename(APP))[0]
archive = None


def archive_file():
    return os.path.join(RESULTS, archive["day"] + "-" + APP_ID + "-" + archive["session"] + ".json")


def archive_open():
    global archive
    if archive and archive["session"] == session:
        return
    try:  # the same class after a server restart: continue its file
        for fn in sorted(os.listdir(RESULTS)):
            if fn.endswith("-" + APP_ID + "-" + session + ".json"):
                with open(os.path.join(RESULTS, fn), encoding="utf-8") as f:
                    archive = json.load(f)
                return
    except (OSError, ValueError):
        pass
    archive = {"app": APP_ID, "session": session, "day": time.strftime("%Y-%m-%d"),
               "started": time.strftime("%Y-%m-%d %H:%M"), "attempts": {}}


def archive_row(name, row):
    """Keep the latest state of this attempt; a new attempt («Ще раз») gets its own entry."""
    archive_open()
    key = row["attempt"] or ("name:" + name.lower())
    now = time.strftime("%H:%M:%S")
    a = archive["attempts"].setdefault(key, {"first": now})
    a.update(row)
    a["name"], a["last"] = name, now
    archive["updated"] = time.strftime("%Y-%m-%d %H:%M")
    try:
        os.makedirs(RESULTS, exist_ok=True)
        tmp = archive_file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(archive, f, ensure_ascii=False, indent=1)
        os.replace(tmp, archive_file())
    except OSError as e:
        print("  Не вдалося записати архів результатів:", e)


def summary():
    """Short result of the group that is being cleared, to compare the two subgroups."""
    rows = board()
    fin = [r for r in rows if r["finished"]]
    if not rows:
        return None
    return {
        "when": time.strftime("%H:%M"),
        "players": len(rows),
        "finished": len(fin),
        "best": {"name": fin[0]["name"], "score": fin[0]["score"]} if fin else None,
        "avg": round(sum(r["score"] for r in fin) / len(fin)) if fin else 0,
        "top": [{"name": r["name"], "score": r["score"]} for r in fin[:3]],
    }


def clear_class():
    """New class: empty the board and make every open browser start fresh."""
    global players, session, ceremony, round_, prev
    prev = summary() or prev
    players, session, ceremony, round_ = {}, new_session(), None, None
    persist()


def num(v, lo=0, hi=100000):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return lo


def follow_rename(key, attempt):
    """A student who changed their name keeps one row: rows from the same attempt move to the new name."""
    if not attempt:
        return
    for k in list(players):
        q = players[k]
        if k == key or attempt not in ((q.get("cur") or {}).get("attempt"), (q.get("best") or {}).get("attempt")):
            continue
        old = players.pop(k)
        mine = players.get(key)
        if mine is None:
            players[key] = old
        else:
            ob, mb = old.get("best"), mine.get("best")
            if ob and (not mb or ob["score"] > mb["score"]):
                mine["best"] = ob


def board():
    now = time.time()
    rows = []
    for p in players.values():
        c, b = p.get("cur") or {}, p.get("best")
        # only finished attempts count; an unfinished one only shows progress
        rows.append({
            "name": p["name"],
            "score": b["score"] if b else 0,
            "finished": bool(b),
            "step": c.get("step", 0),
            "steps": c.get("steps", 8),
            "stars": b["stars"] if b else 0,
            "time": b["time"] if b else 0,
            "badges": b.get("badges", []) if b else [],
            "drawing": bool(c) and not c.get("finished") and now - p.get("seen", 0) < 90,
        })
    rows.sort(key=lambda r: (not r["finished"], -r["score"], r["time"], -r["step"]))
    return rows


def round_state():
    if not round_:
        return None
    return dict(round_, over=time.time() * 1000 > round_["ends"])


def round_closed():
    """True once the class timer has run out (5 s grace for slow wifi)."""
    return bool(round_) and time.time() * 1000 > round_["ends"] + 5000


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent, only picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def make_cert(ip):
    """Self-signed certificate so browsers allow the camera (needs https outside localhost)."""
    os.makedirs(CERT_DIR, exist_ok=True)
    # one key per address: a shared key.pem got overwritten on another network and broke older certs
    crt, key = os.path.join(CERT_DIR, f"cert-{ip}.pem"), os.path.join(CERT_DIR, f"key-{ip}.pem")
    if os.path.exists(crt) and os.path.exists(key):
        try:
            ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(crt, key)
            return crt, key
        except (OSError, ssl.SSLError):
            pass  # mismatched or broken pair: make a fresh one
    base = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "825",
            "-keyout", key, "-out", crt, "-subj", "/CN=house-perspective"]
    san = ["-addext", f"subjectAltName=IP:{ip},DNS:localhost,IP:127.0.0.1"]
    for cmd in (base + san, base):
        try:
            if subprocess.run(cmd, capture_output=True).returncode == 0:
                return crt, key
        except OSError:
            return None  # no openssl (e.g. Windows): run on plain http, selfies only on the teacher laptop
    return None


def public_url():
    ip = lan_ip()
    return f"http://{ip}:{PORT}"  # plain http: no certificate warning that scares students off


class DualServer(ThreadingHTTPServer):
    """One port for both http:// and https://: peek at the first byte of each connection."""
    request_queue_size = 128  # a whole class connects in the same second; the default 5 drops connections
    def finish_request(self, request, client_address):
        if tls_ctx is not None:
            try:
                request.settimeout(10)
                first = request.recv(1, socket.MSG_PEEK)
                if first == b"\x16":  # TLS handshake record
                    request = tls_ctx.wrap_socket(request, server_side=True)
                request.settimeout(None)
            except (OSError, ssl.SSLError):
                return
        try:
            super().finish_request(request, client_address)
        except (ssl.SSLError, ConnectionError):
            pass


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def json(self, obj, code=200):
        self.send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            with open(APP, encoding="utf-8") as f:
                self.send(200, (HEAD + f.read() + "\n</html>").encode(), "text/html; charset=utf-8")
        elif path == "/board":
            with open(BOARD, encoding="utf-8") as f:
                self.send(200, f.read().encode(), "text/html; charset=utf-8")
        elif path == "/api/ping":
            self.json({"ok": True, "app": "vlastyvosti", "session": session})
        elif path == "/api/board":
            with lock:
                self.json({"board": board(), "url": public_url(), "ceremony": ceremony, "session": session, "prev": prev,
                           "round": round_state(), "now": int(time.time() * 1000),
                           "teacher": self.is_local()})
        elif path.startswith("/scratch/") or path.startswith("/chunks/"):
            self.scratch_file(path)
        else:
            self.send(404, b"not found", "text/plain")

    def scratch_file(self, path):
        rel = path[len("/scratch/"):] if path.startswith("/scratch/") else path[1:]
        rel = rel or "index.html"
        full = os.path.normpath(os.path.join(SCR, *[p for p in rel.split("/") if p]))
        if not full.startswith(SCR + os.sep) or not os.path.isfile(full):
            return self.send(404, b"not found", "text/plain")
        gz = "gzip" in (self.headers.get("Accept-Encoding") or "") and os.path.isfile(full + ".gz")
        key = full + (".gz" if gz else "")
        body = scr_cache.get(key)
        if body is None:
            with open(key, "rb") as f:
                body = f.read()
            scr_cache[key] = body
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(os.path.splitext(full)[1].lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=86400")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionError, ssl.SSLError):
            pass

    def is_local(self):
        """The teacher laptop: localhost, or the laptop's own network address (the URL shown on the board)."""
        ip = self.client_address[0]
        if ip.startswith("::ffff:"):
            ip = ip[7:]
        return ip in ("127.0.0.1", "::1") or ip == lan_ip()

    def do_POST(self):
        global ceremony, round_
        path = self.path.split("?")[0]
        if path == "/api/clear":
            if not self.is_local():
                return self.json({"error": "only from the teacher laptop"}, 403)
            with lock:
                clear_class()
                return self.json({"ok": True, "session": session})
        if path == "/api/round":
            if not self.is_local():
                return self.json({"error": "only from the teacher laptop"}, 403)
            n = num(self.headers.get("Content-Length"), 0, 1024)
            try:
                d = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                d = {}
            with lock:
                if d.get("action") == "start":
                    mins = num(d.get("minutes"), 1, 60)
                    now = int(time.time() * 1000)
                    round_ = {"id": str(now), "minutes": mins, "ends": now + mins * 60000}
                elif d.get("action") == "stop":
                    round_ = None
                return self.json({"ok": True, "round": round_state()})
        if path == "/api/ceremony":
            if not self.is_local():
                return self.json({"error": "only from the teacher laptop"}, 403)
            n = num(self.headers.get("Content-Length"), 0, 1024)
            try:
                action = json.loads(self.rfile.read(n) or b"{}").get("action")
            except ValueError:
                action = None
            with lock:
                if action == "start":
                    top = [{"name": r["name"], "score": r["score"], "stars": r["stars"], "time": r["time"]}
                           for r in board() if r["finished"]][:3]
                    ceremony = {"id": str(int(time.time() * 1000)), "top": top}
                elif action == "stop":
                    ceremony = None
                return self.json({"ok": True, "ceremony": ceremony})
        if path != "/api/progress":
            return self.send(404, b"not found", "text/plain")
        n = num(self.headers.get("Content-Length"), 0, 8192)
        try:
            d = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self.json({"error": "bad json"}, 400)
        name = " ".join(str(d.get("name", "")).split())[:40]
        if len(name) < 2:
            return self.json({"error": "name"}, 400)
        row = {
            "attempt": str(d.get("attempt", ""))[:16],
            "score": num(d.get("score"), 0, 5000),
            "step": num(d.get("step"), 0, 30),
            "steps": num(d.get("steps"), 1, 30),
            "stars": num(d.get("stars"), 0, 60),
            "mistakes": num(d.get("mistakes"), 0, 10000),
            "time": num(d.get("time"), 0, 100000),
            "finished": bool(d.get("finished")),
            "badges": [str(b)[:20] for b in (d.get("badges") or [])][:8],
        }
        with lock:
            if d.get("session") != session:  # a browser left over from an earlier class
                return self.json({"ok": False, "stale": True, "session": session})
            if ceremony or round_closed():  # frozen: award ceremony or time is up
                return self.json({"ok": True, "frozen": True, "board": board(), "ceremony": ceremony,
                                  "round": round_state(), "now": int(time.time() * 1000)})
            key = name.lower()
            follow_rename(key, row["attempt"])
            p = players.setdefault(key, {"name": name, "best": None})
            p["name"], p["cur"], p["seen"] = name, row, time.time()
            archive_row(name, row)
            if row["finished"] and (not p["best"] or row["score"] > p["best"]["score"]):
                p["best"] = row
            persist()
            self.json({"ok": True, "board": board(), "ceremony": ceremony,
                       "round": round_state(), "now": int(time.time() * 1000)})


# ---------- the Scratch editor, served from this laptop ----------
# The game reads the student's project straight from the editor, which only works when the editor comes
# from the same address as the game. scratch.mit.edu and TurboWarp do not allow being put inside another page.
# So on first start the server downloads the open-source Scratch 3 editor (scratch-gui, AGPL-3.0,
# https://github.com/scratchfoundation/scratch-gui) pinned to one build, into klas/.scratch-gui/.
# It is not part of this repository and is not published with the site.
SCR = os.path.join(HERE, ".scratch-gui")
SCR_COMMIT = "0c070cce72fd070c562bd0211dbb94007526bc71"
SCR_RAW = "https://raw.githubusercontent.com/scratchfoundation/scratch-gui/" + SCR_COMMIT + "/"
SCR_TREE = "https://api.github.com/repos/scratchfoundation/scratch-gui/git/trees/" + SCR_COMMIT + "?recursive=1"
# scratch-storage asks for this worker, but the upstream build does not ship it. Same protocol, written here.
FETCH_WORKER = """/* Replacement for scratch-storage's fetch worker (missing from the upstream scratch-gui build).
   Receives {id, url, options}; answers with an array of {id, buffer} or {id, error}. */
self.postMessage({support: {fetch: typeof fetch !== 'undefined'}});
self.addEventListener('message', ({data}) => {
  const {id, url, options} = data;
  const opts = Object.assign({}, options);
  if (Array.isArray(opts.headers)) opts.headers = new Headers(opts.headers);
  fetch(url, opts)
    .then(r => (r.ok ? r.arrayBuffer() : r.status === 404 ? null : Promise.reject(new Error('HTTP ' + r.status))))
    .then(buffer => self.postMessage([{id, buffer}], buffer ? [buffer] : []))
    .catch(e => self.postMessage([{id, error: String(e && e.message || e)}]));
});
"""
MIME = {".js": "text/javascript; charset=utf-8", ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml",
        ".json": "application/json", ".png": "image/png", ".jpg": "image/jpeg", ".gif": "image/gif",
        ".ico": "image/x-icon", ".css": "text/css", ".wav": "audio/wav", ".mp3": "audio/mpeg", ".txt": "text/plain; charset=utf-8"}
scr_cache = {}


def ensure_scratch():
    """Download the pinned editor build once. About 25 MB, needs internet only the first time."""
    import concurrent.futures
    import gzip
    import re
    import urllib.request
    done = os.path.join(SCR, ".complete-" + SCR_COMMIT[:12])
    if os.path.exists(done):
        return True
    print("  Перший запуск: завантажую редактор Скретч (близько 25 МБ, лише один раз)...", flush=True)
    try:
        req = urllib.request.Request(SCR_TREE, headers={"Accept": "application/vnd.github+json", "User-Agent": "klasni-ihry"})
        tree = json.loads(urllib.request.urlopen(req, timeout=60).read())["tree"]
        want = ["index.html", "gui.js", "gui.js.LICENSE.txt", "extension-worker.js", "extension-worker.js.LICENSE.txt"]
        for t in tree:
            p = t["path"]
            if t["type"] != "blob" or p.endswith(".map") or p.startswith("static/microbit"):
                continue
            if p.startswith("chunks/") or p.startswith("static/blocks-media/") or p == "static/favicon.ico" or (
                    p.startswith("static/assets/") and p.rsplit(".", 1)[-1] in ("svg", "jpg")):
                want.append(p)

        def get(p):
            dst = os.path.join(SCR, *p.split("/"))
            if os.path.exists(dst):
                return
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            data = urllib.request.urlopen(SCR_RAW + p, timeout=120).read()
            with open(dst + ".part", "wb") as f:
                f.write(data)
            os.replace(dst + ".part", dst)

        with concurrent.futures.ThreadPoolExecutor(12) as ex:
            list(ex.map(get, want))
        with open(os.path.join(SCR, "gui.js"), encoding="utf-8") as f:
            m = re.search(r"chunks/fetch-worker\.[0-9a-f]+\.js", f.read())
        if m:
            with open(os.path.join(SCR, *m.group(0).split("/")), "w", encoding="utf-8") as f:
                f.write(FETCH_WORKER)
        for name in ("gui.js", "extension-worker.js"):  # 18 MB editor goes over Wi-Fi as about 6 MB
            src = os.path.join(SCR, name)
            with open(src, "rb") as f, gzip.open(src + ".gz", "wb", 9) as g:
                g.write(f.read())
        open(done, "w").close()
        print("  Редактор Скретч готовий.", flush=True)
        return True
    except Exception as e:
        print(f"  Не вдалося завантажити Скретч: {e}\n  Перевір інтернет і запусти сервер ще раз.", flush=True)
        return False


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    PORT = int(args[0]) if args else 8000
    if not ensure_scratch():
        sys.exit(1)
    load()  # keep the previous group's summary even when starting fresh
    if "--reset" in sys.argv:
        clear_class()
    ip = lan_ip()
    cert = None if "--no-https" in sys.argv else make_cert(ip)
    if cert:
        try:
            tls_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls_ctx.load_cert_chain(*cert)
            https_on = True
        except (OSError, ssl.SSLError) as e:
            tls_ctx = None
            print(f"  https не запустився: {e}")
    srv = DualServer(("0.0.0.0", PORT), H)
    if https_on:
        print(f"\n  Учням: http://{ip}:{PORT}")
        print(f"     для селфі з камерою: https://{ip}:{PORT} (браузер попередить про сертифікат: Додатково, потім Перейти)")
    else:
        print(f"\n  Учням: http://{ip}:{PORT}")
    print(f"  Проєктор:  http://localhost:{PORT}/board")
    print(f"  Рейтинг зберігається в {DATA}")
    print("  Зупинити: Ctrl+C\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
