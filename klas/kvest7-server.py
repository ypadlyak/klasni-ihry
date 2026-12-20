#!/usr/bin/env python3
# © 2026 Юрій Падляк (Yuriy Padlyak). «Класні ігри».
# Ліцензія CC BY-NC-SA 4.0 (див. LICENSE). Продаж або платне поширення лише за окремою ліцензією автора.
"""Командний квест «Великий квест семестру» (7 клас · командна вікторина).

Запуск на вчительському ноутбуці:
    python3 kvest7-server.py            # порт 8000
    python3 kvest7-server.py 8080       # інший порт
    python3 kvest7-server.py --reset    # почати з нуля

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
APP_ID = "kvest7"
APP = os.path.join(HERE, APP_ID + ".html")
BOARD = os.path.join(HERE, APP_ID + "-board.html")
DATA = os.path.join(HERE, APP_ID + "-scores.json")
RESULTS = os.path.join(HERE, "results")

# type: choice (a = option index) | number | order (items listed in the right order) | output (what the code prints)
QUESTIONS = [
 {
  "type": "choice",
  "text": "Що таке розширення браузера?",
  "opts": [
   "Невелика програма, яка додає браузеру нові можливості",
   "Сайт з великою кількістю сторінок",
   "Формат файлу для збереження вебсторінок",
   "Інша назва пошукової системи"
  ],
  "ans": 0,
  "why": "Розширення (наприклад, блокувальник реклами чи перекладач) встановлюють з офіційного магазину браузера, бо чужі розширення можуть красти дані."
 },
 {
  "type": "choice",
  "text": "Після введення пароля сайт надсилає код на ваш телефон і просить його ввести. Як це називається?",
  "opts": [
   "Двофакторна автентифікація",
   "Реєстрація облікового запису",
   "Відновлення пароля",
   "Перевірка правопису"
  ],
  "ans": 0,
  "why": "Два кроки перевірки: те, що ви знаєте (пароль), і те, що у вас є (телефон). Навіть знаючи пароль, зловмисник без телефона не зайде."
 },
 {
  "type": "order",
  "text": "Розставте рівні доступу до хмарного документа від найменших прав до найбільших.",
  "items": [
   "Читач",
   "Коментатор",
   "Редактор",
   "Власник"
  ],
  "why": "Читач лише переглядає, коментатор ще й лишає коментарі, редактор змінює текст, власник керує доступом і може видалити файл."
 },
 {
  "type": "choice",
  "text": "Що в онлайн-спілкуванні означає повідомлення, написане ВЕЛИКИМИ ЛІТЕРАМИ?",
  "opts": [
   "Що ви кричите на співрозмовника",
   "Що повідомлення дуже важливе для всіх",
   "Що ви ввічливо звертаєтесь",
   "Нічого, це просто стиль"
  ],
  "ans": 0,
  "why": "За правилами мережевого етикету (нетикету) текст великими літерами сприймають як крик."
 },
 {
  "type": "choice",
  "text": "Який пароль найнадійніший?",
  "opts": [
   "qwerty123",
   "Andriy2012",
   "Ky7!mR-sun-42lake",
   "12345678"
  ],
  "ans": 2,
  "why": "Надійний пароль довгий, має літери різного регістру, цифри та символи і не містить імені чи дати народження."
 },
 {
  "type": "choice",
  "text": "У груповому чаті з учня чи учениці постійно глузують. Що варто зробити насамперед?",
  "opts": [
   "Відповісти так само образливо",
   "Зберегти докази (знімки екрана), заблокувати кривдника і розповісти дорослому, якому довіряєш",
   "Мовчки видалити свій обліковий запис",
   "Переслати образливі повідомлення друзям"
  ],
  "ans": 1,
  "why": "Кібербулінг не минає сам. Докази допомагають дорослим і адміністрації платформи зупинити кривдника."
 },
 {
  "type": "choice",
  "text": "Фото має ліцензію Creative Commons BY. Що можна з ним робити?",
  "opts": [
   "Нічого, використовувати заборонено",
   "Використовувати, обовʼязково вказавши автора",
   "Використовувати лише за гроші",
   "Видавати за власне фото"
  ],
  "ans": 1,
  "why": "BY (від англ. «автором») означає: можна використовувати й змінювати, але треба зазначити, хто автор."
 },
 {
  "type": "choice",
  "text": "Як у пошуковій системі знайти сторінки з точною фразою «лінія горизонту»?",
  "opts": [
   "Взяти фразу в лапки",
   "Поставити мінус перед фразою",
   "Написати фразу великими літерами",
   "Додати в кінці знак питання"
  ],
  "ans": 0,
  "why": "Лапки шукають фразу дослівно. Мінус, навпаки, виключає слово з результатів, а site: шукає лише на одному сайті."
 },
 {
  "type": "choice",
  "text": "Що з переліченого найбільше видає фейкову новину?",
  "opts": [
   "Посилання на кілька відомих джерел",
   "Дата публікації і автор",
   "Емоційний заголовок «ТЕРМІНОВО! Поширте всім!» без джерел",
   "Фото з підписом автора знімка"
  ],
  "ans": 2,
  "why": "Фейки грають на емоціях і поспіху. Перш ніж поширювати, перевірте джерело і пошукайте новину на інших сайтах."
 },
 {
  "type": "choice",
  "text": "У лінійній перспективі паралельні лінії (рейки, край дороги) сходяться в одну точку. Як вона називається і де лежить?",
  "opts": [
   "Точка сходу, на лінії горизонту",
   "Центр малюнка, посередині аркуша",
   "Точка фокусу, в нижньому куті",
   "Точка сходу, на краю аркуша"
  ],
  "ans": 0,
  "why": "Лінія горизонту на рівні очей глядача, і саме на ній зникають усі паралельні лінії, що йдуть углиб."
 },
 {
  "type": "choice",
  "text": "Яка з фігур НЕ є багатокутником?",
  "opts": [
   "Трикутник",
   "Квадрат",
   "Коло",
   "Шестикутник"
  ],
  "ans": 2,
  "why": "Багатокутник обмежений відрізками (сторонами). У кола немає ні сторін, ні вершин."
 },
 {
  "type": "number",
  "text": "Роздільність зображення 800 × 600 пікселів. Скільки всього пікселів у зображенні?",
  "ans": 480000,
  "unit": "пікселів",
  "why": "Пікселі розташовані сіткою: 800 у рядку і 600 рядків, тож 800 × 600 = 480 000."
 },
 {
  "type": "number",
  "text": "Глибина кольору 8 біт. Скільки різних кольорів можна закодувати?",
  "ans": 256,
  "unit": "кольорів",
  "why": "Кожен біт подвоює кількість варіантів: 2⁸ = 256. Для 24 біт це вже понад 16 мільйонів кольорів."
 },
 {
  "type": "choice",
  "text": "Логотип школи друкуватимуть і на значку, і на банері на всю стіну. У якому форматі його зберегти, щоб він не став розмитим?",
  "opts": [
   "JPEG",
   "SVG",
   "GIF",
   "PNG"
  ],
  "ans": 1,
  "why": "SVG векторний: фігури задано формулами, тому їх можна збільшувати без втрати якості. JPEG, PNG і GIF растрові, із пікселів."
 },
 {
  "type": "number",
  "text": "Покадрова анімація триває 3 секунди, швидкість 12 кадрів за секунду. Скільки кадрів треба намалювати?",
  "ans": 36,
  "unit": "кадрів",
  "why": "3 × 12 = 36. Що більше кадрів за секунду, то плавніший рух, але й більше роботи."
 },
 {
  "type": "order",
  "text": "Розставте кроки створення покадрової анімації по порядку.",
  "items": [
   "Придумати сюжет і персонажа",
   "Намалювати перший кадр",
   "Скопіювати кадр і трохи змінити положення персонажа",
   "Переглянути анімацію і налаштувати кількість кадрів за секунду"
  ],
  "why": "Кожен наступний кадр відрізняється від попереднього зовсім трохи, тому при швидкій зміні кадрів око бачить рух."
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
