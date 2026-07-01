#!/usr/bin/env python3
"""
fin — 사이버 가계부 / 재정관리 CLI
목표: 순자산 -4,000만원 → +1억원 (2026 하반기)

핵심 기능
  · 순자산 추적 & 목표 진행률
  · 지출 새는 구멍 분석 (카테고리별 · 전월 대비)
  · 월 예산 & 한도 경보
  · 현금흐름 예측 (목표 달성 페이스)

의존성 없음. `python3 fin.py <명령>` 으로 실행.
"""

import os
import sys
import sqlite3
from datetime import datetime, date, timedelta

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "finance.db")

# ── 기본 목표값 (setup 으로 변경 가능) ────────────────────────────
DEFAULT_START_NET = -40_000_000
DEFAULT_TARGET_NET = 100_000_000
DEFAULT_START_DATE = "2026-07-01"
DEFAULT_TARGET_DATE = "2026-12-31"
DEFAULT_CASH_ACCOUNT = "현금"

# ══════════════════════════════════════════════════════════════════
#  색상 / 출력 유틸
# ══════════════════════════════════════════════════════════════════
_TTY = sys.stdout.isatty()


def _c(code):
    return code if _TTY else ""


R = _c("\033[0m")
B = _c("\033[1m")
DIM = _c("\033[2m")
RED = _c("\033[31m")
GRN = _c("\033[32m")
YEL = _c("\033[33m")
BLU = _c("\033[34m")
MAG = _c("\033[35m")
CYN = _c("\033[36m")
GRY = _c("\033[90m")


def won(n):
    """1234567 -> '1,234,567원'"""
    n = int(round(n))
    sign = "-" if n < 0 else ""
    return f"{sign}{abs(n):,}원"


def manwon(n):
    """큰 금액을 '1억 2,340만원' 형태로 압축."""
    n = int(round(n))
    sign = "-" if n < 0 else ""
    n = abs(n)
    eok, rest = divmod(n, 100_000_000)
    man, won_ = divmod(rest, 10_000)
    parts = []
    if eok:
        parts.append(f"{eok}억")
    if man:
        parts.append(f"{man:,}만원")
    elif eok and not won_:
        parts[-1] = f"{eok}억원"
        return f"{sign}{' '.join(parts)}"
    if not eok and not man:
        return f"{sign}{won_:,}원"
    if won_ and not man:
        parts.append(f"{won_:,}원")
    return f"{sign}{' '.join(parts)}".strip()


def color_net(n):
    c = GRN if n >= 0 else RED
    return f"{c}{manwon(n)}{R}"


def bar(pct, width=28, fill_color=GRN):
    pct = max(0.0, min(1.0, pct))
    filled = int(round(pct * width))
    return f"{fill_color}{'█' * filled}{GRY}{'░' * (width - filled)}{R}"


def rule(char="─", width=52):
    return GRY + char * width + R


def parse_amount(s):
    """'15,000' '1.5만' '3만' '300만' '1억' -> int"""
    s = s.strip().replace(",", "").replace(" ", "")
    mult = 1
    if s.endswith("억"):
        mult, s = 100_000_000, s[:-1]
    elif s.endswith("만"):
        mult, s = 10_000, s[:-1]
    elif s.endswith("천"):
        mult, s = 1_000, s[:-1]
    try:
        return int(round(float(s) * mult))
    except ValueError:
        die(f"금액을 이해하지 못했습니다: {s!r}  (예: 15000, 1.5만, 3만, 1억)")


def die(msg):
    print(f"{RED}✗ {msg}{R}")
    sys.exit(1)


def ok(msg):
    print(f"{GRN}✓{R} {msg}")


