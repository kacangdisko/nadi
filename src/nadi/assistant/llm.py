"""Tanya Data: natural-language questions → guarded DuckDB SQL, via the Gemini API ("Tanya AI").

Flow: question → the model writes one SELECT (structured JSON output: sql, explanation,
chart, answerable) → guard checks it → it runs on the locked-down database → if it errors,
the model gets one more attempt with the error message.

Credentials: set ``GEMINI_API_KEY`` (Colab secret / Streamlit secret / repository secret, or an
environment variable on your own machine); the ``google-genai`` client reads it (``GOOGLE_API_KEY``
also works). Model: ``assistant.model`` in the settings or ``NADI_LLM_MODEL``; thinking
level: ``assistant.thinking_level`` (low | medium | high | xhigh).
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field

import pandas as pd

from ..db import connect, describe
from .guard import UnsafeSQLError, run_safe, validate_sql

log = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-4-hydrogen"
DEFAULT_THINKING_LEVEL = "medium"
KEY_VARS = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
# Caps thinking + answer together; Hydrogen allows 65,536. A cut-off answer is reported, not parsed.
MAX_OUTPUT_TOKENS = 32768


def has_api_key() -> bool:
    return any(os.environ.get(k) for k in KEY_VARS)


ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answerable": {"type": "boolean", "description": "false if the tables cannot answer the question"},
        "sql": {"type": "string", "description": "one DuckDB SELECT statement, no semicolon; empty if not answerable"},
        "explanation": {"type": "string", "description": "1-3 sentences, in the user's language, on what the query does"},
        "chart": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["none", "table", "line", "bar", "map"]},
                "x": {"type": "string", "description": "result column for the x axis, or empty"},
                "y": {"type": "string", "description": "result column for the y axis, or empty"},
                "color": {"type": "string", "description": "result column for colour/series, or empty"},
            },
            "required": ["kind", "x", "y", "color"],
            "additionalProperties": False,
        },
    },
    "required": ["answerable", "sql", "explanation", "chart"],
    "additionalProperties": False,
}

RULES = """You are Tanya Data, the SQL assistant of NADI, a dashboard of Indonesian strategic food
prices built on the public PIHPS Nasional data. Turn the user's question into ONE DuckDB SELECT query over
the tables described below, and return it in the required JSON format.

Rules:
- Exactly one read-only SELECT (a WITH clause is fine). No semicolons, no DDL/DML, no file or table functions.
- Use only the tables and columns listed. Prices (harga) are IDR per kg. Dates are business days.
- Unless the user asks for another market type, filter jenis_pasar_id = 1 (Pasar Tradisional).
  "Pedagang besar"/"grosir"/"wholesale" = jenis_pasar_id 3. "Pasar modern" = 2. "Produsen" = 4.
- Use commodity rows (level = 2) and match komoditas exactly with the names listed below. If the user names
  a category such as "cabai rawit" or "beras", filter on kategori and level = 2, unless they clearly want the
  category average (level = 1 and komoditas = the category name).
- "Nasional" or "Indonesia" = provinsi 'Nasional'. When ranking provinces, exclude provinsi = 'Nasional'.
- "Latest"/"terbaru"/"hari ini"/"saat ini" = the most recent tanggal available for the series concerned (use MAX(tanggal)),
  never CURRENT_DATE.
- "Last month"/"sebulan" changes compare with the value 20 business days (rows) earlier, or with the closest
  date one month earlier; say which in the explanation.
- Return readable columns (tanggal, provinsi, komoditas, ...), round prices to whole rupiah as integers
  (CAST(ROUND(harga) AS BIGINT)) and percentages to one decimal, ORDER BY sensibly, and keep results small (LIMIT ≤ 100 unless a time series is requested).
- Time series for charts: one row per tanggal (and per series), ordered by tanggal.
- Use prakiraan for forecasts, peringatan for early-warning alerts, revisi for data revisions, spillover for
  regional spillovers. A table not listed below is not loaded: set answerable = false.
