# Runbook: from zero to a live dashboard

Follow the parts in order the first time. Each step says what to run, what you should see,
and what to do if you don't. Commands are for macOS or Linux; Windows notes are in brackets.

| Part | What | Time |
|---|---|---|
| 0 | Accounts and tools | 15 min |
| 1 | Local setup and tests | 10 min |
| 2 | Get the data | 1 h (focus) to 4 h (all commodities) |
| 3 | Run the analysis | 35 min |
| 4 | Dashboard on your computer | 2 min |
| 5 | Put the project on GitHub and publish the data | 15 min |
| 6 | Daily automation (GitHub Actions) | 10 min |
| 7 | Colab notebooks | as long as you like |
| 8 | Deploy the dashboard (Streamlit Community Cloud) | 10 min |
| 9 | Tanya Data and the Gemini API key | 5 min |
| 10 | Day-to-day operation | 5 min a day |
| 11 | Troubleshooting | |
| 12 | What has been verified | |

> **Before you share anything:** NADI uses only public PIHPS data, and it is an
> independent personal project, **not an official Bank Indonesia product**. Keep the
> disclaimer in the README and on the dashboard, and always cite the data source.

---

## Part 0 · Accounts and tools

1. **GitHub account**, plus the GitHub CLI (`brew install gh`, or see <https://cli.github.com>),
   then sign in:
   ```bash
   gh auth login
   ```
2. **Google account** for Colab and Google Drive.
3. **Streamlit Community Cloud**: sign in at <https://share.streamlit.io> with your GitHub account.
4. **Optional, for Tanya Data:** a Gemini API key from Google AI Studio
   (<https://aistudio.google.com/apikey>). Usage is billed to its Google Cloud project. See Part 9.
5. **Python 3.11 or newer** (`python3 --version`), and git.
6. **macOS only:** LightGBM needs the OpenMP runtime:
   ```bash
   brew install libomp
   ```

## Part 1 · Local setup and tests

```bash
cd nadi
python3 -m venv .venv
source .venv/bin/activate          # [Windows: .venv\Scripts\activate]
pip install --upgrade pip
pip install -e ".[models,app,llm,dev]"
```

Check that everything works (synthetic data, no network, about 30 seconds):

```bash
pytest
ruff check app src tests scripts
```

Expected: `53 passed` and `All checks passed!`.

If the LightGBM tests fail with `Library not loaded: @rpath/libomp.dylib`, see Part 11.

## Part 2 · Get the data

Choose **A** if a published bundle already exists (yours, from Part 5), otherwise **B**.

### A · Download a published bundle (seconds)

```bash
nadi fetch --url https://github.com/<your-username>/nadi/releases/download/data-latest
```

### B · Collect from PIHPS (slow, polite)

Check that the endpoint and the reference lists still match the code:

```bash
nadi refs
```

Expected: `Reference lists match reference.py`.

Collect the four focus commodities (rice, shallot, two chillies) for both market types from 2017:

```bash
nadi backfill --items focus
```

* It sends 700 requests (2 market types × 35 regions × 10 years), 3 at a time. That took
  **about an hour**, with 0 failures, on 2026-12-07.
* `--items all` collects all 21 commodities: the same number of requests, but larger
  responses (about 3–4 hours). Leave it running, or run it in notebook 00 on Colab.
* If it stops, run the same command again. Every response is cached in `data/raw/`, so it
  continues where it stopped.

Then check the data:

```bash
nadi quality
```

This prints a table of the 11 checks and writes `reports/quality/latest.md`. The status of
each check is explained in `docs/METHODOLOGY.md` § 1. WARN is normal for real data (a few
stale or spiky values). FAIL means something is wrong: see Part 11.

## Part 3 · Run the analysis

```bash
nadi backtest --models naive snaive autoets autoarima lightgbm   # ~30 min on a 10-core laptop
nadi evaluate      # leaderboard, DM tests -> reports/backtest/
nadi forecast      # production forecasts (LightGBM by default)
nadi alerts        # early-warning table
nadi ews-eval      # how well the alert rules work -> reports/ews/
nadi spillover     # Diebold–Yilmaz + Granger network
nadi bundle        # collect everything into dist/ for publishing
```

* Read `reports/backtest/leaderboard.md` and `reports/ews/*.csv`, and compare them with
  `docs/METHODOLOGY.md` § 6 (the reference run).
* **The foundation models** (Chronos, TimesFM, Moirai) need their own installs, because they
  pin different PyTorch stacks.
  * They reuse the same backtest dates (`reports/backtest/cutoffs.json`), so their scores
    are directly comparable.
  * Either run notebooks 03–05 on Colab (Part 7), or run them locally. At this size a CPU is
    enough: 1–7 minutes per model on an Apple M4.

  ```bash
  python3 -m venv .venv-fm && .venv-fm/bin/pip install -e ".[chronos,timesfm]"
  .venv-fm/bin/nadi backtest --models chronos2 chronos_bolt timesfm timesfm25
  nadi evaluate      # back in the main environment: rescore all models together
  ```

  * Moirai 2.0 needs a third environment set up like notebook 05's install cell: `uni2ts`
    2.0.0 installed with `--no-deps`.
  * Weights download from Hugging Face on first use, about 3.5 GB for all five models.
* To start the backtest dates over (e.g. a year later), add `--new-cutoffs`.

## Part 4 · Dashboard on your computer

```bash
nadi app            # or: streamlit run app/streamlit_app.py
```

Open <http://localhost:8501>. Data you built yourself is never overwritten by the dashboard.
The theme follows your system's light or dark setting (change it in the ⋮ menu →
Settings).

## Part 5 · Put the project on GitHub and publish the data

1. **Replace the placeholder** `YOUR-ACCOUNT` with your GitHub username (README badges,
   the notebooks' clone URL, the secrets example):
   ```bash
   grep -rl "YOUR-ACCOUNT" README.md scripts .streamlit | xargs sed -i.bak "s/YOUR-ACCOUNT/<your-username>/g"
   find README.md scripts .streamlit -name "*.bak" -delete
   python scripts/build_notebooks.py --force   # regenerate the notebooks with the new URL
   ```
   (These commands work with both macOS and Linux `sed`.)
2. Optionally put your name in `LICENSE` (it says "NADI contributors").
3. **Create the repository and push.** It must be **public**: the dashboard, the notebooks
   and `nadi fetch` download the data release without a token.
   ```bash
   git init -b main
   git add .
   git status            # check: no data/, dist/, .venv/ or secrets.toml listed
   git commit -m "NADI: food price data platform and early-warning system"
   gh repo create nadi --public --source . --push
   ```
4. **Publish the first data bundle** (from Part 3, in `dist/`):
   ```bash
   gh release create data-latest dist/* --title "Data bundle (latest)" --latest=false \
     --notes "Daily NADI data bundle built from public PIHPS data. Not an official Bank Indonesia product."
   ```
   No `gh`? On GitHub: **Releases → Draft a new release → tag `data-latest`**, then drag in
   *every file* from `dist/` (not a zip) and publish. From Colab, notebook 00 step C builds
   the same files as a zip for you to unzip and upload.
5. Check that it downloads:
   ```bash
   nadi fetch --url https://github.com/<your-username>/nadi/releases/download/data-latest
   ```

## Part 6 · Daily automation (GitHub Actions)

The workflow `.github/workflows/daily.yml` runs at 18:23 and 21:23 WIB on working days. The
second run catches provinces that report late and covers for GitHub's scheduler, which can
start a scheduled run hours late or skip it; a repeat run only adds what is new. It downloads
the last bundle, fetches the last 45 days from PIHPS (70 requests), runs the quality gate,
forecasts, alerts, spillover (Fridays), and replaces the files in the `data-latest` release.

1. On GitHub: **Actions** tab → enable workflows if asked.
2. **Settings → Actions → General → Workflow permissions**: choose **Read and write
   permissions** and save. The workflow asks for `contents: write` itself, but some accounts
   default to read-only.
3. Run it once by hand: **Actions → daily → Run workflow**.
   * Already published a bundle (Part 5)? Leave `bootstrap` unticked.
   * No bundle yet? Tick `bootstrap` and the runner does the focus backfill first (about an
     hour).
4. Expected: a green run, a summary line `Published <date> (<rows> rows)`, and new files in
   the release. The quality report is attached to every run as an artifact
   (`quality-report`).
5. The CI workflow (`ci.yml`) runs lint, tests and a notebook check on every push.

Good to know:

* If the quality gate FAILs, nothing is published and the run is red. Download the
  `quality-report` artifact, see Part 11, fix the data and run it again.
* GitHub pauses scheduled workflows after **60 days without commits**. Push something, or
  re-enable the workflow in the Actions tab.
* If PIHPS refuses GitHub's servers (timeouts or 403 in the `daily` step), run the same
  thing from your laptop or Colab and publish by hand:
  ```bash
  nadi fetch && nadi daily && gh release upload data-latest dist/* --clobber
  ```

## Part 7 · Colab notebooks

Open a notebook straight from GitHub:
`https://colab.research.google.com/github/<your-username>/nadi/blob/main/notebooks/00_setup_and_data.ipynb`
(or in Colab: **File → Open notebook → GitHub**, then search for your repository).

1. Run the **Setup** cell first, every session. It clones your repository, installs the
   package and mounts Google Drive. Allow Drive access when asked. Data and reports live in
   `MyDrive/nadi`, so they survive restarts and every notebook sees them.
2. Order:

   | Notebook | Runtime | Notes |
   |---|---|---|
   | 00 setup and data | CPU | paste your release URL into `DATA_URL` (step A) to download, or let step B backfill; step C builds a bundle to publish |
   | 01 EDA | CPU | |
   | 02 classical + LightGBM | CPU | the full backtest takes 30–60 min, depending on the runtime |
   | 03 Chronos, 04 TimesFM, 05 Moirai | GPU recommended (Runtime → Change runtime type → T4); CPU also works | each installs its own libraries; restart the runtime when the notebook says so |
   | 06 comparison | CPU | after 02–05; picks the production model |
   | 07 EWS and spillover | CPU | |
   | 08 Tanya Data eval | CPU | needs `GEMINI_API_KEY` as a Colab secret; costs API credits |

3. Changed the code? Push to GitHub, then rerun the Setup cell: it pulls the latest
   version.

## Part 8 · Deploy the dashboard (Streamlit Community Cloud)

1. <https://share.streamlit.io> → **Create app** → **Deploy a public app from GitHub**.
2. Repository `<your-username>/nadi`, branch `main`, main file path
   **`app/streamlit_app.py`**.
3. **Advanced settings:** Python **3.12**. Under **Secrets**, paste (see
   `.streamlit/secrets.toml.example`):
   ```toml
   NADI_DATA_URL = "https://github.com/<your-username>/nadi/releases/download/data-latest"
   # GEMINI_API_KEY = "..."    # optional, enables the Tanya AI tab
   ```
4. **Deploy.** Streamlit installs `requirements.txt`. On first load the app downloads the
   bundle (a few seconds). Every hour it checks the release for a newer bundle and downloads
   it only if there is one. New daily data appears without redeploying.
5. Put the app URL in the README.

## Part 9 · Tanya Data and the Gemini API key

The **Tanya AI** tab sends the **question and the table descriptions** to the Google Gemini
API, never the data rows. The ready-made questions and the SQL tab work without a key.

* **Get a key:** <https://aistudio.google.com/apikey> → *Create API key*. Treat it like a
  password: never commit it (`.streamlit/secrets.toml` and `.env` are in `.gitignore`).
* **On your own computer:** set it in your shell (or in `~/.zshrc`), then start the app or
  the CLI from that shell:
  ```bash
  export GEMINI_API_KEY="..."
  ```
* **Streamlit Cloud:** add `GEMINI_API_KEY` under Secrets (Part 8).
* **Colab (notebook 08):** 🔑 Secrets panel → add `GEMINI_API_KEY` → turn on notebook
  access.
* Model: `gemini-4-hydrogen` with thinking level `medium` (`assistant.model` and
  `assistant.thinking_level` in `configs/settings.yaml`; `NADI_LLM_MODEL` overrides the
  model). Levels: `low`, `medium`, `high`, `xhigh`. Higher levels are slower and cost more.
* Try it from the terminal:
  ```bash
  nadi ask "Provinsi mana dengan harga cabai rawit merah tertinggi minggu lalu?"
  ```
* Measure accuracy with notebook 08 (20 questions, 20–40 API calls).

## Part 10 · Day-to-day operation

Every working day (or when the Action has run):

1. **Actions:** the daily run is green.
2. **Dashboard → Kualitas data:** no FAIL; read any new WARN. The revisions table shows
   values PIHPS changed after publishing.
3. **Dashboard → Peringatan:** for every Siaga or Awas, read the reasons. A momentum alert
   means prices *have* risen. A forecast alert means the model expects a rise. Check the
   evaluation section for how reliable each signal has been.
4. **Weekly (Friday):** the spillover page refreshes.
5. **Monthly:** rerun `nadi backtest` (or notebook 02) to keep the leaderboard
   current, then `nadi evaluate` and `nadi ews-eval`, and publish
   (`nadi bundle` + `gh release upload data-latest dist/* --clobber`).
6. **Yearly:** add the next year's Idul Fitri and Idul Adha dates (from the government SKB)
   to `src/nadi/features/calendar.py`.

To monitor more commodities, add their ids (`com_1`…`com_21`, listed by `nadi refs`)
to `focus.commodities` in `configs/settings.yaml`. Backfill them, then rerun Part 3.

## Part 11 · Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Library not loaded: @rpath/libomp.dylib` or *"LightGBM … cannot load its OpenMP runtime"* | macOS without OpenMP | `brew install libomp`. With conda, `export DYLD_FALLBACK_LIBRARY_PATH=/opt/anaconda3/lib` also works. |
| Backfill requests time out | PIHPS is slow or busy | Run the same command again later (cached responses are kept). Keep `--workers` at 3 or lower. |
| `nadi refs` lists differences | PIHPS renamed or added an item or province | Update `src/nadi/reference.py` to match, then rerun the tests. |
| Quality **FAIL: bounds** | many recent impossible prices (often zeros in an old store) | Clean once (below), then rerun `nadi quality`. |
| Quality **FAIL: freshness** | no new data for more than 10 business days | Check the PIHPS website. If it shows new data, run `nadi update`. Around Lebaran a gap can be real. |
| Quality **FAIL: completeness** with median ≈ 50 % and hundreds of series below 90 % | an older version of `update` fetched all 21 commodities, adding a few weeks of data for commodities that were never backfilled | Fixed: `update` now fetches only the commodities already in the store. To clean an affected store, drop the commodities whose first date is within the last 45 days (or backfill them properly with `--items all`), then rerun `nadi quality`. |
| Quality **FAIL: schema / uniqueness** | the store was edited by hand or two jobs wrote at once | Rebuild from the raw cache: delete `data/processed/prices/` and run `backfill` again (cached, so fast). |
| Daily Action: `No 'data-latest' release yet` | first run | Part 5 step 4, or run it with `bootstrap` ticked. |
| Daily Action: 403 on `gh release upload` | read-only workflow token | Part 6 step 2. |
| Daily Action fails with *"404 … releases/download/data-latest/…"* in the restore step, or HTTP 5xx in the publish step | GitHub failed during an earlier upload, after deleting the old file | Usually none: the upload retries 5 times, and `nadi fetch --repair` skips a missing file that the daily run rebuilds. If `prices`, `revisions`, `alerts_history` or `manifest.json` is the missing file, publish a bundle again from a computer (`nadi daily`, then `gh release upload data-latest dist/* --clobber`). |
| Daily Action fails with *"PIHPS is unreachable … skipping all 70 requests"*, or *"More than 20% of requests failed"* | the PIHPS site is down or under maintenance (HTTP 503, or a page instead of data) | Nothing to fix: nothing is published and the dashboard keeps the last good data. A quick check stops the run within seconds. The next successful run fills the gap, because every run re-fetches the last 45 days. To catch up sooner, run the workflow by hand once PIHPS answers again. |
| Dashboard says there is no data | no local data and no `NADI_DATA_URL` | Set the secret (Part 8), or run Part 2 locally. |
| Dashboard says *"Checksum mismatch"* or 404 for a file | it loaded while the daily run was replacing the release files, or an upload failed partway | Reload after a minute. If it stays, check the last daily run and start it again by hand. |
| Dashboard shows old data after a release | it checks for a newer bundle once an hour | Wait, or reboot the app (Streamlit Cloud ⋮ → Reboot). |
| Tanya AI: "Gemini API key is missing or invalid" | no key, or the key was revoked | Part 9. The other two tabs still work. |
| Tanya AI: "rate limit or quota reached" | free-tier or project quota used up | Wait a minute, or raise the quota / enable billing on the key's Google Cloud project. |
| Notebook 05 (Moirai) import errors | dependency clash | Use a fresh runtime, run the install cell, restart the runtime when asked, then continue. |

One-time cleanup of zero prices in a store built before the fix (stores from this version never
contain them):

```bash
python - <<'EOF'
from nadi.config import load_settings
from nadi.storage import PriceStore
s = load_settings(); st = PriceStore(s.processed_dir); df = st.read()
st.replace_all(df[df["price"] > 0]); print("kept", (df["price"] > 0).sum(), "of", len(df))
EOF
```

## Part 12 · What has been verified

Status on the evening of 2026-12-07, after the first full runs:

| Item | Status |
|---|---|
| Unit tests (60, synthetic data) and ruff | ✅ pass on Python 3.12 and 3.11 (macOS) and in CI on GitHub's runners |
| Package build (wheel, licence metadata) | ✅ |
| PIHPS endpoints, parsing, backfill of the focus commodities 2017–2026 | ✅ 700/700 requests, real data |
| Quality checks, CPU backtest (24 cutoffs), forecasts, alerts, EWS evaluation, spillover, bundle on real data | ✅ results in `reports/` and `docs/METHODOLOGY.md` § 6 |
| Dashboard, all 8 pages, light and dark | ✅ rendered with no errors |
| Notebooks 00, 01, 03, 04, 05, 08 | ✅ run on Colab on real data; 03–05 on a T4 GPU, including their install cells |
| Notebooks 02, 06, 07 | ✅ run locally on real data (full backtest, all 10 models) |
| Foundation-model wrappers (Chronos-2, Chronos-Bolt, TimesFM 3.0/2.5, Moirai 2.0) | ✅ backtested on real data, 24 cutoffs × 137 series each (METHODOLOGY § 6.3), on CPU and on a Colab GPU; Chronos-2 also produced a live production forecast |
| Chronos-2 as the production model in the daily GitHub workflow | ⚠️ not tested (the option is described in METHODOLOGY § 6.3) |
| Tanya Data guardrails, templates, 20 reference queries | ✅ tested without the API |
| Tanya Data with the live Gemini API (`gemini-4-hydrogen`, medium) | ✅ notebook 08 on Colab: 75 % execution accuracy (15 of 20) on the first attempt, no API errors (METHODOLOGY § 6.6) |
| CI workflow on GitHub's runners | ✅ passes on every push |
| Daily workflow on GitHub's runners, and whether GitHub's servers can reach bi.go.id | ✅ manual run succeeded: 70/70 PIHPS requests, quality WARN, bundle published to the `data-latest` release |
| Daily workflow on its schedule | ✅ runs by itself, but GitHub started Monday's 18:00 WIB run 13 hours late (07:23 WIB, before that day's prices were out). Now scheduled twice, at 18:23 and 21:23 WIB |
| Streamlit Community Cloud deployment | ⚠️ not confirmed (Part 8) |