# ══════════════════════════════════════════════════════════════════
#  DB
# ══════════════════════════════════════════════════════════════════
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = db()
    c = conn.cursor()
    c.executescript(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY,
            name TEXT UNIQUE NOT NULL,
            kind TEXT NOT NULL,              -- 'asset' | 'liability'
            balance INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT
        );
        CREATE TABLE IF NOT EXISTS txns (
            id INTEGER PRIMARY KEY,
            dt TEXT NOT NULL,                -- YYYY-MM-DD
            type TEXT NOT NULL,              -- 'expense' | 'income'
            amount INTEGER NOT NULL,
            category TEXT NOT NULL,
            memo TEXT,
            account TEXT,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS budgets (
            category TEXT PRIMARY KEY,
            monthly_limit INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS networth_history (
            dt TEXT PRIMARY KEY,
            net INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS config (
            key TEXT PRIMARY KEY,
            value TEXT
        );
        """
    )
    # 기본 설정 시드
    defaults = {
        "start_net": str(DEFAULT_START_NET),
        "target_net": str(DEFAULT_TARGET_NET),
        "start_date": DEFAULT_START_DATE,
        "target_date": DEFAULT_TARGET_DATE,
    }
    for k, v in defaults.items():
        c.execute("INSERT OR IGNORE INTO config(key, value) VALUES (?, ?)", (k, v))
    conn.commit()
    conn.close()


def cfg(key, default=None):
    conn = db()
    row = conn.execute("SELECT value FROM config WHERE key=?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default


def set_cfg(key, value):
    conn = db()
    conn.execute(
        "INSERT INTO config(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )
    conn.commit()
    conn.close()


def cfg_int(key, default=0):
    v = cfg(key)
    return int(v) if v is not None else default


# ══════════════════════════════════════════════════════════════════
#  계산
# ══════════════════════════════════════════════════════════════════
def net_worth():
    conn = db()
    rows = conn.execute("SELECT kind, balance FROM accounts").fetchall()
    conn.close()
    assets = sum(r["balance"] for r in rows if r["kind"] == "asset")
    liab = sum(r["balance"] for r in rows if r["kind"] == "liability")
    return assets - liab, assets, liab


def _account_count(conn):
    return conn.execute("SELECT COUNT(*) n FROM accounts").fetchone()["n"]


def _resolve_default_account(conn):
    """계좌 미지정 지출/수입이 반영될 기본 계좌를 결정.
    우선순위: 설정된 기본계좌 → 자산계좌가 딱 하나면 그것 → '현금'(자동생성)."""
    d = cfg("default_account")
    if d and conn.execute("SELECT 1 FROM accounts WHERE name=?", (d,)).fetchone():
        return d
    assets = conn.execute("SELECT name FROM accounts WHERE kind='asset'").fetchall()
    if len(assets) == 1:
        return assets[0]["name"]
    name = DEFAULT_CASH_ACCOUNT
    if not conn.execute("SELECT 1 FROM accounts WHERE name=?", (name,)).fetchone():
        conn.execute(
            "INSERT INTO accounts(name,kind,balance,updated_at) VALUES(?,?,0,?)",
            (name, "asset", date.today().isoformat()),
        )
    return name


def has_accounts():
    conn = db()
    n = _account_count(conn)
    conn.close()
    return n > 0


def current_net():
    """계좌가 있으면 계좌 기반, 없으면 시작 순자산 + 누적 현금흐름."""
    if has_accounts():
        return net_worth()[0]
    start = cfg_int("start_net", DEFAULT_START_NET)
    conn = db()
    inc = conn.execute("SELECT COALESCE(SUM(amount),0) s FROM txns WHERE type='income'").fetchone()["s"]
    exp = conn.execute("SELECT COALESCE(SUM(amount),0) s FROM txns WHERE type='expense'").fetchone()["s"]
    conn.close()
    return start + inc - exp


def snapshot_net():
    net = current_net()
    today = date.today().isoformat()
    conn = db()
    conn.execute(
        "INSERT INTO networth_history(dt,net) VALUES(?,?) "
        "ON CONFLICT(dt) DO UPDATE SET net=excluded.net",
        (today, net),
    )
    conn.commit()
    conn.close()


def month_bounds(d=None):
    d = d or date.today()
    first = d.replace(day=1)
    if d.month == 12:
        nxt = d.replace(year=d.year + 1, month=1, day=1)
    else:
        nxt = d.replace(month=d.month + 1, day=1)
    return first, nxt


def month_flow(first, nxt):
    conn = db()
    q = ("SELECT COALESCE(SUM(amount),0) s FROM txns "
         "WHERE type=? AND dt>=? AND dt<?")
    inc = conn.execute(q, ("income", first.isoformat(), nxt.isoformat())).fetchone()["s"]
    exp = conn.execute(q, ("expense", first.isoformat(), nxt.isoformat())).fetchone()["s"]
    conn.close()
    return inc, exp


def category_spend(first, nxt):
    conn = db()
    rows = conn.execute(
        "SELECT category, SUM(amount) s, COUNT(*) n FROM txns "
        "WHERE type='expense' AND dt>=? AND dt<? GROUP BY category ORDER BY s DESC",
        (first.isoformat(), nxt.isoformat()),
    ).fetchall()
    conn.close()
    return rows


def parse_date(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


# ══════════════════════════════════════════════════════════════════
#  명령: 입력
# ══════════════════════════════════════════════════════════════════
def cmd_add(args, kind):
    """지출/수입 기록.  add <금액> <카테고리> [메모...] [-a 계좌] [-d YYYY-MM-DD]"""
    account = None
    dt = date.today().isoformat()
    pos = []
    it = iter(args)
    for a in it:
        if a in ("-a", "--account"):
            account = next(it, None)
        elif a in ("-d", "--date"):
            dt = next(it, None)
        else:
            pos.append(a)
    if len(pos) < 2:
        verb = "지출" if kind == "expense" else "수입"
        die(f"사용법: fin {'add' if kind=='expense' else 'in'} <금액> <카테고리> [메모]   ({verb} 기록)")
    amount = parse_amount(pos[0])
    category = pos[1]
    memo = " ".join(pos[2:]) if len(pos) > 2 else None

    conn = db()
    # 계좌 미지정 시: 계좌가 하나라도 있으면 기본 현금계좌로 반영해 순자산과 동기화.
    # (계좌를 아예 안 쓰는 사용자는 순자산이 시작점+현금흐름으로 계산되므로 그대로 둠)
    if account is None and _account_count(conn) > 0:
        account = _resolve_default_account(conn)
    conn.execute(
        "INSERT INTO txns(dt,type,amount,category,memo,account,created_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (dt, kind, amount, category, memo, account, datetime.now().isoformat(timespec="seconds")),
    )
    # 계좌 잔액 반영
    if account:
        acc = conn.execute("SELECT * FROM accounts WHERE name=?", (account,)).fetchone()
        if acc:
            delta = amount if kind == "income" else -amount
            if acc["kind"] == "liability":
                delta = -delta
            conn.execute(
                "UPDATE accounts SET balance=balance+?, updated_at=? WHERE name=?",
                (delta, date.today().isoformat(), account),
            )
    conn.commit()
    conn.close()
    snapshot_net()

    sign = "＋" if kind == "income" else "－"
    color = GRN if kind == "income" else YEL
    label = "수입" if kind == "income" else "지출"
    tail = f"  ({account} 반영)" if account else ""
    ok(f"{label} {color}{sign}{won(amount)}{R}  {B}{category}{R}"
       + (f" · {memo}" if memo else "") + tail)
    _budget_flash(category)


def _budget_flash(category):
    """방금 기록한 카테고리가 예산 초과/임박이면 즉시 경보."""
    conn = db()
    row = conn.execute("SELECT monthly_limit FROM budgets WHERE category=?", (category,)).fetchone()
    if not row:
        conn.close()
        return
    limit = row["monthly_limit"]
    first, nxt = month_bounds()
    spent = conn.execute(
        "SELECT COALESCE(SUM(amount),0) s FROM txns "
        "WHERE type='expense' AND category=? AND dt>=? AND dt<?",
        (category, first.isoformat(), nxt.isoformat()),
    ).fetchone()["s"]
    conn.close()
    pct = spent / limit if limit else 0
    if pct >= 1.0:
        print(f"   {RED}⚠ 예산 초과!{R} {category} {won(spent)} / {won(limit)} "
              f"({RED}{pct*100:.0f}%{R})")
    elif pct >= 0.8:
        print(f"   {YEL}⚠ 예산 임박{R} {category} {won(spent)} / {won(limit)} "
              f"({YEL}{pct*100:.0f}%{R})")


def cmd_undo(args):
    conn = db()
    row = conn.execute("SELECT * FROM txns ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        conn.close()
        die("삭제할 기록이 없습니다.")
    conn.execute("DELETE FROM txns WHERE id=?", (row["id"],))
    if row["account"]:
        acc = conn.execute("SELECT * FROM accounts WHERE name=?", (row["account"],)).fetchone()
        if acc:
            delta = row["amount"] if row["type"] == "income" else -row["amount"]
            if acc["kind"] == "liability":
                delta = -delta
            conn.execute("UPDATE accounts SET balance=balance-? WHERE name=?",
                         (delta, row["account"]))
    conn.commit()
    conn.close()
    snapshot_net()
    label = "수입" if row["type"] == "income" else "지출"
    ok(f"취소됨: {label} {won(row['amount'])} · {row['category']}")


# ══════════════════════════════════════════════════════════════════
#  명령: 계좌 (순자산 구성)
# ══════════════════════════════════════════════════════════════════
def cmd_account(args, kind):
    """asset/debt <이름> <잔액>"""
    if len(args) < 2:
        word = "자산" if kind == "asset" else "부채"
        die(f"사용법: fin {'asset' if kind=='asset' else 'debt'} <이름> <잔액>   ({word} 등록/수정)")
    name = args[0]
    balance = parse_amount(args[1])
    conn = db()
    conn.execute(
        "INSERT INTO accounts(name,kind,balance,updated_at) VALUES(?,?,?,?) "
        "ON CONFLICT(name) DO UPDATE SET balance=excluded.balance, "
        "kind=excluded.kind, updated_at=excluded.updated_at",
        (name, kind, balance, date.today().isoformat()),
    )
    conn.commit()
    conn.close()
    snapshot_net()
    word = "자산" if kind == "asset" else "부채"
    ok(f"{word} 갱신: {B}{name}{R}  {won(balance)}")
    net, _, _ = net_worth()
    print(f"   현재 순자산: {color_net(net)}")


def cmd_rm_account(args):
    if not args:
        die("사용법: fin rm-account <이름>")
    name = args[0]
    conn = db()
    cur = conn.execute("DELETE FROM accounts WHERE name=?", (name,))
    conn.commit()
    conn.close()
    if cur.rowcount:
        ok(f"계좌 삭제: {name}")
        snapshot_net()
    else:
        die(f"계좌를 찾지 못했습니다: {name}")


def cmd_accounts(args):
    conn = db()
    rows = conn.execute("SELECT * FROM accounts ORDER BY kind, balance DESC").fetchall()
    conn.close()
    if not rows:
        print(f"{DIM}등록된 계좌가 없습니다. 'fin asset 토스뱅크 500000' 처럼 등록하세요.{R}")
        return
    print(f"\n{B}계좌 현황{R}")
    print(rule())
    assets = [r for r in rows if r["kind"] == "asset"]
    liabs = [r for r in rows if r["kind"] == "liability"]
    if assets:
        print(f"{GRN}자산{R}")
        for r in assets:
            print(f"  {r['name']:<16} {r['balance']:>15,}원  {DIM}{r['updated_at'] or ''}{R}")
    if liabs:
        print(f"{RED}부채{R}")
        for r in liabs:
            print(f"  {r['name']:<16} {r['balance']:>15,}원  {DIM}{r['updated_at'] or ''}{R}")
    net, a, l = net_worth()
    print(rule())
    print(f"  자산 {GRN}{a:,}원{R}  −  부채 {RED}{l:,}원{R}")
    print(f"  {B}순자산  {color_net(net)}{R}\n")


# ══════════════════════════════════════════════════════════════════
#  명령: 예산
# ══════════════════════════════════════════════════════════════════
def cmd_budget(args):
    if len(args) >= 2:
        category = args[0]
        limit = parse_amount(args[1])
        conn = db()
        conn.execute(
            "INSERT INTO budgets(category,monthly_limit) VALUES(?,?) "
            "ON CONFLICT(category) DO UPDATE SET monthly_limit=excluded.monthly_limit",
            (category, limit),
        )
        conn.commit()
        conn.close()
        ok(f"예산 설정: {B}{category}{R}  월 {won(limit)}")
        return
    if args and args[0] in ("rm", "del", "삭제"):
        if len(args) < 2:
            die("사용법: fin budget rm <카테고리>")
        conn = db()
        conn.execute("DELETE FROM budgets WHERE category=?", (args[1],))
        conn.commit()
        conn.close()
        ok(f"예산 삭제: {args[1]}")
        return
    _budget_status()


def _budget_status():
    conn = db()
    budgets = conn.execute("SELECT * FROM budgets ORDER BY monthly_limit DESC").fetchall()
    conn.close()
    if not budgets:
        print(f"{DIM}설정된 예산이 없습니다. 'fin budget 식비 500000' 처럼 설정하세요.{R}")
        return
    first, nxt = month_bounds()
    today = date.today()
    days_in_month = (nxt - first).days
    day_now = today.day
    frac = day_now / days_in_month  # 이번 달 경과 비율

    print(f"\n{B}이번 달 예산{R}  {DIM}({first.strftime('%Y년 %m월')}, {day_now}/{days_in_month}일 경과){R}")
    print(rule())
    conn = db()
    total_lim = total_spent = 0
    for bd in budgets:
        cat, lim = bd["category"], bd["monthly_limit"]
        spent = conn.execute(
            "SELECT COALESCE(SUM(amount),0) s FROM txns "
            "WHERE type='expense' AND category=? AND dt>=? AND dt<?",
            (cat, first.isoformat(), nxt.isoformat()),
        ).fetchone()["s"]
        total_lim += lim
        total_spent += spent
        pct = spent / lim if lim else 0
        projected = spent / frac if frac > 0 else spent  # 이 페이스면 월말 예상
        proj_reliable = day_now >= 5  # 월초 며칠은 예측 노이즈 → 억제
        # 상태 판정
        if pct >= 1.0:
            mark, col = "🔴", RED
        elif proj_reliable and projected > lim:
            mark, col = "🟠", YEL
        elif pct >= 0.8:
            mark, col = "🟡", YEL
        else:
            mark, col = "🟢", GRN
        print(f"{mark} {B}{cat:<10}{R} {bar(pct, 18, col)} {col}{pct*100:>4.0f}%{R}  "
              f"{spent:>10,} / {lim:,}원")
        if pct < 1.0 and proj_reliable and projected > lim:
            print(f"      {YEL}↳ 이 페이스면 월말 약 {won(projected)} 예상 (초과 위험){R}")
    conn.close()
    print(rule())
    tp = total_spent / total_lim if total_lim else 0
    print(f"  합계  {bar(tp,18)} {tp*100:.0f}%   {total_spent:,} / {total_lim:,}원\n")


# ══════════════════════════════════════════════════════════════════
#  명령: 지출 분석 (새는 구멍)
# ══════════════════════════════════════════════════════════════════
def cmd_report(args):
    first, nxt = month_bounds()
    # 전월
    prev_last = first - timedelta(days=1)
    pfirst, pnxt = month_bounds(prev_last)

    cur = {r["category"]: r["s"] for r in category_spend(first, nxt)}
    prev = {r["category"]: r["s"] for r in category_spend(pfirst, pnxt)}
    counts = {r["category"]: r["n"] for r in category_spend(first, nxt)}

    inc, exp = month_flow(first, nxt)
    pinc, pexp = month_flow(pfirst, pnxt)

    print(f"\n{B}📊 지출 분석{R}  {DIM}{first.strftime('%Y년 %m월')}{R}")
    print(rule())
    if not cur:
        print(f"{DIM}이번 달 지출 기록이 없습니다.{R}\n")
        return

    total = sum(cur.values())
    cats = sorted(cur.items(), key=lambda x: -x[1])
    maxv = cats[0][1]
    for cat, amt in cats:
        share = amt / total
        pv = prev.get(cat, 0)
        # 전월 대비
        if pv == 0:
            delta = f"{MAG}NEW{R}"
        else:
            ch = (amt - pv) / pv
            if ch > 0.15:
                delta = f"{RED}▲{ch*100:>3.0f}%{R}"
            elif ch < -0.15:
                delta = f"{GRN}▼{abs(ch)*100:>3.0f}%{R}"
            else:
                delta = f"{DIM}~{ch*100:+3.0f}%{R}"
        barw = bar(amt / maxv, 16, CYN)
        print(f"  {B}{cat:<10}{R} {barw} {amt:>10,}원 {DIM}({share*100:>2.0f}%·{counts.get(cat,0)}건){R}  {delta}")

    print(rule())
    print(f"  이번 달 지출 {RED}{won(total)}{R}   수입 {GRN}{won(inc)}{R}   "
          f"순액 {color_net(inc-total)}")

    # 새는 구멍 진단
    print(f"\n{B}💧 새는 구멍 진단{R}")
    leaks = []
    for cat, amt in cats:
        pv = prev.get(cat, 0)
        if pv and (amt - pv) / pv > 0.20 and amt >= 50_000:
            leaks.append(f"  {RED}▲{R} {B}{cat}{R} 전월비 {(amt-pv)/pv*100:.0f}% 급증 "
                         f"({won(pv)} → {won(amt)})")
    # 전월 대비 총지출
    if pexp:
        totch = (exp - pexp) / pexp
        arrow = f"{RED}▲{R}" if totch > 0 else f"{GRN}▼{R}"
        leaks.append(f"  {arrow} 총지출 전월비 {totch*100:+.0f}% "
                     f"({won(pexp)} → {won(exp)})")
    # 큰 단일 카테고리
    if cats and cats[0][1] / total > 0.4:
        leaks.append(f"  {YEL}●{R} {B}{cats[0][0]}{R} 한 곳에 지출의 "
                     f"{cats[0][1]/total*100:.0f}% 집중 — 여기부터 줄이면 효과 큼")
    if leaks:
        print("\n".join(leaks))
    else:
        print(f"  {GRN}특별히 튀는 지출 없음. 안정적입니다.{R}")
    print()


# ══════════════════════════════════════════════════════════════════
#  명령: 현금흐름 예측
# ══════════════════════════════════════════════════════════════════
def _avg_monthly_net():
    """최근 데이터 기반 월평균 순저축(수입-지출) 추정."""
    conn = db()
    rows = conn.execute("SELECT dt, type, amount FROM txns ORDER BY dt").fetchall()
    conn.close()
    if not rows:
        return None, 0
    first_dt = parse_date(rows[0]["dt"])
    last_dt = parse_date(rows[-1]["dt"])
    days = max((last_dt - first_dt).days, 1)
    inc = sum(r["amount"] for r in rows if r["type"] == "income")
    exp = sum(r["amount"] for r in rows if r["type"] == "expense")
    net = inc - exp
    # 데이터 기간이 짧으면 이번 달 페이스로 보정
    months = max(days / 30.44, 1 / 30.44)
    per_month = net / months
    return per_month, days


def cmd_forecast(args):
    start_net = cfg_int("start_net", DEFAULT_START_NET)
    target_net = cfg_int("target_net", DEFAULT_TARGET_NET)
    target_date = parse_date(cfg("target_date", DEFAULT_TARGET_DATE))
    today = date.today()
    cur = current_net()

    days_left = (target_date - today).days
    months_left = max(days_left / 30.44, 0.01)
    gap = target_net - cur
    required_monthly = gap / months_left

    per_month, data_days = _avg_monthly_net()

    print(f"\n{B}🔮 현금흐름 예측{R}")
    print(rule())
    print(f"  현재 순자산      {color_net(cur)}")
    print(f"  목표 순자산      {GRN}{manwon(target_net)}{R}")
    print(f"  남은 기간        {B}{days_left}일{R} {DIM}(약 {months_left:.1f}개월, ~{target_date}){R}")
    print(f"  남은 금액        {B}{manwon(gap)}{R}")
    print(rule())
    print(f"  {B}목표 달성에 필요한 월 순저축{R}   {YEL}{won(required_monthly)}{R} /월")

    if per_month is None:
        print(f"\n  {DIM}아직 거래 데이터가 없어 실제 페이스를 계산할 수 없습니다.{R}")
        print(f"  {DIM}지출/수입을 며칠 기록하면 달성 가능성이 나옵니다.{R}\n")
        return

    print(f"  {B}현재 페이스 (실제){R}              {color_net(per_month)} /월  "
          f"{DIM}(데이터 {data_days}일){R}")

    print(rule())
    diff = per_month - required_monthly
    if per_month <= 0:
        print(f"  {RED}✗ 현재 지출이 수입보다 많습니다. 이대로면 목표에서 멀어집니다.{R}")
        print(f"    최소 월 {YEL}{won(required_monthly)}{R} 흑자로 전환해야 합니다.")
    elif diff >= 0:
        proj = cur + per_month * months_left
        print(f"  {GRN}✓ 목표 페이스 초과 달성 중!{R}  여유 {GRN}+{won(diff)}{R}/월")
        print(f"    이 페이스 유지 시 목표일 예상 순자산: {color_net(proj)}")
        # 목표 도달 예상일
        m_to_go = gap / per_month
        hit = today + timedelta(days=m_to_go * 30.44)
        print(f"    목표 {manwon(target_net)} 도달 예상: {B}{hit.isoformat()}{R}")
    else:
        proj = cur + per_month * months_left
        short = required_monthly - per_month
        print(f"  {YEL}△ 목표 대비 부족{R}  월 {RED}{won(short)}{R} 더 필요 "
              f"(저축 늘리거나 지출 줄이기)")
        print(f"    이 페이스 유지 시 목표일 예상 순자산: {color_net(proj)} "
              f"{DIM}(목표 {manwon(target_net)}){R}")
        if per_month > 0:
            m_to_go = gap / per_month
            hit = today + timedelta(days=m_to_go * 30.44)
            print(f"    현재 페이스로는 목표 도달 예상: {B}{hit.isoformat()}{R} "
                  f"{DIM}(목표일보다 늦음){R}")
    print()


# ══════════════════════════════════════════════════════════════════
#  명령: 거래 목록 / 순자산 상세
# ══════════════════════════════════════════════════════════════════
def cmd_list(args):
    n = 15
    if args and args[0].isdigit():
        n = int(args[0])
    conn = db()
    rows = conn.execute("SELECT * FROM txns ORDER BY dt DESC, id DESC LIMIT ?", (n,)).fetchall()
    conn.close()
    if not rows:
        print(f"{DIM}기록이 없습니다.{R}")
        return
    print(f"\n{B}최근 거래{R} {DIM}(최신 {len(rows)}건){R}")
    print(rule())
    for r in rows:
        if r["type"] == "income":
            sign, col = "＋", GRN
        else:
            sign, col = "－", YEL
        memo = f" · {r['memo']}" if r["memo"] else ""
        acc = f" {DIM}[{r['account']}]{R}" if r["account"] else ""
        print(f"  {DIM}{r['dt']}{R}  {col}{sign}{r['amount']:>10,}원{R}  "
              f"{B}{r['category']:<8}{R}{DIM}{memo}{R}{acc}")
    print()


def cmd_net(args):
    start_net = cfg_int("start_net", DEFAULT_START_NET)
    target_net = cfg_int("target_net", DEFAULT_TARGET_NET)
    cur = current_net()
    rng = target_net - start_net
    prog = (cur - start_net) / rng if rng else 0

    print(f"\n{B}💰 순자산 & 목표{R}")
    print(rule())
    if has_accounts():
        _, a, l = net_worth()
        print(f"  자산 {GRN}{a:,}원{R}  −  부채 {RED}{l:,}원{R}")
    print(f"  현재 순자산   {B}{color_net(cur)}{R}")
    print(f"  시작점        {DIM}{manwon(start_net)}{R}")
    print(f"  목표          {GRN}{manwon(target_net)}{R}")
    print()
    print(f"  진행률  {bar(prog, 30)} {B}{prog*100:.1f}%{R}")
    print(f"  {DIM}시작 이후 {color_net(cur - start_net)} 이동 · 목표까지 {manwon(target_net - cur)} 남음{R}")
    print()


# ══════════════════════════════════════════════════════════════════
#  대시보드
# ══════════════════════════════════════════════════════════════════
def cmd_dash(args):
    start_net = cfg_int("start_net", DEFAULT_START_NET)
    target_net = cfg_int("target_net", DEFAULT_TARGET_NET)
    target_date = parse_date(cfg("target_date", DEFAULT_TARGET_DATE))
    today = date.today()
    cur = current_net()
    rng = target_net - start_net
    prog = (cur - start_net) / rng if rng else 0

    first, nxt = month_bounds()
    inc, exp = month_flow(first, nxt)
    saved = inc - exp

    days_left = (target_date - today).days
    months_left = max(days_left / 30.44, 0.01)
    required_monthly = (target_net - cur) / months_left

    print()
    print(f"{B}{CYN}  ┌─ 사이버 가계부 ─────────────────────────────┐{R}")
    print(f"{B}{CYN}  │{R}  {today.strftime('%Y년 %m월 %d일')}  "
          f"{DIM}목표일까지 {days_left}일{R}"
          f"{B}{CYN}         │{R}")
    print(f"{B}{CYN}  └──────────────────────────────────────────────┘{R}")

    # 순자산 & 목표
    print(f"\n  {B}순자산{R}  {color_net(cur)}   {DIM}목표 {manwon(target_net)}{R}")
    print(f"  {bar(prog, 30)} {B}{prog*100:.1f}%{R}")
    print(f"  {DIM}시작 {manwon(start_net)} → 현재 · 목표까지 {manwon(target_net-cur)}{R}")

    # 이번 달
    print(f"\n  {B}이번 달{R} {DIM}({first.strftime('%m월')}){R}")
    print(f"    수입 {GRN}{inc:>12,}원{R}")
    print(f"    지출 {RED}{exp:>12,}원{R}")
    scol = GRN if saved >= 0 else RED
    print(f"    저축 {scol}{saved:>12,}원{R}   {DIM}목표 페이스 {won(required_monthly)}/월{R}")

    # 페이스 판정
    if saved >= required_monthly:
        print(f"    {GRN}✓ 이번 달 목표 페이스 달성 중{R}")
    elif saved > 0:
        print(f"    {YEL}△ 목표 페이스까지 월 {won(required_monthly - saved)} 부족{R}")
    else:
        print(f"    {RED}✗ 이번 달 적자 — 흑자 전환 필요{R}")

    # 예산 경보
    alerts = _budget_alerts()
    if alerts:
        print(f"\n  {B}예산 경보{R}")
        for a in alerts:
            print(f"    {a}")

    # Top 지출
    cats = category_spend(first, nxt)
    if cats:
        print(f"\n  {B}이번 달 Top 지출{R}")
        for r in cats[:5]:
            print(f"    {r['category']:<10} {RED}{r['s']:>10,}원{R} {DIM}({r['n']}건){R}")

    print(f"\n  {DIM}fin add 15000 식비 점심 · fin report · fin forecast · fin help{R}\n")


def _budget_alerts():
    conn = db()
    budgets = conn.execute("SELECT * FROM budgets").fetchall()
    if not budgets:
        conn.close()
        return []
    first, nxt = month_bounds()
    today = date.today()
    days_in_month = (nxt - first).days
    frac = today.day / days_in_month
    proj_reliable = today.day >= 5  # 월초 며칠은 예측 노이즈 → 억제
    out = []
    for bd in budgets:
        spent = conn.execute(
            "SELECT COALESCE(SUM(amount),0) s FROM txns "
            "WHERE type='expense' AND category=? AND dt>=? AND dt<?",
            (bd["category"], first.isoformat(), nxt.isoformat()),
        ).fetchone()["s"]
        lim = bd["monthly_limit"]
        pct = spent / lim if lim else 0
        projected = spent / frac if frac > 0 else spent
        if pct >= 1.0:
            out.append(f"{RED}🔴 {bd['category']} 초과 {pct*100:.0f}% "
                       f"({won(spent)}/{won(lim)}){R}")
        elif proj_reliable and projected > lim:
            out.append(f"{YEL}🟠 {bd['category']} 월말 초과 위험 "
                       f"(현재 {pct*100:.0f}%, 예상 {won(projected)}){R}")
        elif pct >= 0.8:
            out.append(f"{YEL}🟡 {bd['category']} {pct*100:.0f}% 도달{R}")
    conn.close()
    return out


# ══════════════════════════════════════════════════════════════════
#  setup / goal / help
# ══════════════════════════════════════════════════════════════════
def cmd_goal(args):
    """fin goal <시작순자산> <목표순자산> <목표일 YYYY-MM-DD>"""
    if len(args) < 3:
        print(f"현재 목표 설정:")
        print(f"  시작 순자산  {manwon(cfg_int('start_net'))}")
        print(f"  목표 순자산  {manwon(cfg_int('target_net'))}")
        print(f"  목표일       {cfg('target_date')}")
        print(f"{DIM}변경: fin goal -40000000 100000000 2026-12-31{R}")
        return
    set_cfg("start_net", parse_amount(args[0]))
    set_cfg("target_net", parse_amount(args[1]))
    parse_date(args[2])  # 검증
    set_cfg("target_date", args[2])
    ok("목표를 갱신했습니다.")
    cmd_goal([])


def cmd_default(args):
    if not args:
        cur = cfg("default_account")
        print(f"현재 기본 계좌: {B}{cur or '(자동)'}{R}")
        print(f"{DIM}변경: fin default 토스뱅크{R}")
        return
    name = args[0]
    conn = db()
    exists = conn.execute("SELECT 1 FROM accounts WHERE name=?", (name,)).fetchone()
    conn.close()
    if not exists:
        die(f"계좌가 없습니다: {name}  (먼저 'fin asset {name} <잔액>' 로 등록)")
    set_cfg("default_account", name)
    ok(f"기본 계좌 설정: {name}  {DIM}(계좌 미지정 지출/수입이 여기로 반영됨){R}")


def cmd_help(args):
    print(f"""
{B}{CYN}사이버 가계부 — 명령어{R}

{B}기록{R}
  {GRN}fin add{R} <금액> <카테고리> [메모]      지출 기록   예) fin add 1.5만 식비 점심
  {GRN}fin in{R}  <금액> <카테고리> [메모]      수입 기록   예) fin in 300만 급여
  {GRN}fin undo{R}                            직전 기록 취소
  {DIM}옵션: -a <계좌>  계좌잔액 반영 · -d YYYY-MM-DD  날짜 지정{R}

{B}순자산 (계좌){R}
  {GRN}fin asset{R} <이름> <잔액>              자산 등록/수정  예) fin asset 토스뱅크 500만
  {GRN}fin debt{R}  <이름> <잔액>              부채 등록/수정  예) fin debt 신용대출 4000만
  {GRN}fin accounts{R}                        계좌 현황
  {GRN}fin rm-account{R} <이름>               계좌 삭제

