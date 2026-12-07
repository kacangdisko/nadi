"""Model registry: ``make_model(name, settings)`` returns a fresh forecaster."""

from __future__ import annotations

from .base import Forecaster, interpolate_quantiles, qcol, quantile_columns
from .baselines import NaiveForecaster, SeasonalNaiveForecaster

MODEL_NAMES = ["naive", "snaive", "autoets", "autoarima", "lightgbm",
               "chronos2", "chronos_bolt", "timesfm", "timesfm25", "moirai2"]


def make_model(name: str, settings=None) -> Forecaster:
    fc = (settings["forecast"] if settings is not None else {}) or {}
    min_history = int(fc.get("min_history", 250))
    stat = fc.get("statistical", {})
    found = fc.get("foundation", {})
    fkw = {"context_length": int(found.get("context_length", 1024)),
           "batch_size": int(found.get("batch_size", 64)), "min_history": min_history}
    if name == "naive":
        return NaiveForecaster(min_history=min_history)
    if name == "snaive":
        return SeasonalNaiveForecaster(season_length=int(stat.get("season_length", 5)), min_history=min_history)
    if name in ("autoets", "autoarima"):
        from .statistical import StatsForecastModel

        return StatsForecastModel(name, season_length=int(stat.get("season_length", 5)),
                                  train_window=int(stat.get("train_window", 750)), min_history=min_history)
    if name == "lightgbm":
        from .lgbm import LightGBMForecaster

        lg = fc.get("lightgbm", {})
        return LightGBMForecaster(horizons=lg.get("horizons", [1, 5, 10, 15, 20]),
                                  quantiles=fc.get("quantiles", [0.1, 0.5, 0.9]),
                                  num_boost_round=int(lg.get("num_boost_round", 400)),
                                  params=lg.get("params"), train_window=int(lg.get("train_window", 1500)),
                                  min_history=min_history)
    if name == "chronos2":
        from .foundation import ChronosForecaster

        return ChronosForecaster("amazon/chronos-2", **fkw)
    if name == "chronos_bolt":
        from .foundation import ChronosForecaster

        return ChronosForecaster("amazon/chronos-bolt-base", name="chronos_bolt", **fkw)
    if name == "timesfm":
        from .foundation import TimesFMForecaster

        return TimesFMForecaster("google/timesfm-3.0-pytorch", **fkw)
    if name == "timesfm25":
        from .foundation import TimesFMForecaster

        return TimesFMForecaster("google/timesfm-2.5-200m-pytorch", name="timesfm25", **fkw)
    if name == "moirai2":
        from .foundation import MoiraiForecaster

        return MoiraiForecaster("Salesforce/moirai-2.0-R-small", **fkw)
    raise ValueError(f"Unknown model '{name}'. Choose from {MODEL_NAMES}")


__all__ = ["MODEL_NAMES", "Forecaster", "interpolate_quantiles", "make_model", "qcol", "quantile_columns"]
