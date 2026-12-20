#!/usr/bin/env python3
# © 2026 Юрій Падляк (Yuriy Padlyak). «Класні ігри».
# Ліцензія CC BY-NC-SA 4.0 (див. LICENSE). Продаж або платне поширення лише за окремою ліцензією автора.
"""Командний квест «Python-квест семестру» (8 клас · командна вікторина).

Запуск на вчительському ноутбуці:
    python3 kvest8-server.py            # порт 8000
    python3 kvest8-server.py 8080       # інший порт
    python3 kvest8-server.py --reset    # почати з нуля

Команди відкривають  http://<IP ноутбука>:8000  (одна команда на компʼютер)
Проєктор і керування: http://localhost:8000/board
Вчитель веде квест з проєктора: «Почати», «Відкрити відповіді», «Далі».
Правильні відповіді лишаються на сервері й ідуть до команд лише після «Відкрити відповіді».
Лише стандартна бібліотека Python, нічого не треба встановлювати.
"""
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
APP_ID = "kvest8"
APP = os.path.join(HERE, APP_ID + ".html")
BOARD = os.path.join(HERE, APP_ID + "-board.html")
DATA = os.path.join(HERE, APP_ID + "-scores.json")
RESULTS = os.path.join(HERE, "results")

# type: choice (a = option index) | number | order (items listed in the right order) | output (what the code prints)
QUESTIONS = [
 {
  "type": "choice",
  "text": "Чим компілятор відрізняється від інтерпретатора?",
  "opts": [
   "Компілятор перекладає всю програму в машинний код наперед, а інтерпретатор виконує її команду за командою",
   "Компілятор працює лише з Python, а інтерпретатор лише з C++",
   "Інтерпретатор шукає помилки, а компілятор малює вікна програми",
   "Нічим, це дві назви одного транслятора"
  ],
  "ans": 0,
  "why": "Обидва є трансляторами. Python зазвичай виконує інтерпретатор, тому програма може впасти з помилкою посеред роботи."
 },
 {
  "type": "choice",
  "text": "Яке імʼя змінної правильне в Python?",
  "opts": [
   "2name",
   "my-name",
   "my_name",
   "class"
  ],
  "ans": 2,
  "why": "Імʼя не може починатися з цифри чи містити дефіс, і не може бути ключовим словом (class, if, for)."
 },
 {
  "type": "choice",
  "text": "Учень увів у програму число 15. Якого типу значення поверне input()?",
  "opts": [
   "int",
   "float",
   "str",
   "bool"
  ],
  "ans": 2,
  "why": "input() завжди повертає рядок. Щоб рахувати, його перетворюють: int(input())."
 },
 {
  "type": "output",
  "text": "Що виведе програма?",
  "code": "name = \"Оля\"\nprint(\"Привіт,\", name)",
  "ans": "Привіт, Оля",
  "why": "Кома в print() розділяє значення пробілом."
 },
 {
  "type": "output",
  "text": "Що виведе програма?",
  "code": "x = 17\ny = 5\nprint(x // y, x % y)",
  "ans": "3 2",
  "why": "// дає цілу частину від ділення (17 // 5 = 3), а % остачу (17 % 5 = 2)."
 },
 {
  "type": "output",
  "text": "Що виведе програма?",
  "code": "a = 10 / 5\nprint(a)",
  "ans": "2.0",
  "why": "Звичайне ділення / у Python завжди дає float, навіть якщо ділиться націло."
 },
 {
  "type": "output",
  "text": "Що виведе програма?",
  "code": "print(2 + 3 * 2 ** 2)",
  "ans": "14",
  "why": "Спершу степінь (2 ** 2 = 4), потім множення (3 * 4 = 12), і лише тоді додавання: 2 + 12 = 14."
 },
 {
  "type": "order",
  "text": "Розставте дії за пріоритетом: зверху та, що виконується першою.",
  "items": [
   "Дужки ( )",
   "Піднесення до степеня **",
   "Множення і ділення * / // %",
   "Додавання і віднімання + -"
  ],
  "why": "Як у математиці: дужки, степінь, множення й ділення, додавання й віднімання. Однакові за пріоритетом дії виконуються зліва направо."
 },
 {
  "type": "output",
  "text": "Що виведе програма?",
  "code": "a = \"5\"\nb = 3\nprint(a * b)",
  "ans": "555",
  "why": "a є рядком, а рядок, помножений на число, повторюється: \"5\" * 3 = \"555\"."
 },
 {
  "type": "number",
  "text": "Яке значення матиме x після виконання цих рядків?",
  "code": "x = 5\nx = x + 3\nx = x * 2",
  "ans": 16,
  "why": "Змінна зберігає останнє присвоєне значення: 5, потім 8, потім 16."
 },
 {
  "type": "output",
  "text": "Що виведе програма? Кожне значення пишіть з нового рядка.",
  "code": "print(round(3.14159, 2))\nprint(abs(-7))",
  "ans": "3.14\n7",
  "why": "round(x, 2) округлює до двох знаків після крапки, abs() повертає модуль числа."
 },
 {
  "type": "number",
  "text": "Яке число виведе програма?",
  "code": "import math\nprint(math.sqrt(81))",
  "ans": 9,
  "why": "math.sqrt() повертає квадратний корінь як float: програма виведе 9.0."
 },
 {
  "type": "output",
  "text": "Що виведе програма?",
  "code": "t = 18\nif t > 25:\n    print(\"спека\")\nelif t >= 18:\n    print(\"тепло\")\nelse:\n    print(\"холодно\")",
  "ans": "тепло",
  "why": "18 > 25 хибне, а 18 >= 18 істинне, бо знак >= включає межу. Після першої істинної умови решта гілок не перевіряється."
 },
 {
  "type": "output",
  "text": "Що виведе програма?",
  "code": "print(5 > 3 and 2 > 4)",
  "ans": "False",
  "why": "and дає True лише тоді, коли обидві умови істинні. 2 > 4 хибне, тому все False (саме з великої літери)."
 },
 {
  "type": "choice",
  "text": "Який рядок спричинить синтаксичну помилку?",
  "opts": [
   "print(\"Привіт\")",
   "print(\"Привіт)",
   "print(2 + 2)",
   "print('Привіт')"
  ],
  "ans": 1,
  "why": "Лапки мають бути парними: рядок, який відкрили, треба закрити. Одинарні й подвійні лапки однаково правильні."
 },
 {
  "type": "order",
  "text": "Розставте рядки так, щоб програма запитала число і вивела його квадрат.",
  "items": [
   "n = int(input(\"Число: \"))",
   "k = n * n",
   "print(\"Квадрат:\", k)"
  ],
  "why": "Спершу отримуємо дані, потім обчислюємо, потім виводимо. Змінну не можна використати раніше, ніж їй присвоїли значення."
 }
]

