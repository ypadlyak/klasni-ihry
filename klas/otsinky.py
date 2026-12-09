#!/usr/bin/env python3
"""Формувальні оцінки з класних ігор: таблиця «учень × день уроку» для кожного класу.

Джерела:
  klas/results/*.json        усі спроби з ігор (класні сервери пишуть їх самі)
  journal-grid.json          журнал школи: список класу і «Н» по датах
                             (створює ~/sandbox/sss/school-today/journal-grid.js, лише читає журнал)

Оцінка за день = найкраща спроба учня того дня:
  виконання = пройдені кроки / усі кроки
  точність  = зароблені зірки / найбільше зірок за пройдені кроки (3 за крок без помилок)
  оцінка    = 12 × виконання × (0,5 + 0,5 × точність), округлено, щонайменше 1

Імена учні вписують самі, тож програма зіставляє їх зі списком класу (прізвище, імʼя, латиниця,
родовий відмінок, зменшувальні імена). Те, що не впізнано, показано під таблицею класу.
Ручні відповідності можна дописати в klas/results/imena.json: {"як написав учень": "Прізвище Імʼя"}.

Запуск:  python3 otsinky.py [шлях до journal-grid.json]
Результат: klas/results/otsinky.html (у results/, тож не потрапляє в git: там імена учнів).
"""
import datetime
import glob
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "results")
JOURNAL = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/sandbox/sss/school-today/journal-grid.json")
TEACHER = {"юрко"}  # перевірки вчителя, не учнівські спроби

# яка гра якого класу; 9 клас ділиться на підгрупи, підгрупу видно зі списку імен
APP_CLASS = {"lystivka": "05", "lyst2": "05", "robot5": "05",
             "spryty": "06", "podii": "06",
             "ruh": "07", "piksel": "07",
             "skrynky": "08", "dialog": "08",
             "poshuk": "09",
             "shyfr": "10",
             "bigdata": "11", "data": "11"}
APP_TITLE = {"lystivka": "Листівка", "lyst2": "Листівка", "robot5": "Буквальний робот", "spryty": "Майстерня спрайтів",
             "podii": "Пульт подій", "ruh": "Оживи підводний світ", "piksel": "Піксельна лабораторія",
             "skrynky": "Скриньки для чисел", "dialog": "Діалог", "poshuk": "Пошук", "shyfr": "Шифрувальня",
             "bigdata": "Детектив даних 2", "data": "Детектив даних"}

SHORT = {"іра": "ірина", "ірка": "ірина", "оля": "ольга", "олька": "ольга", "таня": "тетяна", "даня": "данило",
         "даня": "данило", "настя": "анастасія", "настінька": "анастасія", "соля": "соломія", "юля": "юлія",
         "ліда": "лідія", "надя": "надія", "сашко": "олександр", "саша": "олександр", "коля": "микола",
         "миша": "михайло", "женя": "євгенія", "катя": "катерина", "маша": "марія", "діма": "дмитро",
         "вова": "володимир", "андрійко": "андрій", "зоя": "зоряна", "зоїчка": "зоряна", "льоля": "ольга",
         "тома": "тома", "алекс": "олександр"}
LAT = [("shch", "щ"), ("kh", "х"), ("zh", "ж"), ("ch", "ч"), ("sh", "ш"), ("ts", "ц"), ("ya", "я"), ("yu", "ю"),
       ("ye", "є"), ("yi", "ї"), ("ia", "я"), ("iu", "ю"), ("ie", "є"), ("a", "а"), ("b", "б"), ("v", "в"), ("h", "г"),
       ("g", "г"), ("d", "д"), ("e", "е"), ("z", "з"), ("y", "и"), ("i", "і"), ("k", "к"), ("l", "л"), ("m", "м"),
       ("n", "н"), ("o", "о"), ("p", "п"), ("r", "р"), ("s", "с"), ("t", "т"), ("u", "у"), ("f", "ф"), ("c", "к"),
       ("x", "кс"), ("w", "в"), ("j", "й"), ("q", "к")]


def translit(w):
    out, i = "", 0
    while i < len(w):
        for a, b in LAT:
            if w.startswith(a, i):
                out += b
                i += len(a)
                break
        else:
            out += w[i]
            i += 1
    return out


def tokens(name):
    s = name.lower().replace("’", "'").replace("ʼ", "'").replace("`", "'")
    ws = re.findall(r"[a-zа-яіїєґ']+", s)
    ws = [translit(w) if re.search(r"[a-z]", w) else w for w in ws]
    return [SHORT.get(w, w) for w in ws if len(w.replace("'", "")) >= 3]


