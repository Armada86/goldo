# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A market-indicator monitor: polls gold price and related macro indicators on a schedule, checks alert
rules, sends Telegram messages, and shows a live dashboard. It runs entirely in the cloud (GitHub
Actions + Streamlit Community Cloud + Neon Postgres) — no server to manage, no local process needs to
stay running. Local runs are just for development/testing.

## Commands

Windows venv already exists at `./venv`. Activate or call binaries directly:

```powershell
.\venv\Scripts\Activate.ps1
python main.py                    # continuous local poller (BlockingScheduler loop)
streamlit run dashboard.py        # local dashboard
python poll_job.py                # one-shot poll (what the cloud job actually runs)
python frequency_test.py          # backtest: how often would each intrahour-swing threshold have fired?
python frequency_check_job.py     # one-shot: frequency_test.py + auto-tune off-target thresholds + Telegram report
```

There is no test suite or linter configured in this repo. `frequency_test.py` is the closest thing to
one — not a correctness test, but a historical backtest (see its docstring) against live Twelve Data
1-minute bars (gold spot and the six gold ETFs) and yfinance 5-minute bars (dxy/us10y — see
`docs/data-sources.md` for why those two stay coarser) for computing `INTRAHOUR_SWING_ALERT_THRESHOLD`
(see `docs/technical-analysts/technical-analyst-*-log.md` for what each indicator is and how it's used).
`INTRAHOUR_SWING_ALERT_THRESHOLD` itself lives in `intrahour_swing_thresholds.json`, not inline in
`config.py`, specifically so `frequency_check_job.py` can rewrite it programmatically (see below)
without touching hand-maintained source.

**Two separate frequency-test workflows exist** — an interactive, human-approved one for ad hoc
requests in a Claude Code session, and a fully automatic one that runs every weekday morning. Both run
the same underlying study, defined in `frequency_test.py`: find every moment gold spot itself swung
`GOLD_SWING_THRESHOLDS[window]` (a fixed $5/$10/$15 for the 5/10/15-min windows) within that trailing
window, rising-edge deduped, and restricted to `COMMON_SESSION_START_ET`-`COMMON_SESSION_END_ET`
(9:30am-2:55pm ET, weekdays) — the trading hours shared by all eight intrahour-swing indicators, so a
gold move outside that window can't be compared against all eight. At each of those moments, measure
each indicator's own high-low swing over that identical window and average it across every such moment
— **that average is the indicator's threshold itself**, not a target to search toward. There is no
event-count target/tolerance and no search step (unlike the project's original methodology, which this
replaced): `FREQUENCY_TEST_LOOKBACK_DAYS` (30, a rolling window, not a fixed historical range) is the
only knob. Don't conflate the two workflows:

- **Interactive ("Standing frequency test workflow")**: when a user asks *you* (in a Claude Code
  session) to run a frequency test, (1) run `frequency_test.py` and report each of the twenty-four
  indicator/window combinations' freshly computed average (companion swing, in dollars/index-points/
  yield-points as appropriate) alongside its sample size (`n_used`/`n_total` — how many of gold's
  events actually fell in the common session with enough data to measure); (2) **do not edit
  `intrahour_swing_thresholds.json` or commit anything until the user approves the new values** — report
  and wait. This is for a human explicitly asking in a session; it's the only path that touches
  `config.py` itself (e.g. changing `INTRAHOUR_SWING_WINDOWS_MINUTES`, `GOLD_SWING_THRESHOLDS`, or the
  common-session window), since those aren't things the automatic job below ever rewrites.
- **Automatic (weekday mornings, unattended)**: `frequency_check_job.py` reruns the same study each
  weekday (see Scheduling below) but does *not* wait for approval — it recomputes all twenty-four
  averages fresh every run and rewrites `intrahour_swing_thresholds.json` with whichever ones actually
  changed. The GitHub Actions workflow then commits that file, opens a PR, and merges it — see
  Scheduling below for exactly how and its limits. A Telegram report is sent every run either way,
  naming every one of the twenty-four indicator/window combinations and whether it was left unchanged
  or updated (old threshold -> new threshold, with the sample size behind the new value).

Installing/updating deps: `pip install -r requirements.txt` (into `./venv`).

## Architecture

**Data flow**: `data_fetcher.fetch_latest_prices()` → `main.poll_once()` → `storage.save_readings()`
→ `rules.check_*_alerts()` → `notifier.send_telegram_message()`. Both `main.py` (local, continuous)
and `poll_job.py` (cloud, one-shot) call the same `poll_once()`.

**Three different data sources, per indicator** (all defined in `config.py`):
- `dxy`, `us10y`, `gld`, `iau`, `gldm`, `gdx`, `gdxj`, `ring` — yfinance (`INDICATORS` dict, generic
  path in `data_fetcher._fetch_yfinance_price`)
- `gold` — **Twelve Data**, not yfinance. Yahoo's spot-gold symbols (`XAUUSD=X`, `XAU=X`) no longer
  resolve; `GC=F` (COMEX futures) is the only gold quote yfinance still serves, and it trades at a
  premium/discount to spot. So `gold`'s live price is special-cased in `fetch_latest_prices()` to call
  `fetch_gold_spot_price()` instead. `GC=F` is still used, but only for `rules.check_sma_crossover()`'s
  daily-close history (trend shape doesn't need spot-exact values).
- `inflation`, `financial_stress` — **FRED** (`FRED_SERIES` dict). `inflation` (T10YIE) updates daily;
  `financial_stress` (STLFSI4) updates weekly and oscillates around zero, which is why it's deliberately
  left out of `PCT_CHANGE_ALERT_THRESHOLD` (a % change near zero is meaningless/explosive) and instead
  uses `VALUE_CHANGE_ALERT_NAMES` (alerts on any change at all, via `rules.check_value_change_alerts`).

`config.ALL_INDICATOR_NAMES` (= `INDICATORS` keys + `FRED_SERIES` keys) is what the poll loop and the
dashboard actually iterate over — adding a new indicator to one of those two dicts is enough to make it
show up everywhere (storage, alerts loop, dashboard tiles/charts) without touching other files, unless
it needs its own alert threshold.

**Standing "new indicator" workflow**: whenever a new indicator/price is added to the project (a new
entry in `INDICATORS` or `FRED_SERIES`, or any other tracked price), also add a row for it to the table
in `docs/market.md` — its type (price / index / indicator), data source, update frequency, its typical
relationship (same direction / opposite / mixed) to the gold price, which mechanism (if any) sends it to
Telegram, and its `Agent` cell (`Technical`, `Fundamental`, or `NA` — see the table's intro prose for
which subagent, if any, treats it as its territory).

**Standing "indicator change" workflow**: this cuts the other way too — whenever an *existing*
indicator's config changes (its alert threshold, which alert mechanism it's wired into, whether/how it
alerts to Telegram at all, its data source, its FRED series ID, or its name/key), update that
indicator's row in the `docs/market.md` table in the same change, not just `config.py`. Concretely: a
threshold edit updates the `Telegram alert?`/`In frequency_test.py?` cell text that quotes the old
number; moving an indicator between `PCT_CHANGE_ALERT_THRESHOLD`/`ABS_CHANGE_ALERT_THRESHOLD`/
`VALUE_CHANGE_ALERT_NAMES`/`INTRAHOUR_SWING_ALERT_THRESHOLD` updates both the `Telegram alert?` cell and
the "Alert mechanisms in play" bullets below the table; a data-source change (e.g. switching a series
off FRED) updates the `Data source` cell; removing an indicator removes its row. If an indicator is
excluded from the dashboard (`config.DASHBOARD_INDICATOR_NAMES`), reflect that in the row/prose too. The
goal is that `docs/market.md` never lags `config.py` — treat a config change without the matching doc
update as an incomplete change, the same way a code change without its test would be.

**Every external call is wrapped in `retry.with_retries()`** (Twelve Data, FRED, yfinance, and the
Postgres connection in `storage.get_connection()`) — exponential backoff, re-raises after exhausting
attempts. `fetch_latest_prices()` then catches that final exception per-indicator so one permanently
failing API skips just that indicator for the cycle instead of crashing the whole poll (this was an
observed real failure mode: a single Neon/Twelve Data hiccup used to take down the entire cycle).

**Ordering gotcha in `main.poll_once()`**: `save_readings()` runs *before* the alert checks, not after.
`storage.get_previous_reading()` returns the *second*-most-recent row for a given indicator, assuming
the current price has already been saved as the most recent one. Reordering this was a deliberate bug
fix — doing it the other way around caused every real change to be alerted on twice (compared against
the value from two polls back instead of one).

**Six alert mechanisms in `rules.py`**, each suited to a different kind of signal:
- `check_pct_change_alerts` — % move since the *previous poll only* (`PCT_CHANGE_ALERT_THRESHOLD`) —
  inflation
- `check_abs_change_alerts` — same previous-poll comparison, but a fixed move
  (`ABS_CHANGE_ALERT_THRESHOLD`) instead of a %. Used for gold only now (flat $5.00 threshold matters
  more than a % of a ~$4,300 price). `gold` and `inflation` are mutually exclusive between this and
  `check_pct_change_alerts` — an indicator should only be in one of the two threshold dicts. This
  alert's message is prefixed with a 🟡 (`rules.XAUUSD_ALERT_PREFIX`), same as `check_sma_crossover`'s
  below — every Telegram alert about spot gold (XAU/USD) price itself gets this prefix, distinct from
  `check_rsi_alerts`' 🟠 (`rules.RSI_ALERT_PREFIX`) and the Broker's 🔵 trade alerts (Telegram has no
  real text-color support, so a colored-circle emoji is the practical substitute).
- `check_value_change_alerts` — any change at all (`VALUE_CHANGE_ALERT_NAMES`), for indicators like
  `financial_stress` where a % threshold breaks down near zero
- `check_intrahour_swing_alerts` — absolute high-low range over three independent trailing windows,
  15/10/5 minutes (`INTRAHOUR_SWING_WINDOWS_MINUTES`), each with its own threshold
  (`INTRAHOUR_SWING_ALERT_THRESHOLD[name][window]`), computed from our own 5-min polled readings via
  `storage.get_recent_readings()`. Catches a slow climb/drop that never trips the poll-to-poll %
  check. Uses a rising-edge comparison per window (current window over threshold, the window as of one
  poll ago wasn't) so a sustained swing alerts once per window, not every 5 minutes for the rest of the
  window — so a single poll can produce up to one alert per window (up to 3 per indicator, 24 total
  across all eight indicators this mechanism covers). This is the mechanism for gld ($1.77/$1.18/$0.60
  for 15/10/5 min, dollars, see `docs/technical-analysts/technical-analyst-gld-log.md`), the two other physically-backed
  gold ETFs iau (see `docs/technical-analysts/technical-analyst-iau-log.md`) and gldm
  (`docs/technical-analysts/technical-analyst-gldm-log.md`), and the three gold-**mining** ETFs gdx
  (`docs/technical-analysts/technical-analyst-gdx-log.md`), gdxj (`docs/technical-analysts/technical-analyst-gdxj-log.md`), and ring
  (`docs/technical-analysts/technical-analyst-ring-log.md`, holding mining-company shares rather than gold itself, so
  leveraged/noisier than the physical ETFs) — all five added the same way, alerted/frequency-tested
  identically to gld, and — like gld — now also referenced by the Broker's paper-trading rules below
  (`Consensus5of7-buy`/`-sell`, requiring at least 5 of these seven indicators: the five just listed
  plus gld and dxy) — dxy (0.0445/0.0223/0.0147 index points, see
  `docs/technical-analysts/technical-analyst-dxy-log.md`), also part of the Broker's seven, and us10y
  (0.0071/0.0035/0.0025 yield points, see `docs/technical-analysts/technical-analyst-us10y-log.md`) — alerted and
  frequency-tested identically to the other seven, but deliberately **excluded** from the Broker's
  paper-trading rules (dropped from `Consensus6of8` when it became `Consensus5of7`) — there is no
  single 60-min window anymore; it was replaced by these three shorter windows so each of these
  price/rate indicators alerts at multiple timescales.
  Current values are each the **average companion swing** of that indicator, in that window, at every
  moment over the trailing `FREQUENCY_TEST_LOOKBACK_DAYS` (30) days gold spot itself swung
  `GOLD_SWING_THRESHOLDS[window]` ($5/$10/$15 for 5/10/15 min) — see `frequency_test.py` and
  `docs/frequency-test-thresholds.md` for the full methodology. There is no target event rate to hit;
  `frequency_check_job.py` simply recomputes this average fresh every weekday morning and
  `.github/workflows/frequency_check.yml` merges any change (see Scheduling below), so the numbers above
  are current as of the last successful weekday run, not necessarily what's in this file's git history.
  **Telegram is off for this mechanism**: `config.INTRAHOUR_SWING_SEND_TELEGRAM = False`, so
  `main.poll_once()` still saves every swing alert to the `alerts` table (the Broker's entry rules depend
  on it) but doesn't send it. Each alert message states the window, direction
  (up/down), the swing size, the threshold, and the current price; the `$` vs. no-unit formatting is
  picked per-name via `config.DOLLAR_UNIT_NAMES`, not hardcoded per file.
- `check_sma_crossover` — 20/50-day SMA crossover on gold futures daily closes, no config threshold.
  **Disabled (1 Oct 2026, user request): no longer called from `main.poll_once()`, so no SMA messages reach Telegram.**
- `check_rsi_alerts` — RSI(14) on gold spot only (`RSI_PERIOD`), computed from Twelve Data 15-min
  candles via `data_fetcher.fetch_gold_candles()`/`compute_rsi()` (Wilder's formula, the same helpers
  the dashboard's RSI panel uses). Like `check_sma_crossover`, this is a crossing check (compares the
  two most recent RSI values), not a poll-to-poll or rising-edge-window comparison, so it fires once
  when RSI crosses above `RSI_OVERBOUGHT_THRESHOLD` (70) or below `RSI_OVERSOLD_THRESHOLD` (30), not on
  every poll spent past the threshold. The Telegram message states the RSI value and which threshold it
  crossed, prefixed with a 🟠 (`rules.RSI_ALERT_PREFIX`) rather than the 🟡 gold-price prefix.

**Weekly market open/close notification (`market_hours.py`)**: `check_market_hours_alert()`, called
from `main.poll_once()` before the price fetch (so it still fires even if prices are briefly
unavailable right at the boundary), sends a one-off Telegram message when the market closes for the
week (Friday 5:00 PM ET) and reopens (Sunday 6:00 PM ET) — the standard weekly schedule shared by
XAU/USD and the other intraday indicators (gld/iau/gldm/gdx/gdxj/ring/dxy/us10y), i.e. the daily 5-6 PM
ET settlement break
that simply doesn't reopen until Sunday evening on the week's final session. "ET" here is
`America/New_York`, the same zone the rest of the project already uses (`dashboard.py`'s `DISPLAY_TZ`,
`frequency_check_job.py`) — equivalent to Toronto time, since both share the same UTC offset and DST
transition dates year-round. Checked every poll rather than via a separate cron-job.org-triggered
workflow, so it needs no extra external scheduling setup: the existing 5-minute `poll.yml` cadence
already visits the boundary each side of these two weekly instants, and a `minute < 5` window keeps
each notification firing exactly once.

**Weekend price-fetch skip (`market_hours.is_market_closed()`)**: `poll_once()` calls this right after
`check_market_hours_alert()` above and returns immediately if it's true — added after Twelve Data's
free-tier daily cap started getting exhausted, since `poll.yml` fires every 5 minutes with no
weekday/weekend distinction (unlike `frequency_check.yml`/`ta_forecast.yml`/the two release-watch
workflows, which are already weekday-only), so roughly 49 of every 168 hours (Friday 5pm ET through
Sunday 6pm ET, ~29% of the week) were spending a full poll's worth of API calls — `fetch_gold_spot_price()`
and `fetch_gold_candles()` from Twelve Data, all eight yfinance indicators, and, whenever an open
trade/entry signal would have triggered one, Broker A/B's own Twelve Data candle-scan calls too — on a
market that simply isn't trading and can't have moved. Nothing is lost by skipping: every one of those
instruments (XAU/USD plus gld/iau/gldm/gdx/gdxj/ring/dxy/us10y) shares this same closed window per
`check_market_hours_alert()`'s own docstring, and `inflation`/`financial_stress` (FRED) don't publish
new values on weekends either. Reuses `check_market_hours_alert()`'s own `MARKET_CLOSE_WEEKDAY`/
`MARKET_CLOSE_HOUR`/`MARKET_OPEN_WEEKDAY`/`MARKET_OPEN_HOUR` constants so the two can't drift apart, but
compares on the hour boundary alone (no `minute < 5` narrowing) since this needs to hold true for every
poll across the whole closed window, not fire once like the notification does. An already-open Broker
A/B trade is simply left alone over the weekend — its unrealized P/L is frozen with no price movement to
check against, so skipping the exit-scan calls loses nothing; the next poll after Sunday 6pm ET picks
back up normally. The first post-reopen reading naturally compares against Friday's last saved price,
which is correct — a real weekend gap is exactly the kind of move worth alerting on.

**Overnight Neon compute pause (`market_hours.is_overnight_polling_pause()`)**: added after Neon
compute-hour usage hit 80% of the monthly allowance on the Free plan (whose 5-minute suspend-to-zero
timeout can't be lowered — only a paid plan allows shorter — so a poll every 5 minutes never actually
lets compute idle out between polls). True outside 7:00 AM-5:00 PM Eastern on weekdays (and all weekend) — unlike
`is_market_closed()` above, this is a **deliberate cost-saving pause, not a real market-closed fact**:
gold spot actually trades nearly 24/5, and this window covers real Asian/London session activity, so
some signal genuinely is lost overnight. `poll_job.py` (the cloud one-shot job `poll.yml` actually runs)
checks this — and `is_market_closed()` — *before* calling `storage.init_db()` at all, since
`init_db()`'s `CREATE TABLE IF NOT EXISTS` is itself a Postgres connection that used to run (and wake
compute) on every single cloud poll regardless of market/pause status; `poll_once()` only ever skipped
the price fetch below that, never the `init_db()` call above it. The weekly close/open Telegram
notification (`check_market_hours_alert()`) is called directly in `poll_job.py` in this branch instead
(no DB needed), since it falls inside this window (Friday 5pm/Sunday 6pm ET) and `poll_once()` — which
normally fires it — is skipped entirely here. `main.py`'s own local continuous `BlockingScheduler` loop
is untouched by this (calls `init_db()` once at startup, not per-poll, so it was never the cost driver).