lock = threading.Lock()
S = {}  # session, phase (lobby | q | reveal | end), qi, started (ms), dur (s), teams
archive = None


def now_ms():
    return int(time.time() * 1000)


def fresh(dur=45):
    return {"session": os.urandom(6).hex(), "phase": "lobby", "qi": 0, "started": 0, "dur": dur, "teams": {}}


def load():
    global S
    try:
        with open(DATA, encoding="utf-8") as f:
            S = json.load(f)
        assert isinstance(S.get("teams"), dict)
    except (OSError, ValueError, AssertionError):
        S = fresh()


def persist():
    tmp = DATA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(S, f, ensure_ascii=False)
    os.replace(tmp, DATA)


# ---------- archive: one row per team member, so every pupil gets the team's result ----------
# One file per class (session) in klas/results/: <day>-<game>-<session>.json. It holds pupils' names: do not publish it.
def archive_file():
    return os.path.join(RESULTS, archive["day"] + "-" + APP_ID + "-" + archive["session"] + ".json")


def archive_open():
    global archive
    if archive and archive["session"] == S["session"]:
        return
    try:
        for fn in sorted(os.listdir(RESULTS)):
            if fn.endswith("-" + APP_ID + "-" + S["session"] + ".json"):
                with open(os.path.join(RESULTS, fn), encoding="utf-8") as f:
                    archive = json.load(f)
                return
    except (OSError, ValueError):
        pass
    archive = {"app": APP_ID, "session": S["session"], "day": time.strftime("%Y-%m-%d"),
               "started": time.strftime("%Y-%m-%d %H:%M"), "attempts": {}}


