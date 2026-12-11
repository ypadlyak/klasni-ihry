#!/usr/bin/env python3
# © 2026 Юрій Падляк (Yuriy Padlyak). «Класні ігри».
# Ліцензія CC BY-NC-SA 4.0 (див. LICENSE). Продаж або платне поширення лише за окремою ліцензією автора.
"""Класний сервер для гри «Лічильники» (9 клас, знаходження підсумкових величин).

Запуск на вчительському ноутбуці:
    python3 lichylnyky-server.py            # порт 8000
    python3 lichylnyky-server.py 8080       # інший порт
    python3 lichylnyky-server.py --reset    # почати рейтинг з нуля

При першому запуску сервер сам завантажить Python для браузера (Pyodide, близько 12 МБ), потрібен інтернет.
На уроці інтернет уже не потрібен.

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
APP = os.path.join(HERE, "lichylnyky.html")
BOARD = os.path.join(HERE, "lichylnyky-board.html")
DATA = os.path.join(HERE, "lichylnyky-scores.json")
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

# PULSE-MODULE: warm-up recall answers (1 right, 0 wrong) and the exit question, summarized for the board without names
def pulse_of(d):
    out = {}
    r = d.get("recall")
    if isinstance(r, list):
        out["recall"] = [v if v in (0, 1) and not isinstance(v, bool) else None for v in r[:6]]
    x = d.get("exit")
    if isinstance(x, dict):
        out["exit"] = {"conf": num(x.get("conf"), 0, 3), "hard": num(x.get("hard"), -2, 30)}
    return out


def pulse_summary():
    rec, conf, hard, n_rec, n_exit = [], [0, 0, 0], {}, 0, 0
    for p in players.values():
        pl = p.get("pulse") or {}
        r = pl.get("recall") or []
        if any(v is not None for v in r):
            n_rec += 1
        for i, v in enumerate(r):
            while len(rec) <= i:
                rec.append([0, 0])
            if v is not None:
                rec[i][0] += v
                rec[i][1] += 1
        e = pl.get("exit")
        if e and (e["conf"] or e["hard"] > -2):
            n_exit += 1
            if e["conf"]:
                conf[e["conf"] - 1] += 1
            if e["hard"] > -2:
                hard[e["hard"]] = hard.get(e["hard"], 0) + 1
    top = sorted(hard.items(), key=lambda kv: -kv[1])[:4]
    return {"recall": rec, "conf": conf, "hard": [[k, v] for k, v in top], "nrec": n_rec, "nexit": n_exit}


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
            self.json({"ok": True, "app": "lichylnyky", "session": session})
        elif path == "/api/board":
            with lock:
                self.json({"board": board(), "pulse": pulse_summary(), "url": public_url(), "ceremony": ceremony, "session": session, "prev": prev,
                           "round": round_state(), "now": int(time.time() * 1000),
                           "teacher": self.is_local()})
        elif path.startswith("/pyodide/"):
            self.pyodide_file(path[len("/pyodide/"):])
        else:
            self.send(404, b"not found", "text/plain")

    def pyodide_file(self, rel):
        if rel not in PYO_FILES:
            return self.send(404, b"not found", "text/plain")
        full = os.path.join(PYO, rel)
        gz = "gzip" in (self.headers.get("Accept-Encoding") or "") and os.path.isfile(full + ".gz")
        key = full + (".gz" if gz else "")
        body = pyo_cache.get(key)
        if body is None:
            with open(key, "rb") as f:
                body = f.read()
            pyo_cache[key] = body
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(os.path.splitext(rel)[1], "application/octet-stream"))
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
        key0, pulse = name.lower(), pulse_of(d)
        row.update(pulse)
        with lock:
            if d.get("session") != session:  # a browser left over from an earlier class
                return self.json({"ok": False, "stale": True, "session": session})
            if pulse and key0 in players:  # the exit question still counts after the timer
                players[key0]["pulse"] = pulse
                archive_row(name, dict(pulse, attempt=row["attempt"]))
                persist()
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


# ---------- real Python for the browser (Pyodide), served from this laptop ----------
# Pyodide is CPython compiled to WebAssembly (MPL-2.0, https://pyodide.org). On first start the server
# downloads one pinned version into klas/.pyodide/ (about 12 MB). It is not part of this repository.
PYO = os.path.join(HERE, ".pyodide")
PYO_VER = "0.29.5"
PYO_URL = "https://cdn.jsdelivr.net/npm/pyodide@" + PYO_VER + "/"
PYO_FILES = ["pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json", "package.json"]
MIME = {".js": "text/javascript; charset=utf-8", ".wasm": "application/wasm", ".json": "application/json", ".zip": "application/zip"}
pyo_cache = {}


def ensure_pyodide():
    import gzip
    import urllib.request
    done = os.path.join(PYO, ".complete-" + PYO_VER)
    if os.path.exists(done):
        return True
    print("  Перший запуск: завантажую Python для браузера (близько 12 МБ, лише один раз)...", flush=True)
    try:
        os.makedirs(PYO, exist_ok=True)
        for name in PYO_FILES:
            dst = os.path.join(PYO, name)
            if not os.path.exists(dst):
                data = urllib.request.urlopen(PYO_URL + name, timeout=120).read()
                with open(dst + ".part", "wb") as f:
                    f.write(data)
                os.replace(dst + ".part", dst)
            if name.endswith((".js", ".wasm", ".json")):  # smaller over the classroom Wi-Fi
                with open(dst, "rb") as f, gzip.open(dst + ".gz", "wb", 9) as g:
                    g.write(f.read())
        open(done, "w").close()
        print("  Python для браузера готовий.", flush=True)
        return True
    except Exception as e:
        print(f"  Не вдалося завантажити Python для браузера: {e}\n  Перевір інтернет і запусти сервер ще раз.", flush=True)
        return False


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    PORT = int(args[0]) if args else 8000
    if not ensure_pyodide():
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
