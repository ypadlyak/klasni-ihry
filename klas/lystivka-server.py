#!/usr/bin/env python3
# © 2026 Юрій Падляк (Yuriy Padlyak). «Класні ігри».
# Ліцензія CC BY-NC-SA 4.0 (див. LICENSE). Продаж або платне поширення лише за окремою ліцензією автора.
"""Класний сервер для гри «Листівка в редакторі» (5 клас, текстові документи: узагальнення).

Запуск на вчительському ноутбуці:
    python3 lystivka-server.py            # порт 8000
    python3 lystivka-server.py 8080       # інший порт
    python3 lystivka-server.py --reset    # почати рейтинг з нуля

При першому запуску сервер сам завантажить текстовий редактор (близько 2 МБ), потрібен інтернет.
На уроці інтернет не потрібен.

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
APP = os.path.join(HERE, "lystivka.html")
BOARD = os.path.join(HERE, "lystivka-board.html")
DATA = os.path.join(HERE, "lystivka-scores.json")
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
            self.json({"ok": True, "app": "lystivka", "session": session})
        elif path == "/api/board":
            with lock:
                self.json({"board": board(), "url": public_url(), "ceremony": ceremony, "session": session, "prev": prev,
                           "round": round_state(), "now": int(time.time() * 1000),
                           "teacher": self.is_local()})
        elif path.startswith("/pics/") and path.endswith(".svg") and path[6:-4] in PICS:
            self.send(200, PICS[path[6:-4]].encode("utf-8"), "image/svg+xml")
        elif path.startswith("/tinymce/"):
            self.tinymce_file(path)
        else:
            self.send(404, b"not found", "text/plain")

    def tinymce_file(self, path):
        rel = path[len("/tinymce/"):]
        full = os.path.normpath(os.path.join(TMC, *[p for p in rel.split("/") if p]))
        if not full.startswith(TMC + os.sep) or not os.path.isfile(full):
            return self.send(404, b"not found", "text/plain")
        body = tmc_cache.get(full)
        if body is None:
            with open(full, "rb") as f:
                body = f.read()
            tmc_cache[full] = body
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(os.path.splitext(full)[1].lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=86400")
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


# ---------- a real text editor (TinyMCE), served from this laptop ----------
# The game reads the student's document straight from the editor, so the editor must come from the same
# address as the game. Google Docs does not allow being put inside another page. On first start the server
# downloads TinyMCE 6 (MIT, https://www.tiny.cloud) and its Ukrainian language pack (the same licence) from npm,
# into klas/.tinymce/ (about 2 MB). It is not part of this repository and is not published with the site.
TMC = os.path.join(HERE, ".tinymce")
TMC_VER = "6.8.6"
TMC_PKGS = [("https://registry.npmjs.org/tinymce/-/tinymce-" + TMC_VER + ".tgz", "package/", ""),
            ("https://registry.npmjs.org/tinymce-i18n/-/tinymce-i18n-26.11.2.tgz", "package/langs6/uk.js", "langs/uk.js")]
# names as in Google Docs, so that the lesson carries over to the real thing
UK_DOCS = """
tinymce.addI18n("uk", {"Bullet list": "Маркований список", "Numbered list": "Нумерований список",
  "Paragraph": "Звичайний текст", "Blocks": "Стилі", "Insert": "Вставлення",
  "Text color {0}": "Колір тексту: {0}", "Background color {0}": "Колір фону: {0}", "Block {0}": "Стиль: {0}"});
