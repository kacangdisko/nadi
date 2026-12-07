"""Price-shock spillovers between regions.

**Diebold–Yilmaz (2012)** connectedness from a VAR on weekly log price changes of six island
groups, using the *generalized* forecast-error variance decomposition (Pesaran–Shin), which
does not depend on how the variables are ordered:

    θ_ij(H) = σ_jj⁻¹ Σ_h (e_i' A_h Σ e_j)² / Σ_h (e_i' A_h Σ A_h' e_i),  rows normalized to 1

* total spillover index = 100 · Σ_{i≠j} θ̃_ij / N
* "to others" from j = 100 · Σ_{i≠j} θ̃_ij / N   (column sums)
* "from others" to i = 100 · Σ_{j≠i} θ̃_ij / N   (row sums)
* net = to − from (positive = net transmitter of shocks)

**Lead–lag network**: pairwise Granger-causality tests between provinces on weekly changes,
with Benjamini–Hochberg FDR control. The edges show which provinces' price moves tend to
precede which.
"""

from __future__ import annotations

import logging
import warnings

import numpy as np
import pandas as pd

from ..reference import ISLAND_GROUPS, NATIONAL_REGION_ID, REGIONS

log = logging.getLogger(__name__)


def weekly_returns(panel: pd.DataFrame, item_id: str, freq: str = "W-FRI", by: str = "island") -> pd.DataFrame:
    """Weekly log changes, one column per island group (``by='island'``) or province."""
    df = panel[(panel["item_id"] == item_id) & (panel["region_id"] != NATIONAL_REGION_ID)].dropna(subset=["y"])
    df = df.assign(ly=np.log(df["y"]))
    wk = (df.set_index("ds").groupby("region_id")["ly"].resample(freq).last().unstack(0))
    if by == "island":
        groups = {g: [r for r in wk.columns if REGIONS[int(r)][1] == g] for g in ISLAND_GROUPS}
        wk = pd.DataFrame({g: wk[cols].mean(axis=1) for g, cols in groups.items() if cols})
    else:
        wk.columns = [REGIONS[int(c)][0] for c in wk.columns]
    ret = wk.diff().dropna(how="all")
    return ret.dropna(axis=1, thresh=int(0.8 * len(ret))).dropna()


def fit_var(returns: pd.DataFrame, max_lags: int = 4):
    from statsmodels.tsa.api import VAR

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # statsmodels warns that the weekly index has no freq attribute
        model = VAR(returns)
        try:
            order = model.select_order(maxlags=max_lags).selected_orders.get("bic", 1) or 1
        except (ValueError, np.linalg.LinAlgError):
            order = 1
        return model.fit(max(1, int(order)))


def gfevd(var_result, horizon: int = 10) -> np.ndarray:
    """Generalized FEVD matrix (N×N), rows normalized to sum to 1."""
    A = var_result.ma_rep(horizon - 1)  # (H, N, N), A[0] = I
    sigma = np.asarray(var_result.sigma_u)
    n = sigma.shape[0]
    num = np.zeros((n, n))
    den = np.zeros(n)
    for h in range(horizon):
        ah_s = A[h] @ sigma
        num += ah_s ** 2
        den += np.einsum("ij,jk,ik->i", A[h], sigma, A[h])
    theta = (num / np.diag(sigma)[None, :]) / den[:, None]
    return theta / theta.sum(axis=1, keepdims=True)


def connectedness_table(theta: np.ndarray, names) -> tuple[pd.DataFrame, float]:
    """Diebold–Yilmaz table (in %) plus the total spillover index."""
    n = theta.shape[0]
    t = pd.DataFrame(theta * 100, index=names, columns=names)
    off = theta.copy()
    np.fill_diagonal(off, 0)
    from_others = off.sum(axis=1) * 100
    to_others = off.sum(axis=0) * 100
    table = t.copy()
    table["FROM others"] = from_others
    to_row = pd.Series(np.append(to_others, np.nan), index=list(names) + ["FROM others"], name="TO others")
    net_row = pd.Series(np.append(to_others - from_others, np.nan), index=list(names) + ["FROM others"], name="NET")
    table = pd.concat([table, to_row.to_frame().T, net_row.to_frame().T])
    total = float(off.sum() / n * 100)
    return table, total