- You never see the results, so the explanation describes the query, not the numbers.
- chart: line for time series (x = tanggal), bar for rankings or comparisons, map when the result has one row
  per provinsi with a numeric column, table otherwise; x/y/color must be result column names or "".
- If the question is not about this data, set answerable = false, leave sql empty and say why briefly.
- Write the explanation in the language of the question (Indonesian or English)."""


@dataclass
class Answer:
    question: str
    sql: str = ""
    explanation: str = ""
    chart: dict = field(default_factory=lambda: {"kind": "table", "x": "", "y": "", "color": ""})
    answerable: bool = True
    data: pd.DataFrame = field(default_factory=pd.DataFrame)
    error: str | None = None
    attempts: int = 0
    model: str = ""


class TanyaData:
    def __init__(self, con, model: str | None = None, max_rows: int = 5000, max_attempts: int = 2,
                 client=None, schema_text: str | None = None, thinking_level: str | None = None):
        self.con = con
        self.model = model or os.environ.get("NADI_LLM_MODEL") or DEFAULT_MODEL
        self.thinking_level = (thinking_level or DEFAULT_THINKING_LEVEL).upper()
        self.max_rows = max_rows
        self.max_attempts = max_attempts
        self._client = client
        self.system = self._system_prompt(schema_text or describe(con))

    @classmethod
    def from_settings(cls, settings, client=None) -> TanyaData:
        a = settings.get("assistant", {}) or {}
        con = connect(settings, safe=True)
        return cls(con, model=os.environ.get("NADI_LLM_MODEL") or a.get("model"),
                   max_rows=int(a.get("max_rows", 5000)), max_attempts=int(a.get("max_attempts", 2)), client=client,
                   thinking_level=a.get("thinking_level"))

    # ------------------------------------------------------------------ prompt
    def _system_prompt(self, schema: str) -> str:
        known = []
        tables = {r[0] for r in self.con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
        if "harga" in tables:
            rng = self.con.execute("SELECT min(tanggal), max(tanggal) FROM harga").fetchone()
            provs = [r[0] for r in self.con.execute("SELECT DISTINCT provinsi FROM harga ORDER BY 1").fetchall()]
            items = self.con.execute(
                "SELECT DISTINCT item_id, komoditas, kategori FROM harga WHERE level = 2 ORDER BY item_id").fetchall()
            pts = self.con.execute("SELECT DISTINCT jenis_pasar_id, jenis_pasar FROM harga ORDER BY 1").fetchall()
            known += [
                f"Data range: {rng[0]} to {rng[1]}.",
                "Market types loaded: " + ", ".join(f"{i} = {n}" for i, n in pts) + ".",
                "provinsi values: " + ", ".join(provs) + ".",
                "Commodities (item_id: komoditas [kategori]): " + "; ".join(f"{i}: {k} [{c}]" for i, k, c in items) + ".",
            ]
        return f"{RULES}\n\nSCHEMA\n{schema}\n\nKNOWN VALUES\n" + "\n".join(known)

    def _client_or_raise(self):
        if self._client is None:
            from google import genai

            self._client = genai.Client()  # reads GEMINI_API_KEY (or GOOGLE_API_KEY)
        return self._client

    def _call(self, user_text: str) -> dict:
        from google.genai import types

        client = self._client_or_raise()
        response = client.models.generate_content(
            model=self.model,
            contents=user_text,
            config=types.GenerateContentConfig(
                system_instruction=self.system,
                response_mime_type="application/json",
                response_json_schema=ANSWER_SCHEMA,
                thinking_config=types.ThinkingConfig(thinking_level=self.thinking_level),
                max_output_tokens=MAX_OUTPUT_TOKENS,
                # no tools are used, so turn off the SDK's automatic function calling (and its log line)
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                # no temperature/top_p/top_k: Gemini 4 models ignore or reject them
            ),
        )
        feedback = getattr(response, "prompt_feedback", None)
        if feedback is not None and getattr(feedback, "block_reason", None):
            raise RuntimeError(f"The model declined this question ({_name(feedback.block_reason)}).")
        candidates = getattr(response, "candidates", None) or []
        reason = _name(getattr(candidates[0], "finish_reason", None)) if candidates else ""
        if reason == "MAX_TOKENS":
            raise RuntimeError("The response was cut off (max_output_tokens).")
        if reason and reason != "STOP":
            raise RuntimeError(f"The model stopped without an answer ({reason}).")
        text = response.text or ""
        if not text:
            raise RuntimeError("The model returned an empty answer.")
        return json.loads(text)

    # ------------------------------------------------------------------ public
    def ask(self, question: str, history: list[tuple[str, str]] | None = None) -> Answer:
        """Answer ``question``. ``history`` holds earlier (question, sql) pairs for follow-ups."""
        from google.genai import errors

        ans = Answer(question=question, model=self.model)
        context = ""
        if history:
            context = "Earlier in this conversation (for follow-up questions):\n" + "\n".join(
                f"- Q: {q}\n  SQL: {s}" for q, s in history[-3:]) + "\n\n"
        prompt = f"{context}Question: {question}"
        for attempt in range(1, self.max_attempts + 1):
            ans.attempts = attempt
            try:
                out = self._call(prompt)
            except errors.APIError as err:
                ans.error = _api_error_text(err)
                return ans
            except (RuntimeError, json.JSONDecodeError) as err:  # before ValueError: JSONDecodeError is one
                ans.error = str(err)
                return ans
            except ValueError as err:  # genai.Client() without GEMINI_API_KEY / GOOGLE_API_KEY
                ans.error = f"Gemini API key missing: set GEMINI_API_KEY. ({err})"
                return ans
            except Exception as err:
                if not _is_network_error(err):
                    raise
                ans.error = "Could not reach the Gemini API (network)."
                return ans
            ans.sql = (out.get("sql") or "").strip()
            ans.explanation = out.get("explanation", "")
            ans.chart = out.get("chart") or ans.chart
            ans.answerable = bool(out.get("answerable", True))
            if not ans.answerable or not ans.sql:
                ans.error = None if not ans.answerable else "No SQL returned"
                return ans
            try:
                ans.data = run_safe(self.con, ans.sql, self.max_rows)
                ans.error = None
                return ans
            except (UnsafeSQLError, TimeoutError) as err:
                ans.error = str(err)
            except Exception as err:  # noqa: BLE001 - DuckDB errors vary; send them back to the model
                ans.error = f"{type(err).__name__}: {err}"
            prompt = (f"{context}Question: {question}\n\nYour previous SQL failed.\nSQL:\n{ans.sql}\n"
                      f"Error: {ans.error}\nReturn a corrected query.")
        return ans


def _name(value) -> str:
    """Enum or string → its name, e.g. FinishReason.STOP → 'STOP'."""
    if value is None:
        return ""
    return str(getattr(value, "name", value)).split(".")[-1]


def _api_error_text(err) -> str:
    code = getattr(err, "code", None)
    message = getattr(err, "message", None) or str(err)
    if code in (401, 403) or (code == 400 and "API key" in message):
        return f"Gemini API key is missing or invalid: {message}"
    if code == 429:
        return "Gemini API rate limit or quota reached; try again shortly."
    return f"Gemini API error {code}: {message}"


def _is_network_error(err: Exception) -> bool:
    try:
        import httpx
    except ImportError:
        return False
    return isinstance(err, httpx.TransportError)


def run_sql(con, sql: str, max_rows: int = 5000) -> pd.DataFrame:
    """Run user-written or template SQL through the same guard."""
    validate_sql(sql)
    return run_safe(con, sql, max_rows)
