# -*- coding: utf-8 -*-
"""
Web UI for searching recognized ANPR plates. Simple, for a local network.
Reads the same SQLite database the ANPR service writes. Search by a partial
plate (LIKE), suggestions in the box, results with passage time, camera,
confidence and a snapshot.
Run as a service via waitress (see install_web.ps1). Open: http://<server-ip>:8080
"""
import os
import sqlite3
import yaml
from flask import Flask, request, jsonify, send_file, abort, Response

CONFIG_PATH = os.environ.get("ANPR_CONFIG", r"C:\anpr\config.yaml")
with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    CFG = yaml.safe_load(f)
DB = CFG["paths"]["db"]
PORT = int(os.environ.get("ANPR_WEB_PORT", "8080"))

app = Flask(__name__)


# GOST R 50577: Russian plates use only 12 letters that look like Latin ones.
# OCR writes them in Latin, so a query typed in Cyrillic ("К000АА") must be
# mapped to Latin, otherwise the same-looking plate is not found.
CYR2LAT = str.maketrans("АВЕКМНОРСТУХ", "ABEKMHOPCTYX")


def term_of(req):
    return "%" + req.args.get("q", "").strip().upper().translate(CYR2LAT) + "%"


def q(sql, args=()):
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args).fetchall()]
    finally:
        con.close()


@app.route("/api/suggest")
def suggest():
    # suggestions: distinct plates containing the substring (even a partial one)
    term = term_of(request)
    # "unrecognized" rows (empty plate) are not suggested: there is nothing
    # to put in the search box, and one empty hint would waste a slot
    rows = q("SELECT plate, COUNT(*) c, MAX(ts) last FROM plates "
             "WHERE plate <> '' AND (UPPER(plate) LIKE ? OR UPPER(IFNULL(raw,'')) LIKE ?) "
             "GROUP BY plate ORDER BY last DESC LIMIT 15", (term, term))
    return jsonify(rows)


@app.route("/api/search")
def search():
    # search passages by a partial plate; empty query -> latest rows
    term = term_of(request)
    if request.args.get("unknown") == "1":
        # dedicated mode: only passages where the plate was not read (header button)
        return jsonify(q("SELECT id, ts, camera, plate, IFNULL(raw,'') raw, "
                         "ROUND(confidence,2) confidence, frame_path, IFNULL(frames,1) frames "
                         "FROM plates WHERE plate = '' ORDER BY ts DESC LIMIT 300"))
    # search both the normalized plate and the raw OCR string: a rare format
    # (moto / diplomatic / transit) is not normalized in plate, but must be found
    rows = q("SELECT id, ts, camera, plate, IFNULL(raw,'') raw, ROUND(confidence,2) confidence, "
             "frame_path, IFNULL(frames,1) frames FROM plates "
             "WHERE UPPER(plate) LIKE ? OR UPPER(IFNULL(raw,'')) LIKE ? "
             "ORDER BY ts DESC LIMIT 300", (term, term))
    return jsonify(rows)


@app.route("/frame/<int:pid>")
def frame(pid):
    r = q("SELECT frame_path FROM plates WHERE id=?", (pid,))
    if not r or not r[0]["frame_path"] or not os.path.exists(r[0]["frame_path"]):
        abort(404)
    return send_file(r[0]["frame_path"], mimetype="image/jpeg")


@app.route("/")
def index():
    return Response(PAGE, mimetype="text/html; charset=utf-8")


