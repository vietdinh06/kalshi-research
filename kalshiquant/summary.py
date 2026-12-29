"""Markdown summary for the scheduled GitHub Action: backtest status and the next NFL games on Kalshi."""
import json, re, time
from .config import ROOT
from .ingest import kickoffs
from .kalshi import Kalshi


def main():
    f = ROOT / "reports" / "results.json"
    print(f"# Kalshi research summary, {time.strftime('%Y-%m-%d %H:%M', time.gmtime())} UTC\n")
    if f.exists():
        r = json.loads(f.read_text())
        print(f"**{r['verdict']}.** {r['text']}\n")
        if r.get("pooled"):
            p = r["pooled"]
            print(f"Held-out test: {p['n']:,} simulated trades, return {p['roi']:+.1%} (95% range {p['lo']:+.1%} to {p['hi']:+.1%}).\n")
    else:
        print("No backtest has been published yet.\n")
    k, now, rows = kickoffs(), time.time(), []
    for m in Kalshi(3).pages("/markets", "markets", limit=1000, series_ticker="KXNFLGAME", status="open"):
        gid, kt = k.get(m["event_ticker"].split("-")[1], (None, None))
        if gid and now < kt < now + 8 * 86400:
            rows.append((kt, gid[8:].replace("_", " at "), re.sub(r"[^\w .,'&-]", "", m["yes_sub_title"])[:80], float(m["yes_bid_dollars"]), float(m["yes_ask_dollars"]), float(m["volume_fp"])))
    print("## NFL games in the next 8 days\n\n| Game | Team | Bid | Ask | Contracts traded |\n|---|---|--:|--:|--:|")
    for _, g, t, b, a, v in sorted(rows):
        print(f"| {g} | {t} | {b:.2f} | {a:.2f} | {v:,.0f} |")
    print("\nResearch only. Prices are not recommendations.")


if __name__ == "__main__":
    main()