"""
MIME = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
        ".json": "application/json", ".png": "image/png", ".gif": "image/gif", ".woff": "font/woff", ".woff2": "font/woff2",
        ".txt": "text/plain; charset=utf-8"}
tmc_cache = {}
# pictures for «Вставлення → Зображення»: three fit a birthday, two do not
PICS = {
 "tort": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 120 100\" width=\"180\" height=\"150\"><rect x=\"22\" y=\"48\" width=\"76\" height=\"34\" rx=\"6\" fill=\"#f48fb1\"/><path d=\"M22 58q9 8 19 0t19 0 19 0 19 0\" fill=\"none\" stroke=\"#fff\" stroke-width=\"5\"/><rect x=\"16\" y=\"82\" width=\"88\" height=\"6\" rx=\"3\" fill=\"#bdbdbd\"/><rect x=\"38\" y=\"30\" width=\"5\" height=\"18\" fill=\"#64b5f6\"/><rect x=\"58\" y=\"26\" width=\"5\" height=\"22\" fill=\"#81c784\"/><rect x=\"78\" y=\"30\" width=\"5\" height=\"18\" fill=\"#ffd54f\"/><path d=\"M40 20q4 6 0 9q-4-3 0-9M60 16q4 6 0 9q-4-3 0-9M80 20q4 6 0 9q-4-3 0-9\" fill=\"#ff9800\"/></svg>",
 "kulky": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 120 100\" width=\"180\" height=\"150\"><path d=\"M40 52q6 20-4 44M62 50q-4 22 4 46M84 54q8 18-2 42\" fill=\"none\" stroke=\"#757575\" stroke-width=\"1.5\"/><ellipse cx=\"40\" cy=\"32\" rx=\"17\" ry=\"21\" fill=\"#ef5350\"/><ellipse cx=\"62\" cy=\"28\" rx=\"17\" ry=\"21\" fill=\"#42a5f5\"/><ellipse cx=\"84\" cy=\"34\" rx=\"17\" ry=\"21\" fill=\"#ffca28\"/></svg>",
 "podarunok": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 120 100\" width=\"180\" height=\"150\"><rect x=\"26\" y=\"40\" width=\"68\" height=\"48\" rx=\"4\" fill=\"#7e57c2\"/><rect x=\"20\" y=\"30\" width=\"80\" height=\"14\" rx=\"3\" fill=\"#9575cd\"/><rect x=\"55\" y=\"30\" width=\"10\" height=\"58\" fill=\"#ffd54f\"/><path d=\"M60 30q-22-20-26-6t26 6q22-20 26-6t-26 6\" fill=\"#ffd54f\"/></svg>",
 "avtobus": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 120 100\" width=\"180\" height=\"150\"><rect x=\"14\" y=\"26\" width=\"92\" height=\"50\" rx=\"8\" fill=\"#ffb300\"/><rect x=\"22\" y=\"34\" width=\"20\" height=\"16\" fill=\"#e3f2fd\"/><rect x=\"48\" y=\"34\" width=\"20\" height=\"16\" fill=\"#e3f2fd\"/><rect x=\"74\" y=\"34\" width=\"24\" height=\"16\" fill=\"#e3f2fd\"/><circle cx=\"34\" cy=\"78\" r=\"9\" fill=\"#424242\"/><circle cx=\"88\" cy=\"78\" r=\"9\" fill=\"#424242\"/></svg>",
 "kalkuliator": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 120 100\" width=\"180\" height=\"150\"><rect x=\"34\" y=\"10\" width=\"52\" height=\"80\" rx=\"6\" fill=\"#546e7a\"/><rect x=\"40\" y=\"16\" width=\"40\" height=\"16\" fill=\"#c5e1a5\"/><g fill=\"#eceff1\"><rect x=\"40\" y=\"38\" width=\"10\" height=\"10\"/><rect x=\"55\" y=\"38\" width=\"10\" height=\"10\"/><rect x=\"70\" y=\"38\" width=\"10\" height=\"10\"/><rect x=\"40\" y=\"54\" width=\"10\" height=\"10\"/><rect x=\"55\" y=\"54\" width=\"10\" height=\"10\"/><rect x=\"70\" y=\"54\" width=\"10\" height=\"10\"/><rect x=\"40\" y=\"70\" width=\"10\" height=\"10\"/><rect x=\"55\" y=\"70\" width=\"10\" height=\"10\"/><rect x=\"70\" y=\"70\" width=\"10\" height=\"10\"/></g></svg>"
}


def ensure_tinymce():
    """Download the pinned editor once (about 2 MB), only the first time the server starts."""
    import io
    import tarfile
    import urllib.request
    done = os.path.join(TMC, ".complete-" + TMC_VER)
    if os.path.exists(done):
        return True
    print("  Перший запуск: завантажую текстовий редактор (близько 2 МБ, лише один раз)...", flush=True)
    try:
        for url, src, dst in TMC_PKGS:
            data = urllib.request.urlopen(url, timeout=120).read()
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
                for m in tar.getmembers():
                    if not m.isfile() or not m.name.startswith(src):
                        continue
                    rel = dst + m.name[len(src):] if src.endswith("/") else dst
                    if rel.endswith((".d.ts", ".md")) or (rel.endswith(".js") and not rel.endswith(".min.js") and "langs/" not in rel):
                        continue  # the editor loads only the minified files
                    out = os.path.normpath(os.path.join(TMC, *rel.split("/")))
                    if not out.startswith(TMC + os.sep):
                        continue
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                    with open(out, "wb") as f:
                        f.write(tar.extractfile(m).read())
        with open(os.path.join(TMC, "langs", "uk.js"), "a", encoding="utf-8") as f:
            f.write(UK_DOCS)
        open(done, "w").close()
        print("  Текстовий редактор готовий.", flush=True)
        return True
    except Exception as e:
        print(f"  Не вдалося завантажити редактор: {e}\n  Перевір інтернет і запусти сервер ще раз.", flush=True)
        return False


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    PORT = int(args[0]) if args else 8000
    if not ensure_tinymce():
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