PAGE = r"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ANPR — поиск номеров</title>
<style>
:root{
  --bg:#0a0e14; --panel:#111823; --panel-2:#0d141d; --line:#1d2937;
  --text:#e9eff5; --dim:#8ea3b8; --accent:#ffb020; --ok:#3fb950; --warn:#d29922; --bad:#f0603c;
  --ui:"Bahnschrift","DIN Alternate","Segoe UI Variable Text","Segoe UI",system-ui,sans-serif;
  --mono:"Cascadia Mono",Consolas,"SF Mono",ui-monospace,monospace;
}
*{box-sizing:border-box}
body{
  margin:0;background:var(--bg);color:var(--text);font-family:var(--ui);font-size:17px;
  background-image:
    radial-gradient(900px 420px at 12% -10%, rgba(255,176,32,.10), transparent 65%),
    repeating-linear-gradient(0deg, rgba(255,255,255,.018) 0 1px, transparent 1px 44px),
    repeating-linear-gradient(90deg, rgba(255,255,255,.018) 0 1px, transparent 1px 44px);
}
header{
  position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:16px;flex-wrap:wrap;
  padding:12px 18px;background:rgba(13,20,29,.92);backdrop-filter:blur(8px);
  border-bottom:2px solid var(--line);
}
.mark{width:10px;height:26px;background:var(--accent);box-shadow:0 0 22px rgba(255,176,32,.55)}
h1{margin:0;font-size:21px;font-weight:600;letter-spacing:.06em;text-transform:uppercase}
h1 span{color:var(--accent)}
.sub{margin-left:auto;color:var(--dim);font-size:14px;letter-spacing:.08em;text-transform:uppercase}
.wrap{padding:18px 18px 40px;max-width:1400px;margin:0 auto}
.searchbox{position:relative;max-width:680px}
.searchbox::before{content:"⌕";position:absolute;left:15px;top:50%;transform:translateY(-52%);
  font-size:23px;color:var(--accent);pointer-events:none}
