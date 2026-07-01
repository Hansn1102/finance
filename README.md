# 사이버 가계부 (`fin`)

**A zero-dependency personal-finance CLI that tracks your path to a net-worth goal.**

`Python 3 (stdlib only)` · `SQLite` · global `fin` command

---

## The problem

Money leaks in ways a monthly bank summary never shows. I wanted a tool that (a) tracks net worth against a concrete goal, (b) surfaces where spending is quietly bleeding, and (c) predicts month-end cash flow — fast enough to log in two seconds from the terminal.

## The approach

A single-file Python CLI (`fin.py`) with **no external dependencies** and a local SQLite store.

- **Four metrics, all implemented:** net worth & goal progress / spending leaks (vs. last month) / monthly budget & limit alerts / cash-flow forecast.
- **Korean-style amount parsing** — enter `1.5만`, `300만`, or `1억` directly instead of counting zeros.
- **Net worth stays in sync automatically:** it's derived from accounts (assets − liabilities). Any expense/income without an explicit account posts to a default account, so daily logging updates net worth for free. With no accounts at all, it falls back to `start + Σ(income − expense)`.
- **Noise control:** budget-overrun forecasts only fire after the 5th of the month, so the first few days don't cry wolf.

## Commands

`fin` (dashboard) · `add` / `in` (expense / income) · `asset` / `debt` (accounts) · `budget` · `report` (spending analysis) · `forecast` · `net` · `goal` / `default` (settings). Full list: `fin help`.

## What I learned

Designing the whole stack by hand — CLI parsing, a SQLite schema, amount tokenizing, and the net-worth business logic — with nothing but the standard library. The interesting decisions weren't the code, they were the **product judgments** (auto-syncing net worth to daily logs; suppressing early-month forecast noise) that make a tool people actually keep using.

---

## Install

```bash
# fin.py is pure Python 3, no pip install needed
ln -s ~/finance/fin /usr/local/bin/fin   # wrapper calls fin.py
fin help
```

- Code: `fin.py` (no dependencies) · DB: `finance.db` (SQLite, **gitignored — holds personal data**)

## Roadmap

Weekly auto-reports · per-project income tracking · debt payoff strategy (avalanche vs. snowball).
