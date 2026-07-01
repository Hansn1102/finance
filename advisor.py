#!/usr/bin/env python3
"""
advisor — 재정 대시보드 로컬 웹앱
사이버 가계부(fin) 데이터를 읽어 localhost에 항상 떠 있는 재무 대시보드를 제공.

실행:      python3 advisor.py   → http://localhost:7777
상시 실행:  launchd LaunchAgent로 백그라운드 자동 실행 (설치 스크립트 참고)
"""

import os
import sys
import json
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fin  # 사이버 가계부 로직 재사용

PORT = int(os.getenv("FIN_ADVISOR_PORT", "7777"))


# ══════════════════════════════════════════════════════════════════
#  재무 요약
# ══════════════════════════════════════════════════════════════════
def get_summary():
    fin.init_db()
    start = fin.cfg_int("start_net", fin.DEFAULT_START_NET)
    target = fin.cfg_int("target_net", fin.DEFAULT_TARGET_NET)
    tdate = fin.cfg("target_date", fin.DEFAULT_TARGET_DATE)
    cur = fin.current_net()
    rng = target - start
    prog = (cur - start) / rng if rng else 0

    first, nxt = fin.month_bounds()
    inc, exp = fin.month_flow(first, nxt)
    saved = inc - exp

    today = date.today()
    target_date = fin.parse_date(tdate)
    days_left = (target_date - today).days
    months_left = max(days_left / 30.44, 0.01)
    required_monthly = (target - cur) / months_left

    conn = fin.db()
    accts = conn.execute("SELECT name, kind, balance FROM accounts ORDER BY kind, balance DESC").fetchall()
    conn.close()
    assets = [dict(name=a["name"], balance=a["balance"]) for a in accts if a["kind"] == "asset"]
    liabs = [dict(name=a["name"], balance=a["balance"]) for a in accts if a["kind"] == "liability"]

    cats = [dict(category=r["category"], amount=r["s"], count=r["n"])
            for r in fin.category_spend(first, nxt)]

    conn = fin.db()
    budgets = []
    for bd in conn.execute("SELECT * FROM budgets ORDER BY monthly_limit DESC").fetchall():
        spent = conn.execute(
            "SELECT COALESCE(SUM(amount),0) s FROM txns "
            "WHERE type='expense' AND category=? AND dt>=? AND dt<?",
            (bd["category"], first.isoformat(), nxt.isoformat()),
        ).fetchone()["s"]
        budgets.append(dict(category=bd["category"], limit=bd["monthly_limit"], spent=spent))
    recent = [dict(dt=r["dt"], type=r["type"], amount=r["amount"],
                   category=r["category"], memo=r["memo"])
              for r in conn.execute(
                  "SELECT * FROM txns ORDER BY dt DESC, id DESC LIMIT 10").fetchall()]
    conn.close()

    per_month, data_days = fin._avg_monthly_net()

    return dict(
        net=cur, start=start, target=target, target_date=tdate,
        progress=prog, days_left=days_left,
        month=dict(income=inc, expense=exp, saved=saved),
        required_monthly=required_monthly,
        pace=dict(per_month=per_month, data_days=data_days),
        assets=assets, liabilities=liabs, liab_total=sum(l["balance"] for l in liabs),
        categories=cats, budgets=budgets, recent=recent,
    )


# ══════════════════════════════════════════════════════════════════
#  HTTP
# ══════════════════════════════════════════════════════════════════
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/index"):
            self._send(200, "text/html; charset=utf-8", HTML.encode("utf-8"))
        elif self.path == "/api/summary":
            body = json.dumps(get_summary(), ensure_ascii=False).encode("utf-8")
            self._send(200, "application/json; charset=utf-8", body)
        else:
            self._send(404, "text/plain", b"not found")


