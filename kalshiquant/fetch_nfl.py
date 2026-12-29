"""Download every nflverse file the models need (public data, CC-BY-4.0)."""
from concurrent.futures import ThreadPoolExecutor
import httpx
from .config import RAW
from .features import SEASONS

REL = "https://github.com/nflverse/nflverse-data/releases/download"


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    src = {"games.csv": "https://github.com/nflverse/nfldata/raw/master/data/games.csv", "players.parquet": f"{REL}/players/players.parquet"}
    for y in SEASONS:
        src |= {f"player_week_{y}.parquet": f"{REL}/stats_player/stats_player_week_{y}.parquet",
                f"injuries_{y}.parquet": f"{REL}/injuries/injuries_{y}.parquet", f"snaps_{y}.parquet": f"{REL}/snap_counts/snap_counts_{y}.parquet"}
    with httpx.Client(timeout=90, follow_redirects=True) as c, ThreadPoolExecutor(6) as ex:
        def get(kv):
            r = c.get(kv[1])
            r.raise_for_status()
            (RAW / kv[0]).write_bytes(r.content)
        list(ex.map(get, src.items()))
    print(len(src), "files")


if __name__ == "__main__":
    main()
