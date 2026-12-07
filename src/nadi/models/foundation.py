"""Wrappers for pretrained time-series foundation models (zero-shot).

| Model        | Package (pinned in its notebook)        | Checkpoint                         | Licence        |
|--------------|-----------------------------------------|------------------------------------|----------------|
| Chronos-2    | chronos-forecasting 3.0.0               | amazon/chronos-2                   | Apache-2.0     |
| Chronos-Bolt | chronos-forecasting 3.0.0               | amazon/chronos-bolt-base / -small  | Apache-2.0     |
| TimesFM 3.0  | timesfm[torch] 3.0.2                    | google/timesfm-3.0-pytorch         | see model card |
| TimesFM 2.5  | timesfm[torch] 3.0.2                    | google/timesfm-2.5-200m-pytorch    | Apache-2.0     |
| Moirai 2.0   | uni2ts 2.0.0 (installed with --no-deps) | Salesforce/moirai-2.0-R-small      | CC-BY-NC-4.0   |

Each model gets the last ``context_length`` prices of every series (gaps filled by
interpolation) and returns quantiles. The libraries are imported lazily, so the core
package works without PyTorch.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from .base import Forecaster, interpolate_quantiles, series_matrix

DECILES = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]


def default_device() -> str:
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


class _FoundationBase(Forecaster):
    def __init__(self, model_id: str, context_length: int = 1024, batch_size: int = 64,
                 device: str | None = None, min_history: int = 60):
        super().__init__(min_history)
        self.model_id = model_id
        self.context_length = context_length
        self.batch_size = batch_size
        self.device = device or default_device()
        self._model = None

    def _contexts(self):
        uids = self.last_["unique_id"].tolist()
        last_ds = self.last_["last_ds"].tolist()
        return uids, last_ds, series_matrix(self.train_, uids, self.context_length, fill=True)

    def _batches(self, seq):
        for i in range(0, len(seq), self.batch_size):
            yield i, seq[i:i + self.batch_size]


class ChronosForecaster(_FoundationBase):
    """Chronos-2 (default) or Chronos-Bolt through ``BaseChronosPipeline``."""

    def __init__(self, model_id: str = "amazon/chronos-2", name: str | None = None, **kw):
        super().__init__(model_id, **kw)
        self.name = name or ("chronos2" if "chronos-2" in model_id else
                             "chronos_bolt" if "bolt" in model_id else "chronos")

    def _load(self):
        if self._model is None:
            import torch
            from chronos import BaseChronosPipeline

            dtype = torch.bfloat16 if self.device.startswith("cuda") else torch.float32
            self._model = BaseChronosPipeline.from_pretrained(self.model_id, device_map=self.device, dtype=dtype)
        return self._model

    def predict(self, h: int, quantiles: Sequence[float]) -> pd.DataFrame:
        import torch

        pipe = self._load()
        uids, last_ds, ctx = self._contexts()
        out = np.zeros((len(uids), h, len(quantiles)))
        for i, batch in self._batches(ctx):
            tensors = [torch.tensor(c, dtype=torch.float32) for c in batch]
            q, _mean = pipe.predict_quantiles(tensors, prediction_length=h, quantile_levels=list(quantiles))
            if isinstance(q, list):  # Chronos-2: one (n_variates, h, q) tensor per series
                arr = np.stack([t[0].float().cpu().numpy() for t in q])
            else:  # Chronos / Chronos-Bolt: (batch, h, q)
                arr = q.float().cpu().numpy()
            out[i:i + len(batch)] = arr
        return self._frame(uids, last_ds, out, quantiles)


class TimesFMForecaster(_FoundationBase):
    """TimesFM 3.0 (default) or TimesFM 2.5."""

    def __init__(self, model_id: str = "google/timesfm-3.0-pytorch", name: str | None = None, **kw):
        super().__init__(model_id, **kw)
        self.name = name or ("timesfm25" if "2.5" in model_id else "timesfm")

    def _load(self, h: int):
        if self._model is None:
            import timesfm

            if "2.5" in self.model_id:
                m = timesfm.TimesFM_2p5_200M_torch.from_pretrained(self.model_id)
                m.compile(timesfm.ForecastConfig(
                    max_context=self.context_length, max_horizon=max(h, 128), normalize_inputs=True,
                    use_continuous_quantile_head=True, force_flip_invariance=True,
                    infer_is_positive=True, fix_quantile_crossing=True))
            else:
                m = timesfm.TimesFM3Forecaster.from_pretrained(self.model_id, device=self.device)
            self._model = m
        return self._model

    def predict(self, h: int, quantiles: Sequence[float]) -> pd.DataFrame:
        model = self._load(h)
        uids, last_ds, ctx = self._contexts()
        out = np.zeros((len(uids), h, len(quantiles)))
        for i, batch in self._batches(ctx):
            if "2.5" in self.model_id:
                _point, qf = model.forecast(horizon=h, inputs=batch)
                dec = np.asarray(qf)[:, :h, 1:10]  # column 0 is the mean, 1..9 the deciles
            else:
                res = list(model.predict_batch(batch, horizon=h, return_quantiles=True, make_positive=True))
                dec = np.stack([np.asarray(r.quantiles)[:h, :] for r in res])
            out[i:i + len(batch)] = interpolate_quantiles(DECILES, dec, quantiles)
        return self._frame(uids, last_ds, out, quantiles)


class MoiraiForecaster(_FoundationBase):
    """Moirai 2.0 through ``uni2ts.model.moirai2``."""

    name = "moirai2"

    def __init__(self, model_id: str = "Salesforce/moirai-2.0-R-small", **kw):
        super().__init__(model_id, **kw)
        self._module = None

    def predict(self, h: int, quantiles: Sequence[float]) -> pd.DataFrame:
        from uni2ts.model.moirai2 import Moirai2Forecast, Moirai2Module

        if self._module is None:
            self._module = Moirai2Module.from_pretrained(self.model_id)
        model = Moirai2Forecast(prediction_length=h, target_dim=1, feat_dynamic_real_dim=0,
                                past_feat_dynamic_real_dim=0, context_length=self.context_length,
                                module=self._module)
        model.to(self.device)
        levels = list(self._module.quantile_levels)
        uids, last_ds, ctx = self._contexts()
        out = np.zeros((len(uids), h, len(quantiles)))
        for i, batch in self._batches(ctx):
            pred = model.predict(past_target=[c.astype("float32") for c in batch])  # (b, n_q, h)
            pred = np.asarray(pred)
            if pred.ndim == 4:
                pred = pred[..., 0]
            pred = np.transpose(pred, (0, 2, 1))  # -> (b, h, n_q)
            out[i:i + len(batch)] = interpolate_quantiles(levels, pred, quantiles)
        return self._frame(uids, last_ds, out, quantiles)
