"""Live check of the published estimates against sales that closed after they were published.

Each monthly build saves the estimate and ranges it published for that month (`tracking/estimates_YYYY-MM.csv.gz`,
parcel ID + numbers only). Later builds join those snapshots to qualified sales that closed in the following
month, which the model could not have seen, and report how often the 90% and 50% ranges actually contained the
sale price. The backtest answers the same question for past years; this one keeps answering it for the estimates
people actually saw. Following-month sales are used because county sale dates are often month-precision (on the
1st), so same-month sales cannot be proven to have closed after the snapshot was built.
"""
from pathlib import Path

import re

import numpy as np
import pandas as pd

from model import _pid

TRACKING = Path(__file__).resolve().parent.parent / "tracking"
MIN_SALES = 30  # months with fewer matched sales aren't reported


def snapshot(res: pd.DataFrame, ok, month: pd.Timestamp, built: pd.Timestamp, seg: str = "minneapolis_house"):
    TRACKING.mkdir(exist_ok=True)
    s = res.loc[np.asarray(ok), ["PID", "est_now", "low_now", "high_now", "low50_now", "high50_now"]].round(0)
    s = s.assign(PID=_pid(s.PID).astype("Int64"), built=built.strftime("%Y-%m-%d")).dropna(subset=["PID"])
    name = (f"estimates_{month:%Y-%m}.csv.gz" if seg == "minneapolis_house"
            else f"estimates_{seg}_{month:%Y-%m}.csv.gz")
    s.to_csv(TRACKING / name, index=False)


def report(sales: pd.DataFrame, seg: str = "minneapolis_house") -> list[dict]:
    if seg == "minneapolis_house":
        # Keep reading the original monthly files (written before segments existed) for history.
        paths = [p for p in sorted(TRACKING.glob("estimates_*.csv.gz"))
                 if re.fullmatch(r"estimates_\d{4}-\d{2}\.csv\.gz", p.name)]
        prefix = "estimates_"
    else:
        paths = sorted(TRACKING.glob(f"estimates_{seg}_*.csv.gz"))
        prefix = f"estimates_{seg}_"
    out = []
    for path in paths:
        month = pd.Period(path.name.removeprefix(prefix).removesuffix(".csv.gz"), "M")
        snap = pd.read_csv(path, dtype={"PID": "Int64"})
        later = sales[sales.SALE_DATE.dt.to_period("M") == month + 1]
        j = later.assign(PID=_pid(later.PID).astype("Int64"))[["PID", "SALE_PRICE"]].merge(snap, on="PID")
        if len(j) < MIN_SALES:
            continue
        p = j.SALE_PRICE
        out.append({
            "month": str(month), "sales": int(len(j)),
            "range90_coverage": round(float(((p >= j.low_now) & (p <= j.high_now)).mean()), 3),
            "range50_coverage": round(float(((p >= j.low50_now) & (p <= j.high50_now)).mean()), 3),
            "median_abs_pct_error": round(float((j.est_now / p - 1).abs().median()), 4),
            "median_ratio": round(float((j.est_now / p).median()), 4),
        })
    return out
