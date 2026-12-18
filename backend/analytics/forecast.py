"""Demand forecasting: statistical baselines first, scikit-learn only when enough history exists.
Never fabricates a forecast – returns status=insufficient_data instead."""
import datetime as dt
import math

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.analytics.frames import sales_frame
from backend.models import Medicine
from backend.services.inventory import stock_summary
from backend.services.settings import get_setting
from backend.utils.common import today as _today

HOLDOUT = 14


def _ma(train, h):
    return np.repeat(train[-14:].mean(), h)


def _ses(train, h):
    best = None
    for a in (0.1, 0.2, 0.3, 0.5):
        lvl, err = train[0], 0.0
        for y in train[1:]:
            err += abs(y - lvl)
            lvl = a * y + (1 - a) * lvl
        if best is None or err < best[0]:
            best = (err, lvl)
    return np.repeat(best[1], h)


def _dow(train, h, start):
    if len(train) < 56:
        return None
    idx = pd.date_range(end=start - dt.timedelta(days=1), periods=len(train))
    s = pd.Series(train, index=idx).iloc[-56:]
    overall = s.mean()
    if overall <= 0:
        return None
    f = (s.groupby(s.index.dayofweek).mean() / overall).reindex(range(7)).fillna(1.0)
    base = s.iloc[-28:].mean()
    return np.array([base * f[(start + dt.timedelta(days=i)).weekday()] for i in range(h)])


def _features(dates: pd.DatetimeIndex, t0: pd.Timestamp):
    t = ((dates - t0).days.values / 365.0)[:, None]
    dow = np.eye(7)[dates.dayofweek]
    doy = 2 * np.pi * dates.dayofyear.values / 365.25
    return np.hstack([t, dow, np.sin(doy)[:, None], np.cos(doy)[:, None]])


def _ridge(train, h, start):
    if len(train) < 90:
        return None
    from sklearn.linear_model import Ridge
    idx = pd.date_range(end=start - dt.timedelta(days=1), periods=len(train))
    fut = pd.date_range(start, periods=h)
    m = Ridge(alpha=2.0).fit(_features(idx, idx[0]), train)
    return m.predict(_features(fut, idx[0]))


def _candidates(train, h, start):
    c = {"moving_average_14d": _ma(train, h), "exponential_smoothing": _ses(train, h)}
    d = _dow(train, h, start)
    if d is not None:
        c["weekday_profile"] = d
    r = _ridge(train, h, start)
    if r is not None:
        c["ridge_calendar (scikit-learn)"] = r
    return {k: np.clip(v, 0, None) for k, v in c.items()}