def archive_row(name, row):
    archive_open()
    key = row["attempt"]
    t = time.strftime("%H:%M:%S")
    a = archive["attempts"].setdefault(key, {"first": t})
    a.update(row)
    a["name"], a["last"] = name, t
    archive["updated"] = time.strftime("%Y-%m-%d %H:%M")


def archive_save():
    try:
        os.makedirs(RESULTS, exist_ok=True)
        tmp = archive_file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(archive, f, ensure_ascii=False, indent=1)
        os.replace(tmp, archive_file())
    except OSError as e:
        print("  Не вдалося записати архів результатів:", e)


def archive_team(tid):
    t = S["teams"][tid]
    asked = asked_count()
    per = [None] * len(QUESTIONS)
    for k, v in t["answers"].items():
        if int(k) < asked:
            per[int(k)] = 1 if v["ok"] else 0
    for qi in range(asked):
        if per[qi] is None:
            per[qi] = 0  # no answer counts as wrong once the answers are open
    row = {"team": t["name"], "members": t["members"], "score": score(t), "correct": correct(t),
           "asked": asked, "total": len(QUESTIONS), "finished": S["phase"] == "end", "per": per}
    for m in t["members"]:
        archive_row(m, dict(row, attempt="team:" + tid + ":" + m.lower()))


def archive_all():
    for tid in S["teams"]:
        archive_team(tid)
    if S["teams"]:
        archive_save()


# ---------- quiz logic ----------
def asked_count():
    """Questions whose answers are already open (they count for the score)."""
    if S["phase"] == "end":
        return len(QUESTIONS)
    if S["phase"] == "reveal":
        return S["qi"] + 1
    if S["phase"] == "q":
        return S["qi"]
    return 0


def counted(t):
    asked = asked_count()
    return [v for k, v in t["answers"].items() if int(k) < asked]


def score(t):
    return sum(v["pts"] for v in counted(t))


def correct(t):
    return sum(1 for v in counted(t) if v["ok"])


def time_left():
    if S["phase"] != "q":
        return 0
    return max(0, S["started"] + S["dur"] * 1000 - now_ms())


def norm_text(s):
    return "\n".join(line.rstrip() for line in str(s).replace("\r", "").strip().split("\n"))


def check(q, a):
    k = q["type"]
    try:
        if k == "choice":
            return int(a) == q["ans"]
        if k == "number":
            return abs(float(str(a).strip().replace(",", ".").replace(" ", "")) - float(q["ans"])) < 1e-9
        if k == "order":
            return [int(x) for x in a] == list(range(len(q["items"])))
        if k == "output":
            return norm_text(a) == norm_text(q["ans"])
    except (TypeError, ValueError):
        return False
    return False


def shuffled(q, qi):
    """Order questions show their items in a fixed mixed order (never the right one)."""
    n = len(q["items"])
    idx = list(range(n))
    seed = qi * 7 + 3
    for i in range(n - 1, 0, -1):
        seed = (seed * 1103515245 + 12345) % 2147483648
        j = seed % (i + 1)
        idx[i], idx[j] = idx[j], idx[i]
    if idx == list(range(n)):
        idx = idx[1:] + idx[:1]
    return idx


def public_q(qi, with_answer):
    q = QUESTIONS[qi]
    p = {"type": q["type"], "text": q["text"], "code": q.get("code", ""), "n": qi + 1, "total": len(QUESTIONS)}
    if q["type"] == "choice":
        p["opts"] = q["opts"]
    if q["type"] == "order":
        p["items"] = [{"id": k, "label": q["items"][i]} for k, i in enumerate(shuffled(q, qi))]  # ids are shown positions, not the answer
    if q["type"] == "number":
        p["unit"] = q.get("unit", "")
    if with_answer:
        p["why"] = q.get("why", "")
        if q["type"] == "choice":
            p["ans"] = q["ans"]
            p["ansText"] = q["opts"][q["ans"]]
        elif q["type"] == "order":
            p["ansText"] = " → ".join(q["items"])
        else:
            p["ansText"] = str(q["ans"])
    return p