def cp(a, b):
    """скільки перших літер збігається; рахується, лише якщо це корінь (решта схожа на відмінкове закінчення)"""
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n if n >= max(3, min(len(a), len(b)) - 3) else 0


PATR = re.compile(r"(ович|евич|івна|ївна|овна)$")


def match(raw, roster, alias, want_score=False):
    if raw in alias:
        ok = alias[raw] in roster
        return (alias[raw] if ok else None, 100 if ok else 0) if want_score else (alias[raw] if ok else None)
    if re.search(r"\b(біля|поруч|сусід)", raw.lower()):
        return (None, 0) if want_score else None  # «той, що сидить біля Дем'яна»: це хтось інший, вирішує вчитель
    t = tokens(raw)
    if not t:
        return (None, 0) if want_score else None
    best, score, tie = None, 0, False
    for full in roster:
        r = [w for w in tokens(full) if not PATR.search(w)]
        # прізвище й перше імʼя важать повністю, друга частина подвійного імені трохи менше
        sc = sum(max(cp(x, w) for x in t) * (1 if i < 2 else 0.9) for i, w in enumerate(r))
        if sc > score:
            best, score, tie = full, sc, False
        elif sc == score and sc:
            tie = True
    who = None if tie or not best else best
    return (who, score) if want_score else who


def grade(a):
    steps = a.get("steps") or 0
    step = min(a.get("step") or 0, steps) if steps else 0
    if not steps or not step:
        return None
    done = step / steps
    acc = min(1.0, (a.get("stars") or 0) / (3 * step))
    return max(1, round(12 * done * (0.5 + 0.5 * acc))), done, acc


def num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def clean(a):
    """спроби приходять з браузерів учнів: лише числа, текстове лише імʼя (його екрануємо під час виводу)"""
    return {"name": str(a.get("name") or ""), "step": num(a.get("step")), "steps": num(a.get("steps")),
            "stars": num(a.get("stars")), "mistakes": num(a.get("mistakes")), "finished": bool(a.get("finished"))}


