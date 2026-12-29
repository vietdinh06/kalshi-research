"""Kalshi fees: 7% (taker) or 1.75% (maker, only on maker-fee series) of price * (1 - price), total rounded up to a cent."""
import math


def fee(price, qty, mult=1.0, maker=False, maker_fees=False):
    if maker and not maker_fees:
        return 0.0
    raw = (0.0175 if maker else 0.07) * mult * qty * price * (1 - price)
    return math.ceil(round(raw * 100, 6)) / 100


def ev(prob, price, qty=100, mult=1.0):
    """Expected profit per contract for a taker buying at price."""
    return prob - price - fee(price, qty, mult) / qty