def answer_text(q, a):
    if a is None:
        return ""
    try:
        if q["type"] == "choice":
            return q["opts"][int(a)]
        if q["type"] == "order":
            return " → ".join(q["items"][int(i)] for i in a)
    except (TypeError, ValueError, IndexError):
        return "?"
    return str(a)


def ranking():
    rows = [{"tid": tid, "name": t["name"], "members": t["members"], "score": score(t), "correct": correct(t),
             "first": t["joined"]} for tid, t in S["teams"].items()]
    rows.sort(key=lambda r: (-r["score"], -r["correct"], r["first"]))
    return rows


def team_view(tid):
    t = S["teams"][tid]
    v = {"session": S["session"], "phase": S["phase"], "team": t["name"], "members": t["members"],
         "score": score(t), "correct": correct(t), "total": len(QUESTIONS), "left": time_left(), "dur": S["dur"]}
    if S["phase"] in ("q", "reveal"):
        qi = S["qi"]
        rev = S["phase"] == "reveal"
        v["q"] = public_q(qi, rev)
        mine = t["answers"].get(str(qi))
        v["locked"] = bool(mine)
        if mine:
            v["mine"] = mine["a"]
            v["mineText"] = answer_text(QUESTIONS[qi], mine["a"])
        if rev:
            v["ok"] = bool(mine and mine["ok"])
            v["pts"] = mine["pts"] if mine else 0
    if S["phase"] in ("reveal", "end"):
        r = ranking()
        v["place"] = next((i + 1 for i, x in enumerate(r) if x["tid"] == tid), 0)
        v["teams"] = len(r)
    return v


def board_view(teacher):
    v = {"session": S["session"], "phase": S["phase"], "qi": S["qi"], "total": len(QUESTIONS), "left": time_left(),
         "dur": S["dur"], "url": public_url(), "teacher": teacher, "ranking": ranking()}
    if S["phase"] in ("q", "reveal"):
        qi = S["qi"]
        rev = S["phase"] == "reveal"
        v["q"] = public_q(qi, rev)
        teams = []
        for tid, t in S["teams"].items():
            mine = t["answers"].get(str(qi))
            row = {"name": t["name"], "locked": bool(mine)}
            if rev:
                row.update(answer=answer_text(QUESTIONS[qi], mine["a"]) if mine else "",
                           ok=bool(mine and mine["ok"]), pts=mine["pts"] if mine else 0)
            teams.append(row)
        v["teams"] = teams
    else:
        v["teams"] = [{"name": t["name"], "locked": False} for t in S["teams"].values()]
    return v


def public_url():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
    except OSError:
        ip = "127.0.0.1"
    finally:
        s.close()
    return f"http://{ip}:{PORT}"