def ddmm(day):
    day = str(day or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return None
    return day[8:10] + "." + day[5:7]


def main():
    jr = json.load(open(JOURNAL, encoding="utf-8"))
    alias_f = os.path.join(RES, "imena.json")
    alias = json.load(open(alias_f, encoding="utf-8")) if os.path.exists(alias_f) else {}
    groups = {}  # key -> {grade, group, roster, dates, absent}
    for c in jr["classes"]:
        key = c["grade"] + (f"-{c['group']}" if c["group"] else "")
        absent = {}
        for p in c["pupils"]:
            for d, v in zip(c["dates"], p["cells"]):
                if v.strip().upper().startswith("Н"):
                    absent.setdefault(p["name"], set()).add(d)
        groups[key] = {"grade": c["grade"], "group": c["group"], "roster": [p["name"] for p in c["pupils"]],
                       "dates": list(dict.fromkeys(c["dates"])), "absent": absent, "cells": {}, "unknown": [], "apps": {}}

    for f in sorted(glob.glob(os.path.join(RES, "*.json"))):
        if os.path.basename(f) == "imena.json":
            continue
        d = json.load(open(f, encoding="utf-8"))
        app, day = d.get("app"), d.get("day")
        g = APP_CLASS.get(app)
        atts = [clean(a) for a in d.get("attempts", {}).values() if isinstance(a, dict)]
        atts = [a for a in atts if a["name"].strip().lower() not in TEACHER]
        if not g or not atts:
            continue
        cands = [k for k, v in groups.items() if v["grade"] == g]
        # підгрупа: та, зі списком якої імена збігаються найповніше (прізвище важить більше за саме імʼя)
        key = max(cands, key=lambda k: sum(match(a["name"].strip(), groups[k]["roster"], alias, True)[1] for a in atts))
        G = groups[key]
        dm = ddmm(day)
        if not dm:
            continue
        G["apps"].setdefault(dm, set()).add(APP_TITLE.get(app, app))
        for a in atts:
            r = grade(a)
            who = match(a["name"].strip(), G["roster"], alias)
            if not who:
                G["unknown"].append((dm, a["name"].strip(), r, a))
                continue
            cur = G["cells"].get((who, dm))
            if r and (not cur or not cur[0] or r[0] > cur[0][0]):
                G["cells"][(who, dm)] = (r, a)
            elif not cur:
                G["cells"][(who, dm)] = (None, a)

    first = min((dm for G in groups.values() for dm in G["apps"]), key=lambda s: (s[3:], s[:2]), default=None)
    today = datetime.date.today().strftime("%d.%m")
    key_d = lambda s: (s[3:], s[:2])
    out = ['<!doctype html><meta charset="utf-8"><title>Формувальні оцінки з ігор</title><style>',
           'body{font:14px/1.4 system-ui,sans-serif;margin:24px;color:#1d2433}h2{margin:28px 0 6px}',
           'table{border-collapse:collapse}td,th{border:1px solid #d5dae3;padding:4px 10px;text-align:center}',
           'th{background:#f1f3f7;font-weight:600}td.n{text-align:left;white-space:nowrap}',
           '.g{font-weight:700;font-size:16px}.s{display:block;color:#6b7385;font-size:11px}',
           '.abs{color:#c0392b;font-weight:700}.no{color:#b8bfcc}.both{background:#fff4e0}',
           '.lo{background:#fdecec}.hi{background:#e8f6ec}.app{font-weight:400;font-size:11px;color:#6b7385;display:block}',
           'p.note{color:#6b7385;max-width:900px}ul{margin:4px 0;color:#444}</style>',
           '<h1>Формувальні оцінки з класних ігор</h1>',
           f'<p class="note">Найкраща спроба дня. Оцінка = 12 × виконання × (0,5 + 0,5 × точність); точність = зірки / найбільше зірок за пройдені кроки. '
           f'«н» з журналу school-today (прочитано {html.escape(jr["fetched"][:16].replace("T", " "))} UTC). «—» урок був, але спроби в грі немає. '
           'Наведи мишку на оцінку, щоб побачити кроки, зірки і помилки.</p>']
    for key in sorted(groups, key=lambda k: (groups[k]["grade"], groups[k]["group"] or 0)):
        G = groups[key]
        days = [d for d in G["dates"] if first and key_d(first) <= key_d(d) <= key_d(today)]
        for d in G["apps"]:
            if d not in days:
                days.append(d)
        days.sort(key=key_d)
        if not days:
            continue
        title = f'{int(G["grade"])} клас' + (f', підгрупа {G["group"]}' if G["group"] else "")
        out.append(f"<h2>{title}</h2><table><tr><th>Учень</th>")
        for d in days:
            apps = ", ".join(sorted(G["apps"].get(d, []))) or "без гри"
            out.append(f'<th>{html.escape(d)}<span class="app">{html.escape(apps)}</span></th>')
        out.append("</tr>")
        for who in G["roster"]:
            out.append(f'<tr><td class="n">{html.escape(who)}</td>')
            for d in days:
                ab = d in G["absent"].get(who, set())
                cell = G["cells"].get((who, d))
                if cell:
                    r, a = cell
                    tip = f'{a["name"]}: кроків {a.get("step")}/{a.get("steps")}, зірок {a.get("stars")}, помилок {a.get("mistakes")}, ' \
                          f'{"завершено" if a.get("finished") else "не завершено"}'
                    if r:
                        cls = "hi" if r[0] >= 10 else "lo" if r[0] <= 6 else ""
                        inner = f'<span class="g">{r[0]}</span><span class="s">{round(r[1] * 100)}% · точн. {round(r[2] * 100)}%</span>'
                    else:
                        cls, inner = "", '<span class="s">почав, 0 кроків</span>'
                    if ab:
                        cls, inner = "both", inner + '<span class="s abs">н у журналі</span>'
                    out.append(f'<td class="{cls}" title="{html.escape(tip)}">{inner}</td>')
                elif ab:
                    out.append('<td class="abs">н</td>')
                elif d in G["apps"]:
                    out.append('<td class="no">—</td>')
                else:
                    out.append('<td class="no"></td>')
            out.append("</tr>")
        out.append("</table>")
        if G["unknown"]:
            out.append('<p class="note">Не впізнано (допиши в results/imena.json, якщо знаєш, хто це):</p><ul>')
            for d, raw, r, a in G["unknown"]:
                out.append(f'<li>{html.escape(d)}: «{html.escape(raw)}», {f"оцінка {r[0]}" if r else "0 кроків"} '
                           f'(кроків {a.get("step")}/{a.get("steps")}, помилок {a.get("mistakes")})</li>')
            out.append("</ul>")
    path = os.path.join(RES, "otsinky.html")
    open(path, "w", encoding="utf-8").write("\n".join(out))
    print(path)


if __name__ == "__main__":
    main()
