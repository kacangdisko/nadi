import json
from types import SimpleNamespace

import duckdb
import pandas as pd
import pytest

from nadi.assistant import BY_KEY, TEMPLATES, TanyaData, UnsafeSQLError, run_sql, validate_sql
from nadi.assistant.evaluate import load_questions, results_match
from nadi.assistant.guard import run_safe
from nadi.db import connect


@pytest.mark.parametrize("sql", [
    "DROP TABLE harga",
    "SELECT 1; SELECT 2",
    "INSERT INTO harga VALUES (1)",
    "COPY harga TO 'x.csv'",
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM read_parquet('data/processed/prices/pt=1/2026.parquet')",
    "ATTACH 'other.db'",
    "PRAGMA database_list",
    "SET enable_external_access = true",
    "SELECT getenv('HOME')",
    "SELECT * FROM glob('*')",
    "",
])
def test_guard_blocks(sql):
    with pytest.raises(UnsafeSQLError):
        validate_sql(sql)


@pytest.mark.parametrize("sql", [
    "SELECT 1",
    "WITH x AS (SELECT 2 AS a) SELECT a FROM x",
    "select komoditas, 'drop table' as note from harga -- a comment with delete\nlimit 1",
])
def test_guard_allows_select(sql):
    assert validate_sql(sql)


def test_safe_connection_cannot_read_files(project, store):
    con = connect(project, safe=True)
    with pytest.raises(duckdb.Error):
        con.execute(f"SELECT * FROM '{project.processed_dir}/regions.parquet'").fetchall()
    with pytest.raises(duckdb.Error):
        con.execute("SET enable_external_access = true")
    assert con.execute("SELECT count(*) FROM harga").fetchone()[0] > 0


def test_run_safe_caps_rows(project, store):
    con = connect(project, safe=True)
    assert len(run_safe(con, "SELECT * FROM harga", max_rows=7)) == 7


def test_templates_run(project, store):
    con = connect(project, safe=True)
    tables = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    for t in TEMPLATES:
        if t.needs not in tables:
            continue
        params = {"komoditas": "Cabai Rawit Merah", "provinsi": "Nasional"}
        df = run_sql(con, t.build(**{k: params[k] for k in t.params}))
        assert len(df) > 0, t.key
    assert "latest_by_province" in BY_KEY


def test_eval_gold_queries_pass_the_guard_and_run(project, store):
    con = connect(project, safe=True)
    tables = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    qs = load_questions()
    assert len(qs) == 20
    for q in qs:
        validate_sql(q["sql"])
        if q.get("needs", "harga") in tables:
            run_safe(con, q["sql"])


def test_results_match_ignores_names_and_order():
    a = pd.DataFrame({"x": ["Jawa Barat", "Papua"], "y": [1.04, 2.0]})
    b = pd.DataFrame({"harga": [2.0, 1.0], "provinsi": ["Papua", "Jawa Barat"]})
    assert results_match(a, b)
    assert not results_match(a, b.head(1))


class FakeClient:
    """Stands in for google.genai.Client: returns queued JSON answers and records the requests."""

    def __init__(self, answers, finish_reason="STOP"):
        self.answers = list(answers)
        self.calls = []
        self.finish_reason = finish_reason
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, **kwargs):
        self.calls.append(kwargs)
        text = json.dumps(self.answers.pop(0))
        return SimpleNamespace(text=text, prompt_feedback=None,
                               candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name=self.finish_reason))])


def _answer(sql, kind="table"):
    return {"answerable": True, "sql": sql, "explanation": "ok", "chart": {"kind": kind, "x": "", "y": "", "color": ""}}


def test_tanya_data_runs_sql_and_retries_once(project, store):
    con = connect(project, safe=True)
    client = FakeClient([_answer("SELECT nonexistent FROM harga"),
                         _answer("SELECT provinsi, max(harga) AS harga FROM harga GROUP BY 1")])
    bot = TanyaData(con, client=client)
    ans = bot.ask("Harga tertinggi per provinsi?")
    assert ans.error is None and ans.attempts == 2 and len(ans.data) > 0
    assert "previous SQL failed" in client.calls[1]["contents"]
    req = client.calls[0]
    cfg = req["config"]
    assert req["model"] == "gemini-4-hydrogen"
    assert cfg.response_mime_type == "application/json" and cfg.response_json_schema["required"]
    assert cfg.thinking_config.thinking_level.name == "MEDIUM"
    assert cfg.temperature is None  # Gemini 4 models reject custom sampling settings
    assert cfg.automatic_function_calling.disable
    assert "Cabai Rawit Merah" in cfg.system_instruction  # known values are in the prompt


def test_tanya_data_reports_cut_off_answers_and_missing_key(project, store, monkeypatch):
    con = connect(project, safe=True)
    ans = TanyaData(con, client=FakeClient([_answer("SELECT 1")], finish_reason="MAX_TOKENS")).ask("x")
    assert ans.error and "cut off" in ans.error and ans.sql == ""
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    ans = TanyaData(con).ask("x")
    assert ans.error and "GEMINI_API_KEY" in ans.error


def test_tanya_data_rejects_unsafe_sql(project, store):
    con = connect(project, safe=True)
    bot = TanyaData(con, client=FakeClient([_answer("DROP TABLE harga"), _answer("DELETE FROM harga")]))
    ans = bot.ask("hapus data")
    assert ans.error and "not allowed" in ans.error.lower() or "only select" in ans.error.lower()
    assert con.execute("SELECT count(*) FROM harga").fetchone()[0] > 0