def directional(theta: np.ndarray, names) -> pd.DataFrame:
    off = theta.copy()
    np.fill_diagonal(off, 0)
    to_others = off.sum(axis=0) * 100
    from_others = off.sum(axis=1) * 100
    return pd.DataFrame({"region": list(names), "to_others": to_others, "from_others": from_others,
                         "net": to_others - from_others}).sort_values("net", ascending=False)


def rolling_total(returns: pd.DataFrame, window: int = 104, step: int = 4, max_lags: int = 4,
                  horizon: int = 10) -> pd.DataFrame:
    rows = []
    for end in range(window, len(returns) + 1, step):
        sub = returns.iloc[end - window:end]
        try:
            res = fit_var(sub, max_lags)
            theta = gfevd(res, horizon)
            _, total = connectedness_table(theta, sub.columns)
            rows.append({"week": sub.index[-1], "total_spillover": total})
        except (ValueError, np.linalg.LinAlgError) as err:
            log.debug("rolling window ending %s skipped: %s", sub.index[-1], err)
    return pd.DataFrame(rows)


def _granger_kwargs() -> dict:
    import inspect

    from statsmodels.tsa.stattools import grangercausalitytests

    return {"verbose": False} if "verbose" in inspect.signature(grangercausalitytests).parameters else {}


def granger_network(returns: pd.DataFrame, max_lag: int = 2, alpha: float = 0.05) -> pd.DataFrame:
    """Pairwise Granger tests (does column a help predict column b?) with BH-FDR q-values."""
    from statsmodels.stats.multitest import multipletests
    from statsmodels.tsa.stattools import grangercausalitytests

    kw = _granger_kwargs()
    rows = []
    cols = list(returns.columns)
    for a in cols:
        for b in cols:
            if a == b:
                continue
            data = returns[[b, a]].dropna()
            if len(data) < 30:
                continue
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                try:
                    # statsmodels < 0.15 prints results unless verbose=False; 0.15 removed the argument.
                    res = grangercausalitytests(data, maxlag=max_lag, **kw)
                except (ValueError, np.linalg.LinAlgError):
                    continue
            best_lag, best_p = min(((lag, r[0]["ssr_ftest"][1]) for lag, r in res.items()), key=lambda x: x[1])
            rows.append({"source": a, "target": b, "lag_weeks": best_lag, "p_value": best_p})
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    # Choosing the best lag per pair is a multiple test; correct for it (Bonferroni over lags).
    out["p_value"] = np.minimum(1.0, out["p_value"] * max_lag)
    out["q_value"] = multipletests(out["p_value"], method="fdr_bh")[1]
    out["significant"] = out["q_value"] < alpha
    return out.sort_values("q_value").reset_index(drop=True)


def spillover_analysis(panel: pd.DataFrame, item_id: str, settings) -> dict:
    sp = settings["spillover"]
    ret = weekly_returns(panel, item_id, sp.get("frequency", "W-FRI"), by="island")
    result = {"item_id": item_id, "weeks": len(ret)}
    if len(ret) < 60 or ret.shape[1] < 2:
        log.warning("%s: not enough weekly data for spillover (%d weeks)", item_id, len(ret))
        return result
    res = fit_var(ret, int(sp.get("max_lags", 4)))
    theta = gfevd(res, int(sp.get("fevd_horizon", 10)))
    table, total = connectedness_table(theta, ret.columns)
    result.update({
        "var_lags": int(res.k_ar),
        "table": table,
        "total": total,
        "directional": directional(theta, ret.columns),
        "rolling": rolling_total(ret, int(sp.get("rolling_window", 104)), int(sp.get("rolling_step", 4)),
                                 int(sp.get("max_lags", 4)), int(sp.get("fevd_horizon", 10))),
    })
    prov = weekly_returns(panel, item_id, sp.get("frequency", "W-FRI"), by="province")
    if prov.shape[1] >= 2 and len(prov) >= 60:
        result["granger"] = granger_network(prov.tail(260), int(sp.get("granger_max_lag", 2)),
                                            float(sp.get("granger_alpha", 0.05)))
    return result
