from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RAW = DATA / "raw" / "nflverse"
KALSHI = DATA / "kalshi"
STATE = DATA / "state"
API = "https://api.elections.kalshi.com/trade-api/v2"  # public market data, no key
