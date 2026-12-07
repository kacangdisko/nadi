"""Global LightGBM quantile model, direct multi-horizon.

One model per (horizon knot, quantile) is trained on *all* series together, so cabai in
Aceh learns from cabai in Jawa Timur. The target is the log change
``log y[t+h] - log y[t]``. Every feature at time t uses data up to t only:

* momentum: log returns over 1–250 business days
* volatility: rolling std of daily returns (5/20/60 days)
* level: distance from the 20/60/250-day moving averages; position in the 60-day range
* wholesale gap: retail vs Pedagang Besar price (a leading indicator) and wholesale momentum
* national gap: region vs national price for the same item, and national momentum
* calendar at t and at the target date: days to Idul Fitri, Ramadan, Idul Adha, Natal,
  season of the year
* categories: item, region, island group

Predictions are made at the knots (e.g. h = 1, 5, 10, 15, 20). The log change is
interpolated linearly in between, starting from 0 at h = 0.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from ..features.calendar import calendar_features
from ..reference import ITEMS, NATIONAL_REGION_ID, REGIONS
from .base import Forecaster

RET_LAGS = [1, 2, 3, 5, 10, 20, 40, 60, 120, 250]
CAT_FEATURES = ["item_code", "region_code", "island_code"]
_ITEM_CATS = sorted(ITEMS)
_REGION_CATS = sorted(REGIONS)
_ISLAND_CATS = sorted({v[1] for v in REGIONS.values()})


def build_features(panel: pd.DataFrame, wholesale: pd.DataFrame | None = None) -> pd.DataFrame:
    """Features for every (series, ds) row of ``panel``; only past data is used."""
    df = panel.sort_values(["unique_id", "ds"]).reset_index(drop=True).copy()
    df["ly"] = np.log(df["y"])
    g = df.groupby("unique_id", sort=False)["ly"]
    for k in RET_LAGS:
        df[f"ret_{k}"] = df["ly"] - g.shift(k)
    r1 = df["ret_1"]
    gr1 = r1.groupby(df["unique_id"], sort=False)
    for w in (5, 20, 60):
        df[f"vol_{w}"] = gr1.transform(lambda s, w=w: s.rolling(w, min_periods=max(3, w // 2)).std())
    gy = df.groupby("unique_id", sort=False)["y"]
    for w in (20, 60, 250):
        ma = gy.transform(lambda s, w=w: s.rolling(w, min_periods=w // 2).mean())
        df[f"dev_ma{w}"] = df["ly"] - np.log(ma)
    mx = gy.transform(lambda s: s.rolling(60, min_periods=30).max())
    mn = gy.transform(lambda s: s.rolling(60, min_periods=30).min())
    df["range_60"] = np.log(mx) - np.log(mn)
    df["pos_60"] = (df["ly"] - np.log(mn)) / df["range_60"].replace(0, np.nan)

    # National price for the same item (region 0), if it is part of the panel.
    nat = df.loc[df["region_id"] == NATIONAL_REGION_ID, ["item_id", "ds", "ly", "ret_20"]]
    nat = nat.rename(columns={"ly": "nat_ly", "ret_20": "nat_ret_20"})
    df = df.merge(nat, on=["item_id", "ds"], how="left")
    df["nat_gap"] = df["ly"] - df["nat_ly"]

    # Wholesale (Pedagang Besar) price for the same region and item.
    if wholesale is not None and len(wholesale):
        w = wholesale[["region_id", "item_id", "ds", "y"]].copy()
        w = w.sort_values(["region_id", "item_id", "ds"])
        w["ws_ly"] = np.log(w["y"])
        gw = w.groupby(["region_id", "item_id"], sort=False)["ws_ly"]
        w["ws_ret_5"] = w["ws_ly"] - gw.shift(5)
        w["ws_ret_20"] = w["ws_ly"] - gw.shift(20)
        df = df.merge(w[["region_id", "item_id", "ds", "ws_ly", "ws_ret_5", "ws_ret_20"]],
                      on=["region_id", "item_id", "ds"], how="left")
        df["ws_gap"] = df["ly"] - df["ws_ly"]
    else:
        for c in ("ws_ly", "ws_ret_5", "ws_ret_20", "ws_gap"):
            df[c] = np.nan

    cal = calendar_features(df["ds"], prefix="t_")
    df = pd.concat([df.reset_index(drop=True), cal], axis=1)
    df["item_code"] = pd.Categorical(df["item_id"].astype(str), categories=_ITEM_CATS)
    df["region_code"] = pd.Categorical(df["region_id"].astype(int), categories=_REGION_CATS)
    df["island_code"] = pd.Categorical(df["region_id"].map(lambda r: REGIONS[int(r)][1]), categories=_ISLAND_CATS)
    return df.sort_values(["unique_id", "ds"]).reset_index(drop=True)


BASE_FEATURES = (
    [f"ret_{k}" for k in RET_LAGS]
    + ["vol_5", "vol_20", "vol_60", "dev_ma20", "dev_ma60", "dev_ma250", "range_60", "pos_60",
       "nat_gap", "nat_ret_20", "ws_gap", "ws_ret_5", "ws_ret_20"]
    + [f"t_{c}" for c in ("dow", "month", "doy_sin", "doy_cos", "days_to_eid", "days_since_eid",
                          "ramadan", "days_to_adha", "days_to_christmas")]
    + CAT_FEATURES
)
TARGET_CAL = ["doy_sin", "doy_cos", "days_to_eid", "ramadan", "days_to_adha", "days_to_christmas"]


def horizon_frame(feats: pd.DataFrame, h: int, with_target: bool) -> pd.DataFrame:
    """Add target-date calendar features (and the target itself) for horizon ``h``."""
    target_ds = feats["ds"] + pd.offsets.BDay(h)
    cal = calendar_features(target_ds, prefix="T_")[[f"T_{c}" for c in TARGET_CAL]]
    out = pd.concat([feats.reset_index(drop=True), cal.reset_index(drop=True)], axis=1)
    out["target_ds"] = target_ds.to_numpy()
    if with_target:
        fut = out.groupby("unique_id", sort=False)["ly"].shift(-h)
        out["target"] = fut - out["ly"]
    return out


def feature_names() -> list[str]:
    return BASE_FEATURES + [f"T_{c}" for c in TARGET_CAL]



def _import_lightgbm():
    """Import LightGBM, with a clear hint when its OpenMP runtime is missing (common on macOS)."""
    try:
        import lightgbm
    except OSError as err:  # e.g. "Library not loaded: @rpath/libomp.dylib"
        raise ImportError(
            "LightGBM is installed but cannot load its OpenMP runtime. On macOS run `brew install libomp` "
            "(or point DYLD_FALLBACK_LIBRARY_PATH at a folder containing libomp.dylib); on Debian/Ubuntu "
            "install `libgomp1`."
        ) from err
    return lightgbm

class LightGBMForecaster(Forecaster):
    name = "lightgbm"

    def __init__(self, horizons: Sequence[int] = (1, 5, 10, 15, 20), quantiles: Sequence[float] = (0.1, 0.5, 0.9),
                 num_boost_round: int = 400, params: dict | None = None, train_window: int = 1500,
                 min_history: int = 250):
        super().__init__(min_history)
        self.horizons = sorted(set(int(h) for h in horizons))
        self.quantiles = list(quantiles)
        self.num_boost_round = num_boost_round
        self.params = {"learning_rate": 0.03, "num_leaves": 31, "min_data_in_leaf": 50,
                       "feature_fraction": 0.8, "bagging_fraction": 0.8, "bagging_freq": 1,
                       "lambda_l2": 1.0, "verbosity": -1, "seed": 42, **(params or {})}
        self.train_window = train_window
        self.models_: dict[tuple[int, float], object] = {}
        self.feats_: pd.DataFrame | None = None

    def _fit(self, train: pd.DataFrame, wholesale: pd.DataFrame | None) -> None:
        lgb = _import_lightgbm()

        feats = build_features(train, wholesale)
        self.feats_ = feats
        end = train["ds"].max()
        start = end - pd.offsets.BDay(self.train_window)
        names = feature_names()
        for h in self.horizons:
            hf = horizon_frame(feats, h, with_target=True)
            # Only targets observed on or before the training end: no peeking past the cutoff.
            m = hf["target"].notna() & (hf["target_ds"] <= end) & (hf["ds"] >= start) & ~hf["imputed"]
            m &= hf["ret_20"].notna()
            data = hf.loc[m]
            for q in self.quantiles:
                params = {**self.params, "objective": "quantile", "alpha": float(q)}
                ds = lgb.Dataset(data[names], label=data["target"], categorical_feature=CAT_FEATURES,
                                 free_raw_data=True)
                self.models_[(h, q)] = lgb.train(params, ds, num_boost_round=self.num_boost_round)

    def predict(self, h: int, quantiles: Sequence[float]) -> pd.DataFrame:
        if list(quantiles) != self.quantiles:
            raise ValueError(f"model was trained for quantiles {self.quantiles}")
        feats = self.feats_
        end = feats["ds"].max()
        now = feats[(feats["ds"] == end) & feats["unique_id"].isin(self.last_["unique_id"])]
        now = now.dropna(subset=["ly"]).reset_index(drop=True)
        names = feature_names()
        knots = [k for k in self.horizons if k <= max(h, self.horizons[0])]
        if knots[-1] < h:
            knots = self.horizons
        knot_vals = np.zeros((len(now), len(knots) + 1, len(quantiles)))  # h=0 column stays 0
        for i, k in enumerate(knots, start=1):
            X = horizon_frame(now, k, with_target=False)[names]
            for j, q in enumerate(quantiles):
                knot_vals[:, i, j] = self.models_[(k, q)].predict(X)
        steps = np.arange(1, h + 1)
        xs = np.array([0, *knots], dtype=float)
        changes = np.empty((len(now), h, len(quantiles)))
        for j in range(len(quantiles)):
            for n in range(len(now)):
                changes[n, :, j] = np.interp(steps, xs, knot_vals[n, :, j])
        values = np.exp(now["ly"].to_numpy())[:, None, None] * np.exp(changes)
        return self._frame(now["unique_id"].to_numpy(), [end] * len(now), values, quantiles)

    def feature_importance(self, h: int | None = None, q: float = 0.5) -> pd.DataFrame:
        h = h or self.horizons[-1]
        booster = self.models_[(h, q)]
        return (pd.DataFrame({"feature": booster.feature_name(),
                              "gain": booster.feature_importance("gain")})
                .sort_values("gain", ascending=False).reset_index(drop=True))