class Server(ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True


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

    def is_local(self):
        ip = self.client_address[0]
        if ip.startswith("::ffff:"):
            ip = ip[7:]
        return ip in ("127.0.0.1", "::1") or ip == public_url().split("//")[1].split(":")[0]

    def body(self):
        try:
            n = max(0, min(16384, int(self.headers.get("Content-Length") or 0)))
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def do_GET(self):
        path, _, qs = self.path.partition("?")
        if path in ("/", "/index.html"):
            with open(APP, encoding="utf-8") as f:
                self.send(200, f.read().encode(), "text/html; charset=utf-8")
        elif path == "/board":
            with open(BOARD, encoding="utf-8") as f:
                self.send(200, f.read().encode(), "text/html; charset=utf-8")
        elif path == "/api/ping":
            self.json({"ok": True, "app": APP_ID, "session": S["session"]})
        elif path == "/api/board":
            with lock:
                self.json(board_view(self.is_local()))
        elif path == "/api/state":
            p = dict(x.split("=", 1) for x in qs.split("&") if "=" in x)
            with lock:
                t = S["teams"].get(p.get("tid", ""))
                if not t or t["token"] != p.get("token") or p.get("session") != S["session"]:
                    return self.json({"stale": True, "session": S["session"], "phase": S["phase"]})
                self.json(team_view(p["tid"]))
        else:
            self.send(404, b"not found", "text/plain")

    def do_POST(self):
        path = self.path.split("?")[0]
        d = self.body()
        if path == "/api/join":
            team = " ".join(str(d.get("team", "")).split())[:30]
            members = [" ".join(str(m).split())[:40] for m in (d.get("members") or [])][:4]
            members = [m for m in members if len(m) >= 3]
            if len(team) < 2:
                return self.json({"error": "Напишіть назву команди."}, 400)
            if len(members) < 1:
                return self.json({"error": "Впишіть імена й прізвища учасників."}, 400)
            with lock:
                if any(t["name"].lower() == team.lower() for t in S["teams"].values()):
                    return self.json({"error": "Команда з такою назвою вже є. Оберіть іншу назву."}, 400)
                tid, token = os.urandom(4).hex(), os.urandom(8).hex()
                S["teams"][tid] = {"name": team, "members": members, "token": token, "answers": {}, "joined": now_ms()}
                persist()
                archive_team(tid)
                archive_save()
                return self.json({"tid": tid, "token": token, "session": S["session"]})
        if path == "/api/answer":
            with lock:
                tid = str(d.get("tid", ""))
                t = S["teams"].get(tid)
                if not t or t["token"] != d.get("token") or d.get("session") != S["session"]:
                    return self.json({"stale": True}, 400)
                if S["phase"] != "q" or int(d.get("qi", -1)) != S["qi"]:
                    return self.json({"error": "Це питання вже закрите."}, 400)
                if now_ms() > S["started"] + S["dur"] * 1000 + 1500:  # 1.5 s grace for slow wifi
                    return self.json({"error": "Час вийшов."}, 400)
                if str(S["qi"]) in t["answers"]:
                    return self.json({"error": "Відповідь уже зафіксовано."}, 400)
                q = QUESTIONS[S["qi"]]
                a = d.get("a")
                if q["type"] == "order":
                    mix = shuffled(q, S["qi"])
                    a = [mix[int(x)] for x in (a or [])[:12] if 0 <= int(x) < len(mix)]
                elif q["type"] == "choice":
                    a = int(a)
                else:
                    a = str(a or "")[:200]
                ok = check(q, a)
                bonus = round(50 * max(0, time_left()) / (S["dur"] * 1000)) if ok else 0
                t["answers"][str(S["qi"])] = {"a": a, "ok": ok, "pts": (100 + bonus) if ok else 0, "t": now_ms()}
                persist()
                return self.json(team_view(tid))
        if path == "/api/control":
            if not self.is_local():
                return self.json({"error": "лише з вчительського ноутбука"}, 403)
            act = d.get("action")
            with lock:
                if act == "timer":
                    S["dur"] = max(10, min(180, int(d.get("dur") or 45)))
                elif act == "start" and S["phase"] == "lobby":
                    S.update(phase="q", qi=0, started=now_ms())
                elif act == "reveal" and S["phase"] == "q":
                    S["phase"] = "reveal"
                    archive_all()
                elif act == "next" and S["phase"] == "reveal":
                    if S["qi"] + 1 >= len(QUESTIONS):
                        S["phase"] = "end"
                        archive_all()
                    else:
                        S.update(phase="q", qi=S["qi"] + 1, started=now_ms())
                elif act == "clear":
                    archive_all()
                    dur = S["dur"]
                    S.clear()
                    S.update(fresh(dur))
                persist()
                return self.json(board_view(True))
        self.send(404, b"not found", "text/plain")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    PORT = int(args[0]) if args else 8000
    load()
    if "--reset" in sys.argv:
        S = fresh(S.get("dur", 45))
        persist()
    srv = Server(("0.0.0.0", PORT), H)
    print(f"\n  Командам: {public_url()}")
    print(f"  Проєктор і керування:  http://localhost:{PORT}/board")
    print(f"  Стан квесту зберігається в {DATA}")
    print("  Зупинити: Ctrl+C\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
