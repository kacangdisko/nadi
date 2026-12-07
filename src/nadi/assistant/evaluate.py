"""Execution-accuracy evaluation for Tanya Data.

For every question in ``eval_questions.yaml``, the reference SQL and the model's SQL are run on
the same database, and their results are compared as multisets of rows. Column names and
order are ignored, numbers are rounded to 1 decimal and dates compared as YYYY-MM-DD.
Running it calls the Gemini API once or twice per question, which costs API credits.
"""

from __future__ import annotations

import math
from collections import Counter
from pathlib import Path

import pandas as pd
import yaml

from .guard import run_safe
from .llm import TanyaData

QUESTIONS_PATH = Path(__file__).with_name("eval_questions.yaml")


def load_questions(path: Path | None = None) -> list[dict]:
    return yaml.safe_load(Path(path or QUESTIONS_PATH).read_text(encoding="utf-8"))


def _norm_value(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "∅"
    if isinstance(v, pd.Timestamp) or hasattr(v, "isoformat"):
        try:
            return pd.Timestamp(v).strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            return str(v)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{round(float(v), 1):.1f}"
    try:
        return f"{round(float(v), 1):.1f}"
    except (TypeError, ValueError):
        return str(v).strip()


def result_signature(df: pd.DataFrame) -> Counter:
    rows = [tuple(sorted(_norm_value(v) for v in row)) for row in df.itertuples(index=False)]
    return Counter(rows)


def results_match(gold: pd.DataFrame, pred: pd.DataFrame) -> bool:
    if gold.shape[0] != pred.shape[0]:
        return False
    if result_signature(gold) == result_signature(pred):
        return True
    # Allow extra helper columns in the prediction if the gold columns' values all appear in each row.
    if pred.shape[1] > gold.shape[1]:
        g = [set(_norm_value(v) for v in r) for r in gold.itertuples(index=False)]
        p = [set(_norm_value(v) for v in r) for r in pred.itertuples(index=False)]
        return all(gs <= ps for gs, ps in zip(g, p, strict=False))
    return False


def evaluate(bot: TanyaData, questions: list[dict] | None = None, limit: int | None = None) -> pd.DataFrame:
    questions = questions or load_questions()
    tables = {r[0] for r in bot.con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    rows = []
    for q in questions[:limit]:
        if q.get("needs") and q["needs"] not in tables:
            rows.append({"id": q["id"], "question": q["question"], "status": "skipped (table not loaded)"})
            continue
        gold = run_safe(bot.con, q["sql"])
        ans = bot.ask(q["question"])
        ok = ans.error is None and ans.answerable and results_match(gold, ans.data)
        rows.append({"id": q["id"], "question": q["question"], "status": "correct" if ok else "wrong",
                     "attempts": ans.attempts, "error": ans.error, "sql": ans.sql,
                     "gold_rows": len(gold), "pred_rows": len(ans.data)})
    out = pd.DataFrame(rows)
    scored = out[out["status"].isin(["correct", "wrong"])]
    out.attrs["accuracy"] = float((scored["status"] == "correct").mean()) if len(scored) else float("nan")
    return out
