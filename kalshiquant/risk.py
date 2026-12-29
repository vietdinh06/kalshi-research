"""Deterministic limits. Nothing in the model or an LLM can raise them; edit this file to change them."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    bankroll: float = 5000.0
    daily_risk: float = 100.0        # most that can be newly put at risk per day
    per_market: float = 25.0
    per_game: float = 50.0           # contracts in one game are correlated
    total_open: float = 500.0
    max_drawdown: float = 0.10       # halt when equity falls this far below its peak
    quote_age_s: float = 120.0
    book_share: float = 0.25         # take at most this share of the displayed size
    kelly: float = 0.25


def size(prob, price, quote_age, displayed, risk_today, game_risk, open_risk, equity, peak, L=Limits()):
    """Dollars to risk and the reason. Zero means no trade. Never grows after losses."""
    if not (0 < price < 1 and 0 < prob < 1):
        return 0.0, "abnormal price or forecast"
    if quote_age > L.quote_age_s:
        return 0.0, "stale quote"
    if equity < peak * (1 - L.max_drawdown):
        return 0.0, "drawdown halt"
    f = L.kelly * (prob - price) / (1 - price)
    if f <= 0:
        return 0.0, "no edge"
    room = {"per-market cap": L.per_market, "daily risk cap": L.daily_risk - risk_today, "game cap": L.per_game - game_risk,
            "open risk cap": L.total_open - open_risk, "displayed size": L.book_share * displayed * price,
            "quarter Kelly": f * min(equity, L.bankroll)}
    why = min(room, key=room.get)
    return max(0.0, round(room[why], 2)), why