def forecast_medicine(db: Session, medicine_id: int, horizon: int | None = None, today: dt.date | None = None, current_stock=None, lead_time=7):
    today = today or _today()
    cfg = get_setting(db, "forecast")
    horizon = horizon or cfg["horizon_days"]
    med = db.get(Medicine, medicine_id)
    df = sales_frame(db, None, today, medicine_id=medicine_id)
    base = {"medicine_id": medicine_id, "medicine": med.name if med else None}
    if df.empty:
        return {**base, "status": "insufficient_data", "message": "No sales recorded for this medicine yet.", "history": []}
    sysdf = sales_frame(db, None, today)
    first = min(df["day"].min(), sysdf["day"].min()).date()  # zero-fill from the pharmacy's first day of sales
    series = df.groupby("day")["net_qty"].sum().reindex(pd.date_range(first, today), fill_value=0).astype(float)
    n, sale_days = len(series), int((series > 0).sum())
    hist = [{"date": d.date().isoformat(), "qty": float(v)} for d, v in series.iloc[-90:].items()]
    if n < cfg["min_days"] or sale_days < cfg["min_sale_days"]:
        return {**base, "status": "insufficient_data", "history": hist, "history_days": n, "sale_days": sale_days,
                "message": f"Need at least {cfg['min_days']} days of history with {cfg['min_sale_days']}+ days containing sales "
                           f"(have {n} days / {sale_days} sale days). No forecast is shown rather than guessing."}
    y = series.values
    train, test = y[:-HOLDOUT], y[-HOLDOUT:]
    start_test = today - dt.timedelta(days=HOLDOUT - 1)
    scores = {}
    for name, pred in _candidates(train, HOLDOUT, start_test).items():
        mae = float(np.mean(np.abs(test - pred)))
        wape = float(np.sum(np.abs(test - pred)) / test.sum()) if test.sum() > 0 else None
        scores[name] = {"mae": round(mae, 3), "wape": round(wape, 3) if wape is not None else None, "resid": test - pred}
    ranked = sorted(scores.items(), key=lambda kv: kv[1]["mae"])
    best_name, best = ranked[0]
    fut_start = today + dt.timedelta(days=1)
    fc = _candidates(y, horizon, fut_start)[best_name]
    sigma = float(np.std(best["resid"], ddof=1)) if len(best["resid"]) > 2 else 0.0
    fdates = pd.date_range(fut_start, periods=horizon)
    forecast = [{"date": d.date().isoformat(), "qty": round(float(v), 2), "low": round(max(0.0, float(v) - 1.28 * sigma), 2),
                 "high": round(float(v) + 1.28 * sigma, 2)} for d, v in zip(fdates, fc)]
    wape = best["wape"]
    conf = "high" if wape is not None and wape < 0.3 else "medium" if wape is not None and wape < 0.6 else "low"
    total = float(fc.sum())
    stock = current_stock if current_stock is not None else stock_summary(db, None, today).get(medicine_id, {}).get("sellable", 0)
    cum = np.cumsum(fc)
    stockout = next((fdates[i].date().isoformat() for i, v in enumerate(cum) if v >= stock), None)
    cover = cfg["horizon_days"]
    recommended = math.ceil(float(fc[: lead_time + cover].sum()) + 1.65 * sigma * math.sqrt(max(lead_time, 1)))
    seasonality = {"weekday_index": None, "monthly_index": None, "note": ""}
    if n >= 56:
        s = pd.Series(y, index=pd.date_range(first, today))
        dow = (s.groupby(s.index.dayofweek).mean() / s.mean()).reindex(range(7)).fillna(1.0).round(2)
        seasonality["weekday_index"] = dow.tolist()
    if n >= 365:
        s = pd.Series(y, index=pd.date_range(first, today))
        seasonality["monthly_index"] = (s.groupby(s.index.month).mean() / s.mean()).round(2).to_dict()
    else:
        seasonality["note"] = "Monthly seasonality needs at least 12 months of history."
    return {**base, "status": "ok", "history": hist, "forecast": forecast, "history_days": n, "sale_days": sale_days,
            "method": best_name, "metrics": {"holdout_days": HOLDOUT, "mae": best["mae"], "wape": wape, "confidence": conf,
                                              "compared": {k: {"mae": v["mae"], "wape": v["wape"]} for k, v in scores.items()}},
            "expected_demand_total": round(total, 1), "current_sellable_stock": stock,
            "projected_shortage_units": max(0, math.ceil(total - stock)), "projected_stockout_date": stockout,
            "recommended_stock_level": recommended, "seasonality": seasonality}


def forecast_overview(db: Session, horizon=30, today=None):
    today = today or _today()
    stock = stock_summary(db, None, today)
    rows = []
    for med in db.scalars(select(Medicine).where(Medicine.is_archived == False)):  # noqa: E712
        f = forecast_medicine(db, med.id, horizon, today, stock.get(med.id, {}).get("sellable", 0))
        rows.append({"medicine_id": med.id, "medicine": med.name, "status": f["status"], "method": f.get("method"),
                     "expected_demand": f.get("expected_demand_total"), "current_stock": f.get("current_sellable_stock", stock.get(med.id, {}).get("sellable", 0)),
                     "shortage_units": f.get("projected_shortage_units"), "stockout_date": f.get("projected_stockout_date"),
                     "confidence": (f.get("metrics") or {}).get("confidence"), "message": f.get("message")})
    rows.sort(key=lambda r: (r["status"] != "ok", -(r["shortage_units"] or 0)))
    return rows
