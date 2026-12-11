"""Add a warm-up recall (no points) and an exit question to a house app, with an anonymous summary on the board.

Usage: python3 klas/pulse/pulse.py <app-id> klas/pulse/<app-id>.json   (once per app; a second run stops with "already patched")
The config gives the storage prefix, the recall questions about the previous lesson and the exit question.
Every replacement must match exactly once, so a changed skeleton fails loudly instead of half-patching.
"""
import json
import os
import sys

KLAS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
app, cfg_path = sys.argv[1], sys.argv[2]
cfg = json.load(open(cfg_path, encoding='utf-8'))
P = cfg['prefix']


def patch(path, pairs):
    s = open(path, encoding='utf-8').read()
    if 'PULSE-MODULE' in s:
        sys.exit(path + ': already patched')
    for old, new in pairs:
        if new is None:  # keep the line, add the warm-up greeting after it
            new = old + "  if(recallOn())say('Привіт, '+name.split(' ')[0]+'! '+RECALL.hello,'ok');\n"
        n = s.count(old)
        assert n == 1, (path, old[:60], n)
        s = s.replace(old, new)
    open(path, 'w', encoding='utf-8').write(s)


J = lambda v: json.dumps(v, ensure_ascii=False)

# ---------------- the app ----------------
CLIENT = r'''// ---------- PULSE-MODULE: warm-up recall (no points) and exit question; the board shows a summary without names ----------
const RKEY='__P__recall', XKEY='__P__exit';
const RECALL=__RECALL__, EXITQ=__EXITQ__;
let R, X;
function loadJ(k,d){try{const v=JSON.parse(ls.get(k)||'null');return v&&typeof v==='object'?Object.assign(d,v):d}catch(_){return d}}
function pulseLoad(){R=loadJ(RKEY,{at:0,ans:[],done:false});X=loadJ(XKEY,{conf:0,hard:-2})}
pulseLoad();
function pulseSave(){ls.set(RKEY,JSON.stringify(R));ls.set(XKEY,JSON.stringify(X));save()}
function recallOn(){return !!name&&!R.done&&!S.done.length&&!timeUp()}
function pulsePayload(){
  return {recall:RECALL.qs.map((q,i)=>R.ans[i]==null?null:(q.opts[R.ans[i]].ok?1:0)),
          exit:(X.conf||X.hard>-2)?{conf:X.conf,hard:X.hard}:null};
}
function renderRecall(){
  const i=Math.min(R.at,RECALL.qs.length-1), q=RECALL.qs[i], a=R.ans[i], ex=$('extra');
  $('bHint').hidden=true;
  $('eyebrow').textContent='Розминка · питання '+(i+1)+' з '+RECALL.qs.length;
  $('title').textContent=RECALL.title;
  $('task').innerHTML=(i===0?'<span class="rc-note">'+RECALL.intro+'</span><br>':'')+q.text;
  $('why').hidden=true;
  if(q.code){const p=document.createElement('pre');p.className='qcode';p.textContent=q.code;ex.appendChild(p)}
  const box=document.createElement('div');box.className='opts';
  q.opts.forEach((o,j)=>{const b=document.createElement('button');b.type='button';if(o.mono)b.className='mono';b.textContent=o.label;
    if(a!=null){b.disabled=true;if(o.ok)b.classList.add('rc-ok');else if(j===a)b.classList.add('rc-no');}
    b.onclick=()=>{if(R.ans[i]!=null)return;R.ans[i]=j;pulseSave();render();sync();
      say(o.ok?'Так, памʼятаєш!':'Нічого страшного, для цього й розминка. Прочитай пояснення.',o.ok?'ok':'');};
    box.appendChild(b)});
  ex.appendChild(box);
  if(a!=null){const w=document.createElement('p');w.className='why';w.style.marginTop='10px';w.textContent=q.why;ex.appendChild(w)}
  if(a!=null){
    const bx=document.createElement('div');bx.className='btns';bx.style.marginTop='12px';
    const last=i===RECALL.qs.length-1, n=document.createElement('button');n.type='button';n.className='primary';
    n.textContent=last?'До уроку →':'Далі →';
    n.onclick=()=>{if(last){R.done=true;say(RECALL.go,'');}else R.at=i+1;pulseSave();render();};
    bx.append(n);ex.appendChild(bx);setTimeout(()=>n.scrollIntoView({block:'nearest'}),0);
  }
}
function exitBox(){
  const d=document.createElement('div');d.className='exitq';
  const answered=X.conf&&X.hard>-2;
  const conf=EXITQ.conf.map((l,j)=>'<button type="button" data-c="'+(j+1)+'"'+(X.conf===j+1?' class="on"':'')+'>'+esc(l)+'</button>').join('');
  const hard=STEPS.map((s,j)=>[j,s.t]).concat([[-1,'Нічого не було важко']])
    .map(([j,t])=>'<button type="button" data-h="'+j+'"'+(X.hard===j?' class="on"':'')+'>'+esc(t)+'</button>').join('');
  d.innerHTML='<b>'+(answered?'Дякую! Учитель бачить відповіді класу на проєкторі, без імен. Відповідь можна змінити.':'Два швидкі питання наостанок')+'</b>'+
    '<p>'+EXITQ.text+'</p><div class="xrow">'+conf+'</div><p>Що було найважче?</p><div class="xrow">'+hard+'</div>';
  d.onclick=e=>{const b=e.target.closest('button');if(!b)return;
    if(b.dataset.c)X.conf=+b.dataset.c;
    if(b.dataset.h!=null)X.hard=+b.dataset.h;
    pulseSave();render();sync();};
  return d;
}
'''.replace('__P__', P).replace('__RECALL__', J(cfg['recall'])).replace('__EXITQ__', J(cfg['exit']))

