"""Which inputs drive the NFL player forecasts: exact tree SHAP values, computed by LightGBM itself.
python -m kalshiquant.explain     writes reports/explain.json; describes the model, chooses nothing

Models are fitted on games before 2025 and explained on 2025 to 2026 week 9. A SHAP value is how far one input moved one forecast
from the average forecast; for each game they add up to the forecast. They show what the model uses, not what causes the result."""
import json
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from . import nfl_v2 as V
from .config import ROOT
from .features import STATS, build
from .metrics import NAMES

REPORT = ROOT / "reports" / "explain.json"


def shares(contrib, cols):
    """{input: share of all movement away from the average forecast}, largest first."""
    size = np.abs(contrib[:, :-1]).mean(0)
    return {cols[i]: float(size[i] / size.sum()) for i in np.argsort(-size)}


def one(args):
    d, s = args
    e = V.eligible(d, s)
    old, new = e[e.season < 2025], e[(e.season >= 2025) & V.before_cut(e) & ~e.future]
    m = V.fit(old, s, new.kick_ts.min())
    c = m.predict(new[V.COLS[s]], pred_contrib=True)
    raw = m.predict(new[V.COLS[s]], raw_score=True)
    assert np.allclose(c.sum(1), raw, atol=1e-6), "SHAP values must add up to the forecast"
    return s, dict(name=NAMES[s], fitted_on=len(old), explained=len(new), log_scale=bool(m.objective_ in ("poisson", "tweedie", "gamma")), shares=shares(c, V.COLS[s]))


def main():
    d = V.players(build(), V.teams(V.load_games()))
    with ProcessPoolExecutor(4) as ex:
        out = dict(ex.map(one, [(d, s) for s in STATS]))
    REPORT.write_text(json.dumps(out, indent=1) + "\n")
    for s, r in out.items():
        print(f"{r['name']} ({r['explained']:,} games, log scale {r['log_scale']}):", ", ".join(f"{k} {v:.0%}" for k, v in list(r["shares"].items())[:10]))


if __name__ == "__main__":
    main()