{B}예산{R}
  {GRN}fin budget{R} <카테고리> <월한도>       예산 설정   예) fin budget 식비 50만
  {GRN}fin budget{R}                          예산 현황 & 경보
  {GRN}fin budget rm{R} <카테고리>            예산 삭제

{B}분석{R}
  {GRN}fin{R} 또는 {GRN}fin dash{R}                    대시보드 (한눈에)
  {GRN}fin net{R}                             순자산 & 목표 진행률
  {GRN}fin report{R}                          지출 분석 (새는 구멍)
  {GRN}fin forecast{R}                        현금흐름 예측 (목표 달성 페이스)
  {GRN}fin list{R} [n]                        최근 거래

{B}설정{R}
  {GRN}fin goal{R} <시작> <목표> <목표일>      목표 재설정
  {GRN}fin default{R} <계좌>                   기본 계좌 지정 (미지정 지출이 반영될 곳)
  {GRN}fin help{R}                            이 도움말
""")


# ══════════════════════════════════════════════════════════════════
#  main
# ══════════════════════════════════════════════════════════════════
def main():
    init_db()
    argv = sys.argv[1:]
    if not argv:
        return cmd_dash([])
    cmd, rest = argv[0], argv[1:]
    table = {
        "add": lambda a: cmd_add(a, "expense"),
        "지출": lambda a: cmd_add(a, "expense"),
        "in": lambda a: cmd_add(a, "income"),
        "수입": lambda a: cmd_add(a, "income"),
        "undo": cmd_undo,
        "asset": lambda a: cmd_account(a, "asset"),
        "자산": lambda a: cmd_account(a, "asset"),
        "debt": lambda a: cmd_account(a, "liability"),
        "부채": lambda a: cmd_account(a, "liability"),
        "accounts": cmd_accounts,
        "rm-account": cmd_rm_account,
        "budget": cmd_budget,
        "예산": cmd_budget,
        "report": cmd_report,
        "분석": cmd_report,
        "forecast": cmd_forecast,
        "예측": cmd_forecast,
        "list": cmd_list,
        "net": cmd_net,
        "순자산": cmd_net,
        "dash": cmd_dash,
        "goal": cmd_goal,
        "default": cmd_default,
        "help": cmd_help,
        "-h": cmd_help,
        "--help": cmd_help,
    }
    fn = table.get(cmd)
    if not fn:
        die(f"알 수 없는 명령: {cmd}   (fin help 로 도움말 확인)")
    fn(rest)


if __name__ == "__main__":
    main()