CSS = ('.opts button.rc-ok{border-color:var(--ok);color:var(--ok);opacity:1;box-shadow:0 0 0 3px color-mix(in srgb,var(--ok) 25%,transparent)}\n'
       '.opts button.rc-no{border-color:var(--err);color:var(--err);opacity:1}\n'
       '.rc-note{display:block;color:var(--muted);font-size:.9rem;margin-bottom:6px}\n'
       '.exitq{border:2px solid var(--accent);border-radius:10px;padding:12px 14px;margin-bottom:12px;display:flex;flex-direction:column;gap:6px}\n'
       '.exitq p{margin:4px 0 0;font-size:.95rem}\n'
       '.exitq .xrow{display:flex;flex-wrap:wrap;gap:6px}\n'
       '.exitq .xrow button{padding:7px 12px;font-size:.88rem}\n'
       '.exitq .xrow button.on{border-color:var(--accent);background:var(--accent);color:#fff}\n')

import re

html = os.path.join(KLAS, app + '.html')
TITLES = re.findall(r"\{t:'([^']*)'", open(html, encoding='utf-8').read())
assert TITLES, 'no step titles'
patch(html, [
    ('.opts button.hl{', CSS + '.opts button.hl{'),
    ('function renderPanel(c){', CLIENT + 'function renderPanel(c){'),
    ("  $('why').hidden=false;\n  renderHud();\n", "  $('why').hidden=false;\n  renderHud();\n  if(c&&recallOn()){renderRecall();return}\n"),
    ("bx.style.marginTop='12px';\n    const b2=", "bx.style.marginTop='12px';\n    ex.prepend(exitBox());\n    const b2="),
    ("    $('bHint').hidden=true;\n    return;\n  }\n  const s=STEPS[c.si]",
     "    $('bHint').hidden=true;\n    if(S.done.length)$('extra').appendChild(exitBox());\n    return;\n  }\n  const s=STEPS[c.si]"),
    ("badges:badges().filter(b=>b[2]).map(b=>b[0])})})", "badges:badges().filter(b=>b[2]).map(b=>b[0]),...pulsePayload()})})"),
    ("[KEY,NKEY,SKEY,PKEY,NEONKEY,CKEY].forEach(k=>ls.del(k));ls.set(DKEY,today);}",
     "[KEY,NKEY,SKEY,PKEY,NEONKEY,CKEY,RKEY,XKEY].forEach(k=>ls.del(k));ls.set(DKEY,today);pulseLoad();}"),
    ("[KEY,NKEY,SKEY,PKEY,NEONKEY,CKEY].forEach(k=>ls.del(k));\n  ls.set(SESSKEY,sess);",
     "[KEY,NKEY,SKEY,PKEY,NEONKEY,CKEY,RKEY,XKEY].forEach(k=>ls.del(k));pulseLoad();\n  ls.set(SESSKEY,sess);"),
    # the greeting after the name: mention the warm-up instead of the first task
    (re.search(r"  say\('Привіт, '\+name\.split\(' '\)\[0\]\+'![^\n]*\n", open(html, encoding='utf-8').read()).group(0),
     None),
    ("  render();\n  applyNeon();\n  if(!name) askName();",
     "  if(!S.done.length&&!R.done)say(RECALL.hello,'');\n  render();\n  applyNeon();\n  if(!name) askName();"),
])