**Candle-scan price source (`price_bars.py`, changed 30 Sep 2026)**: Broker A's exit scan and Broker B's
entry/exit scans no longer use Twelve Data's 1-minute candles. They read 1-minute bid/ask bars from the
FOREX.com demo account (`ForexClient.get_bars()`, `/market/{id}/barhistory`, read-only) because Twelve Data
disagreed with the platform the user actually trades on -- 29 Sep 2026: an 11:47 ET bid high of $4,161.71
(Twelve Data: $4,158.30) crossed a $4,160 take-profit, and a 12:21 ET ask low of exactly $4,150.00 (Twelve
Data: $4,150.44) touched a $4,150.00 support level, and neither was visible to the bot. Prices are
side-correct: a Buy enters on the **ask** and exits on the **bid**, a Sell enters on the bid and exits on the
ask (`broker._find_exit()`, `broker_b._entry_side()`). Any FOREX.com failure (credentials unset, login or
request error) falls back to Twelve Data candles, the old behavior, with a log warning. The live spot price
in the poll, alerts, RSI, dashboard and everything else still come from Twelve Data -- only these scans moved.
The Forex broker (`forex_broker.py`) is untouched.

**Broker A automated paper-trading (`broker.py`)**: `check_broker_trades()`, called from
`main.poll_once()` right after this cycle's alerts are saved, is a fully automated imaginary
buy/sell engine layered on top of the alert mechanisms above — the code
(`broker.py`) and this file are the spec; `.claude/agents/broker.md` only lists the rule names and tables. Currently two mirror-image rules
(`Consensus5of7-buy`/`-sell`): buy 1 troy oz of gold spot when at least 5 of 7 intrahour-swing
indicators (any window) land alerts in the `alerts` table within a trailing 10 minutes in the required
direction — GLD/IAU/GLDM/GDX/GDXJ/RING up, DXY down (sell on the exact opposite, and it's 5-of-7, not
all 7); US10Y is deliberately excluded from this indicator set (still alerted/frequency-tested like
the others, just never consulted for a Broker entry — was included when this rule was
`Consensus6of8`); exit on a **trailing stop** (2 Oct 2026; no fixed take-profit any more -- see "Trailing stop" below) that starts at the $10 stop-loss (`broker.STOP_LOSS_THRESHOLD`; briefly widened to $15 on 29-30 Sep 2026, back to $10; the Telegram `make SL <n>` command overrides it for both brokers -- see below), using a real 1-minute candle scan
(not a single point-in-time price) so a spike that briefly touched $10 and reversed before the next
poll still closes at the true level (`broker._find_exit()`). **There is no TA-bias gate on either engine** -- Broker A's (skip a Buy while the latest forecast reads bearish, a
Sell while bullish) was removed 30 Sep 2026 at the user's request; Broker B never had one. **Two further entry
filters, added 26 Sep 2026** after analyzing a live loss (`Consensus5of7-sell` sold $4,264.94 at
14:06:57 UTC on 25 Sep, the exact poll gold dropped $12.04 in five minutes and RSI(14) alerted "entered
oversold territory" in the same cycle — all 7 of 7 indicators flagged off that single spike, DXY only
barely cleared its own 10-min threshold and had stalled within minutes; price mean-reverted straight
through the $10 stop): `broker._rsi_confirms()` skips a Sell if gold's RSI(14) is already
`<= RSI_OVERSOLD_THRESHOLD` (30), a Buy if already `>= RSI_OVERBOUGHT_THRESHOLD` (70) — the same
computation `broker_b._rsi_confirms()` uses for its two breakout rules, and the exact check that would
have blocked the loss trade (RSI read 30.0 in that same poll); `broker._dxy_confirms()` requires DXY's
own net move over the trailing `DXY_CONFIRM_WINDOW_MINUTES` (15) to independently clear its own
calibrated 15-min companion-swing threshold in the trade's favor, since Consensus5of7 only needs 5 of 7
indicators to flag on any of their own windows — DXY might not have flagged at all, or only on a thin
blip (as happened in the loss trade: barely cleared its 10-min threshold, then stalled). This is
**stricter** than `broker_b._dxy_confirms()`, which only blocks a clear *opposing* move — Broker A
requires genuine confirmation, since DXY here is just one of seven alert sources rather than Broker B's
dedicated fade signal. Both fail open on missing/insufficient data. A block from either sends a deduplicated Telegram notice (🔵⛔,
`broker._notify_blocked()`, `storage.record_broker_a_blocked_if_new()`, `broker_a_blocked` table, keyed
on `(rule_name, reasons, since_ts)` where `since_ts` is Broker A's own entry watermark since there's no
forecast row to scope by here) — since 30 Sep 2026 a new **trading-hours window** (7am-5pm ET weekdays, `broker._within_entry_window()`,
shared with Broker B) also send this notice; an already-open-trade skip still stays unlogged beyond the GitHub Actions run log. **A blocked signal is never opened later (30 Sep 2026)**: a signal that any of these filters blocks has its alerts consumed (`broker_a_blocked.signal_ts` = the newest alert behind it, `storage.get_last_blocked_signal_ts_a()`; alerts at or before the later of that and the last trade's open time are ignored), so once the block clears a poll or two later it isn't opened off the same still-fresh alerts -- a fresh 5-of-7 consensus is needed. The blocked-notice dedup floor (`since_ts`) advances with it, so the next blocked signal notifies again. Trade state lives in a Postgres `trades` table (mirrors
`readings`/`alerts` — required since `poll_job.py` is a stateless one-shot run each cloud poll, so
in-memory state can't survive between polls); only one trade open at a time, and a fresh entry only
considers alerts newer than the last trade's open time so a stale alert can't retrigger. Every
open/close sends a Telegram message (`notifier.send_telegram_message`), prefixed with a 🔵
(`broker.TRADE_ALERT_PREFIX`) and labeled "BROKER A" (distinguishing it from Broker B below, and from
XAU/USD price alerts' 🟡 prefix, `rules.XAUUSD_ALERT_PREFIX`) in the chat. The open message's "Trigger:"
line names only the flagging indicators (`broker._triggering_names()`, e.g. "GLD, GDX, GDXJ, RING,
DXY") — deliberately no prices/swing sizes/thresholds, to keep the message short. The full detail
(`broker._triggering_text()`) still goes into the `trades` row's `triggering_alerts` column for the
Broker subagent's later analysis; only the Telegram message is trimmed. Every open/close message names the trade by its table id (`BROKER A #7`, `BROKER B #36` --
`insert_trade()`/`insert_trade_b()` return it; the Telegram-command Worker does the same via `RETURNING id`), so a
conversation can refer to a trade unambiguously; ids are per broker, so always read it with the broker letter. Every open/close message also
ends with a `Filled: <date> <time> <tz>` line (`broker._format_ts()`, ET via the same `DISPLAY_TZ`
convention `dashboard.py`/`ta_forecast_job.py` use) stating `open_ts`/`exit_ts` exactly — added 25 Sep
2026 because a poll only runs every 5 minutes, so the Telegram message can arrive several minutes
after the real crossing it reports (most visibly on a close, whose `exit_ts` comes from the 1-minute
candle scan rather than "now"); the message now states the real tick time instead of leaving the
reader to assume it means "just now." Shared by both engines — `broker_b.py` imports `_format_ts()`
alongside `_find_exit()`/`_result_marker()` so the format can't drift between them. Close messages add
a second marker right after the broker's own: 🟢 for a profit, 🔴 for a loss (`broker._result_marker()`)
— so an open is `🔵`, a close is `🔵🟢`/`🔵🔴`. Broker A uses circles only; Broker B squares only. Deliberately no
markdown/doc log of trades — the `trades` table (`id`, `rule_name`, `trade_type`, `entry_price`,
`open_ts`, `triggering_alerts`, `exit_price`, `close_ts`, `pnl`, `status`) is the only record, so a
trade never requires a repo commit; `poll.yml` doesn't need write access to the repo for this reason.

**ADX entry filters (added 1 Oct 2026, both brokers)**: ADX(14) on gold's 15-min candles (one candle fetch shared
with RSI, `data_fetcher.fetch_gold_rsi_adx()`; `config.ADX_TRENDING_THRESHOLD` 25, `ADX_CHOP_THRESHOLD` 20 --
textbook cutoffs, to be calibrated from the `adx14` in `entry_context`). Broker A: `_adx_confirms()` blocks a
Consensus5of7 entry when ADX < 20. **REVERTED 14 Dec 2026 (user, after the 12 Dec scorecard: Broker F -$44.22 on 22 trades since 30 Nov, below the -$40 line): `config.FADE_LOW_ADX_BLOCK = False` switches the low-ADX fade block off again and a `block_rules` row restores `adx_trending` 28; fades are back to the pre-29 Nov filters.** Decision 29 Nov 2026 (user, after the full study rerun): Broker B/F fades were blocked at ADX < `adx_chop` (20) too, like the breakouts (ADX < 20 fades: 41 trades, -$142), and the high-ADX fade block is switched off by a `block_rules` row with `adx_trending` 99 (blocked fades at high ADX replayed +$90). Kill criterion in `docs/studies.md` ("Decisions of 29 Nov 2026").** Previously: Broker B: `_adx_confirms()` blocks the fade rules (`TA-Zone-*`) when ADX >= 25 **and ADX is still rising** (6 Oct 2026: ADX above the previous 15-min candle's, `data_fetcher.gold_adx_rising_from_candles()`; a strong but fading ADX lets the fade through. A +DI/-DI direction version was tried and dropped the same day: a fade enters after price ran into the level, so it nearly always read as "against". `start BRA` replays it via `Event.adx_rising`)
and the breakout rules (`TA-Breakout-*`) when ADX < 20. Both brokers' `_rsi_confirms()` used to waive their RSI
exhaustion block when ADX >= 25; **that waiver was removed 6 Oct 2026** (Broker B #45 bought a breakout at RSI 80 / ADX 34, closed by hand) -- an overbought RSI always blocks a Buy, oversold a Sell. Each block goes through the existing deduplicated blocked-entry Telegram notice
(Broker A `_notify_blocked()`, Broker B `_notify_blocked()`), with a fixed dedup category and the live ADX only in
the message text; unknown ADX fails open (RSI block stays on). Blocked touches/signals are consumed as before.

**Volatility + fade-RSI gates (Broker B, added 3 Oct 2026)**: after Friday 2 Oct's end-of-day review (5 trades, 1 win, -$30; ATR(14) was $11-13
on all five, both fade-sells at RSI >= ~69 lost), `broker_b._atr_confirms()` blocks all four rules when ATR(14) on gold's 15-min candles is >=
`config.ATR_HIGH_VOLATILITY_THRESHOLD` ($12), and `_rsi_confirms()` now also blocks `TA-Zone-sell` at RSI >= `FADE_RSI_OVERBOUGHT_THRESHOLD` (68) /
`TA-Zone-buy` at RSI <= `FADE_RSI_OVERSOLD_THRESHOLD` (32) (no ADX waiver). One candle fetch now
supplies RSI/ADX/ATR (`data_fetcher.fetch_gold_rsi_adx_atr()`; Broker A still uses the RSI/ADX wrapper). Every block sends the usual deduplicated ⛔
Telegram notice naming the level and the live reading. Broker A is unaffected. Cutoffs are hand-picked from 15 trades -- calibrate from
`entry_context` (`rsi14`, `atr14`) or `start SLA`.
**Spike gate (live since 8 Oct 2026, Broker B, split fade/breakout)**: `broker_b._spike_confirms()` blocks an entry when the last 15 one-minute bars' entry-side high-low range
(`_entry_range()`, the same number as `entry_context.range_15m_bid/ask`; fewer than 10 bars or no ATR fails open) is >= `spike_fade` x ATR(14) for the fade rules (`TA-Zone-*`, default
`config.SPIKE_FADE_ATR_MULTIPLE` 3.0 since 4 Nov 2026 (user approved; plus a fade-only dollar ceiling `SPIKE_FADE_RANGE_MAX_DOLLARS` (lowered $16 -> $10 on 30 Dec 2026, see "Fade ceiling and level-flip block" below), breakouts keep `SPIKE_RANGE_MAX_DOLLARS` $10; before that 2.0 from 31 Oct, set by the studies review (a `block_rules` row, source `manual`, set it live; 3.0 had been raised from 2.5 on 9 Oct 2026 after a 2.59x support fade that bounced +$13 was blocked -- the 31 Oct replay found fades at 2.0x+ lose, so the 9 Oct reason no longer holds; see `docs/studies-25-plus.md`). `start BRA` may move it from 2.0 by one grid step per run) or >= `spike_breakout` x ATR(14) for the breakout rules (default `SPIKE_BREAKOUT_ATR_MULTIPLE` 2.0). ATR lags a sudden spike (B #48: range 12.5 vs ATR 6.08);
fades get the looser multiple because they enter after a run into the level and bet on the reversal (a blanket 2.0x would have blocked winning fades B #44/#41), breakouts follow the move.
Replay of the 35 closed trades on 8 Oct: split 2.5/2.0 blocks 5 trades (-$51.14, no winners), +$25.75 -> +$76.89 -- hand-picked from that small sample, so treat the values as a start. Both multiples live in
`block_rules` (`spike_fade`, `spike_breakout`; nullable columns added by `init_db()`, which also appends a row with the defaults when the gate first goes in, so the dashboard can show older runs as off) and `start BRA` tunes them
(`Event.range_15m`, measured by `block_rules_analysis_job.range_15m_at()` from the 1-minute bars it already fetches, FOREX.com bid/ask else Twelve Data mid, ending at the event time rather than the poll). A spike block sends the usual deduplicated
⛔ notice (category "recent spike ...") and consumes the touch like the other filters; `get_broker_b_blocked_touches()` includes it so BRA can judge loosening it. `python spike_gate_replay.py` is the quick trades-only replay (it cannot see touches the gate itself blocked).

**Bias/ADX shadow flag (23 Oct 2026, LOG ONLY, Broker B and Broker F, study 26 in `docs/studies-25-plus.md`)**: `entry_context.shadow_bias_adx()` adds `shadow_bias_adx` (true/false) to the `entry_context` of every `TA-Zone-*` fade at entry: true when the fade is against the TA `bias_score` (a buy with a negative score, a sell with a positive one) by at least `config.SHADOW_BIAS_ADX_MIN_BIAS` (4) and ADX(14) is at least `SHADOW_BIAS_ADX_MIN_ADX` (25). No key when the bias or ADX is missing, and breakouts never get it. It blocks nothing, sends nothing and no gate, BRA, SLA or review reads it; `broker_b.check_broker_b_trades()` and `forex_watcher._try_open()` just add it. Purpose: after about 20 flagged trades (review reminder 31 Oct 2026) compare flagged and unflagged fades and decide whether to turn it into a real block.

**Quiet-market shadow flag (2 Nov 2026, LOG ONLY, Broker B and Broker F, every rule, study 35 in `docs/studies-25-plus.md`)**: `entry_context.shadow_quiet_market()` adds `shadow_quiet_market` (true/false) to the `entry_context` of every Broker B and Broker F trade at entry: true when ATR(14, 15-min) is below `config.SHADOW_QUIET_MAX_ATR` ($6) **and** ADX(14) is below `SHADOW_QUIET_MAX_ADX` (20). No key when either is missing; Telegram-opened trades have no context. It blocks nothing, changes no stop or trail, sends nothing, and no gate, BRA, SLA or review reads it; `broker_b.check_broker_b_trades()` and `forex_watcher._try_open()` just add it. Purpose: study 35's replay suggested that in such a market activating the trail at +$10 instead of +$3 (and, separately, a $12-15 trail after +$20) would have helped (#48), but on about 8 trades picked from about 70 variants. At the monthly combined review (last Saturday; 28 Nov 2026) compare flagged trades under the live 3/10 rule with what the +$10 activation would have done (replay on these trades, not the 136 of study 35); build the real rule only if it still wins.

**Stretched shadow flag (4 Nov 2026, LOG ONLY, Broker B and Broker F, every rule, study 39 in `docs/studies-25-plus.md`)**: `entry_context.shadow_stretched(trade_type, price)` adds `bb20_pos_1h` (price vs the 1h Bollinger band (20, 2); +1 = on the upper band), `ext_sma20_1h_pct` (% from the 1h SMA20) and `shadow_stretched` (true for a Buy at `bb20_pos_1h >= config.SHADOW_STRETCHED_BB_POS` (1.0) or `ext >= SHADOW_STRETCHED_EXT_PCT` (2.0), a Sell at the mirror image) to every trade's `entry_context`, from one extra Twelve Data 1h call per entry. Nothing is added if the candles can't be read. It blocks nothing, changes no stop or trail, sends nothing, and no gate, BRA, SLA or review reads it; `broker_b.check_broker_b_trades()` and `forex_watcher._try_open()` just add it. Judged at the 28 Nov combined review (study 39); the Fibonacci levels above are study 38.

**Candle-pattern shadow flag (12 Nov 2026, LOG ONLY, Broker B and Broker F, every rule, study 43 in `docs/studies-25-plus.md`)**: `entry_context.shadow_candle_pattern()` (patterns in `candle_patterns.py`, pure Python; engulfing matches TA-Lib, the others are own definitions) adds `candle_15m`, `candle_15m_prev` and `shadow_candle_support` (true when either of the last two closed 15-min candles points the trade's way) to every trade's `entry_context`, from one extra Twelve Data call per entry. Blocks nothing, sends nothing, no gate, BRA, SLA or review reads it; `broker_b.check_broker_b_trades()` and `forex_watcher._try_open()` just add it. A 52-day edge check found no pattern with t above 1.6 (`python candle_pattern_study.py --edge`). Judged at the 28 Nov combined review with `--trades` / `candle_pattern_study.yml`.

**Broker A is excluded from every study (user rule, 3 Nov 2026), with one exception: study 44 (25 Nov 2026, the user's request, part of the 28 Nov combined review) reads Broker A's trades, signals and `broker_a_blocked` rows to see how its block rules, above all the DXY confirmation on `Consensus5of7`, could be changed (`docs/studies-25-plus.md`); apart from that study** no study, replay, analysis or recorded total reads Broker A's trades, signals or blocked entries, and Broker A's results never feed a setting (`storage.get_closed_trades_for_analysis()`, used by `start SLA` / `start BRA`, reads Broker F's live trades only since 4 Nov 2026). Broker B and Broker F share the same rules; a study of Broker K uses Broker K's own trades only. Broker A itself still trades.

**Standing "monthly combined review" workflow (set 2 Nov 2026)**: on the **last Saturday of every month** (first: 28 Nov 2026) studies 25 and up in `docs/studies-25-plus.md` (25, 26, 27, 28, 35, 36, 37, 38, 39, 40, 41, 42, 44 and any later ones; 44 = Broker A's blocked signals and DXY gate, the one study that reads Broker A; 42 reads all Broker F daily reviews (saved in `broker_daily_reviews`; also check `broker_f_daily_reviews`) together: all their good points, bad points and fixes, and what repeats) are rerun **together** as one study with one result, on one shared data set and one replay engine, never as separate studies on separate dates; studies 1-24 are not part of it. The item list and the method are in `docs/studies.md` under "Open / to repeat"; the results go to `docs/studies-25-plus.md`. **Studies use Broker F only (user rule, 2 Nov 2026)**: Broker B and Broker F traded the same levels, so every study, replay and recorded total from now on uses Broker F's live trades (`forex_b_trades`) alone and never Broker B's closed trades, which avoids counting a level twice; no pair matching is needed. Study 36 (Broker K's settings, `python broker_k_study.py`) is the exception to the Broker-F-only rule because Broker K is its own engine with its own table (`broker_k_trades`). Earlier studies (1-35) are not redone. The review is observation only: it changes no rule or setting without the user's approval, and its results go into `docs/studies.md` on a branch and PR.

**Block rules analysis (BRA, 4 Oct 2026, Broker B)**: the DXY / ADX / RSI / ATR / spike entry-filter values now live in a Postgres `block_rules` table
(`block_rules.py`; append-only, newest row = active; `init_db()` creates it and seeds the first row, `source = 'seed'`, from `config.py`), and
`broker_b.check_broker_b_trades()` reads it once per poll (`block_rules.get_block_rules()`), falling back to `config.py` per value if the table
is missing/empty/unreadable. The Telegram command `start block rules analysis` / `start BRA` dispatches `.github/workflows/block_rules_analysis.yml`
-> `block_rules_analysis_job.py`, which replays every touch (Broker F's closed live trades since 4 Nov 2026, plus touches blocked by these filters, from `broker_b_blocked`)
against candidate values with `block_rules_analysis.py` (the real gate functions, the live exit rule, the current stop/trail settings), **applies
the result by writing a new `block_rules` row** (every run writes one, changed or not) and sends a report. Guards: each rule moves at most one grid step per run, and switching a block off needs twice the usual margin. **Since 4 Nov 2026 the spike gate is tuned as two separate 2-D units, fades and breakouts, each searching its ATR multiple (`spike_fade` / `spike_breakout`) and its dollar ceiling (`spike_fade_ceiling` / `spike_breakout_ceiling`, nullable `block_rules` columns, config defaults $16 / $10) together; Broker B only.** Unlike `start SLA` it applies its advice
itself; there is no `make` command for these values. `config.py`'s constants are the defaults/fallback and are never edited by BRA; the dashboard's
entry-rules block shows the rules in force at each forecast run's time. Broker A keeps its own constants. Method/limits: `docs/block-rules-analysis.md`.

**Broker K (`broker_k.py`, `broker_k_trades` table, 22 Oct 2026) -- independent RSI/ADX/ATR trend-follower, paper only.** Called from `main.poll_once()` (own `try/except`) with the poll's own 15-min candle frame, so it adds no candle call. Sees no alerts, TA levels, `block_rules`, stop/trail settings or DXY, and, since 27 Oct 2026 (user request), **obeys `stop trading` / `start trading` / scheduled pauses** like the others (`K` is in the Worker's `BROKER_LETTERS`, so a command with no broker name now covers A, B, F and K; `broker_k.check_broker_k_trades()` calls `trading_control.trading_pause_reason(now, "K")`, closes an open trade at spot with `exit_reason` `Stop`, and opens nothing while paused; the Worker closes it immediately via `closeBrokerK()`). Entry (8am-5pm ET weekdays since 26 Dec 2026 (`config.K_ENTRY_START_HOUR`, user decision after the study 36 rerun: 7 AM entries lost $69.57 on 10 live trades and $34.70 on 11 replayed; was 7am), one trade at a time, no cooldown): ADX(14) >= `K_ADX_MIN` (35), ATR(14) in [`K_ATR_MIN` $3, `K_ATR_MAX` $12], RSI(14) in [50, 70] -> `Trend-buy`, [30, 50] -> `Trend-sell`; fills at the FOREX.com ask/bid (Twelve Data spot if unreachable). Exit: fixed `K_TAKE_PROFIT` $12 / `K_STOP_LOSS` $8 / `K_TIME_STOP_MINUTES` 60, scanned on side-correct 1-minute bars like Broker A/B (stop wins a same-bar tie; a trade left open past the 5pm poll cutoff is closed retroactively the next morning). Telegram `🟫 BROKER K #n` (closes `🟫🟩`/`🟫🟥`); the table has `exit_reason` (`TP`/`SL`/`Time`), `entry_context` and `exit_context` (RSI/ADX/ATR). The dashboard's Recent Trades and P&L line include K, and the Telegram `broker status` reply ends with a Broker K block (market/hours state, open trade, latest ADX/RSI/ATR and whether it is an entry signal; the Worker mirrors the entry rule in `brokerKSignal()`, so keep it in step with `config.K_*`; K is in `BROKER_LETTERS`, so it is in the `stop trading` scope). The constants come from `python broker_k_backtest.py --study wide` (6 weeks of 1-minute bars: the "very small" $2-6 limits and pullback entries lost after spread; strong-trend + wider limits was positive in 6 of 7 weeks, ~65 trades, hand-picked from that small sample -- judge it on the live paper record). SLA/BRA/the end-of-day review do not read K's trades. Details, findings and limits: `docs/broker-k.md`. **Study 36 (3 Nov 2026, `broker_k_study.py`, part of the monthly combined review):** the current rule replays at +$47.9 on 81 trades but t = 0.63 and the result flips sign above a ~$1.00-1.20 spread; no entry/exit setting beat it stably and none was changed. At the user's request (3 Nov 2026) two protections went live: `config.K_MAX_SPREAD` ($1.50: no entry when the live bid-ask spread is wider; unknown spread fails open) and `K_PAUSE_AFTER_STOPS` 2 / `K_PAUSE_MINUTES` 30 (after two consecutive stop-loss closes, no new entry for 30 minutes; `storage.get_last_closed_trades_k()`, `broker_k.stop_streak_pause_until()`; the close message and the Worker's `broker status` mention the pause, `kStreakPauseUntil()` mirrors it, so keep `K_PAUSE_*` in step). The pause costs about $10 in the replay (it is a risk limit); the cap cannot be replayed.

**Broker R (`broker_r.py`, `ta_short.py`, `broker_r_view.py`; tables `broker_r_trades`, `ta_short_forecasts`; 5 Nov 2026) -- short-range fade paper broker.** **STOPPED 14 Dec 2026 (user decision after the 12 Dec scorecard: R paper -$154.30 on 163 trades since 30 Nov, -$164 on 305 since 12 Oct): `config.R_ENABLED = False` -- no new R entries (`forex_r.entry_possible()` / `entry_ok()` are False), no half-hourly short-range TA (`main.poll_once()`), an R trade still open is managed to its close; R's history stays in the database and on the dashboard, and R is out of the P&L totals on both pages (R live's old trades still count). To restart R set `R_ENABLED = True`.** Broker B's fade logic on much tighter levels, by the user's design: (1) its **own half-hourly short-range TA** (`ta_short.maybe_run()`, called from `main.poll_once()` -- no cron-job.org entry; writes a row when the current ET :00/:30 slot, 7am-5pm weekdays, has none; one 5-min Twelve Data candle call per run; not sent to Telegram) whose only levels -- exactly one resistance and one support, the nearest ones, and the only two its chart shows -- are the nearest resistance/support `config.R_LEVEL_MIN_DISTANCE`-`R_LEVEL_MAX_DISTANCE` ($3-$10) from price (5-min swings, last-hour and day high/low, round $10 / $5 numbers, so a level always exists each side); (2) **fades only** (`R-Fade-sell` / `R-Fade-buy`), no breakouts; (3) **its own stop rule, no take-profit (17 Nov 2026, replacing the fixed +$5/-$5)**: the stop starts at -`R_STOP_LOSS` ($5); once the best profit reaches +`R_LOCK_PROFIT` ($5) it moves to +$5 and never goes below it; from +$10 of best profit upward it trails `R_TRAIL_DISTANCE` ($5) behind the best price (`broker_r.stop_profit()` / `scan_trail()`, judged on every tick, evaluated against the stop as it stood before that tick can raise the best price, exit at the stop level), so a trade that reaches +$5 can no longer close below +$5; no time stop, `make SL` / `make trail` do not touch it; (4) **no entry filters** (no DXY/RSI/ADX/ATR/spike, no BRA `block_rules`, no bias gate) -- only the 7am-5pm ET window and `stop trading` / pauses (reached through the global/no-name state; the Worker does not name R). It reuses Broker B's `_scan_zone_entry()` (fresh approach + exact-level fill, touch older than 7 min never filled), trades a level at most `R_MAX_TRADES_PER_LEVEL` (2) times per forecast row (a stop-out retires it), only uses a forecast younger than `R_TA_FORECAST_MAX_AGE_MINUTES` (40) from today. Telegram `🟧 BROKER R #n` (closes `🟧🟩`/`🟧🟥`). Dashboard: the separate "Short TA (R)" page was removed on 10 Nov 2026 -- Broker R's run is drawn beside Broker B/F's on the main page (`compare_diagram.py`, chosen with the "Broker R analysis" dropdown) and its trades table sits under the forecast section (`broker_r_view.py`); Broker R is also a column on the Weekly P&L page, and a row in the main page's P&L table (5 Nov 2026: Total of F + K + R live + A on top (B is left out: same rules as F), then F, R paper, R live, K -- K last since 9 Nov 2026; since 16 Nov 2026 R is split into a paper and a live row by `broker_r_trades.mode` and only R live is added to the total -- since 3 Dec 2026 R paper was added too (R live is deactivated) and removed again 14 Dec 2026 (R stopped trading); `load_broker_pnl_for_date()`). The Telegram `broker status` reply ends with a Broker R block (trading state, open trade, the latest short-range sell/buy levels and their age, a warning once they are older than 40 min; `brokerRStatusLines()` in the Worker mirrors `R_TA_FORECAST_MAX_AGE_MINUTES` and the stop rule's numbers, so keep it in step (redeploy the Worker with `wrangler deploy` after changing it)); R is deliberately not in the Worker's `BROKER_LETTERS`, so `stop trading` scope and named commands are unchanged. SLA/BRA/reviews/studies do not read it; `docs/broker-r.md`. **Tick-level, inside the Broker F watcher (16 Nov 2026):** Broker R no longer trades in the 5-minute poll (`check_broker_r_trades()` is gone; `main.poll_once()` only runs `ta_short` and `resolve_shadow_exits()`). `forex_r.RTickTrader` runs in `forex_watcher.Watcher.step()` right after Broker F, on the same live bid/ask stream and the same Postgres lease (so one process trades both and "does F have a trade" is answered in memory); it uses `broker_b._scan_zone_entry()` on tick frames (a touch older than 15 s is dropped, a stale feed judges nothing), fills at the live entry-side tick (paper) or the real fill (live), and judges the stop rule above on every tick for paper trades. On activation a still-open paper trade is first checked against 1-minute bars (left open overnight / across a handover). The watcher stays alive while R could trade or holds a trade. **R live is switched off (29 Nov 2026, user decision: R live 147 trades -$110.84, paper -$19.92): `config.R_LIVE_ENABLED = False` makes `broker_r.forex_mode()` return `paper` whatever `FOREX_R_MODE` says; R keeps trading as paper. Re-enable only by setting it True and `FOREX_R_MODE=live`; review 12 Dec 2026 (delete R if paper is still <= $0).** **FOREX.com demo orders (off by default):** with the repo variable `FOREX_R_MODE=live` (`forex_watch.yml` passes it; unset = `paper`) R's entries are real market orders on the FOREX.com demo account (`broker_r.choose_venue()` / `open_trade_r()`), with a **stop-only** platform order attached at fill - `R_STOP_LOSS` (`ForexClient.attach_stop()`; no take-profit order) that `manage_live_trade()` (every 3 s) moves up to the trailing level (`ForexClient.move_stop()`, only when at least $0.50 better; `move_stop`/`cancel_order` are the calls `forex_live_check.py` verifies), and records the close from forex.com's trade history (`stop trading` closes it at market; a missing stop is re-attached, else the price is judged here). The watcher also judges the stop on every tick itself and closes at market at once if it was crossed between two platform checks, so protection does not depend on the platform stop having been moved in time. **Only while Broker F has no open trade (any mode) and the account shows no other XAU/USD position**; otherwise -- or if forex.com is unreachable or the order is rejected/uncertain -- the trade opens as paper at the live tick and Telegram says "Paper only -- not on Forex because ..." (e.g. "Broker F already has a trade"; `entry_context.not_on_forex`). `broker_r_trades` gained `mode` ('paper'/'live'), `forex_order_id`, `forex_close_order_id`; `forex_broker._reconcile` and `forex_watcher._live_ready()` know R's order ids. **Orphan R rows (23 Nov 2026):** live R #203 stayed `Open` after its platform stop fired (a handover overlap let a second process open paper #204 seven seconds later, so #203 was never tracked) and blocked every Broker F entry. Fixes: `broker_r.reconcile_if_gone()` closes a live R row whose position is gone from forex.com (history close price); `forex_watcher._place_entry()` calls it before refusing; `RTickTrader._sweep_orphans()` (every 60 s) reconciles/adopts any Open R row it does not track; `_check_entry()` re-reads the DB and never opens a second open R row. **Broker F has priority (16 Nov 2026):** when an F entry has passed its gates (and for Telegram `buy/sell broker F`), `RTickTrader.close_for_broker_f()` first closes any open R trade on the spot, live (market close, TP/SL cancelled, `broker_r.close_live_now()`) or paper (at the live tick), in profit or loss, `exit_reason` `Priority`; only then does F open. If a live R close is not confirmed, F does not open (both share one account, an opposite order could net against the other position); `forex_watcher._place_entry()` still refuses while an R live trade is open as a backstop. R may then open again, as paper, while F holds its trade. Messages: `🟧 BROKER R (Forex demo) #n` live, `BROKER R (paper)` when it fell back. `python broker_r_tp_sl_study.py` (6 Nov 2026) is the read-only fixed TP/SL grid replay of R's real entries (it models the old fixed +$5/-$5 exit, not the trailing rule of 17 Nov 2026, so its "live" baseline no longer equals the live exit); it changes nothing. **Shadow +$7/-$4 exit (6 Nov 2026, LOG ONLY, study 41 in `docs/studies-25-plus.md`):** `broker_r.resolve_shadow_exits()` (own `try/except` in `main.poll_once()`) scores `config.R_SHADOW_TAKE_PROFIT` (7) / `R_SHADOW_STOP_LOSS` (4) on every R trade, open or closed, into `broker_r_trades.shadow_exit` (JSONB, added by `init_db()`), on the same side-correct 1-minute bars, stop wins a tie, `EOD` at 5 PM ET; it trades nothing, sends nothing and the live exit ignores it. `python broker_r_tp_sl_study.py --shadow` compares live against shadow; judged at the 28 Nov combined review.

**Entry context on every trade (`entry_context.py`, added 30 Sep 2026)**: each Broker A / Broker B trade now stores a
JSONB snapshot of the conditions at entry (`trades.entry_context` / `broker_b_trades.entry_context`, added by
`init_db()`): ET hour/minute/weekday, RSI(14), DXY's net 15-min change and its threshold, the latest forecast's
bias score/label/session/id, the bid-ask spread and the last 15 one-minute bars' bid/ask range, plus per-broker
extras (Broker A: the flagging indicators and the signal price; Broker B: the scenario, trigger price, spot at the
poll, minutes between the touch and the poll that acted on it, and the distance to the next resistance/support
zone). It is descriptive only -- nothing gates, changes or delays a trade -- and every field is best-effort (a
failed fetch leaves it out, never raises). Purpose: judge which rules and conditions actually work without
re-deriving them afterward, e.g. `SELECT rule_name, (entry_context->>'rsi14')::float, pnl FROM broker_b_trades`.
Trades from before this, and Telegram-opened ones, have a NULL context. **Exit context (12 Oct 2026)**: when a Broker A / Broker B / Broker F trade closes through the poll or the watcher, `exit_context` (JSONB, same tables, added by `init_db()`) stores `rsi14`, `adx14`, `atr14`, `adx_rising` (live forming 15-min candle), `hour_et` and `held_minutes` (`entry_context.build_exit_context()`; best-effort, never raises, one extra candle fetch per close). Descriptive only -- added so an RSI/ADX-keyed exit rule (e.g. tighten a breakout's stop when RSI goes oversold while ADX is weak; an 11-trade backtest was inconclusive) can be judged on real trades later. Trades closed by the Telegram Worker have a NULL exit context.

**Broker B automated paper-trading (`broker_b.py`)**: `check_broker_b_trades()`, also called from
`main.poll_once()` (right after Broker A, wrapped in its own `try/except` so a problem here can't
break the rest of the poll) — a second, fully independent imaginary buy/sell engine, this one trading
the **latest** `ta_forecasts` row's price zones instead of Broker A's alert-consensus signal. The code
(`broker_b.py`) and this file are the spec. **Trades all four** of the
forecast's scenarios, not just the two fade zones — `sell_resistance`/`buy_support` (`TA-Zone-sell`/
`TA-Zone-buy`) *and* their mirrored breakout scenarios `bull_breakout`/`bear_breakdown`
(`TA-Breakout-buy`/`TA-Breakout-sell`), each entering the moment a real 1-minute candle actually
reaches the level (same candle-scan technique as Broker A's exit, applied to an entry instead —
`broker_b._scan_zone_entry()`), at that exact level price — the price a resting order would have
filled at — rather than at whatever the live spot price is when the poll notices. (A $2 entry
tolerance was added 24 Sep 2026 to cover the routine $1–2 gap between Twelve Data and a broker
platform's feed, then removed the next day at the user's request; back to an exact touch.)
Candles at or before the last Broker B trade's close, **and** at or before the current forecast row's
own `ts`, are ignored (`storage.get_last_close_ts_b()`, `ta_forecasts.ts`) — needed for the re-arm rule
below, and (the `ts` guard, fixed 25 Sep 2026) to stop a brand-new forecast whose levels happen to land
on a price the market already touched minutes earlier from retroactively opening a trade timestamped
before that forecast even existed. Observed live: the Midday forecast (ts 16:00:39 UTC) landed with a
`buy_support` zone at $4,283.21 that gold had already touched at 15:43 UTC, 17 minutes earlier, and
`TA-Zone-buy` opened citing that forecast with an `open_ts` stamped before it was generated. The two fade rules are
invalidated (no trade) if price already broke the zone's far side (the scenario's `stop`)
before/without a clean touch; the two breakout rules have no such invalidation, since crossing the
trigger is the entire signal. **Deliberately applies no TA-bias gate** — Broker B trades whichever of the four levels price actually reaches, buy or sell, regardless of
what the forecast's overall bias score says (this bias check and the breakout scenarios were both
added/removed at the user's explicit request; the TA bias gate was removed from Broker A on 30 Sep 2026). Fires **up to `MAX_TRADES_PER_LEVEL` (2) times per (forecast row, rule), re-arming only after a
win**: `storage.trade_b_level_history()` returns that level's trade count and whether any was stopped
out, and the first stop-out retires the rule for that forecast row (the level broke; a fade stopped out
above resistance would otherwise re-enter at once), until the next `ta_forecast_job.py` run supplies
fresh levels. **Every new TA run re-arms all four levels with a fresh budget, even a level whose price is unchanged (15 Oct 2026, replacing the 6 Oct carry-over; `trade_b_level_history()` counts only trades under that forecast row)**: the earlier carry-over silently retired Broker F's 4158 `TA-Zone-sell` after two trades across TA1 and TA2. **Every entry (first or re-arm, all four rules) only counts a touch after price is actually seen on the
approach side of the trigger first** (`_scan_zone_entry()`; extended from re-arms only on 29 Sep 2026) — fixed 25 Sep 2026 after `TA-Breakout-buy` opened three "Buy @ $4293.21" trades
within ~30 minutes even though real price never dropped back below $4293.21 after the first one closed;
without the retreat check, a level that broke out and kept running had every later candle's high/low
still trivially satisfy "touched," so each poll opened another phantom trade at the same stale price. A
level price was already past when the forecast landed waits for a retreat and a fresh approach.
Still only **one Broker B position open at a time, across all four rules** —
a rule can't fire while any other already has an open trade. When more than one rule's level is touched
within the same poll's candle window, whichever was reached earliest chronologically wins **and passes
its entry filters**; a touch that fails one is skipped in favor of the next-earliest touch, not treated
as blocking the whole poll.

**A blocked touch is never filled later (fixed 30 Sep 2026)**: when a filter (DXY, RSI, trading hours) blocks a
touch, that touch's time is stored (`broker_b_blocked.touch_ts`, `storage.get_last_blocked_touch_ts_b()`) and
the entry scan skips every candle at or before it for that rule, so the level needs a fresh approach and
touch. Before this, the 20-minute candle lookback re-found the same touch on the next poll and opened it once
the filter cleared, at the stale trigger price and time -- observed live 29 Sep 2026: `TA-Breakout-buy`'s 16:40
ET touch was blocked at 16:46 (RSI 70.9), then opened at 16:51 stamped 16:40.

**Blocked touches are consumed in full, and stale touches are never filled (fixed 30 Sep 2026, second pass)**: the fix above
consumed only the *first* touch a blocked poll found. A level chopping around its trigger touches nearly every minute, so
that left a backlog that later polls worked through one per poll, and the first poll where the filters cleared filled a
touch ~20 minutes old -- observed live: `TA-Breakout-buy` (level $4,212.03) blocked at 8:36-9:01 ET by RSI/ADX, then opened
at 9:04 stamped 8:44. Now (1) any block or too-old touch consumes every bar that poll already saw
(`consumed_through` in `check_broker_b_trades()`, stored as `broker_b_blocked.touch_ts`), so only a genuinely new touch can
trade; and (2) a touch older than `broker_b.ENTRY_MAX_TOUCH_AGE_MINUTES` (7) when noticed is never filled -- it sends a
one-time ⛔ notice ("touched N min ago ... not filled retroactively") and is consumed the same way.

**Three entry filters (added 25 Sep 2026, gate fresh entries only — never exits)**, after a live double
loss (`TA-Zone-sell` sold $4,283.21 resistance at 9:01pm ET while DXY was already sliding — a real
tailwind, not a fakeout — so price ran through the zone to $4,295.53, stopping that short out, and the
immediate `TA-Breakout-buy` then also stopped out on the round-trip back down, all inside the 9-11pm ET
window, the day's thinnest-liquidity stretch): (1) **trading hours** — no new entry outside
`broker_b.ENTRY_WINDOW_START_ET`-`ENTRY_WINDOW_END_ET` (7am-5pm America/New_York, weekdays; formerly 8am-4pm, the
NY cash close) — both incident trades fired at 9pm ET, so this alone would have blocked both; (2)
**DXY confirmation** (`broker_b._dxy_confirms()`) — a Buy is skipped if DXY has risen, a Sell skipped
if DXY has fallen, by at least its own calibrated 15-min companion-swing threshold
(`config.INTRAHOUR_SWING_ALERT_THRESHOLD["dxy"][15]`) over the trailing 15 minutes — this is the check
that would have stopped the incident's short, since DXY was already easing before it fired. **Since 6 Oct 2026 the move must clear the threshold on three consecutive polls** (`broker_b.DXY_CONFIRM_POLLS`; `_dxy_changes()` takes the trailing-15-min move at each of the last three 5-minute polls, `_dxy_confirms_changes()` blocks only if all three are adverse; one- or two-poll blips and moves that already faded no longer block; too little DXY history fails open; the blocked notice says "3 polls in a row"; `start BRA` replays it via `Event.dxy_changes`; Broker A's DXY check is unchanged); (3) **RSI
exhaustion, breakout rules only** (`broker_b._rsi_confirms()`) — `TA-Breakout-buy` is skipped if gold's
RSI(14) (same computation as `rules.check_rsi_alerts()`) is already >= `RSI_OVERBOUGHT_THRESHOLD` (70),
`TA-Breakout-sell` skipped if already <= `RSI_OVERSOLD_THRESHOLD` (30); the two fade rules aren't RSI-gated.
All three fail open (no block) on missing data, same fail-open convention as Broker A's filters.

**Blocked-entry Telegram notice** (also sent, via `_notify_crossed_during_trade()`, for another still-armed level crossed while a trade held the slot -- never filled retroactively, notice only; since 5 Oct 2026 it is checked on every poll while the trade is open, so the notice arrives when the level is crossed, not only when the trade closes -- the open and closed variants share one dedup key, so it is sent once): whenever a level is reached but one of the three filters above
stops the trade, one message names the level and reason(s), e.g. `🟦⛔ BROKER B: TA-Zone-sell level
$4283.21 reached but blocked -- DXY fell -0.0900 in 15 min (fresh tailwind, threshold 0.0532).`
(`broker_b.BLOCKED_MARKER`, a no-entry sign, tells it apart from a real open/close). DXY/RSI blocks use
the real candle-scan touch already computed that poll (no extra cost); a timing block instead uses a
cheap point check against the poll's already-fetched spot price rather than a real candle scan, so the
~16 off-hours polls a day don't each burn a Twelve Data 1-minute-candle call (~190/day) purely to
report a block that was never going to trade anyway. Both paths are deduplicated in Postgres
(`broker_b_blocked` table, `storage.record_broker_b_blocked_if_new()`, keyed on `(ta_forecast_id,
rule_name, reasons)`) so a level sitting past its trigger for hours sends one notice, not one per poll. **Re-notify on a fresh touch (5 Oct 2026)**: a touch-based block (DXY/RSI/ADX/ATR/spike, too-old touch) whose *newer* touch of the same level arrives at least `storage.BLOCKED_RENOTIFY_MINUTES` (30) after the last notice sends the notice again (`broker_b_blocked.last_notified_ts`); observed live: TA3's 4139.78 sell was ADX-blocked at 2:06 PM ET and again at 3:10 PM ET, and only the first sent a message. Notices without a touch time (timing blocks, "crossed while a trade was open") stay one per combination.
The stored `reasons` string is a fixed **dedup category** with no poll-varying number in it (e.g. "DXY
rose against the Buy (fresh headwind)", not the live delta) — `_dxy_confirms()`/`_rsi_confirms()` return
`(ok, category, detail)` and `_notify_timing_block()` builds its own category/detail pair the same way,
so the live numbers (clock time, DXY delta, RSI value) only ever land in the Telegram text itself, never
the dedup key. Fixed 25 Sep 2026 — the original version put the live number straight into the dedup
key, so the same ongoing block re-sent every ~5-minute poll instead of once.

Same trailing-stop exit as Broker A (`broker._find_exit()`, imported directly
rather than reimplemented, so the two engines' exit math can't drift apart), same 1 oz size. Entirely
separate Postgres `broker_b_trades` table (`trades`' columns plus `ta_forecast_id`, so a trade can be
traced back to the exact forecast row/scenario that produced it) and separate open-trade tracking —
Broker A and Broker B never see or affect each other's positions. Telegram messages are prefixed 🟦
(`broker_b.TRADE_ALERT_PREFIX`, a deep-blue square — same blue family as Broker A's 🔵 but a different
shape, since there's no darker-blue circle emoji) and labeled "BROKER B"; squares only, so closes add a
🟩 profit / 🟥 loss square (`🟦🟩`/`🟦🟥`) rather than Broker A's circles.

**Forex broker (`forex_broker.py`, `forex_client.py`) — built but deliberately disconnected**: a third
paper-trading engine, the "Forex" broker, that runs the *identical* entry rules (exits differ — see below) as `broker.py`'s
Broker A specifically, not Broker B (`forex_broker.py` imports `_match_entry_rule`/`_triggering_text`/`_pnl`/
`ENTRY_WINDOW_MINUTES`/`EXIT_THRESHOLD` directly from `broker.py` rather than re-implementing them,
so the two rule sets can't drift apart) but, instead of only writing an imaginary trade to Postgres,
places and closes real orders against a FOREX.com **demo** account via `forex_client.ForexClient`
(GAIN Capital's session-based REST "TradingAPI" — login with `FOREX_USERNAME`/`FOREX_PASSWORD`/
`FOREX_APP_KEY`, then market search / order placement / opposite-direction close). Trade state lives in
its own `forex_trades` table (same shape as `trades` plus `forex_order_id`/`forex_close_order_id` for
traceability against the real orders) — entirely separate from `broker.py`'s `trades` table, so the two
engines' open positions and watermarks never interact.

**Exits are on the platform, not in `forex_broker.py`**: right after an entry fills, the broker attaches a
take-profit and a stop-loss at fill ± `EXIT_THRESHOLD` ($10) via `ForexClient.attach_take_profit_and_stop_loss()`
(`/order/updatetradeorder` with `IfDone [{Stop, Limit}]`, confirmed live on position 1032567283: both
orders appear on the forex.com platform, linked one-cancels-the-other, good-till-cancelled), so forex.com
closes the position the moment either level trades. Each later run just reconciles: position gone from
`/order/openpositions` → record the close in `forex_trades`, exit price from `/order/tradehistory`
(`find_closing_trade()`; a closing entry's shape hasn't been observed live yet, so if none is found it
falls back to the nearer TP/SL level and flags the price as an estimate in Telegram); position still open
with TP/SL → do nothing. The old "send our own close once |P/L| ≥ $10" path only runs for a position with
**no** TP/SL attached (attachment failed, which also sends an "UNPROTECTED" Telegram warning) — sending
our own close alongside live TP/SL orders could double-close and flip the position. This is a deliberate
divergence from `broker.py`'s exit logic (which scans 1-minute candles for the $10 crossing), not drift.

**Only the read-only close-check is wired into the poll** — `main.poll_once()` calls
`forex_broker.check_forex_closes()` every poll, right after `check_broker_trades()`, inside its own
`try/except` so a forex.com or credentials problem only logs and never breaks the rest of the poll. It
never places, closes, or modifies an order. It reconciles `forex_trades` with forex.com's open positions:
a tracked trade whose position is gone gets its close recorded, with a Telegram alert. If nothing is
tracked, the oldest open XAU/USD position on the account gets tracked as a `rule_name = 'Manual'` trade
(entry and open time taken from forex.com, "now tracking" Telegram message), so trades placed by hand on
the platform are alerted on close too. `forex_trades` tracks one open trade at a time; any further
untracked positions are picked up one per poll as each closes. It no-ops with a log line if the `FOREX_*`
secrets aren't set in the GitHub repo (`poll.yml` passes them through). The full broker
(`check_forex_broker_trades()`: rule-triggered entries, TP/SL attachment, the unprotected-position
fallback close) is still **not** wired in: `python forex_broker.py` by hand is the only way to run it,
checking the rules once against the real demo account without looping or scheduling itself. Keep it
disconnected from `main.poll_once()` unless the user explicitly asks to connect it — this is a
deliberate, standing exception to "adding an indicator/mechanism makes it show up everywhere
automatically." While a `Manual` trade is open, the full broker won't open another, and its fallback
close never touches a `Manual` trade (that position is the user's to manage).

`forex_client.py`'s endpoint paths/JSON field names were reconstructed from third-party client
implementations, not forex.com's official (login-gated) API reference — its module docstring lists what
to verify against the real docs portal — now just whether the demo account nets an opposite-direction
order into a close vs. needing a dedicated close call. Login, the account lookup, the price fetch
(`python forex_client.py` — connectivity only, never places an order), and order placement (one manual
test buy of 1 oz XAU/USD, 2026-09-22) are confirmed working against the live demo account. The order
response's executed price is in its `Orders[]` entry, not the top level — `_fill_price()` reads it from
there (reading the top level silently fell back to the pre-trade quote, $0.34 off on the test order). Spot gold is market `XAU/USD`
(MarketId 401153870, min size 0.1); the lookup uses `/cfd/markets` with an exact name match, because
`/market/search` ignores its name filter and returns the whole catalog (it silently resolved "Spot Gold" to
an unrelated stock). **Orders are locked to XAU/USD only**: `TRADABLE_MARKET_NAME`/`TRADABLE_MARKET_ID` are hardcoded
(not env-overridable), `place_market_order()`/`close_position()` take no market argument, and every order
first re-resolves the name and refuses (raising `ForexClientError`, nothing sent) unless it maps to exactly
that ID. Letting the Forex broker trade anything else is a deliberate code change, not a config tweak. **Order
placement (and TP/SL attachment) is a single attempt** — the one deliberate exception to "every external call is wrapped in
`retry.with_retries()`", since retrying a request that forex.com may already have filled could double the
position. A 4xx or explicit rejection raises `ForexClientError` (nothing placed); a timeout, dropped
connection, 5xx, or unreadable response raises `ForexOrderUncertainError` (outcome unknown, with the
account's open positions from `/order/openpositions` attached). `forex_broker.py` catches the latter, sends
a Telegram warning to check the demo account, and records nothing in `forex_trades`. Credentials are three
optional env vars (`FOREX_USERNAME`/`FOREX_PASSWORD`/`FOREX_APP_KEY`, see `.env.example`) read the same
`load_dotenv()`-then-`os.environ.get()` way as every other secret in this project. `poll.yml` passes all
three through from repo secrets of the same names for the close-check above; until those repo secrets
exist they arrive empty, `ForexClient()` raises `ForexClientError`, and the close-check skips with only a
log line.

**Broker F (the Forex broker; `forex_watcher.py`, `forex_b_trades` table, added 10 Oct 2026) -- Broker B's rules traded on the FOREX.com demo account at tick granularity.** The user plans to trade
Broker B's exact rules on the demo account, which needs live-price tracking (the 5-minute poll is too coarse) and a stop-loss design that works as platform orders. `forex_watcher.py` streams
the live bid/ask ticks (13 Oct 2026, "Watcher v2": FOREX.com's Lightstreamer feed via `forex_stream.py`, ~4 ticks/s, ~50 ms behind the market -- the REST tick history it used before is refreshed in ~1-minute batches, so its latest tick was 60-130 s old and most touches were dropped as stale) and runs Broker B's own code on every tick (`broker_b.armed_candidates()`, `_scan_zone_entry()`, `evaluate_gates()`,
`broker._scan_exit_crossing()` -- shared, not copied), writing `forex_b_trades` (`mode` 'shadow' or 'live'). **Two modes, set by the GitHub repo variable `FOREX_B_MODE`** (unset = shadow): shadow records and announces what it would do (🟪, "FOREX B (shadow)") and sends no order; **live** (written 10 Oct 2026, to start Monday 12 Oct 7am ET, not yet exercised
against forex.com because the market was closed) places real orders on the FOREX.com **demo** account: market order on the touch, a stop-only platform order right after the fill, the platform stop moved to the stop `broker._scan_exit()` computes each tick, close at market (stop cancelled first) if the watcher's own stop is crossed or trading is paused.
`forex_live_check.py` / `forex_live_check.yml` (1 oz demo test of attach / move / cancel / close) must pass before switching to live. The poll's `forex_broker._reconcile` ignores Broker F's positions. It never writes to
Broker B's tables. It is a separate loop (`forex_watch.yml`, cron-job.org every 5 min, 7:00am-5:55pm ET weekdays), not wired into `poll_once()`; the old `forex_broker.py` stays as it was. **Runs overlap and a Postgres lease (`forex_b_lease`, `storage.forex_lease_*`) lets exactly one process trade**: each run loops 25 min; a dispatch that finds a healthy active watcher with more than 7 minutes left exits at once, one landing in the last 7 minutes becomes the warm standby (streams, never trades) and takes over within ~2 s when the active run hands the lease over (with the used-up touches in the lease state); a crashed holder is replaced after 20 s; an active run with no standby keeps going up to 6 minutes past its end. `forex_watch.yml` therefore has no `concurrency` group. Blocked-entry ⛔ notices are throttled to one per rule per minute (`BLOCKED_NOTICE_MIN_SECONDS`, 16 Oct 2026; a level chopping at its trigger sent one per touch). During the daily 5-6 PM ET break (Mon-Thu, `market_hours.is_daily_break()`) and the weekend close no ticks are expected, so `watch_stream()` sends no silence/lag warnings and makes no reconnects then (3 Nov 2026). Otherwise, if the stream is silent for 20 s the watcher logs in again and reconnects (Telegram note), polls the laggy REST history meanwhile, and makes no entry on a tick older than 20 s. `python forex_watcher_sim.py` runs two overlapping watchers on a scripted tick path with fake orders (no network, no database).
**Broker F follows Broker B automatically** because it calls the same code and settings: the active `ta_forecasts` row, `block_rules` (BRA), `stop_loss_setting` / `trailing_stop_setting` (SLA, `make SL`, `make trail`), the fade lock/cap, `rearm levels` (`broker_b_rearm`, counted against `forex_b_trades`), and `trading_control` (`stop trading` / `start trading` / scheduled pauses -- the watcher closes its position within a tick and opens nothing). **Telegram commands `buy/sell/close broker F`** (user request 11 Oct 2026): the Worker only queues a row in `forex_b_commands` and dispatches `forex_watch.yml`; the watcher executes it (`_manual_open()` / `_manual_close()`, rule `Telegram-buy/sell`, same platform stop and trailing stop) and sends the confirmation; a command older than 5 minutes expires. The dashboard's Recent Trades table lists Broker B and Broker F (live trades), without Broker A, and the P&L line shows Broker B and Broker F as two separate numbers (no Broker A, no combined total, 13 Oct 2026). SLA/BRA learn from Broker B history only (Broker A excluded 3 Nov 2026), not from Broker F's trades. The user calls this engine "Broker F" in chat.
Design, the planned stop layers and the open API questions: `docs/forex-b.md`.

**Overnight take-profit (23 Dec 2026, Broker F live only, user request):** while the 7am-5pm ET entry window is closed, an open live Broker F position gets a take-profit at entry +/- `config.OVERNIGHT_TP_DISTANCE` ($10) next to its existing stop (`forex_watcher.Watcher._overnight_tp()`, run every step even without ticks, retried every 30 s; `ForexClient.attach_take_profit()`; switch `OVERNIGHT_TP_ENABLED`). The point: nothing watches the price after the watcher ends, so a move after 5 PM was missed. While it is on, the platform stop is NOT moved (a stop update sends only a Stop leg and may drop the limit); the stop stays where it was at 5 PM. A trade already at or beyond +$10 at 5 PM is closed at market at once (user rule, 23 Dec 2026; `exit_reason` `overnight take-profit`). When the window opens again (7 AM) the limit is cancelled and the normal trailing stop resumes. State: `forex_b_trades.entry_context.overnight_tp` (`{limit_order_id, price}`); a close at the limit records `exit_reason` `overnight take-profit`. Fixed target, no trailing above it. **Unverified on forex.com:** adding a limit to a position that already has a stop -- `forex_live_check.py` now has a step for it and must pass (it opens a 1 oz demo position) before relying on it; the paper brokers and Broker R are not touched.

**Inbound Telegram commands (`telegram_webhook/`)**: the project's first (and, so far, only) inbound
path — every other Telegram interaction is one-way, `notifier.send_telegram_message()` only ever
sending. Lets the user open or close a Broker A or Broker B position in real time by sending a
plain-text message to the bot — "sell broker A" / "Broker B buy" to open, "close broker A"/"close
broker B" to close — and have it take effect the instant the message is sent, not on the next poll.
**This is a Cloudflare Worker (JavaScript), not a Python job** — the one piece of this project not
written in Python, and deliberately so: a true webhook needs a fixed, always-reachable public HTTPS
URL for Telegram to POST to the moment a message arrives, and nothing else in this repo can be that.
GitHub Actions (every other job here) can only be *triggered by* an API call this project makes,
never the reverse — there is no way to point a Telegram webhook at a `workflow_dispatch` endpoint. A
Cloudflare Worker is the smallest "no server to manage" way to get that fixed URL: it sits dormant
between requests and wakes in milliseconds, so it's still nothing to babysit, just a different kind
of infrastructure than the rest of the repo. `parseCommand()`'s regex match is deliberately forgiving
about phrasing/case/spacing but requires "broker a"/"broker b" plus either "close" or a buy/sell word
to be present, or the message is silently ignored (no reply), so the chat doesn't become a bot that
talks back to unrelated messages.

**Scope is deliberately narrow**: Broker A and Broker B only. The Forex broker (`forex_broker.py`,
real orders on a FOREX.com demo account) is **not** reachable from here — wiring a real-money-adjacent
broker to an inbound command path is exactly the kind of decision `forex_broker.py`'s own docstring
says must stay a deliberate, separate ask, not a side effect of adding Telegram commands. An **open**
command writes straight into the same `trades`/`broker_b_trades` tables `broker.py`/`broker_b.py` use
(via Neon's serverless driver, `@neondatabase/serverless` — HTTP-based single queries, built for edge
runtimes that can't hold a normal TCP pool open), `rule_name` set to `Telegram-buy`/`Telegram-sell`
(distinguishable from `Consensus5of7-buy`/`TA-Zone-buy`), `triggering_alerts` set to `"Manual
(Telegram command)"`; if that broker already has an open trade, or (Broker B only) no `ta_forecasts`
row exists yet to attribute the trade to, it replies explaining why instead of opening one. If no
manual **close** command ever arrives, a Telegram-opened trade is still picked up and auto-closed the
normal way by the existing Python poll (`check_broker_trades()`/`check_broker_b_trades()`, already
scanning for the trailing stop every 5 minutes) — the two paths don't conflict, they just
both watch the same `status = 'Open'` row. A **close** command is an unconditional override: it closes
at whatever the current spot price is, regardless of unrealized P/L, unlike the automatic trailing stop —
the whole point of a manual close is to not wait for that target.

**Per-broker trading control and `broker status` (11 Oct 2026)**: `stop trading` / `start trading` / the scheduled pause now accept a broker name ("stop trading broker F", "start trading B", "stop trading broker A and B", "... Stop trading broker F from 7 till 10"); **no name = all three brokers (A, B, F)**. Each broker has its own state row (`broker_trading_override`, created by `init_db()` and the Worker); a command with no name writes the same mode to all three rows (and the old global `trading_override` row, which a broker with no row of its own still falls back to), so the latest command wins per broker. Scheduled pauses carry a `trading_pauses.brokers` list (NULL = all). `trading_control.trading_pause_reason(now, "A"|"B"|"F")` is what each engine calls. `broker status` / `brokers' status` makes the Worker reply with the market state, the 7am-5pm ET trading hours, and per broker TRADING / NOT TRADING with the reason, any open trade, and for Broker F its mode and a watcher heartbeat (`forex_b_heartbeat`, written by `forex_watcher.py` every minute); the Worker re-implements `evaluate_pause()` / `is_market_closed()` / the entry window in JS (`tradingState()`), so keep them in step.

**Trading on/off commands (`trading_control.py`, all brokers)**: three more messages the Worker understands,
all stored in Postgres (`trading_override` single-row table, `trading_pauses` table -- the Worker creates them on
first use, `init_db()` too) and enforced by the Python poll, not the Worker: `stop trading` closes both brokers'
open positions at spot and pauses trading until the program's own window next opens (7am ET weekday);
`start trading` resumes until the program's own window next closes (5pm ET) and also lifts any scheduled pause
that began before it; `<date>. Stop trading from 7 till 10` (e.g. "Thursday, 1st of October 2026. Stop trading
from 7 till 10 o'clock") schedules a pause in America/New_York time -- no times = the whole day, no date =
immediate stop, weekday/date mismatch or unreadable date = an error reply and nothing scheduled, times 1-6
without am/pm are read as pm. `check_broker_trades()`/`check_broker_b_trades()` call
`trading_control.trading_pause_reason()` first: while paused they close any open trade at market (at the first
poll inside a scheduled pause, so up to 5 minutes late) and open nothing. Fails open on a DB error.

**TA run naming (TA1, TA2, ...)**: runs are no longer Morning/Midday. A run's name is its position among that ET
day's `ta_forecasts` rows (`ta_forecast_job.py` stores it as `levels.session` = `TA<n>` via `storage.
count_ta_forecasts_for_date()`, and puts it in the Telegram header); `dashboard.py`'s second ◀/▶ row
(`load_forecast_runs_for_date()`) steps through all of them, defaulting to the latest on a date change, and derives
the label from position, so older rows stored as Morning/Midday show as TA1/TA2 too. Weekend dates aren't
selectable on the dashboard, so a run started on a weekend isn't browsable there (it still is the active forecast
for Broker B).

**Pause note on the dashboard**: beside the forecast header, `dashboard.py` shows a red "Trading paused from 7:00 AM to
10:30 AM" (ET) for any scheduled pause (`trading_pauses`) overlapping the selected TA run's stretch -- from that run's
`ts` to the next run's (or the end of that ET day for the last run). Only scheduled pauses: a `stop trading` override
keeps just its latest state, so past manual stops aren't shown.

**Bias mode (`start bias` / `stop bias` / `bias status`, 4 Nov 2026)**: the Worker writes a one-row `bias_setting` table (`active`, `set_ts`; created on first use); `bias_filter.bias_confirms(trade_type)` is a gate that is a no-op unless it is on, then allows only the direction of the latest `ta_forecasts` row's combined `levels.bias` label (exactly `Bullish` Buy only, exactly `Bearish` Sell only, any Neutral label not affected (both directions allowed); not the regime/lean split) and fails open on a DB error, no forecast or no score. It is wired into `broker_b.evaluate_gates()` (so Broker B and Broker F share it, a blocked touch is consumed and sends the usual ⛔ notice), Broker A's filter chain (`check_broker_trades()`) and Broker K's entry (log only). It gates fresh entries only: open trades are left alone, Telegram `buy/sell broker X` is not gated, and it stays on until `stop bias` (no 5pm expiry). `forex_watcher_sim.py` stubs it out. Docs: `docs/telegram-commands.md`.

**`rearm levels` command (Broker B)**: the Worker writes the current time to a one-row `broker_b_rearm` table
(`rearm_ts`); `storage.trade_b_level_history()` then counts only trades opened *after* it, so every level's trade count
and stop-out flag reset and each of the four levels may trade again (`MAX_TRADES_PER_LEVEL` more times) off the current
forecast. Entry still needs a fresh approach and touch, and every normal filter (hours, DXY, RSI, ADX, pauses) still applies.
Broker A has no levels, so it is unaffected.

**`make SL <n>` command (both brokers)**: "make SL 15" / "set stop loss 12.5" stores the stop-loss distance in a one-row
`stop_loss_setting` table (Worker creates it on first use, `init_db()` too; 1-100, else an error reply and nothing changes).
`broker.stop_loss_threshold()` reads it (falls back to `STOP_LOSS_THRESHOLD`, $10, if unset or on a DB error) and
`_find_exit()` uses it for both brokers, so it applies to every later check, open trades included, until changed again.
It is the *initial* stop; the trailing stop below takes over once a trade is in profit. Docs: `docs/telegram-commands.md`.

**Trailing stop, no take-profit (2 Oct 2026, both brokers)**: the fixed +$10 target is gone. `broker._scan_exit_crossing()` replays every
1-minute bar since the trade opened (`_exit_bar_count()` fetches them, up to 3000) against a stop that starts at
`-stop_loss_threshold()` and, once the trade has been `TRAILING_STOP_ACTIVATION` ($7) in profit, follows
`TRAILING_STOP_DISTANCE` ($7) behind the best price reached (`_exit_stop_offset()`) -- so after activation it is at breakeven or
better and only moves in the trade's favour; a trade that peaks at +$15 can't close below +$8. Exit price is the stop level
(like before), on the bid for a Buy / ask for a Sell. Each bar is checked against the stop as it stood *before* that bar can raise
the peak (conservative). The peak is recomputed from the bars every poll, so no extra state is stored; if the candle fetch fails
the point-price fallback can only judge the initial stop, and the next good scan closes the trade retroactively at the true level.
Chosen after a backtest of 28 trades (+$42.46 vs +$40 for fixed $10/$10; tighter trails and early breakeven locks lost money --
see the Stop Loss Analysis artifact). Broker B treats a close of at least `broker_b.REARM_MIN_WIN_PNL` ($3, 7 Oct 2026; $5 from 6 Oct; before that any pnl >= 0) as a win for its re-arm rule -- a smaller close retires the level like a stop-out (B #46 trailed out at +$1.13 and re-armed #47, which lost the full $15).
`forex_broker.py` keeps its platform TP/SL at `EXIT_THRESHOLD`. The Telegram `make trail <activation> <distance>` command (activation first; one number sets both; `make trail 10 activate 3` also works) overrides the two constants
for both brokers (`trailing_stop_setting` one-row table, created by the Worker on first use and by `init_db()`; 1-100 each, activation defaults to the
distance; `broker.trailing_stop_params()` reads it once per `_find_exit()` and falls back to the constants on unset/DB error), open trades included.

**Profit lock at +$20 (26 Oct 2026, every trade, Broker A/B/F; study 27 in `docs/studies-25-plus.md`)**: once a trade's best profit reaches `config.PROFIT_LOCK_ACTIVATION` ($20) the stop follows `PROFIT_LOCK_DISTANCE` ($5) behind the best price, applied inside `broker._exit_stop_offset()` as `max(ordinary/fade offset, peak - 5)`, so it only ever raises the stop and sits on top of `make SL` / `make trail` / the fade rules. Broker F and the platform stop use the same scan; Broker K's fixed $12 take-profit never reaches it. `stop_loss_analysis.replay()` (SLA and BRA) models it too (parity checked on 1,500 random paths). Replay of 103 trades (45 days, mostly mid prices): +$109.38 vs +$101.72 baseline (T=$20, D=$5); negative below ~$18, noisy above, so hand-picked at the user's request. Re-check on about 31 Oct 2026. Not in the SLA grid (fixed, not tuned). The dashboard's "Exits" line mentions it for runs from 26 Oct 2026.

**Exit details in close messages (2 Nov 2026, all brokers):** every Telegram close message now adds which part of the exit rule closed the trade (initial stop loss / trailing stop / profit lock / fade lock) and the numbers in force for that trade (stop loss incl. the fade cap, trail activation/distance, best profit reached, where the stop sat). `broker._scan_exit()` fills an optional `info` dict on the hit bar (`_exit_info()`), `_find_exit(..., info=)` passes it through, `_exit_detail_text()` formats it. Manual/Telegram/pause closes carry no detail. Broker F (`forex_watcher._finish()` note; not for platform-stop closes, which the watcher did not compute) and Broker K (fixed TP/SL/time-stop line) have it too (same day).

**Fade profit lock at the opposite fade level (5 Oct 2026, Broker B fade rules only)**: for `TA-Zone-sell` / `TA-Zone-buy` trades, the exit scan
(`broker._scan_exit_crossing()`'s `lock_level`, fed by `broker_b._fade_lock_level()`) knows the trade's *opposite* fade level -- the entry price of the
other fade scenario in the **latest** forecast row (changed 5 Oct 2026 -- B #44 bought TA2's support, then TA3 moved the resistance from 4150 to 4139.78 and price reached it without the lock firing; falls back to the trade's own forecast if the latest can't be read, and a level not beyond the entry in the trade's favour is ignored) (a sell fade's `buy_support`, a buy fade's `sell_resistance`; e.g. 4150 for a sell opened at
4164.37). Once a 1-minute bar reaches it, from the next bar on the stop is a plain trail `broker.FADE_LOCK_TRAIL_DISTANCE`
($5) behind the best price (changed 13 Oct 2026: it used to be floored at the level itself, so the stop sat at the level until price ran $5 past it; now it is $5 behind the best price from the touch on, which can sit slightly beyond the level, or at a small loss when the level is under $5 from the entry); price coming back to that stop closes the trade there. It replaces the ordinary
trail only after that touch (the ordinary stop/trail, set by `make SL` / `make trail`, applies before it); breakouts and Telegram-opened trades never lock. It is
recomputed from the bars every poll like the trail, so an open trade picks it up on the next poll and an already-passed level closes it retroactively at the level.
`start SLA` / `start BRA` replays model this lock and the fade exit rule below (9 Oct 2026, see "Fade exit rule" -- `TradePath.fade` / `lock_profit`).
**Fade exit rule (9 Oct 2026, near-only since 9 Oct, Broker B fades only):** after B #61 sold the 4183.93 resistance and was trailed out at -$6.21 by the $3/$10 trail (it tightens the $20 stop to ~$6 after a +$4 move) just before gold fell $14 to the support, `broker._scan_exit_crossing(..., fade=True)` / `_find_exit(..., fade=True)` (passed by `broker_b.check_broker_b_trades()` for `TA-Zone-*`) cap the hard stop at `config.FADE_STOP_LOSS_CAP` ($15; `min(stop loss, 15)`, so `make SL` below 15 still applies) and **replace the ordinary trailing stop (`make trail`) only while the fade's opposite level (lock level) is known and within `config.FADE_NO_TRAIL_MAX_LOCK_DISTANCE` ($15) of the entry** -- since 16 Oct 2026 by a fixed trail (`config.FADE_NEAR_TRAIL_ACTIVATION` $10 / `FADE_NEAR_TRAIL_DISTANCE` $5: once $10 in profit the stop follows $5 behind the best price; before 16 Oct there was no trail at all, only the hard stop); the lock above still takes over once price reaches the opposite level. A fade whose lock level is further away or unreadable keeps the ordinary trail (and still locks at that level when known). Breakouts and Telegram-opened trades are unchanged. The first version (9 Oct) dropped the trail at any distance; replaying 60 trades with SLA/BRA's new model showed that scored +$62 vs +$148 for the plain trail and +$187 for lock + ordinary trail, because older forecasts had the opposite level $20-40 away and a fade with no trail gives everything back on the way; the $15 cutoff scores +$194.5 (cutoffs of $20-30: +$145-154), picked on 60 trades so a start, not a calibration (`docs/broker-b.md`). B #54-61: +$0.31 old rule vs +$42.00 now. Known cost: a near fade that runs +$10 and reverses still gives it back to the hard stop (#59: -$15 vs -$6.14). **SLA and BRA model it (9 Oct 2026):** `stop_loss_analysis.TradePath` carries `fade` and `lock_profit`, and `replay()` applies the same rule (parity with `broker._scan_exit_crossing(fade=True)` checked on 4,000 random paths, 0 mismatches; constants shared via `config.py`). The jobs find each fade's lock level with `stop_loss_analysis_job.fade_lock_level()` (the opposite fade level of the latest forecast written at or before the trade's close, else the one it opened under; `storage.get_ta_forecasts_since()`, and `close_ts` / `ta_forecast_id` come back from `get_closed_trades_for_analysis()` / `get_broker_b_blocked_touches()`), a static approximation of what each poll saw. The SLA grid's activation/distance therefore drive Broker A, breakouts and fades without a near level; the Telegram report says how many trades were fades.

**RSI mid-zone entry block (26 Dec 2026, user decision, Broker B and Broker F, every rule):** `broker_b._rsi_midzone_confirms()`, wired into `evaluate_gates()` (so B and F share it, a blocked touch is consumed and sends the usual ⛔ notice naming the RSI reading), blocks a new entry while gold's RSI(14, 15-min) is from `config.RSI_MIDZONE_BLOCK_MIN` (45) up to but not including `RSI_MIDZONE_BLOCK_MAX` (55); unknown RSI fails open; switch `RSI_MIDZONE_BLOCK_ENABLED`. Evidence: Broker F's 47 trades in that band lost $216 (40% win) against +$143 for the other 99, negative in both halves (-$107 / -$109), permutation p 0.007 but about 20 buckets were tried (corrected nearer 0.13), so a start, not a calibration. Kill criterion: after about 20 blocked entries replay them and revert if they would have made more than they cost, or if Broker F is below -$40 from 28 Dec 2026; review 11 Jan 2027. Broker A is unaffected.

**Fade ceiling $10 and level-flip block (30 Dec 2026, user decision after reading the end-of-day reviews against Broker F's 154 live trades, Broker B and Broker F):** (1) the fade spike ceiling is **$10** like the breakouts' (`config.SPIKE_FADE_RANGE_MAX_DOLLARS`, and a `block_rules` row, source `manual`, so the live gate and the fallback agree): 33 fades entered with a 15-min range of $10+ lost $156 (42% win), negative in both halves (-$74 / -$82), while 88 below $10 made +$10. (2) `broker_b._level_flip_confirms()` (wired into `evaluate_gates()` through the new `trigger_price` / `now` / `trades_table` arguments, so B and F share it, a blocked touch is consumed and sends the usual ⛔ notice) blocks a fade whose direction is the OPPOSITE of a fade already opened the same ET day within `config.LEVEL_FLIP_DISTANCE` ($3) of that level (`storage.get_fade_trades_since()`, open trades count; a broken support that becomes resistance, or the reverse): on 6 level-days since 12 Oct the flipped trade lost the full stop every time, -$90.35. Same-direction re-entries and breakouts are unaffected; fails open on a database error; switch `LEVEL_FLIP_BLOCK_ENABLED`. Both rules together would have blocked 38 of 154 trades worth -$231 (in-sample; second half only +$14, so expect a fraction). Kill criteria: after about 15 blocked fades (ceiling) / 10 blocked flips replay them and revert the rule if the blocked trades would have made more than they cost; review 11 Jan 2027. (3) `broker_review.py trades` / `trades-f` now put `settings_in_force` on every B/F trade (stop loss and trail from `stop_settings_history`, the `block_rules` row in force at its open time): the end-of-day reviews judged stops and gates against the code defaults (at least 7 false alarms such as "a -$15 loss exceeds the $10 stop") because the live settings were not in their data.

**SLA and BRA auto-tuning is paused until 11 Jan 2027 (user decision, 29 Nov 2026; extended from 28 Dec on 26 Dec 2026)**: `config.TUNING_PAUSED_UNTIL`; `stop_loss_analysis_job.run()` and `block_rules_analysis_job.run()` print a line and return (nothing computed, applied or sent, including for a manual `start SLA` / `start BRA`), so the stop settings (15 / 10 / 10) and the `block_rules` row stay as they are while the new rules are measured. The cron-job.org entries are untouched.

**`start SLA` command (stop loss analysis, 2 Oct 2026)**: "start stop loss analysis" / "start SLA" makes the Worker dispatch
`.github/workflows/stop_loss_analysis.yml` (same `GITHUB_DISPATCH_TOKEN` mechanism as `run TA`, via the shared `dispatchWorkflow()`),
which runs `stop_loss_analysis_job.py`: it reads every closed live Broker F trade (`forex_b_trades`; since 4 Nov 2026 -- Broker A excluded since 3 Nov, Broker B since 4 Nov), fetches 1-minute bars (FOREX.com bid/ask for the last
~2.8 days, Twelve Data mid before that, paced to the free tier's 8 calls/min, key sent in a header), replays each trade's entry against a
grid of stop-loss / trailing-stop settings with the live exit rule (`stop_loss_analysis.py`, vectorised and checked against
`broker._scan_exit_crossing()`; 5 PM ET horizon; one position at a time per broker) and sends advice to Telegram. Since 4 Oct 2026 it **applies its own advice**:
when the advice is CHANGE the job writes the new stop loss / trailing stop straight into `stop_loss_setting` / `trailing_stop_setting` (`storage.set_stop_loss_override()` /
`set_trailing_stop_override()`, the same rows `make SL` / `make trail` write; if the write fails the message says so and gives the commands). Method, grid, advice rule and limits: `docs/stop-loss-analysis.md`.

**`run TA` command**: the Worker dispatches `.github/workflows/ta_forecast.yml` through GitHub's `workflow_dispatch`
API (`runTa()`), so a manual run is the exact same job as the 7:00am/10:00am/2:00pm cron-job.org ones -- it grades the previous row,
writes a new `ta_forecasts` row and sends it to Telegram. That row is the latest by `ts`, so it is automatically the
"active" forecast for Broker B (`get_latest_ta_forecast()`) and the dashboard (its run picker lists every row of the day). Needs one extra Worker secret, `GITHUB_DISPATCH_TOKEN` (fine-grained token, Actions: read & write on this
repo; the one cron-job.org uses works); optional `GITHUB_REPO` var (default `Armada86/goldo`).

**TA re-run shadow log (`ta_rerun_shadow.py`, `ta_rerun_shadow` table, 17 Oct 2026) -- LOG ONLY.** Tests whether an automatic mid-day TA re-run is worth building (study 25 in `docs/studies-25-plus.md`: fade levels come from three scheduled snapshots, so after a hard move none may be near price; a 17 Oct simulation of re-running with extra intraday levels gave +$4-$39 over 10 days, too noisy to act on). Each poll inside the 7am-5pm ET weekday window, called from `main.poll_once()` after the Forex close check in its own `try/except`, it checks whether gold is more than `config.TA_RERUN_SHADOW_ATR_MULTIPLE` (2) x ATR(14, 15-min; the poll's own candles) from **both** fade levels in force, and if so writes one row: price, ATR, the levels in force, and the fade levels a re-run **would** have produced (the latest forecast's zones plus 1h swings and session high/low, through the real `ta_forecast_job` zone code), with `differs` = whether they moved by at least `TA_RERUN_SHADOW_MIN_LEVEL_CHANGE` ($3). It starts no TA run, sends no Telegram and touches no broker. After an event the would-be levels become the reference for the next check (as if the re-run had happened) until a real TA run lands; `TA_RERUN_SHADOW_COOLDOWN_MINUTES` (60) and `TA_RERUN_SHADOW_MAX_PER_DAY` (3) bound it. Cost: one 1-hour candle call per logged event, no extra calls on a normal poll. `python ta_rerun_shadow.py report [days]` lists the events. Review after one week (about 24 Oct 2026) and only then decide whether to build a real re-run (it would need a "levels actually changed" rule, since each TA run re-arms all four levels and sends a Telegram message).

**Security**: every request's `X-Telegram-Bot-Api-Secret-Token` header is checked against a secret
set when the webhook was registered (`setWebhook`'s own `secret_token` param) — a request that doesn't
carry the right header is rejected outright (403), so the Worker can't be triggered by anyone who
merely finds its URL. Independently, every message's `chat.id` is also checked against
`TELEGRAM_CHAT_ID` before anything is acted on, same authorization check as this project's other
Telegram-adjacent logic.

**Deployment lives outside the Python deploy path entirely** — `telegram_webhook/` is a separate
Node project (`package.json`, `wrangler.toml`) deployed with Cloudflare's `wrangler` CLI, not
`poll.yml`/cron-job.org. One-time setup: `cd telegram_webhook && npm install`, `wrangler secret put`
for each of `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TWELVE_DATA_API_KEY`, and a
newly-generated `TELEGRAM_WEBHOOK_SECRET` (any random string — this is the value `setWebhook` also
needs to register), then `wrangler deploy`, then call Telegram's `setWebhook` once (`curl
"https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/setWebhook?url=<worker-url>&secret_token=<same
value>"`) so Telegram starts pushing updates to the deployed Worker's URL. `npm test` (Node's built-in
test runner, no extra framework) covers the pure parsing/formatting/P&L logic
(`parseCommand()`/`formatTs()`/`pnl()`) without needing live Telegram/Postgres access.

**NFP fundamental-analysis data (`nfp_reports` table)**: `docs/fundamental-analysts/fundamental-analyst-nfp-log.md` used to
hold a hand-maintained markdown table of Non-Farm Payrolls release data (previous/expected/actual
figures plus gold spot's reaction at +5/10/30min/1h/2h) — that raw data now lives in Postgres instead,
in a `nfp_reports` table (`release_ts`, `data_month`, `previous_value`/`expected_value`/`actual_value`,
`gold_at_release`, `gold_5min`/`gold_10min`/`gold_30min`/`gold_1h`/`gold_2h`, `notes`), same reasoning
as the Broker's `trades` table: a routine update (a new release's figures) shouldn't need a code change
or a repo commit. `storage.insert_nfp_report()`/`get_nfp_reports()` are the write/read paths; nothing
in the poll loop touches this table automatically — unlike `readings`/`alerts`/`trades`, there's no
existing automated source for NFP consensus ("expected") figures or precise post-release candle
reactions, so a new row is still added the same way the original 12 were compiled (a one-off research
session), just written to Postgres instead of appended to the doc. `storage.update_nfp_report_reaction()`
fills in `gold_5min`/`gold_10min`/`gold_30min`/`gold_1h`/`gold_2h` on an already-inserted row (matched by
`release_ts`) once those windows are observable, so recording a release the moment it prints doesn't
require waiting on the later reaction columns first. The doc itself is kept for descriptive/methodology
content (what NFP is, sourcing method, shutdown-disruption caveats, narrative findings) — see its own
text for the current split. `backfill_nfp_reports.py` was a one-time migration of the 12 releases that
used to be the doc's table; it no-ops if the table already has rows.

**ADP NEC fundamental-analysis data (`adp_reports` table)**: same shape and reasoning as `nfp_reports`
above, for the separate ADP National Employment Change report (`adp_employment`, FRED `ADPMNUSNERSA`,
released a couple of days before BLS NFP each month at 8:15am ET rather than NFP's 8:30am ET — see
`docs/market.md`'s intro note on not conflating the two). The `adp_reports` table has the identical
column set (`release_ts`, `data_month`, `previous_value`/`expected_value`/`actual_value`,
`gold_at_release`, `gold_5min`/`gold_10min`/`gold_30min`/`gold_1h`/`gold_2h`, `notes`), written/read via
`storage.insert_adp_report()`/`get_adp_reports()`/`update_adp_report_reaction()`. `backfill_adp_reports.py`
loaded the last 12 releases (Oct 2025 – Sep 2026 print dates) the same one-off-research way
`backfill_nfp_reports.py` did; it no-ops if the table already has rows. `docs/fundamental-analysts/fundamental-analyst-adp-log.md`
holds the descriptive/methodology content and the retrospective analysis of those 12 releases, the same
split `docs/fundamental-analysts/fundamental-analyst-nfp-log.md` uses for NFP — see that doc for the finding worth noting
here: ADP NEC's immediate (+5min) reaction tracks the beat/miss direction far more consistently than NFP's
does (92% hit rate vs. NFP's roughly coin-flip record), but that edge decays to near-chance by +1h.

**ADP/NFP release trigger (`routine_trigger.py`)**: the live analysis+Telegram+`notes` write for a fresh
ADP/NFP release (the automated equivalent of `fundamental-analyst`'s New-release recommendation
workflow) runs as a Claude Code Routine ("ADP/NFP release watcher"), not as project code — it's scheduled
infrastructure outside this repo (see the "Subagents" section below), and on its own schedule alone it
only rechecks FRED hourly. `routine_trigger.trigger_release_analysis()` closes that latency gap: in
`main.poll_once()`, right after `check_value_change_alerts()`'s alert loop saves/sends each alert, any
alert for `adp_employment`/`nonfarm_payrolls` (`routine_trigger.RELEASE_TRIGGER_NAMES`) also POSTs to
that Routine's API-trigger endpoint (`ROUTINE_FIRE_URL`/`ROUTINE_FIRE_TOKEN`), so the Routine re-checks
FRED and fires within the same ~5-minute poll cycle instead of waiting up to an hour. The Routine's own
hourly schedule stays on as a fallback (harmless and non-duplicating, since the Routine's own logic
already no-ops when the release it would record is already in `adp_reports`/`nfp_reports`) in case the
API call itself fails. Both env vars are optional -- `routine_trigger.py` no-ops with a log line if
either is unset, and `main.poll_once()` catches any exception from the fire call so a Routines-API
hiccup never blocks the rest of that poll cycle (the remaining alerts and `check_broker_trades()` still
run). This is the only place project code talks to the Routines API; the Routine itself is still
never allowed to edit repository files when it fires, live-trigger or scheduled alike.

**Same-minute release detection (`release_watch_job.py`)**: the mechanism above still ultimately
depends on FRED having ingested the fresh ADP/NFP number, which can lag the real BLS/ADP release by
anywhere from minutes to hours -- so `check_value_change_alerts`'s detection (and the Routine nudge it
triggers) is "eventually," not "same-minute." `release_watch_job.py` is a separate, faster, purely
additive path: triggered by cron-job.org (`.github/workflows/release_watch_adp.yml`/
`release_watch_nfp.yml`) at 8:14am/8:29am ET weekdays -- a few minutes before ADP's 8:15am and NFP's
8:30am ET scheduled releases -- it checks FMP's economic-calendar endpoint (`FMP_API_KEY`,
`config`'s `docs/data-sources.md` has the source comparison) for today's matching release, and if one
is scheduled, burst-polls that same endpoint every `BURST_POLL_INTERVAL_SECONDS` (15) for up to
`BURST_POLL_MAX_MINUTES` (6) -- unlike every other job in this repo, this one is not a pure one-shot,
since cron-job.org itself can't reliably schedule sub-minute triggers. The moment FMP's `actual` field
goes from `null` to a real number, it sends a Telegram alert (prefixed 🟣, `RELEASE_ALERT_PREFIX`)
immediately and exits. On the large majority of weekday mornings neither release is scheduled that
day, so the job is a single FMP call and an immediate no-op. Deliberately does **not** write to
`nfp_reports`/`adp_reports` or fire `routine_trigger.trigger_release_analysis()` itself -- the existing
Routine still owns recording the release and sending its recommendation message, and its own no-op
check keys off whether the release is already in those tables; writing the row here first would make
the Routine think its job was already done and skip its recommendation entirely. This job only adds a
faster "the number just printed" alert on top of that unchanged pipeline.

**API Weekly Crude Oil Stock data (`oil_weekly_reports` table)**: the first indicator in this project
sourced from neither FRED/yfinance/Twelve Data nor the regular poll loop at all -- see
`docs/fundamental-analysts/fundamental-analyst-oil-weekly-log.md`. FRED has no matching series (checked directly; only the
official EIA report exists there, not the API's, and this project doesn't track EIA's either), so this
one is FMP-only (`/stable/economic-calendar`, same endpoint `release_watch_job.py` uses). Real-world
release timing is Tuesday evenings but at a much less precise minute than ADP/NFP (observed anywhere
from ~19:00-22:00 UTC / 3pm-6pm ET), so a short burst-poll like `release_watch_job.py`'s doesn't fit --
instead `oil_weekly_job.py` is a pure one-shot (check FMP once, act or exit) that cron-job.org triggers
repeatedly across that whole window (`.github/workflows/oil_weekly_watch.yml`), same philosophy as
`poll.yml`'s own repeated-external-trigger pattern, just scoped to Tuesday evenings instead of running
continuously. Unlike `release_watch_job.py`, this job **does** write directly to Postgres -- there's no
competing Routine for this indicator, so it's the sole source of truth: the moment `actual` appears for
a week not already in `oil_weekly_reports`, it sends a Telegram alert (🟣, same prefix as the ADP/NFP
same-minute alerts) and records the release (`storage.insert_oil_weekly_report()`) in one step.
`storage.oil_weekly_report_exists()` plus the table's `UNIQUE (week_ending)` constraint make repeated
invocations after the real release (there will be several, since the job fires on a schedule not tied
to the actual release minute) a safe no-op rather than a duplicate alert. `week_ending` is a real `DATE`
(parsed from FMP's event-name suffix, e.g. `(Sep/18)`), not a text label like `nfp_reports`/
`adp_reports`' `data_month` -- the natural per-release key for a weekly report.
`backfill_oil_weekly_reports.py` loaded the last 52 weeks, fetched live from FMP (paginated in ~85-day
chunks around a silent per-call history cap FMP's economic-calendar endpoint turned out to have,
confirmed empirically -- see `docs/data-sources.md`) -- unlike the original 12-row NFP/ADP backfills,
this one needed no manual research, since FMP already has clean structured history for this specific
event. `gold_at_release` and the reaction columns are left `NULL` for every backfilled row (fillable
later via `storage.update_oil_weekly_report_reaction()`); only the release figures themselves
(`previous_value`/`expected_value`/`actual_value`/`week_ending`) are backfilled.

**XAU/USD technical forecast (`ta_forecast_job.py`, `ta_forecasts` table)**: a one-shot generator
that writes one row per run to `ta_forecasts` (`id`, `forecast_date` (ET date), `ts`, `analysis` TEXT,
`levels` JSONB, `diagram_svg` TEXT) via `storage.insert_ta_forecast()`/`get_latest_ta_forecast()`.
It's modelled on third-party analysis styles the user supplied: an indicator snapshot (1h
EMA20/50/100/200, RSI(14), MACD(12,26,9), pivot, bias), a conditional trading plan (fade the
nearest resistance/support zone with a hard stop, where that stop is also the breakout trigger the
other way, plus target ladders), and a daily-chart outlook (daily SMA50/100/200 and ~6 months of dated
daily swing points as levels, plus a BIG PICTURE block -- price vs the 200-day SMA, daily RSI -- kept
out of the short-term bias score). Everything is computed from Twelve Data XAU/USD candles (1h/4h/daily,
and 15min for grading), with yfinance DXY/US10Y for context. Each run also grades the previous row's
four scenarios against the 15-min candles since it was written (triggered? stop or which targets
first?), which is why the structured `levels` JSONB is stored alongside the text. `render_diagram_svg()`
turns that same price/resistances/supports/scenarios data into a self-contained SVG price ladder --
resistance zones above price in red, support zones below in green, a thin price hairline (laid out in
the same label pass as the zones, not a filled badge, so it never covers a zone/label it happens to land
on), and the two breakout/breakdown stop lines (only the nearest two resistances and two supports are drawn, `DIAGRAM_MAX_ZONES_PER_SIDE`, since 9 Oct 2026 -- the third zone per side was dropped to declutter the picture; the analysis text and stored `levels` still list every zone), at a fixed mobile width rather than hand-placed per-run
coordinates. `price` (`levels['price']`, frozen at whenever the forecast ran) always gets this same
hairline treatment, whether or not `candle`/`live_price` (below) are given -- it's the number the
forecast's plan was actually written against, so it doesn't change just because the day has since moved
on. Two further optional arguments layer on top of it: `candle` ({open, high, low, close}), drawn as an
actual OHLC candlestick (green/red the same as the support/resistance colors, hollow body rather than
filled so it doesn't hide whatever zone band it overlaps) centered in the band column at its true price
position -- overlapping a zone is normal and expected here, the same way a real chart overlays a candle
on support/resistance lines; and `live_price`, gold spot's actual current price (`dashboard.py`'s
live/current-day view fetches this fresh from `readings` -- a different number from `price` above, which
can be hours stale by the time the page is viewed), drawn as a small dot (`DIAGRAM_PRICE_DOT_RADIUS`,
in `DIAGRAM_COLOR_LIVE` -- distinct from the price hairline's `DIAGRAM_COLOR_PRICE` so both read clearly
together) centered in the same band column `candle` would use. In practice the two are mutually
exclusive in how `dashboard.py` calls this function (`candle` only for a past date, `live_price` only
for today), so they never actually share that column, but neither is enforced against the other here.
The legend gains a "Live" dot entry only when `live_price` is given. A third optional argument,
`scenario_outcomes` (`dict[str, dict]`, keyed by scenario name -- `sell_resistance`/`buy_support`/
`bull_breakout`/`bear_breakdown`, each value `{"results": [bool, ...]}`, one bool per closed trade in order, True = win), draws Broker B's
actual track record for that forecast row's four levels as one mark per trade -- a green "✓" per win
(`DIAGRAM_COLOR_SUPPORT`) and a red "✗" per loss (`DIAGRAM_COLOR_RESISTANCE`), so a level that won once
then lost reads "✓✗" (changed 29 Sep 2026 from a single "✓N"/"✗" summarizing the level). A fade's marks
trail its zone label on the right; a breakout/breakdown's sit on the right end of its stop line. Nothing
at all if Broker B has never traded the level (or its first trade is still open) this forecast row. this forecast row. `dashboard.py` supplies this for every forecast it renders, not just the latest one
-- browsing to any past date/session shows that row's own outcomes, not just today's. No legend entry
was added for these markers (the ✓/✗ symbols and existing red/green zone coloring were judged
self-explanatory, and the legend row is already tight on a phone-width screen).

**Leader lines for nudged labels**: zone/price/live-price labels (marks trail their zone's label) are
placed at `DIAGRAM_MIN_LABEL_GAP`-nudged positions, not their true proportional price position, whenever
rows land close together -- common in a crowded cluster (e.g. price/live-price/the nearest zone all
within a few dollars of each other), which makes it ambiguous which bar a displaced label belongs to.
Fixed by a thin dashed leader line, colored to match the row (the zone's own band color, or
`DIAGRAM_COLOR_PRICE`/`DIAGRAM_COLOR_LIVE`), from a small dot on the band's right edge at the row's true
y-position to the label's left edge. Only drawn when a row actually got nudged (`label_y !=
natural_label_y`). (Outcome marks used to sit on the left edge with their own leader, which crossed the
axis tick labels and drew from the wrong end; moving them onto the label/stop line removed the need.) The SVG itself is set to
`width:100%; height:auto` so it stretches to fill its container on any screen instead of rendering at a
fixed intrinsic size (which used to leave a blank margin on a wide phone screen); a live/current forecast
never passes a `candle` (the day isn't finished yet), but `dashboard.py`'s historical date view does (see
"Dashboard layout" below). The function is
saved into `diagram_svg` alongside `analysis`/`levels` right after each run (candle-less, since that's
the "today" case), but that's a cache/audit copy only -- `dashboard.py` never reads it back, since it
needs the ability to re-render with a candle for a past date and would otherwise need two code paths.
`--dry-run` prints the text without any DB read/write or diagram render, and is how the
read-only `technical-analyst` subagent can run it. Triggered through `.github/workflows/ta_forecast.yml`
(`workflow_dispatch` only; three cron-job.org entries fire it weekdays at 7:00am, 10:00am and 2:00pm (since 12 Oct 2026; 6:55am/9:55am/1:55pm from 6 Oct; before that 6:45am and 11:45am, and 7:00am/12:00pm until 4 Oct 2026)
America/New_York — moved from midnight to 7am 25 Sep 2026, closer to trading hours, without adding a
third daily run). The header labels each run Morning or Midday by its ET hour (`session_label()`, also
stored as `levels.session`); each run grades whichever row came before it, so the midday run grades the
morning plan and the next morning's run grades the midday one. After
saving the row, it sends a short version of the analysis text (`telegram_summary()`: the title line plus the SUMMARY, PLAN and CONTEXT sections only, from 4 Oct 2026; the full text stays in `ta_forecasts.analysis` and the dashboard; no diagram) to Telegram with the 🟡
`rules.XAUUSD_ALERT_PREFIX`, split on line boundaries if it exceeds Telegram's length limit. The row is
saved first, so a Telegram failure never loses the forecast. Full methodology, the reference
analyses, and known gaps are in `docs/technical-analysts/technical-analyst-forecast-log.md`.

**Fibonacci levels -- SHADOW ONLY since 9 Nov 2026 (`ta_forecast_job.FIB_LIVE = False`, user request after TA2 of 9 Nov had the sell and buy fades only $1.78 apart because a lone Fib 61.8% was the sell entry; study 38).** The Fibs are still computed but no longer join the zone candidates, so zones, fade entries, text, diagram, Telegram and Broker B / Broker F are exactly as without Fibs. What is logged: `levels.indicators.fib` (the swing, `live: false` and the three levels) and `levels.fib_shadow` (`used` vs `with_fib` sell/buy entry prices and their gap, and `changed`), written by `_fib_shadow()`, which only reads. Judged at the 28 Nov combined review from those two keys; setting `FIB_LIVE = True` turns them back on. Below is the description of the (now switched-off) live behaviour. **Fibonacci levels, when live (4 Nov 2026, reference analysis 5 in `docs/technical-analysts/technical-analyst-forecast-log.md`)**: `ta_forecast_job._fib_swing_and_levels()` adds Fib 38.2/50/61.8% of the major swing in the last `FIB_LOOKBACK_DAYS` (30) finished daily bars as level candidates (weight 2 each), skipped when the swing is under `FIB_MIN_SWING_ATR` (2) x daily ATR; the swing is stored in `levels.indicators.fib`. No ATR-multiple stop was added (declined by the user); scenario stops are unchanged (zone buffer), so Broker B / Broker F entry and invalidation logic is affected only through which zones get picked.

**Regime / lean split and breakout confirmation (29 Oct 2026, study 28 in `docs/studies-25-plus.md`)**: the combined `bias`/`bias_score` (-6..+6) showed no skill at 1h/3h/5pm
(hit rate 49-50% over 447 rebuilt forecasts), so `ta_forecast_job._regime_and_lean()` adds, beside the unchanged `bias`/`bias_score` (the dashboard and the study 26
shadow flag still read those), `levels.regime`/`regime_score` (price vs 1h EMA200, 4h EMA100, daily SMA50; a multi-day read) and `levels.lean`/`lean_score` (1h EMA20 vs EMA50, MACD
histogram, 1h RSI; "Bullish lean"/"Bearish lean" only at |score| >= `LEAN_MIN_SCORE` (2), else "No edge"). The SUMMARY line prints both; the `[PRIMARY]` plan tag follows the lean
and is absent on "No edge". `grade_scenario()` now counts a breakout/breakdown as triggered only after a 15-min **close** beyond the trigger (wick-only touches grade "not triggered (wick
through the trigger ...)"; fades still trigger on a touch). This changes forecast text and grading only: Broker B / Broker F entries still trigger on the level touch, unchanged.

**Bias grading (`ta_bias_grading.py`, `ta_bias_grades` table, 29 Oct 2026, observation only)**: scores each forecast's combined bias, regime and lean against gold's move at +1h, +3h, until the next run and
until 5pm ET (15-min Twelve Data candles; under $2 = flat; compared with the always-short baseline). `ta_forecast_job.main()` adds one REVIEW line for the previous forecast and, after saving the new row,
calls `update_grades()` (best-effort, a failure only logs); rows not yet complete are refilled each run until all four horizons exist or 48 h pass. `source` is 'live' when the forecast was written with `lean`
in its levels, else 'backfill' (regime/lean recomputed from stored indicators); only 'live' rows test the lean out of sample. `python ta_bias_grading.py backfill|report`, or the manual `ta_bias_grading.yml`
workflow (the sandbox cannot reach Neon's port 5432, so run it in Actions). Changes no forecast, broker or threshold.

**Standing reference-analysis workflow**: the user periodically pastes a third-party XAU/USD technical
analysis of their choosing, to steer `ta_forecast_job.py`. Don't search online for analyses
yourself; the user picks the sources. For each one:
1. Verify its levels and indicators against Twelve Data candles, and report what checks out and what
   doesn't (stale price, levels that can't be reproduced, contradictions).
2. Add it, dated, to the "Reference analyses" section of `docs/technical-analysts/technical-analyst-forecast-log.md`,
   with what checked out, its weak points, and what's worth taking from it.
3. Propose the concrete generator changes it suggests (a new level source, a different stop or target
   rule, a new section), and only edit `ta_forecast_job.py` after the user approves. Where the
   `ta_forecasts` review history has enough rows, use its graded outcomes to support or argue
   against the change.

**Weekday threshold audit trail (`threshold_history` table)**: same move as the two tables above —
`docs/frequency-test-thresholds.md` used to have a "Threshold history" table that
`frequency_check_job.py` appended one row to every weekday run (the date plus that run's final value for
all twenty-four GLD/IAU/GLDM/GDX/GDXJ/RING/DXY/US10Y 15/10/5-min thresholds, whether or not any
changed); that now
goes straight to a `threshold_history` table in Postgres (`storage.insert_threshold_history_row()`/
`get_threshold_history()`) instead, so the log entry doesn't need a repo commit — `poll.yml`
and `frequency_check.yml`'s automated commits are both now purely "when a value actually changed", not
"every scheduled run". `backfill_threshold_history.py` migrated the doc's one existing row.

**`data_fetcher.fetch_gold_candles()`/`compute_rsi()`** are now only called by `rules.check_rsi_alerts()`
(uncached, called every poll) — `dashboard.py` no longer fetches candles or renders RSI/ADX itself (see
"Dashboard layout" below), so the Twelve Data fetch/retry logic that helper wraps has a single caller.

**Dashboard login (4 Dec 2026, user request)**: `auth.require_login()` runs right after `st.set_page_config()` in `dashboard.py`, so nothing is shown or read before a login. One user: `APP_USERNAME` and `APP_PASSWORD_HASH` (`pbkdf2$iterations$salt$hash`, make one with `python auth.py hash`) come from Streamlit secrets (or `.env`/environment locally); the password itself is never in the repo. The 5-minute meta refresh starts a new Streamlit session, so after a login the URL also carries a signed 12-hour token (`?t=`, HMAC keyed by the stored hash, so changing the password invalidates it). A "Log out" button sits under the page-refresh caption. 5 failed attempts lock the form until the page is reloaded; with no credentials configured the app stays locked (fails closed). To change the password: new hash into the `APP_PASSWORD_HASH` secret.

**Dashboard menu + Weekly P&L page (26 Oct 2026)**: under the title, `dashboard.py` shows a horizontal `st.radio` menu (Dashboard / Weekly P&L); the choice lives in the URL (`?page=weekly`) so the 5-minute meta refresh keeps the page. `weekly_pnl.py` renders the second page: realized P&L per day (ET date of `close_ts`) for Broker A, B, K, R and F (columns titled A paper, B paper, K paper, R paper, R live, F live since 25 Nov 2026, then a last Total (A+K+R live+F live) column adding A, K, R live and F live (R paper was added to the total 3 Dec 2026 and removed again 14 Dec 2026 when R stopped trading); K added 10 Nov 2026, R split by mode 16 Nov 2026), grouped by Monday-Sunday week with a bold total row per week, newest first, under an "Overall total" row at the top (all closed trades per broker). Broker A (paper) is back on the dashboard since 25 Nov 2026: a "Broker A paper" row on the main page's P&L table and a "Broker A" column on this page, both added to the total (F + R live + K + A).

**Dashboard layout (`dashboard.py`)**: at the very top, above everything else, an optional forecast
section -- a date navigator (◀/▶ `st.button`s plus a `st.date_input`, all three bound to one
`st.session_state["forecast_date_picker"]` key so the buttons and the picker stay in sync; `st.columns`
stacks its columns vertically below a width breakpoint by default (each `stColumn` gets
`min-width: calc(100% - 24px)`, which wraps via `flex-wrap` once they can't all fit) -- on a phone-width
screen that stacked the ◀/date/▶ row instead of keeping it in one line, so a CSS override in the same
`<style>` block (`flex-wrap: nowrap` on `stHorizontalBlock` plus
`min-width: 0; width: auto` on `stColumn`) forces this specific row to stay side by side at any width;
scoped file-wide since it's the only `st.columns()` layout pattern used here, but should be scoped
tighter if it ever needs to coexist with a differently-behaved multi-column block) followed by a second,
identical ◀/▶ row for the **session** (`st.session_state["forecast_session_picker"]`, one of
`SESSIONS = ["Morning", "Midday"]`) -- added because selecting a date alone used to only ever show
whichever session's row was most recent for that date (`get_latest_ta_forecast()` for today, or the
Morning-only `load_forecast_for_date()` for a past date), which meant the Morning run became unreachable
the moment a Midday run printed for the same day (the original bug report). `load_forecast_sessions_for_date()`
returns whichever of Morning/Midday actually have a row for the selected date (a row with no `session`
key at all -- the very first-ever forecast row, 23 Sep 2026 ~9:23am ET, predates the Morning/Midday split
added later that same day -- counts as Morning); the session navigator's arrows are disabled past
whichever end doesn't have a row, and the selected session falls back to the latest available one
(`available[-1]`) whenever the currently selected session doesn't exist for a newly selected date (first
load, or navigating to a date lacking it) -- this reproduces the old "show the latest" default without
overriding a session the user deliberately picked, as long as it's still available after a date change.
**Gotcha:** every ◀/▶ button in both navigator rows calls `st.rerun()` right after mutating its
`st.session_state` key, not just the mutation alone -- without it, the *same* script run that processes
a click still renders every arrow's `disabled=` from the state as of *before* that click (the mutation
happens later in the script than the buttons that read it, and Streamlit doesn't re-execute the script
just because `session_state` changed internally, only on a fresh widget interaction), so landing on a
boundary (today, or the last available session) left the wrong arrow looking enabled/disabled on screen
until some unrelated widget happened to force a real rerun -- reported as "the arrows point the wrong
way" after switching from Morning to Midday. This bit the session row harder than the date row: both of
its arrows share one `cur_idx` computed once before either button runs, so a click there left *both*
arrows showing the fully inverted, pre-click state, not just the clicked one's own.
`load_forecast_for_date_session(d, session)` replaces the old date-only `load_forecast_for_date()`,
looking up that exact (date, session) pair, with the same NULL-counts-as-Morning handling, and now also
returns that row's `id` -- needed to look up its own Broker B trades. `load_broker_b_outcomes(forecast_id)`
queries `broker_b_trades WHERE ta_forecast_id = %s`, translates each row's `rule_name` to a scenario name
via `broker_b.ZONE_SCENARIOS` (the same mapping `broker_b.py` itself uses, so this can never drift from
which rule actually trades which scenario), and returns `{scenario_name: {"results": [bool, ...]}}`
counting only `status == 'Closed'` rows in `open_ts` order (True = win; a loss can only be the last, since
`broker_b.py` retires a rule for the rest of a forecast row after its first stop-out; an open trade with
no result yet is left out) -- passed to `render_diagram_svg()`'s
`scenario_outcomes` argument (see "XAU/USD technical forecast" above) so every forecast the dashboard
renders, past or present, shows its own real outcome markers, not just the latest one. Either way
`dashboard.py` calls `render_diagram_svg()` itself, from that row's `levels`, rather than ever reading
the job's cached `diagram_svg` column back (see "XAU/USD technical forecast" above for why) -- one code
path for both cases, and it always reflects the diagram code's current look even for an old row. A
candle is only ever passed for a *past* date (`selected_date != today_et`, independent of which session
is showing -- both Morning and Midday for today are still "the day isn't over yet"): `load_gold_day_ohlc()`
pulls that ET calendar day's `readings` for `gold` (open = first reading, close = last, high/low =
max/min) and passes it as `render_diagram_svg()`'s `candle` argument, so the diagram overlays a real
OHLC candlestick for that day. For today instead, `load_latest_gold_price()` (the single most recent
`gold` row in `readings`) is passed as `render_diagram_svg()`'s `live_price` argument, so the diagram
also shows a dot for gold's actual current price alongside the forecast's own price hairline (see
"XAU/USD technical forecast" above) -- the two are deliberately different numbers whenever the forecast
has gone stale since it ran. `min_value` for the date picker comes from `MIN(forecast_date)` in
`ta_forecasts`; a date/session combination with no row (a weekend, a holiday, a day the job didn't run,
or before the Midday run of the day) shows a "No forecast recorded" caption instead of a diagram, rather
than an error. Directly below the two navigator rows, `load_broker_pnl_for_date()` sums Broker B's
(`broker_b_trades`) and Broker F's (`forex_b_trades`, live) `pnl` for trades that *closed* within the selected ET
calendar day (a trade opened the day before but closed that day counts as that day's), shown as one line
-- Broker B's total and Broker F's total as two separate numbers (green/red by sign; Broker A and any combined total were removed 13 Oct 2026) -- tied to the same selected date as the forecast navigator, not fixed to
"today," so browsing to a past date shows that day's P&L too. **Gotcha:** every dollar
amount shown via `st.caption()`/`st.markdown()` as *plain text* (not inside the HTML/SVG blocks, which
CommonMark passes through verbatim and are therefore unaffected) must escape its `$` as `\$` --
Streamlit's markdown renderer treats a pair of literal `$` as inline LaTeX, so two or more
`$`-prefixed numbers in the same caption (exactly what the candle's O/H/L/C line adds) silently mangle
into math notation otherwise; a single `$` in an otherwise plain caption happens to be safe (no partner
to pair with), which is why this wasn't caught until the candle line combined several in one string.
A closed-by-default `st.expander("Full forecast text")` below the diagram holds the same `analysis`
text Telegram got. The whole section is skipped -- no header, no empty-state message -- only when
`ta_forecasts` has no rows at all (a fresh deploy before the first scheduled run), so a fresh deploy
doesn't leave a broken-looking gap above the always-present table below. This is the one chart on the
dashboard by design (see "XAU/USD technical forecast" for why it isn't the old Plotly kind); everything
below it is still deliberately chart-free. **The symbols table (a compact HTML table of the latest price of every `DASHBOARD_INDICATOR_NAMES` symbol plus gold's RSI/ADX/ATR) and the Recent Alerts table were removed from the dashboard on 26 Oct 2026 at the user's request.** Nothing else changed: `main.poll_once()` still saves every reading, including the RSI/ADX/ATR ones under `config.TECHNICAL_READING_NAMES`, and every alert to Postgres (the brokers, the forecast diagram's live price and the weekly P&L page use them); `config.DASHBOARD_INDICATOR_NAMES` / `DOLLAR_UNIT_NAMES` are now unused by the dashboard but kept, and the dashboard no longer fetches the latest readings at all. What remains below the forecast section is the "Recent Trades" table.

**Broker B entry rules on the dashboard (4 Oct 2026)**: right below the forecast diagram (moved from above it, 9 Oct 2026), `dashboard.py` shows a small
"Broker B rules in force" block (`broker_b_entry_rules_html()`): the DXY / ADX / RSI / ATR / spike entry cutoffs (the `block_rules` row in force at the run's time, `config` as fallback)
and an "Exits" line with the stop loss and trailing stop in force at that time. The exit numbers come from `stop_settings_history` (`storage.insert_stop_settings_history()` /
`get_stop_settings_as_of()`): a display-only, append-only log (a NULL column = unchanged) written by the stop loss analysis job when it applies its advice and by the Worker's
`make SL` / `make trail`, because the brokers' own `stop_loss_setting` / `trailing_stop_setting` tables only keep the latest value; `broker.py` defaults apply if nothing is logged yet.
Both are looked up as of each forecast run's time, so with SLA (6:15) and BRA (6:30) running before the 7:00 TA run, every TA page of a date shows that morning's values. Shown for every forecast
run whose ET date is on or after `BROKER_B_RULES_SHOWN_FROM` (Monday 5 Oct 2026) -- earlier sessions traded under different rules, so they show nothing. A last "Fade exit" line (9 Oct 2026) states the fade exit rule (stop capped at `config.FADE_STOP_LOSS_CAP`, no trailing stop before an opposite level within `FADE_NO_TRAIL_MAX_LOCK_DISTANCE`, then the `FADE_LOCK_TRAIL_DISTANCE` lock; values read from `config.py`) and only appears for runs from `FADE_EXIT_RULE_SHOWN_FROM` (the 9:55 AM ET TA2 run of 9 Oct, the first whose levels traded under it).

**Responsive laptop/desktop layout**: everything above is the mobile-first *default*, unconditional in
the CSS -- so a phone viewer's experience is completely unchanged by what follows. A single
`@media (min-width: LAPTOP_BREAKPOINT_PX)` block (700px; the constant lives in Python, interpolated
into the CSS string via f-string so the two can't drift apart) widens things up once the actual browser
viewport is wide enough, purely by width, not by detecting "a laptop" as a device -- the standard,
correct way to do this on the web: one URL, one page, no separate mobile/desktop site. Three things
change at that breakpoint: (1) `.block-container` gets a `max-width: 1000px; margin: 0 auto`, so
`layout="wide"`'s available width is capped and centered instead of stretching a single-column page
edge-to-edge on an ultra-wide monitor; (2) (removed 26 Oct 2026 with the symbols table: its fonts/padding used to scale up here); (3) the forecast diagram's SVG, which
is `width:100%;height:auto` and therefore fills whatever contains it (and, since its viewBox aspect
ratio is preserved, grows just as tall as it grows wide), gets capped at `max-width: 640px` and centered
via a `.goldo-diagram-wrap` div `dashboard.py` wraps it in specifically for this -- otherwise it would
stretch oversized next to the now-comfortably-sized table below it. The `st.dataframe` table below
("Recent Trades") isn't touched by the breakpoint -- Streamlit's own dataframe
component already sizes and paginates itself reasonably at any width, so no custom rule was needed
there. Below the
forecast section sits one `st.dataframe` table (not hand-built HTML, since no per-cell
layout control is needed here beyond one column's background color — see below): "Recent Trades"
(`load_trades()` — Broker B's `broker_b_trades` and Broker F's `forex_b_trades` (live only) `UNION ALL`-ed into one combined timeline, not two separate tables; Broker A is not shown (13 Oct 2026) —
most recent 20 combined by `open_ts`, with an extra `broker` column (`'Broker B'`/`'Broker F'`,
a SQL literal, not a real column on either table) so `rule_name` alone doesn't have to be the only way
to tell which engine opened a row; columns renamed for display and `$`-formatted, `exit_price`/
`close_ts`/`pnl` are `—` for the still-open trade, if any). **Gotcha:** `st.dataframe` doesn't apply
`Styler.apply_index()` styling to the plain pandas index column (confirmed empirically -- it renders
with no visible effect), so the leftmost "#" row-number column is a real data column instead
(`trades.insert(0, "#", range(len(trades)))`, captured from `pnl`'s raw numeric sign into `trade_won`
*before* `pnl` gets formatted to a display string), colored green (win, `pnl > 0`) or red (loss,
`pnl < 0`) via `Styler.apply(..., subset=["#"])` on that data column, which `st.dataframe` *does* honor
-- an open or exactly-breakeven trade's "#" cell is left unstyled. `hide_index=True` drops the
now-redundant default index next to it. `readings`/
`alerts`/`trades`/`broker_b_trades` timestamps are all stored as UTC (`storage.py`'s
`datetime.now(timezone.utc)`)
regardless of where the poll job or dashboard happen to run — the "last loaded" caption and the Recent
Trades table are the only places that convert to a human timezone for display, all
through the shared `to_display_str()` helper, to `DISPLAY_TZ` (`America/New_York`, matching the
project's existing scheduling convention — see "Scheduling" below). The `readings` timestamps are not rendered on the dashboard any more.

**Storage is Postgres (Neon), not SQLite** — despite `market_data.db` and `streamlit.log` still sitting
in the repo root (gitignored, unused leftovers from an earlier local-SQLite version). `storage.py` and
`dashboard.py` both read `DATABASE_URL` and share the same DB across the poll job and the dashboard,
which run in two completely separate deployments.

**Scheduling**: GitHub Actions' own `schedule:` cron trigger was tried and found unreliable (confirmed
via the Actions API: it didn't fire at all for 90+ minutes on a 5-minute cron). The workflow
(`.github/workflows/poll.yml`) now only declares `workflow_dispatch`, and an external service
(cron-job.org) calls the `POST /repos/.../actions/workflows/poll.yml/dispatches` API every 5 minutes to
trigger it — this is the actual scheduler. `.github/workflows/frequency_check.yml` follows the same
pattern for `frequency_check_job.py`, but weekday mornings (6 AM America/New_York, Monday–Friday)
instead of every 5 min — same reasoning for avoiding GitHub's own `schedule:` (UTC-only, no DST
handling), plus cron-job.org lets both the specific time and the weekday-only restriction be set
directly, in `America/New_York`, without any code in this repo.
`.github/workflows/release_watch_adp.yml`/`release_watch_nfp.yml` follow the same pattern for
`release_watch_job.py` (see "Same-minute release detection" above), weekdays at 8:14am/8:29am
America/New_York respectively. `.github/workflows/ta_forecast.yml` follows the same pattern for `ta_forecast_job.py` (see "XAU/USD
technical forecast" above), weekdays at 7:00am, 10:00am and 2:00pm America/New_York (three cron-job.org
entries for the same workflow; three runs since 6 Oct 2026, earlier 6:45am/11:45am). `.github/workflows/oil_weekly_watch.yml` follows the same pattern again
for `oil_weekly_job.py` (see "API Weekly Crude Oil Stock data" above), but triggered *repeatedly* —
roughly every 10 minutes across a Tuesday-evening window (~3pm-6pm ET) — rather than once, since that
report's release minute is far less precise than ADP/NFP's. All six workflows need their own
cron-job.org job pointed at their `workflow_dispatch` endpoint — that setup (including the weekday
exclusion, the two release-watch workflows' specific 8:14am/8:29am trigger times, and the oil-weekly
workflow's Tuesday-only repeated-trigger window) lives in the cron-job.org account, not in this repo.
**Weekday morning sequence (4 Oct 2026)**: cron-job.org fires, in America/New_York, weekdays only: 6:00 `frequency_check.yml`, 6:15 `stop_loss_analysis.yml`
(auto-applies its stop settings), 6:30 `block_rules_analysis.yml` (writes a `block_rules` row), 7:00 `ta_forecast.yml` (first TA run of the day, from 12 Oct 2026 at the same moment the 7:00 trading window opens -- until its row lands, `broker_b.armed_candidates()` arms nothing because the latest row is not from today's ET date; the others run at 10:00 and 14:00). The order matters: BRA replays trades with the stop settings SLA just set, and the TA run's levels come after
both. These cron-job.org entries live in the cron-job.org account, not in this repo.
`telegram_webhook/` (see "Inbound Telegram commands" above) is the one exception to this whole
scheduling section — it's not a GitHub Actions job at all, so it has no cron-job.org entry; Telegram
pushes to it directly, on its own schedule of "whenever a message is sent."
`frequency_check_job.py` reruns `frequency_test.py`'s companion-swing study fresh (see the "Two
separate frequency-test workflows" entry above for the full methodology) and rewrites
`intrahour_swing_thresholds.json` with whichever of the twenty-four indicator/window combinations'
newly computed averages actually differ from what's on disk — see the "Automatic (weekday mornings,
unattended)" workflow above for how this differs from an interactive session's frequency test. A
Telegram message is sent every run either way, listing all twenty-four indicator/window combinations and
whether each was left unchanged or updated (old threshold -> new threshold).
`.github/workflows/frequency_check.yml` is what actually applies the change: after the script runs, if
`intrahour_swing_thresholds.json` changed, the workflow commits it on a new branch, opens a PR, and
merges it (`gh pr merge --squash`, no `--admin` bypass) — so on a `main` with branch protection
requiring reviews or passing checks, that merge step simply fails and the PR sits open for a human to
merge instead of silently forcing it through. Whether the default `GITHUB_TOKEN` is allowed to
create/merge PRs at all, and whether this workflow's runs are exempted from `main`'s review
requirement, are repository settings the owner configures directly in GitHub — not something this
workflow file controls, same as the cron-job.org scheduling setup above. `poll.yml` has a `concurrency` group (one running + one waiting, `cancel-in-progress: false`) and a 10-minute job timeout, added 5 Oct 2026 after GitHub-hosted runners went unassigned for ~45 minutes (7 runs cancelled unstarted, readings gaps of 10-45 min, Broker B touches noticed 9-20 min late); the cron-job.org triggers themselves fired on time. `poll.yml` itself never
commits anything back to the repo — `check_broker_trades()`'s trades go straight to the `trades` table
in Postgres, not to a file, so `poll.yml` only needs the read/query secrets it already had
(`DATABASE_URL` etc.), not repo write access.

**Secrets arrive three different ways** depending on where the code runs:
- Locally: `.env` file + `python-dotenv` (`load_dotenv()` in `data_fetcher.py`, `storage.py`, `notifier.py`)
- GitHub Actions: repo secrets injected as env vars in `poll.yml`
- Streamlit Community Cloud: `st.secrets`, bridged into `os.environ` at the top of `dashboard.py` before
  `storage` is imported (since `storage.DATABASE_URL` is read once at import time)

Required env vars: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TWELVE_DATA_API_KEY`, `FRED_API_KEY`,
`DATABASE_URL` (see `.env.example`).

**Poll interval is 5 minutes** (`config.POLL_INTERVAL_MINUTES`) — not arbitrary. Twelve Data's free
tier caps at 800 requests/day (1-minute polling of gold alone would need 1,440/day), and `inflation`/
`financial_stress` only update daily/weekly from FRED regardless of poll frequency, so polling faster
wouldn't add real signal, just burn through rate limits faster.

## Subagents

`.claude/agents/technical-analyst.md` defines a **read-only** subagent (no `Edit`/`Write` tools) for
studying gold price action/indicators using this project's real data. It's instructed to ask
clarifying questions, plan any recommended change, and explicitly request permission before
implementation — it cannot self-edit code even if asked to. Note: `.claude/agents/` files are only
loaded at session start, so a newly-added or edited agent definition won't be callable until the next
session.

`.claude/agents/broker.md` defines the **Broker** subagent, covering both engines — unlike the
mechanisms above, its actual trading logic is NOT this subagent; it's the fully automated `broker.py`
(Broker A) and `broker_b.py` (Broker B) (see the "Broker A"/"Broker B automated paper-trading" entries
above), which run every poll with no human/session involved. The subagent itself is **read-only**
(`Read`, `Grep`, `Glob`, `Bash` — no `Edit`/`Write`, same as `technical-analyst`): it explains rules
explains why a
specific trade in the Postgres `trades` or
`broker_b_trades` table fired, and analyzes performance by rule/engine, querying those tables plus
`alerts`/`ta_forecasts` directly (there is no markdown trade log to read instead). It reads
`broker.py`/`broker_b.py` for the rules (its file keeps only the rule names and a table guide, slimmed down
3 Oct 2026 because a prose copy of the rules kept drifting), and never edits any of them; a proposed rule change is drafted in prose and handed
off for the user or a coding session to apply to both files together. It's invoked on demand like
`technical-analyst`.

**Broker end-of-day review (`broker_review.py`, `broker_daily_reviews` table, added 3 Oct 2026)**: each weekday after the
5:00 PM ET close, the `broker` subagent reviews every Broker A/B trade that opened or closed that ET day -- per trade: what was
good, what was bad, what could be improved or changed -- sends it to Telegram (🔵🟦 `BROKER DAILY REVIEW`) and logs it in
`broker_daily_reviews` (`review_date` UNIQUE, `trade_count`, `total_pnl`, `analysis`, `trade_reviews` JSONB). Observation only: it
never edits code or settings. The analysis runs as a Claude Code Routine (the same scheduled-infrastructure pattern as the ADP/NFP
release watcher, since a subagent can't run inside a GitHub Actions job); `broker_review.py trades` gives it the day's data and
`broker_review.py save` is its only write path (it talks to Neon over its HTTPS SQL endpoint, `https://<pooler host>/sql`, not psycopg2: a Routine's cloud sandbox only has an HTTPS proxy, so a raw Postgres connection on port 5432 hangs there even with full network access) (saves first, then sends; no-op if the date already has a row, so a re-fire can't
duplicate). No trades that day = nothing sent. Procedure: the "End-of-day review workflow" in `.claude/agents/broker.md`.
**Broker F review (13 Oct 2026)**: Broker F gets its own review, not mixed into the A/B one: `broker_review.py trades-f [date]` lists that ET day's live `forex_b_trades` (with `exit_reason`, `stop_level`), `broker_review.py save-f DATE FILE` saves to `broker_f_daily_reviews` (same columns as `broker_daily_reviews`, created on first use) and sends it to Telegram prefixed 🟪 `BROKER F DAILY REVIEW`. Same JSON format and procedure as above; no Routine is scheduled for it yet, so it runs on request.

`.claude/agents/fundamental-analyst.md` defines a subagent (no `Edit`/`Write` tools, same as
`technical-analyst` and `broker`) for analyzing scheduled macro data releases (NFP, CPI, PPI, retail
sales, jobless claims, etc.) and how they move gold. Unlike `technical-analyst`, it *is* meant to query
Postgres — release-by-release data (e.g. the `nfp_reports` table) lives there, not in markdown, per the
"NFP fundamental-analysis data" entry above. It reads `docs/fundamental-analysts/fundamental-analyst-*.md` for
context/methodology (`docs/fundamental-analysts/fundamental-analyst-nfp-log.md`, `docs/fundamental-analysts/fundamental-analyst-adp-log.md`, and
`docs/fundamental-analysts/fundamental-analyst-oil-weekly-log.md`; more will be added the same way as other releases get
their own research), the same way `technical-analyst` reads `docs/technical-analysts/technical-analyst-*-log.md`. It's
read-only and plans-then-asks for everything **except** one pre-approved live action, scoped to
`nfp_reports`/`adp_reports` only (not `oil_weekly_reports` — see "API Weekly Crude Oil Stock data"
above for why that one's fully automated instead): when a release just printed, its "New-release
recommendation workflow" lets it send exactly one Telegram message (`notifier.send_telegram_message()`)
recommending gold's likely
5/10/15-minute move, and record the release in `nfp_reports` via `storage.insert_nfp_report()`/
`update_nfp_report_reaction()` — without stopping to ask first, since the user has already authorized
that specific pairing of actions. It still never touches any other table, edits any file, or sends
Telegram outside that one workflow; everything else (a threshold change, a new indicator, a dashboard
tweak) is a plan handed back to the user or a coding session, same as the other two subagents.