HTML = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>재정 대시보드</title>
<style>
  :root{
    --bg:#0b0e14; --bg2:#0f131c; --card:#151a24; --card2:#1a212e;
    --line:#232b3a; --txt:#e8edf5; --dim:#8a94a6; --faint:#5b6473;
    --grn:#4ade80; --red:#f87171; --yel:#fbbf24; --cyn:#38bdf8; --vio:#a78bfa;
    --shadow:0 4px 24px rgba(0,0,0,.35);
  }
  *{box-sizing:border-box;margin:0;padding:0}
  body{background:radial-gradient(1200px 600px at 20% -10%,#141b2a 0%,var(--bg) 55%);
       color:var(--txt);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",sans-serif;
       min-height:100vh;padding:26px;font-feature-settings:"tnum"}
  .num{font-variant-numeric:tabular-nums}
  .max{max-width:1100px;margin:0 auto}
  header{display:flex;align-items:center;gap:12px;margin-bottom:22px}
  header h1{font-size:17px;font-weight:700;letter-spacing:-.2px}
  header .live{display:flex;align-items:center;gap:6px;color:var(--dim);font-size:12px;margin-left:auto}
  header .live .d{width:7px;height:7px;border-radius:50%;background:var(--grn);box-shadow:0 0 0 0 rgba(74,222,128,.6);animation:pulse 2.4s infinite}
  @keyframes pulse{0%{box-shadow:0 0 0 0 rgba(74,222,128,.5)}70%{box-shadow:0 0 0 7px rgba(74,222,128,0)}100%{box-shadow:0 0 0 0 rgba(74,222,128,0)}}

  .hero{background:linear-gradient(135deg,var(--card2),var(--card));border:1px solid var(--line);
        border-radius:18px;padding:26px 28px;box-shadow:var(--shadow);margin-bottom:16px;position:relative;overflow:hidden}
  .hero::after{content:"";position:absolute;right:-60px;top:-60px;width:220px;height:220px;
        background:radial-gradient(circle,rgba(56,189,248,.10),transparent 70%);pointer-events:none}
  .hero .lbl{color:var(--dim);font-size:12px;letter-spacing:.4px;text-transform:uppercase}
  .hero .net{font-size:44px;font-weight:800;letter-spacing:-1px;margin:4px 0 2px}
  .hero .net.neg{color:var(--red)} .hero .net.pos{color:var(--grn)}
  .hero .goalrow{display:flex;justify-content:space-between;align-items:baseline;margin-top:18px;font-size:13px;color:var(--dim)}
  .hero .goalrow b{color:var(--txt)}
  .track{height:12px;background:#0c1119;border:1px solid var(--line);border-radius:8px;overflow:hidden;margin-top:8px;position:relative}
  .track>i{display:block;height:100%;background:linear-gradient(90deg,var(--cyn),var(--grn));border-radius:8px;transition:width .8s cubic-bezier(.4,0,.2,1)}
  .hero .meta{display:flex;gap:26px;margin-top:18px;flex-wrap:wrap}
  .hero .meta .m .k{color:var(--faint);font-size:11px;text-transform:uppercase;letter-spacing:.4px}
  .hero .meta .m .val{font-size:19px;font-weight:700;margin-top:2px}
  .dday{background:#1a1206;border:1px solid #4a3410;color:var(--yel);border-radius:12px;
        padding:10px 16px;text-align:center;align-self:center}
  .dday .big{font-size:24px;font-weight:800;line-height:1}
  .dday .sub{font-size:10px;color:#b8923a;margin-top:3px;letter-spacing:.5px}
  .herotop{display:flex;justify-content:space-between;align-items:flex-start;gap:16px}

  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:16px}
  .card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px 20px;box-shadow:var(--shadow)}
  .card h3{font-size:12px;color:var(--dim);text-transform:uppercase;letter-spacing:.5px;margin-bottom:14px;display:flex;justify-content:space-between}
  .card h3 .tag{color:var(--faint);text-transform:none;letter-spacing:0}
  .row{display:flex;justify-content:space-between;align-items:center;padding:6px 0;font-size:14px}
  .row+.row{border-top:1px solid rgba(255,255,255,.03)}
  .row .v{font-weight:600}
  .green{color:var(--grn)} .red{color:var(--red)} .yel{color:var(--yel)} .cyn{color:var(--cyn)} .dim{color:var(--dim)}
  .big{font-size:22px;font-weight:800}

  .bl{margin:11px 0}
  .bl .top{display:flex;justify-content:space-between;font-size:13px;margin-bottom:5px}
  .bl .top .name{font-weight:600} .bl .top .amt{color:var(--dim)}
  .blbar{height:8px;background:#0c1119;border:1px solid var(--line);border-radius:6px;overflow:hidden}
  .blbar>i{display:block;height:100%;border-radius:6px;transition:width .6s ease}

  .fc .line{display:flex;justify-content:space-between;padding:7px 0;font-size:14px}
  .fc .verdict{margin-top:12px;padding:12px 14px;border-radius:10px;font-size:13px;line-height:1.6}
  .fc .verdict.bad{background:#2a0f0f;border:1px solid #5a2020;color:#fca5a5}
  .fc .verdict.warn{background:#2a1e06;border:1px solid #574011;color:#fcd34d}
  .fc .verdict.good{background:#0d2416;border:1px solid #1d4a2f;color:#86efac}
  .fc .verdict.info{background:#0e1b2b;border:1px solid #1d3a5a;color:#93c5fd}

  .empty{color:var(--faint);font-size:13px;padding:6px 0}
  footer{margin-top:22px;text-align:center;color:var(--faint);font-size:12px;line-height:1.8}
  footer code{background:var(--card);border:1px solid var(--line);border-radius:5px;padding:2px 7px;color:var(--dim)}
  .tx{display:flex;justify-content:space-between;font-size:13px;padding:5px 0}
  .tx+.tx{border-top:1px solid rgba(255,255,255,.03)}
  .tx .l{color:var(--dim)} .tx .memo{color:var(--faint)}
</style>
</head>
<body>
<div class="max">
  <header>
    <h1>💰 재정 대시보드</h1>
    <span class="live"><span class="d"></span><span id="upd">연결 중…</span></span>
  </header>
  <div id="app"><div class="empty">불러오는 중…</div></div>
  <footer>
    <div>기록: <code>fin add 1.5만 식비 점심</code> · <code>fin in 180만 급여</code> · 상담은 클로드코드에서</div>
    <div style="margin-top:6px">20초마다 자동 갱신 · localhost:7777</div>
  </footer>
</div>
<script>
const won=n=>{const s=n<0?'-':'';n=Math.abs(Math.round(n));return s+n.toLocaleString()+'원';};
const manwon=n=>{const s=n<0?'-':'';n=Math.abs(Math.round(n));
  const eok=Math.floor(n/1e8),man=Math.floor((n%1e8)/1e4),w=n%1e4;
  let p=[];if(eok)p.push(eok+'억');if(man)p.push(man.toLocaleString()+'만원');
  if(!eok&&!man)return s+n.toLocaleString()+'원';return s+p.join(' ');};
const pad=n=>String(n).padStart(2,'0');

function render(s){
  const netcls=s.net>=0?'pos':'neg';
  const pct=Math.max(0,Math.min(100,s.progress*100));
  const daily=s.required_monthly/30.44;
  const m=s.month, scol=m.saved>=0?'green':'red';

  // 부채
  let debts='';
  if(s.liabilities.length){
    const mx=Math.max(...s.liabilities.map(l=>l.balance));
    debts=`<div class="card"><h3>부채 <span class="tag">${won(s.liab_total)}</span></h3>`;
    for(const l of s.liabilities){
      const p=mx?l.balance/mx*100:0;
      debts+=`<div class="bl"><div class="top"><span class="name">${l.name}</span><span class="amt num">${won(l.balance)}</span></div>
        <div class="blbar"><i style="width:${p}%;background:linear-gradient(90deg,#7f1d1d,var(--red))"></i></div></div>`;
    }
    debts+='</div>';
  }

  // 예산
  let bud='';
  if(s.budgets.length){
    bud='<div class="card"><h3>이번 달 예산</h3>';
    for(const b of s.budgets){
      const p=Math.min(100,b.spent/b.limit*100), over=b.spent>b.limit;
      const col=over?'var(--red)':p>=80?'var(--yel)':'var(--grn)';
      bud+=`<div class="bl"><div class="top"><span class="name">${b.category}</span>
        <span class="amt num" style="color:${over?'var(--red)':'var(--dim)'}">${won(b.spent)} / ${won(b.limit)}</span></div>
        <div class="blbar"><i style="width:${p}%;background:${col}"></i></div></div>`;
    }
    bud+='</div>';
  }

  // Top 지출
  let cats='';
  if(s.categories.length){
    const mx=Math.max(...s.categories.map(c=>c.amount));
    cats='<div class="card"><h3>이번 달 지출</h3>';
    for(const c of s.categories.slice(0,6)){
      const p=mx?c.amount/mx*100:0;
      cats+=`<div class="bl"><div class="top"><span class="name">${c.category} <span class="dim" style="font-weight:400">·${c.count}건</span></span>
        <span class="amt num red">${won(c.amount)}</span></div>
        <div class="blbar"><i style="width:${p}%;background:linear-gradient(90deg,#0369a1,var(--cyn))"></i></div></div>`;
    }
    cats+='</div>';
  }

  // 예측
  let verdict, vcls;
  const pace=s.pace.per_month;
  if(pace===null){
    vcls='info'; verdict=`아직 거래 데이터가 없어 도달 예상일을 계산할 수 없습니다. <b>fin</b>으로 며칠만 기록하면 실제 페이스가 나옵니다.`;
  }else if(pace<=0){
    vcls='bad'; verdict=`현재 지출이 수입보다 많습니다. 이대로면 목표에서 멀어집니다. 최소 <b>${won(s.required_monthly)}/월</b> 흑자 전환이 필요합니다.`;
  }else{
    const monthsToGo=(s.target-s.net)/pace;
    const hit=new Date(Date.now()+monthsToGo*30.44*864e5);
    const hitStr=`${hit.getFullYear()}.${pad(hit.getMonth()+1)}.${pad(hit.getDate())}`;
    const onTrack=pace>=s.required_monthly;
    vcls=onTrack?'good':'warn';
    const diff=Math.abs(pace-s.required_monthly);
    verdict=onTrack
      ? `✓ 목표 페이스 달성 중 (여유 +${won(diff)}/월). 이 페이스면 <b>${hitStr}</b> 목표 도달 예상.`
      : `△ 월 <b>${won(diff)}</b> 부족. 현재 페이스로는 목표 도달 <b>${hitStr}</b> 예상 (목표일보다 늦음).`;
  }
  const paceRow = pace===null
    ? `<div class="line"><span class="dim">현재 페이스</span><span class="dim">데이터 부족</span></div>`
    : `<div class="line"><span class="dim">현재 페이스 (실제)</span><span class="num ${pace>=0?'green':'red'}">${won(pace)}/월</span></div>`;
  const fc=`<div class="card fc"><h3>목표 달성 예측</h3>
      <div class="line"><span class="dim">필요 월 순저축</span><span class="num yel big">${won(s.required_monthly)}</span></div>
      <div class="line"><span class="dim">→ 하루 환산</span><span class="num dim">${won(daily)}/일</span></div>
      ${paceRow}
      <div class="verdict ${vcls}">${verdict}</div></div>`;

  // 최근 거래
  let recent='';
  if(s.recent.length){
    recent='<div class="card"><h3>최근 거래</h3>';
    for(const r of s.recent){
      const inc=r.type==='income';
      recent+=`<div class="tx"><span class="l">${r.dt}</span>
        <span><span class="${inc?'green':'red'}">${inc?'+':'-'}${won(r.amount)}</span>
        <span class="dim"> ${r.category}</span>${r.memo?`<span class="memo"> ·${r.memo}</span>`:''}</span></div>`;
    }
    recent+='</div>';
  }

  const app=`
    <div class="hero">
      <div class="herotop">
        <div>
          <div class="lbl">순자산</div>
          <div class="net ${netcls} num">${manwon(s.net)}</div>
          <div class="lbl" style="text-transform:none">1차 목표 ${manwon(s.target)} · 다음 관문 1억</div>
        </div>
        <div class="dday"><div class="big num">D-${s.days_left}</div><div class="sub">${s.target_date}</div></div>
      </div>
      <div class="goalrow"><span>진행률 <b>${pct.toFixed(1)}%</b></span><span>목표까지 <b class="num">${manwon(s.target-s.net)}</b></span></div>
      <div class="track"><i style="width:${pct}%"></i></div>
      <div class="meta">
        <div class="m"><div class="k">이번 달 수입</div><div class="val green num">${won(m.income)}</div></div>
        <div class="m"><div class="k">이번 달 지출</div><div class="val red num">${won(m.expense)}</div></div>
        <div class="m"><div class="k">이번 달 저축</div><div class="val ${scol} num">${won(m.saved)}</div></div>
        <div class="m"><div class="k">필요 월저축</div><div class="val yel num">${won(s.required_monthly)}</div></div>
      </div>
    </div>
    <div class="grid">${fc}${debts}${bud}${cats}${recent}</div>`;
  document.getElementById('app').innerHTML=app;
  const now=new Date();
  document.getElementById('upd').textContent=`${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())} 갱신`;
}

async function tick(){
  try{const s=await (await fetch('/api/summary',{cache:'no-store'})).json();render(s);}
  catch(e){document.getElementById('upd').textContent='연결 끊김';}
}
tick(); setInterval(tick,20000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)tick();});
</script>
</body>
</html>"""


def main():
    fin.init_db()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"\n  재정 대시보드 → http://localhost:{PORT}\n  종료: Ctrl+C\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n  종료했습니다.")


if __name__ == "__main__":
    main()
