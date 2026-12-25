# Kronos Sentinel

Paper-trading research and execution system for BTC/USD and SPY, built to the specification `Kronos Sentinel: Final Specification and Architecture v1.1`. It fetches and validates hourly candles, produces sampled forecasts with Kronos, turns them into cost-aware decisions, enforces deterministic risk limits with a final veto, places paper orders on Alpaca behind a 60-second human confirmation window, and records everything in an append-only ledger for human review.

**Paper trading only. There is no live-trading path. Profit is not promised; the goal is disciplined, traceable decisions, and choosing not to trade is a valid result.** Alerts are shown only in the dashboard, so nobody is notified unless the dashboard is open. A host that sleeps (for example a laptop) is not a supported deployment; see `deploy/README.md`.

## Status

All seven phases are implemented and covered by tests (`pytest`: 207 passed, 3 live tests deselected).

| Phase | Scope | State |
|---|---|---|
| 1 | core, data: settings, types, logging, Alpaca fetch, Twelve Data cross-check, validator, SQLite storage, market calendar | complete |
| 2 | Kronos adapter: vendored source (pinned commit), seeded 10-path sampling | complete |
| 3 | baselines, evaluator, backtester | complete; the pass-mark judgment itself must be run by the owner (see below) |
| 4 | indicators, strategy, decision, risk engine, portfolio, stop-loss | complete |
| 5 | paper broker, ledger, health, alerts, main, deploy | complete |
| 6 | dashboard (7 pages), records-only chat, operator interventions | complete |
| 7 | news gate (Finnhub) + Groq analyst | complete |

## Layout

```
kronos_sentinel/
  core/        settings.py  log.py  types.py
  data/        alpaca_data.py  twelve_data.py  validator.py  storage.py  calendar.py
  model/       kronos_adapter.py  baselines.py  evaluator.py  backtester.py
  strategy/    indicators.py  strategy.py  decision.py  pipeline.py
  risk/        engine.py  portfolio.py  stoploss.py
  execution/   paper_broker.py
  records/     ledger.py  health.py  alerts.py
  context/     news.py  groq_analyst.py
  dashboard/   api.py  chat.py  static/
  main.py      backtest_cli.py
vendor/kronos/          vendored Kronos model source (pinned commit, MIT licence)
deploy/        Dockerfile  docker-compose.yml  README.md
tests/
.env.example  .gitignore  requirements.txt  pytest.ini  README.md
```

## Setup

1. Python 3.11+
2. `python -m venv .venv && source .venv/bin/activate`
3. `pip install -r requirements.txt` (torch and transformers are needed for the model)
4. `cp .env.example .env` and fill in your paper-trading keys. Keys live only in `.env` or the environment; they are never committed, never logged and never stored in the ledger.
5. `python -m pytest`

Optional checks against the real APIs once keys are configured: `RUN_LIVE_TESTS=1 pytest -m live`.

## Running

```
python -m kronos_sentinel.main
```

This starts the scheduler (one cycle per symbol after each hourly candle close), the per-minute stop-loss watcher and heartbeat, the pending-order executor, and the dashboard on `http://127.0.0.1:5000`. On startup it reconciles positions with the paper broker, records missed cycles after downtime, backfills candles and raises a critical alert if anything is inconsistent. A single-instance lock prevents two copies from trading at once. Docker deployment: see `deploy/README.md`.

## Backtesting and the pass mark

```
python -m kronos_sentinel.backtest_cli BTC/USD 2025-08-01 2026-04-30
python -m kronos_sentinel.backtest_cli SPY 2026-05-01 2026-08-31
```

Results (with round-trip costs, fills at the next candle open, no look-ahead, SPY crossing and non-crossing trades separated, BTC cost sensitivity via `COST_PCT_CRYPTO=0.30/0.60/0.90`) are saved to `data/backtests/*.json` and shown on the dashboard's Backtesting page. The spec's phase 3 pass mark (beats zero-change error and majority-direction guessing, positive return after costs in validation and final test, drawdown under 10%, better risk-adjusted return than buy-and-hold at matching exposure, at least 50 trades) is judged **per symbol from these runs on real data**; it requires the Kronos weights and API keys on the owner's machine and has not been executed here, so no pass/fail claim is made.

## Dashboard

Deep-navy console at `127.0.0.1:5000` with seven pages: Overview (paper badge, pause, alert banner, forecast paths chart, pending confirmation window, chat, intervention panel), Forecast lab (paths vs actual vs zero-change, SPY crossing split), Decision journal, Risk & portfolio, Alerts (filters and acknowledge), Backtesting, and System health. Login is required (`DASHBOARD_PASSWORD`), state-changing requests need a CSRF token and an explicit confirmation, and every operator action (pause, resume, block pending, reduce pending, close position, acknowledge alert, reset suspension) is idempotent and written to the ledger. Critical alerts persist in the banner until acknowledged and the browser tab title shows the unacknowledged critical count. **Alerts exist only here — nobody is notified unless the dashboard is open.**

## News gate (phase 7)

When `NEWS_ENABLED=true`, Finnhub headlines are analysed by the configured `GROQ_MODEL`. Severity 4–5 negative news blocks new entries for 4 hours; news can only block or reduce. Headline text is treated as untrusted data and never reaches the engine as instructions. If Groq or Finnhub fails, a warning alert is raised and entries continue at half size.

## Recorded data choices (specification section 7)

- Alpaca is the only model and execution source; Twelve Data only flags problems (close difference above `SOURCE_MISMATCH_CLOSE_DIFF_PCT` sets the cycle to WAIT).
- SPY uses the IEX feed for both history and live input so volume stays consistent across both; record this choice when comparing with SIP data.
- `amount` is derived as volume x vwap when vwap is available, otherwise volume x close. No values are invented; missing volume is reported by the validator as `MISSING_VOLUME`.
- Crypto runs every hour of every day; SPY only during regular US market sessions from the Alpaca market calendar, which handles holidays and early closes; SPY forecasts that cross the session close are flagged, sized down (`CROSSING_SIZE_FACTOR`) and reported separately.

## Validation semantics

The validator returns `ok`, `degraded` or `failed`. `failed` covers schema violations, order violations, duplicate open times and forming candles. `degraded` covers gaps, a stale feed, source mismatch, missing volume and missing data. The cycle layer maps degraded to WAIT and stale or missing data to SUSPENDED per the specification.

## Library differences from the specification (specification section 0.4)

- `alpaca-py` names the candle interval class `TimeFrame`/`TimeFrameUnit` (the spec text says `Timeframe`), and request models strip `tzinfo` from timestamps; naive datetimes are treated as UTC.
- The vendored Kronos source pins upstream commit `67b630e67f6a18c9e9be918d9b4337c960db1e9a` (MIT licence, kept in `vendor/kronos/LICENSE`). Individual paths are kept by calling `predict` with `sample_count=1` ten times under a per-path seed (`MODEL_SEED`/`--seed`), because upstream `sample_count>1` averages the paths.
- The stop-loss watcher and heartbeat run on a 60-second loop in-process; SPY checks are deferred while the market is closed and evaluated at the next open.
- Alerts need a mutable field (`repeat_count`, acknowledgement) while unacknowledged for the spec's deduplication rule; the event ledger itself stays append-only.
