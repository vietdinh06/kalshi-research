"""Simulated account in SQLite. Fills only at the displayed ask, only for displayed size. No real orders."""
import json, sqlite3, time
from .config import DATA, STATE
from .fees import fee
from .risk import Limits, size

DDL = """
create table if not exists fills(id text primary key, ts real, ticker text, title text, game text, side text,
  qty real, price real, fee real, prob real, reason text);
create table if not exists settlements(ticker text primary key, ts real, value real);
create table if not exists equity(ts real primary key, equity real);
create trigger if not exists fills_fixed before update on fills begin select raise(abort,'fills are immutable'); end;
create trigger if not exists fills_kept before delete on fills begin select raise(abort,'fills are immutable'); end;
"""


class Paper:
    def __init__(self, path=DATA / "paper.db", L=Limits()):
        self.db, self.L = sqlite3.connect(path), L
        self.db.executescript(DDL)

    def positions(self):
        q = """select f.ticker,f.title,f.game,f.side,sum(f.qty),sum(f.qty*f.price)/sum(f.qty),sum(f.fee),min(f.ts),s.value
               from fills f left join settlements s using(ticker) group by f.ticker,f.side"""
        k = ("ticker", "title", "game", "side", "qty", "price", "fee", "ts", "value")
        return [dict(zip(k, r)) for r in self.db.execute(q)]

    def account(self, marks):
        cash, eq, realized, out, open_risk = self.L.bankroll, 0.0, 0.0, [], 0.0
        for p in self.positions():
            cost = p["qty"] * p["price"] + p["fee"]
            cash -= cost
            if p["value"] is not None:
                v = p["value"] if p["side"] == "yes" else 1 - p["value"]
                cash += p["qty"] * v
                realized += p["qty"] * v - cost
            else:
                v = marks.get((p["ticker"], p["side"]), p["price"])  # marked at the price we could sell at
                eq += p["qty"] * v
                open_risk += cost
            out.append(p | dict(mark=v, pnl=p["qty"] * v - cost, status="Open" if p["value"] is None else "Settled"))
        peak = max([self.L.bankroll] + [r[0] for r in self.db.execute("select equity from equity")])
        day = time.time() - 86400
        today = self.db.execute("select coalesce(sum(qty*price+fee),0) from fills where ts>?", (day,)).fetchone()[0]
        return dict(cash=cash, equity=cash + eq, realized=realized, positions=out, open_risk=open_risk, peak=peak, risk_today=today)

    def buy(self, ticker, title, game, side, prob, price, displayed, quote_ts, marks):
        """One entry per contract, ever: a repeat call with the same ticker is ignored."""
        if self.db.execute("select 1 from fills where ticker=?", (ticker,)).fetchone():
            return 0, "already held"
        a = self.account(marks)
        g = sum(p["qty"] * p["price"] + p["fee"] for p in a["positions"] if p["game"] == game and p["status"] == "Open")
        usd, why = size(prob, price, time.time() - quote_ts, displayed, a["risk_today"], g, a["open_risk"], a["equity"], a["peak"], self.L)
        qty = int(usd / (price + .07 * price * (1 - price) + .01))
        if qty < 1:
            return 0, why
        with self.db:
            self.db.execute("insert into fills values(?,?,?,?,?,?,?,?,?,?,?)",
                            (f"{ticker}:{side}", time.time(), ticker, title, game, side, qty, price, fee(price, qty), prob, why))
        return qty, why

    def settle(self, ticker, value):
        with self.db:
            self.db.execute("insert or ignore into settlements values(?,?,?)", (ticker, time.time(), value))

    def publish(self, marks):
        a = self.account(marks)
        with self.db:
            self.db.execute("insert or replace into equity values(?,?)", (time.time(), a["equity"]))
        a["risk_limit"] = self.L.daily_risk
        a["halt"] = "equity is more than 10% below its peak" if a["equity"] < a["peak"] * (1 - self.L.max_drawdown) else None
        (STATE / "paper.json").write_text(json.dumps(a))
        return a