# ---------------- the server ----------------
SRV = '''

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
    return {"recall": rec, "conf": conf, "hard": [[k, v] for k, v in top], "nrec": n_rec, "nexit": n_exit}'''
srv = os.path.join(KLAS, app + '-server.py')
s2 = open(srv, encoding='utf-8').read()
i = s2.index('def num(v, lo=0, hi=100000):')
j = s2.index('\n\n', i)
s2 = s2[:j] + SRV + s2[j:]
for old, new in [
    ('self.json({"board": board(), "url": public_url(),', 'self.json({"board": board(), "pulse": pulse_summary(), "url": public_url(),'),
    ('        with lock:\n            if d.get("session") != session:  # a browser',
     '        key0, pulse = name.lower(), pulse_of(d)\n        row.update(pulse)\n        with lock:\n            if d.get("session") != session:  # a browser'),
    ('            if ceremony or round_closed():  # frozen: award ceremony or time is up\n',
     '            if pulse and key0 in players:  # the exit question still counts after the timer\n'
     '                players[key0]["pulse"] = pulse\n'
     '                archive_row(name, dict(pulse, attempt=row["attempt"]))\n'
     '                persist()\n'
     '            if ceremony or round_closed():  # frozen: award ceremony or time is up\n'),
]:
    assert s2.count(old) == 1, (old[:50], s2.count(old))
    s2 = s2.replace(old, new)
open(srv, 'w', encoding='utf-8').write(s2)

# ---------------- the board ----------------
BCSS = ('.pulse{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:16px}\n'
        '.pc{background:var(--panel);border-radius:12px;padding:14px 18px}\n'
        '.pc h3{margin:0 0 10px;font-size:.8rem;color:var(--muted);letter-spacing:.05em}\n'
        '.pq{display:grid;grid-template-columns:1fr 160px 80px;gap:12px;align-items:center;margin:6px 0;font-weight:600}\n'
        '.pq span:last-child{text-align:right;font-variant-numeric:tabular-nums}\n'
        '.chips{display:flex;gap:8px;flex-wrap:wrap}\n'
        '.chip{background:var(--chip);border-radius:999px;padding:6px 14px;font-weight:700}\n'
        '.ph{margin:10px 0 0;font-weight:600}\n')
BJS = '''// PULSE-MODULE: the class at a glance, without names
const PFROM=__FROM__, PQ=__PQ__, PST=__PST__, PCONF=__PCONF__;
function drawPulse(p){
  if(!p||(!p.nrec&&!p.nexit)){$('pulse').hidden=true;return}
  $('pulse').hidden=false;$('pRec').hidden=!p.nrec;$('pExit').hidden=!p.nexit;
  $('pRec').innerHTML='<h3>РОЗМИНКА: '+esc(PFROM)+' · ПАМʼЯТАЮТЬ</h3>'+p.recall.map((r,i)=>{const pct=r[1]?Math.round(r[0]/r[1]*100):0;
    return '<div class="pq"><span>'+(i+1)+'. '+esc(PQ[i]||'')+'</span><div class="bar fin"><i style="width:'+pct+'%"></i></div><span>'+r[0]+' з '+r[1]+'</span></div>'}).join('');
  const hd=p.hard.map(([j,n])=>esc(j<0?'нічого':(PST[j]||('крок '+(j+1))))+' ('+n+')').join(', ');
  $('pExit').innerHTML='<h3>НАПРИКІНЦІ · ВІДПОВІЛИ '+p.nexit+'</h3><div class="chips">'+p.conf.map((n,i)=>'<span class="chip">'+esc(PCONF[i])+': '+n+'</span>').join('')+'</div>'+
    (p.hard.length?'<p class="ph">Найважче: '+hd+'</p>':'');
}
'''.replace('__FROM__', J(cfg['recall']['from'])).replace('__PQ__', J([q['short'] for q in cfg['recall']['qs']])) \
   .replace('__PST__', J(TITLES)).replace('__PCONF__', J(cfg['exit']['confShort']))
board = os.path.join(KLAS, app + '-board.html')
patch(board, [
    ('</style>', BCSS + '</style>'),
    ('  <div class="podium" id="podium" hidden></div>',
     '  <div class="pulse" id="pulse" hidden><div class="pc" id="pRec"></div><div class="pc" id="pExit"></div></div>\n  <div class="podium" id="podium" hidden></div>'),
    ('    const b=d.board;\n', '    drawPulse(d.pulse);\n    const b=d.board;\n'),
    ('tick();setInterval(tick,2000);', BJS + 'tick();setInterval(tick,2000);'),
])
print('patched', app, 'steps:', TITLES)