input{
  width:100%;padding:13px 14px 13px 44px;font-family:var(--mono);font-size:19px;letter-spacing:.06em;
  color:var(--text);background:var(--panel-2);border:2px solid var(--line);border-radius:10px;outline:none;
  transition:border-color .15s, box-shadow .15s;
}
input:focus{border-color:var(--accent);box-shadow:0 0 0 4px rgba(255,176,32,.14)}
input::placeholder{font-family:var(--ui);letter-spacing:0;color:#5f7183;font-size:16px}
.count{margin:10px 2px 12px;color:var(--dim);font-size:15px;letter-spacing:.04em;
  display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.count b{color:var(--text);font-size:18px}
#unk{font-family:var(--ui);font-size:14px;letter-spacing:.06em;color:#c8b184;cursor:pointer;
  background:transparent;border:1px dashed #6b5a33;border-radius:8px;padding:6px 12px}
#unk:hover{color:var(--accent);border-color:var(--accent)}
#unk.on{color:#101010;background:var(--accent);border-style:solid;border-color:var(--accent)}
.tablewrap{border:1px solid var(--line);border-radius:14px;overflow:auto;background:var(--panel)}
table{width:100%;border-collapse:collapse;min-width:680px;table-layout:fixed}
thead th{
  position:sticky;top:0;background:var(--panel-2);color:var(--dim);text-align:left;
  font-size:13px;font-weight:600;letter-spacing:.12em;text-transform:uppercase;
  padding:11px 12px;border-bottom:2px solid var(--line);white-space:nowrap;
}
th:nth-child(1){width:15%}th:nth-child(2){width:30%}th:nth-child(3){width:13%}
th:nth-child(4){width:20%}th:nth-child(5){width:22%}
tbody td{padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:middle;font-size:17px}
tbody tr:nth-child(even){background:rgba(255,255,255,.018)}
tbody tr:hover{background:rgba(255,176,32,.07)}
tbody tr:last-child td{border-bottom:none}
.date{font-family:var(--mono);font-size:13px;color:var(--dim);white-space:nowrap}
.time{font-family:var(--mono);font-size:19px;color:var(--text);white-space:nowrap;letter-spacing:.03em}
/* номер как настоящая табличка ГОСТ */
.plate{display:inline-flex;align-items:stretch;background:#f4f4f0;color:#101010;border:2px solid #d5d5cc;
  border-radius:6px;overflow:hidden;font-family:var(--mono);font-weight:700;line-height:1;
  box-shadow:0 2px 0 rgba(0,0,0,.45)}
.plate .main{padding:7px 10px;font-size:21px;letter-spacing:.07em}
.plate .reg{padding:5px 7px 4px;border-left:2px solid #d5d5cc;display:flex;flex-direction:column;
  align-items:center;justify-content:center;gap:1px;background:#fafaf6}
.plate .reg b{font-size:16px;letter-spacing:.04em}
.plate .reg i{font-style:normal;font-size:8px;letter-spacing:.1em;color:#25457d}
.plate.raw{background:#20303f;color:var(--text);border-color:#33475c;box-shadow:none}
.plate.raw .main{font-size:18px}
.plate.unknown{background:transparent;color:#8a7a55;border:2px dashed #6b5a33;box-shadow:none}
.plate.unknown .main{font-size:15px;letter-spacing:.12em}
.meta{margin-top:4px;font-family:var(--mono);font-size:12px;color:#6f8499;letter-spacing:.05em}
.cam{color:var(--dim);font-size:15px;letter-spacing:.03em}
.conf{display:flex;align-items:center;gap:8px}
.bar{flex:1;min-width:40px;height:7px;border-radius:4px;background:#1c2836;overflow:hidden}
.bar i{display:block;height:100%;border-radius:4px}
.conf b{font-family:var(--mono);font-size:16px;font-weight:600;min-width:42px;text-align:right}
td img{height:56px;border-radius:6px;cursor:zoom-in;border:1px solid var(--line);transition:transform .15s,border-color .15s}
td img:hover{transform:scale(1.06);border-color:var(--accent)}
.empty{padding:60px 20px;text-align:center;color:var(--dim);font-size:19px}
dialog{background:var(--panel);border:2px solid var(--line);border-radius:14px;padding:14px;max-width:94vw}
dialog::backdrop{background:rgba(4,7,11,.82)}
dialog img{display:block;height:auto;max-height:78vh;max-width:88vw;border-radius:8px}
dialog button{margin-top:12px;padding:10px 20px;font-family:var(--ui);font-size:16px;color:#101010;
  background:var(--accent);border:none;border-radius:8px;cursor:pointer;letter-spacing:.06em;text-transform:uppercase}
@media(max-width:700px){
  header{padding:14px 16px} h1{font-size:20px} .sub{display:none} .wrap{padding:18px 14px 40px}
  input{font-size:19px;padding:15px 15px 15px 46px}
}
</style></head>
<body>
<header>
  <div class="mark"></div>
  <h1>ANPR <span>·</span> поиск номеров</h1>
  <div class="sub">CPU ANPR · plate search</div>
</header>
<div class="wrap">
  <div class="searchbox">
    <input id="s" list="sug" placeholder="Номер целиком или часть — например A000 или 000" autocomplete="off">
    <datalist id="sug"></datalist>
  </div>
  <div class="count" id="cnt"><span id="cntTxt"></span>
    <button id="unk" type="button">Не опознанные</button>
  </div>
  <div class="tablewrap">
    <table>
      <thead><tr>
        <th>Время проезда</th><th>Номер</th><th>Камера</th><th>Точность</th><th>Кадр</th>
      </tr></thead>
      <tbody id="rows"></tbody>
    </table>
  </div>
  <div class="empty" id="empty" style="display:none">Ничего не найдено</div>
</div>
<dialog id="dlg"><img id="big"><form method="dialog" style="text-align:right"><button>Закрыть</button></form></dialog>
<script>
const s=document.getElementById('s'), rows=document.getElementById('rows'),
      sug=document.getElementById('sug'), cnt=document.getElementById('cntTxt'),
      unk=document.getElementById('unk'), empty=document.getElementById('empty'),
      dlg=document.getElementById('dlg'), big=document.getElementById('big');
let tmr=null, onlyUnknown=false;
function esc(x){return (x||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
// номер ГОСТ РФ: буква-3цифры-2буквы + регион 2..3 цифры -> табличка с блоком региона.
// Буквы только 12 разрешённых (латинские двойники кириллицы) — Z, W и т.п. в РФ-номерах нет.
const L='[ABEKMHOPCTYXАВЕКМНОРСТУХ]';
function plateHtml(p){
  // машину видели, номер не прочитали: запись существует ради кадра
  if(!p) return `<span class="plate unknown"><span class="main">НЕ ОПОЗНАН</span></span>`;
  const m=new RegExp('^('+L+')(\\d{3})('+L+'{2})(\\d{2,3})$').exec((p||'').toUpperCase());
  if(!m) return `<span class="plate raw"><span class="main">${esc(p)}</span></span>`;
  return `<span class="plate"><span class="main">${m[1]} ${m[2]} ${m[3]}</span>`+
         `<span class="reg"><b>${m[4]}</b><i>RUS</i></span></span>`;
}
function confHtml(c){
  const v=Number(c)||0, col=v>=0.85?'var(--ok)':v>=0.7?'var(--warn)':'var(--bad)';
  return `<div class="conf"><div class="bar"><i style="width:${Math.round(v*100)}%;background:${col}"></i></div>`+
         `<b style="color:${col}">${v.toFixed(2)}</b></div>`;
}
async function load(){
  const q=encodeURIComponent(s.value.trim());
  const r=await fetch('/api/search?q='+q+(onlyUnknown?'&unknown=1':'')); const d=await r.json();
  cnt.innerHTML=`Найдено <b>${d.length}</b> проездов`+(onlyUnknown?' без номера':'')
                +(d.length>=300?' · показаны последние 300':'');
  empty.style.display=d.length?'none':'block';
  rows.innerHTML=d.map(x=>{
    // ts обычно "ГГГГ-ММ-ДД ЧЧ:ММ:СС"; при ISO-виде и любом другом формате не теряем строку
    const ts=String(x.ts||''), sp=/[ T]/.exec(ts);
    const dt=sp?ts.slice(0,sp.index):ts, tm=sp?ts.slice(sp.index+1):'';
    const raw=(x.raw||'').toUpperCase();
    const fc=Number(x.frames);
    const meta=[Number.isFinite(fc)?fc+' кадр.':'', raw && raw!==(x.plate||'').toUpperCase() ? 'OCR: '+esc(raw) : '']
               .filter(Boolean).join(' · ');
    return `<tr>
      <td><div class="time">${esc(tm.slice(0,8))}</div><div class="date">${esc(dt)}</div></td>
      <td>${plateHtml(x.plate)}<div class="meta">${meta}</div></td>
      <td class="cam">${esc(x.camera)}</td>
      <td>${confHtml(x.confidence)}</td>
      <td><img loading="lazy" src="/frame/${x.id}" onclick="show(${x.id})" onerror="this.style.display='none'"></td>
    </tr>`;}).join('');
}
async function fillSug(){
  const q=encodeURIComponent(s.value.trim()); if(!q){sug.innerHTML='';return;}
  const r=await fetch('/api/suggest?q='+q); const d=await r.json();
  sug.innerHTML=d.map(x=>`<option value="${esc(x.plate)}">${x.c} проездов, посл. ${esc(x.last)}</option>`).join('');
}
function show(id){big.src='/frame/'+id; dlg.showModal();}
s.addEventListener('input',()=>{
  // поиск по номеру и режим «только неопознанные» несовместимы: набрал номер — режим снят
  if(onlyUnknown && s.value.trim()){onlyUnknown=false;unk.classList.remove('on');}
  clearTimeout(tmr);tmr=setTimeout(()=>{fillSug();load();},250);});
unk.addEventListener('click',()=>{onlyUnknown=!onlyUnknown;unk.classList.toggle('on',onlyUnknown);load();});
load();
</script>
</body></html>"""


if __name__ == "__main__":
    from waitress import serve
    serve(app, host="0.0.0.0", port=PORT)
