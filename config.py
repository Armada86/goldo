"""Indicators to track and the rules that trigger an alert."""

import json
from datetime import time
from pathlib import Path

# yfinance tickers.
INDICATORS = {
    "gold": "GC=F",
    "dxy": "DX-Y.NYB",
    "us10y": "^TNX",
    "gld": "GLD",
    "iau": "IAU",
    "gldm": "GLDM",
    "gdx": "GDX",
    "gdxj": "GDXJ",
    "ring": "RING",
}

# Live gold price (Twelve Data spot quote, not yfinance).
GOLD_SPOT_SYMBOL = "XAU/USD"

# Indicators whose price/alert values are dollar-denominated (vs. index points/yield points) --
# picks the "$" unit in rules.py/frequency_test.py/frequency_check_job.py/dashboard.py alike, one
# shared list instead of repeating the same per-name check in each.
DOLLAR_UNIT_NAMES = {"gold", "gld", "iau", "gldm", "gdx", "gdxj", "ring"}

# FRED series.
FRED_SERIES = {
    "inflation": "T10YIE",
    "financial_stress": "STLFSI4",
    "interest_rate": "DFF",
    # Scheduled macro releases (flat between releases, jumps once per print).
    "empire_state_manufacturing": "GACDISA066MSFRBNY",
    "retail_sales": "RSAFS",
    "industrial_production": "INDPRO",
    "capacity_utilization": "TCU",
    "housing_starts": "HOUST",
    "adp_employment": "ADPMNUSNERSA",
    "nonfarm_payrolls": "PAYEMS",
    "unemployment_rate": "UNRATE",
    "initial_jobless_claims": "ICSA",
    "cpi": "CPIAUCSL",
    "ppi": "PPIFIS",
}

# Scheduled-macro-report subset of FRED_SERIES — excluded from the dashboard.
MACRO_REPORT_NAMES = [
    "empire_state_manufacturing",
    "retail_sales",
    "industrial_production",
    "capacity_utilization",
    "housing_starts",
    "adp_employment",
    "nonfarm_payrolls",
    "unemployment_rate",
    "initial_jobless_claims",
    "cpi",
    "ppi",
]

# Every tracked indicator name (used by the poll loop, storage, and alerting).
ALL_INDICATOR_NAMES = list(INDICATORS) + list(FRED_SERIES)

# Non-macro-report FRED series also excluded from the dashboard (at the user's request) — still
# polled, stored, and alerted on like everything else, just not shown in the symbols table, since
# their once-daily/weekly update cadence looks out of place next to the other rows' continuous
# intraday prices.
DASHBOARD_EXCLUDED_NAMES = ["inflation", "financial_stress", "interest_rate"]

# Gold technical readings the poll computes from the 15-min candles it already fetches for the RSI alert and stores in
# `readings` (not in INDICATORS -- they aren't fetched from a data source); the dashboard shows their latest values.
TECHNICAL_READING_NAMES = ["rsi", "adx", "atr"]

# Indicators shown on the dashboard (tiles + chart).
DASHBOARD_INDICATOR_NAMES = [
    name for name in ALL_INDICATOR_NAMES
    if name not in MACRO_REPORT_NAMES and name not in DASHBOARD_EXCLUDED_NAMES
]

# Poll interval, in minutes.
POLL_INTERVAL_MINUTES = 5

# Percentage move (since previous poll) that triggers an alert.
PCT_CHANGE_ALERT_THRESHOLD = {
    "inflation": 1.0,
}

# Absolute move (since previous poll) that triggers an alert.
ABS_CHANGE_ALERT_THRESHOLD = {
    "gold": 5.0,
}

# Indicators that alert on any change from the previous poll.
VALUE_CHANGE_ALERT_NAMES = [
    "financial_stress",
    "interest_rate",
    "empire_state_manufacturing",
    "retail_sales",
    "industrial_production",
    "capacity_utilization",
    "housing_starts",
    "adp_employment",
    "nonfarm_payrolls",
    "unemployment_rate",
    "initial_jobless_claims",
    "cpi",
    "ppi",
]

# Trailing-window sizes (minutes) checked by check_intrahour_swing_alerts.
# The old single 60-minute window has been dropped in favor of three shorter,
# independently-thresholded windows.
INTRAHOUR_SWING_WINDOWS_MINUTES = [15, 10, 5]

# Absolute high-low swing over each trailing window in
# INTRAHOUR_SWING_WINDOWS_MINUTES that triggers an alert, per indicator. Lives in its own JSON
# file (not inline here) because frequency_check_job.py rewrites it automatically every
# weekday morning -- see docs/frequency-test-thresholds.md for the companion-swing
# methodology, and the "Standing frequency test workflow" in CLAUDE.md.
INTRAHOUR_SWING_THRESHOLDS_PATH = Path(__file__).parent / "intrahour_swing_thresholds.json"

with open(INTRAHOUR_SWING_THRESHOLDS_PATH) as _f:
    INTRAHOUR_SWING_ALERT_THRESHOLD = {
        name: {int(window): value for window, value in by_window.items()}
        for name, by_window in json.load(_f).items()
    }
del _f

# Whether check_intrahour_swing_alerts' alerts (gld/iau/gldm/gdx/gdxj/ring/dxy/us10y) are sent to
# Telegram. Off: they're still saved to the alerts table every poll, since broker.py's entry rules
# read them from there -- only the Telegram message is skipped.
INTRAHOUR_SWING_SEND_TELEGRAM = False

# Dollar move gold spot itself must swing, within the matching window, to count as a "gold
# event" for frequency_test.py's companion-swing study -- $5 in 5 min, $10 in 10 min, $15 in
# 15 min. Each of the eight indicators' thresholds is then the average of what that indicator
# was doing, in that same window, at every one of those events (see frequency_test.py).
GOLD_SWING_THRESHOLDS = {5: 5.0, 10: 10.0, 15: 15.0}

# How far back frequency_test.py looks (rolling window, recomputed fresh each run -- not a
# fixed historical range). Twelve Data can paginate true 1-minute bars back this far for gold
# and the six gold ETFs; yfinance cannot (its 1-minute bars are capped at ~7-8 days), which is
# why dxy/us10y -- the two indicators frequency_test.py still sources from yfinance, at 5-min
# resolution -- are the coarser-grained pair. See docs/data-sources.md.
FREQUENCY_TEST_LOOKBACK_DAYS = 30

# Trading hours shared by all eight intrahour-swing indicators (gld/iau/gldm/gdx/gdxj/ring/
# dxy/us10y), America/New_York, weekdays only. frequency_test.py only counts a gold event (and
# the companion swings measured against it) when the *entire* window falls inside this range,
# so every indicator actually has a chance to have moved. The tightest constraint is us10y
# (^TNX only quotes ~8:20am-2:55pm ET); the six equity ETFs trade 9:30am-4pm ET; dxy is
# near-24hr. See docs/data-sources.md for how these hours were determined.
COMMON_SESSION_START_ET = time(9, 30)
COMMON_SESSION_END_ET = time(14, 55)

# Simple moving-average crossover on gold price, evaluated on daily closes.
SMA_SHORT = 20
SMA_LONG = 50

# RSI on gold spot only.
RSI_PERIOD = 14
RSI_OVERBOUGHT_THRESHOLD = 70
RSI_OVERSOLD_THRESHOLD = 30

# ADX(14) on gold spot's 15-min candles (same series as RSI). Gates Broker A/B entries -- see
# broker._adx_confirms() / broker_b._adx_confirms(). Textbook cutoffs, not yet calibrated on our own
# trades (entry_context logs adx14 on every trade so they can be).
ADX_PERIOD = 14
ADX_TRENDING_THRESHOLD = 25  # at/above: a real trend -- fades are blocked (RSI blocks are never waived)
ADX_CHOP_THRESHOLD = 20  # below: no trend -- breakouts, (since 29 Nov 2026) Broker B/F fades and Broker A's momentum consensus are blocked
# Broker B's breakout ADX cutoff (block_rules.adx_chop) is never allowed below this, even if the block_rules table says so
# (6 Oct 2026: BRA had lowered it to 18 and B #48 bought a breakout at ADX 18.54 and lost the full stop). BRA's grid starts here too.
ADX_CHOP_FLOOR = 20

# Broker B entry gates added 3 Oct 2026 after Friday 2 Oct's review (4 of 5 trades stopped out). Both are
# hand-picked from a 15-trade sample (see broker_b.py); validate with a backtest/`start SLA` before tightening.
# ATR(14) on gold's 15-min candles: at/above this the $10 stop is about one ATR wide, i.e. inside normal noise
# (ATR was ~$5-10 on earlier days, $11-13 on all five of Friday's trades). Blocks every Broker B rule.
ATR_PERIOD = 14
ATR_HIGH_VOLATILITY_THRESHOLD = 12.0
# TA re-run shadow log (17 Oct 2026, ta_rerun_shadow.py): LOG-ONLY. When gold is this many ATR(14, 15-min) away from both fade levels in
# force, the poll records the TA run it would have started and the fade levels that run would have produced (no TA run, no Telegram, no
# effect on any broker). Reviewed after a week against the 17 Oct simulation (docs/studies-25-plus.md) before anything is built for real.
TA_RERUN_SHADOW_ATR_MULTIPLE = 2.0
TA_RERUN_SHADOW_COOLDOWN_MINUTES = 60  # minimum gap after the last TA run or logged event
TA_RERUN_SHADOW_MAX_PER_DAY = 3
TA_RERUN_SHADOW_MIN_LEVEL_CHANGE = 3.0  # $; the would-be fade levels count as "different" only if one moved by at least this
# Profit lock for every trade (26 Oct 2026, all brokers that use broker._scan_exit: A, B, F): once the best profit reaches
# PROFIT_LOCK_ACTIVATION the stop follows PROFIT_LOCK_DISTANCE behind the best price (only ever raising the stop, never lowering it), whatever the
# ordinary `make trail` or fade settings say. Replay of 103 trades (45 days): +$109.38 vs +$101.72 without it; negative below ~$18, noisy above,
# hand-picked at the user's request -- re-check on about 31 Oct 2026 (docs/studies-25-plus.md, study 27).
PROFIT_LOCK_ACTIVATION = 20.0
PROFIT_LOCK_DISTANCE = 5.0
# Broker B fade exit rule (see broker.py): once a TA-Zone-* trade reaches its opposite fade level its stop locks there and trails
# this many $ behind the best price; before that it has no ordinary trailing stop and its hard stop is capped at the second value.
FADE_LOCK_TRAIL_DISTANCE = 5.0
FADE_STOP_LOSS_CAP = 15.0
# ... and that "no ordinary trail before the lock" applies only when the lock level is within this many $ of the entry (9 Oct 2026): a fade
# whose opposite level is further away keeps the ordinary trail (plus the lock and the capped stop). Replay of 60 trades: +$62 with no trail
# at any distance, +$187 with the ordinary trail always, +$194.5 with this $15 cutoff (docs/broker-b.md).
FADE_NO_TRAIL_MAX_LOCK_DISTANCE = 15.0
# ... and for such a near-lock fade the ordinary `make trail` settings are replaced (16 Oct 2026) by this fixed trail: once the trade is
# FADE_NEAR_TRAIL_ACTIVATION in profit the stop follows FADE_NEAR_TRAIL_DISTANCE behind the best price (before that only the capped hard
# stop protects it; the lock at the opposite level still applies on top). Before 16 Oct 2026 a near-lock fade had no trail at all.
FADE_NEAR_TRAIL_ACTIVATION = 10.0
FADE_NEAR_TRAIL_DISTANCE = 5.0
# Bias/ADX shadow flag (23 Oct 2026, LOG ONLY, Broker B and Broker F): a fade (TA-Zone-*) taken against the TA bias -- a buy while the bias
# score is negative, a sell while it is positive -- by at least this many points, with ADX(14) at or above the second value, is flagged
# `shadow_bias_adx: true` in the trade's entry_context. Nothing is blocked; the flag is only there to compare flagged and unflagged fades
# later (docs/studies-25-plus.md study 26). Cutoffs picked from a 62-fade replay on 23 Oct, which found only 5 such trades (1 win, -$30).
SHADOW_BIAS_ADX_MIN_BIAS = 4.0
SHADOW_BIAS_ADX_MIN_ADX = 25.0
# Quiet-market shadow flag (2 Nov 2026, LOG ONLY, Broker B and Broker F, every rule, study 35 in docs/studies-25-plus.md): a trade entered with ATR(14, 15-min)
# below the first value AND ADX(14) below the second is flagged `shadow_quiet_market: true` in its entry_context. Nothing changes for the trade: the
# study 35 replay only suggested that, in such a market, activating the trail at +$10 instead of +$3 would have stopped fewer trades out in the chop
# (Broker F #48). Cutoffs picked from a 136-trade replay with about 70 variants tried, so they are a hypothesis to judge on later trades.
SHADOW_QUIET_MAX_ATR = 6.0
SHADOW_QUIET_MAX_ADX = 20.0
# Stretched shadow flag (4 Nov 2026, LOG ONLY, Broker B and Broker F, every rule, study 39 in docs/studies-25-plus.md): from 1h gold candles at entry,
# `bb20_pos_1h` = (price - SMA20) / (2 x stdev of the last 20 closes), i.e. +1 = on the upper Bollinger band (20, 2) and -1 = on the lower, and
# `ext_sma20_1h_pct` = % distance of price from the 1h SMA(20). `shadow_stretched: true` when the trade chases the move: a Buy with
# bb20_pos_1h >= SHADOW_STRETCHED_BB_POS or ext >= SHADOW_STRETCHED_EXT_PCT, a Sell with the mirror image. Nothing is blocked or changed. Cutoffs are
# hand-picked from a third-party report (4 Nov 2026), not calibrated; the raw values are logged so the 28 Nov review can pick better ones.
SHADOW_STRETCHED_BB_POS = 1.0
SHADOW_STRETCHED_EXT_PCT = 2.0
# Candle-pattern shadow flag (12 Nov 2026, LOG ONLY, Broker B and Broker F, every rule, study 43 in docs/studies-25-plus.md): `candle_patterns.py` reads the last
# two CLOSED 15-min gold candles at entry; `candle_15m` / `candle_15m_prev` hold their pattern names (bull_engulfing, bear_engulfing, hammer, shooting_star, doji,
# inside_bar, none) and `shadow_candle_support` is true when either one points the way of the trade (a Buy after a bullish pattern, a Sell after a bearish one).
# A candle under CANDLE_MIN_RANGE_ATR x ATR(14) is noise and gets no pattern. Nothing is blocked or changed. A 52-day edge check (`python candle_pattern_study.py
# --edge`) found no pattern with a t-stat above 1.6, so this is logged to be judged on trades, not because an edge was found.
CANDLE_MIN_RANGE_ATR = 0.5
# Spike gate (live since 8 Oct 2026, Broker B, split by rule type): blocks an entry when the last 15 one-minute bars' entry-side
# high-low range is at/above this multiple of ATR(14) on 15-min candles -- ATR lags a sudden spike (B #48: range 12.5 vs ATR 6.08
# = 2.06x, lost the full stop). Fades (TA-Zone-*) trade the reversal AFTER a run into the level, so they get the looser gate (only
# the extreme spikes, 2.6x+ in the 35-trade replay of 8 Oct, lost money); breakouts follow the move and get the tighter one.
# Fade multiple raised 2.5 -> 3.0 on 9 Oct 2026: a textbook 4170.60 support fade (range $15.89 = 2.59x ATR, mostly the drop INTO the level)
# was blocked and the bounce was +$13. A 3.0 limit still blocks the one real spike in the B #54-61 sample (#59, 3.28x).
# Fade multiple lowered 3.0 -> 2.0 on 31 Oct 2026 (studies review, user approved): 9 trades in 6 events, expected +$39-52 in replay, medium-low confidence.
# Defaults/fallback only: the live values come from the block_rules table, which `start BRA` tunes (see block_rules.py).
# Fade multiple raised 2.0 -> 3.0 on 4 Nov 2026 together with the separate fade ceiling below (user approved; study 26 in docs/studies-25-plus.md).
SPIKE_FADE_ATR_MULTIPLE = 3.0
SPIKE_BREAKOUT_ATR_MULTIPLE = 2.0
SPIKE_RANGE_BARS = 15  # one-minute bars in the range window
# Absolute ceiling on that range, all four Broker B rules (21 Oct 2026): the ATR multiples above never bit in Broker F's first 30 live trades
# (3.0x ATR is $15-27). The 8 entries with a 15-min range >= $10 won 2 and lost $52.11 (the 22 others made +$53.09), 4 of the 6 full-stop
# losses among them. Hand-picked from 30 trades -- not in block_rules, so BRA does not tune it.
SPIKE_RANGE_MAX_DOLLARS = 10.0  # breakouts: unchanged (fades use the separate ceiling below)
# Fades have their own, higher ceiling since 4 Nov 2026 (user approved): on 52 Broker F fades + spike-blocked fade touches, a $16 ceiling with a 3.0x
# multiple gained +$17.68 against +$13.27 for the live $10/2.0x pair, blocking only 3 events (2 full stops). Small sample: re-check at the 28 Nov review.
# Lowered 16 -> 10 on 30 Dec 2026 (user decision after the end-of-day review study): Broker F's 33 fades entered with a 15-min range of $10 or more
# lost $156 (42% win), negative in both halves (-$74 / -$82), while the 88 fades below $10 made +$10. The same $10 as the breakout ceiling.
# Kill criterion: after about 15 blocked fades replay them; revert (16) if they would have made more than they cost.
SPIKE_FADE_RANGE_MAX_DOLLARS = 10.0
# RSI(14) exhaustion on the two FADE rules (the breakout rules already use RSI_OVERBOUGHT/OVERSOLD above):
# TA-Zone-sell blocked at/above the first, TA-Zone-buy at/below the second (both 68-and-up fade-sells lost).
FADE_RSI_OVERBOUGHT_THRESHOLD = 68
FADE_RSI_OVERSOLD_THRESHOLD = 32

# Broker K (22 Oct 2026, broker_k.py): independent paper broker trading strong gold trends from RSI/ADX/ATR alone -- no levels, block rules,
# alerts or other broker's settings. Values come from broker_k_backtest.py --study wide (6 weeks of 1-minute bars): ADX >= 35 without requiring it
# to be rising, RSI on the trade's side of 50 but not exhausted, ATR in a workable band, fixed $12 take-profit / $8 stop-loss, 60-minute time stop.
# Hand-picked from a small sample (~65 trades), so a starting point to judge on the live paper record, not a calibration; the $2-6 "very small"
# limits and pullback entries tested in the same study lost money.
K_ADX_MIN = 35.0
K_RSI_BUY_MIN = 50.0   # a Buy needs RSI(14) in [K_RSI_BUY_MIN, K_RSI_BUY_MAX]; a Sell the mirror image (100 - each)
K_RSI_BUY_MAX = 70.0
K_ATR_MIN = 3.0
K_ATR_MAX = 12.0
K_TAKE_PROFIT = 12.0   # $ per troy ounce
K_STOP_LOSS = 8.0
K_TIME_STOP_MINUTES = 60
K_ENTRY_START_HOUR = 8  # ET: first entry hour (user decision 26 Dec 2026, was 7). Study 36 rerun: K's 7 AM entries lost $69.57 on 10 live trades (8 stop-outs) and $34.70 on 11 replayed; starting at 8 would have made +$64 on 57 replayed trades. Exits and the 5 PM end are unchanged.
K_MAX_SPREAD = 1.50    # $: no entry when the live bid-ask spread is wider (study 36: live #10 paid $3.04; the replay flips negative near $1.00-1.20). Unknown spread fails open.
K_PAUSE_AFTER_STOPS = 2          # this many consecutive stop-loss closes ...
K_PAUSE_MINUTES = 30             # ... pause new entries for this long after the last one (risk limit, study 36)

# --- Broker R: short-range fade paper broker (broker_r.py, ta_short.py; 5 Nov 2026) ---
# Fades only, tight levels, fixed exits: no trail, no block rules, no stop-loss analysis.
R_TAKE_PROFIT = 5.0              # $ per troy ounce: no longer a fixed take-profit (16 Nov 2026) -- the profit at which the stop locks (R_LOCK_PROFIT); ta_short.py still draws it as the first target
R_STOP_LOSS = 5.0                # initial stop: -$5
R_LOCK_PROFIT = R_TAKE_PROFIT    # once the best profit reaches this, the stop moves to this profit and never goes below it (secures +$5)
R_TRAIL_DISTANCE = 5.0           # from +$10 of best profit upward the stop trails this far behind the best price (best - 5)
R_SHADOW_TAKE_PROFIT = 7.0       # LOG ONLY (6 Nov 2026, study 41): a second, hypothetical exit scored beside every Broker R trade; never trades
R_SHADOW_STOP_LOSS = 4.0
R_LEVEL_MIN_DISTANCE = 3.0       # short-range TA: a resistance/support must be at least this far from price ...
R_LEVEL_MAX_DISTANCE = 10.0      # ... and at most this far (user: "not more than 5 to $10 away")
R_LEVEL_STEP = 5.0               # round-number candidates every $5 (guarantees a level each side)
R_TA_INTERVAL_MINUTES = 30       # a new short-range TA every half hour (ET :00 / :30 slots, 7am-5pm weekdays)
R_TA_FORECAST_MAX_AGE_MINUTES = 40   # Broker R ignores a short-range forecast older than this (a missed run must not leave stale levels armed)
R_MAX_TRADES_PER_LEVEL = 2       # like Broker B: a level re-arms only after a win, at most this many trades per forecast row

# 29 Nov 2026 (user decisions after the full study rerun):
# Broker R may not place real FOREX.com demo orders any more (R live: 147 trades -$110.84; paper -$19.92). R keeps trading as paper.
# Re-enable only by setting this True AND FOREX_R_MODE=live.
R_LIVE_ENABLED = False
# SLA and BRA auto-tuning (stop loss / block rules) is paused until this date (ET) so the new settings can be measured; the jobs only print.
TUNING_PAUSED_UNTIL = "2027-01-11"  # extended from 2026-12-28 on 26 Dec 2026 (user decision, after the 26 Dec review)

# 14 Dec 2026 (user decisions after the 12 Dec scorecard):
# Broker R is deleted from trading: R paper -$154.30 on 163 trades since 30 Nov (-$164 since 12 Oct). False = no new R entries and no short-range TA runs;
# an R trade still open is managed to its close, and R's history stays in the database and on the dashboard.
R_ENABLED = False
# Broker B/F fades blocked at ADX < adx_chop (added 29 Nov) -- reverted: Broker F -$44.22 on 22 trades since 30 Nov, below the -$40 line. False = off.
FADE_LOW_ADX_BLOCK = False

# Overnight take-profit (Broker F live only, added 23 Dec 2026, user request): once the 7am-5pm ET entry window has closed, an open live
# position gets a take-profit at entry +/- OVERNIGHT_TP_DISTANCE next to its stop, so a move after 5pm is not missed while nothing watches
# the price. Removed again when the next entry window opens, so the normal trailing stop takes over.
OVERNIGHT_TP_ENABLED = True
OVERNIGHT_TP_DISTANCE = 10.0

# RSI mid-zone entry block (26 Dec 2026, user decision, Broker B and Broker F): no new entry, fade or breakout, while gold's RSI(14, 15-min)
# is from RSI_MIDZONE_BLOCK_MIN up to but not including RSI_MIDZONE_BLOCK_MAX. Broker F's 47 trades in that band lost $216 (40% win)
# against +$143 for the other 99; negative in both halves of the history (-$107 / -$109), permutation p 0.007 but about 20 buckets were
# tried, so the corrected figure is nearer 0.13: a start, not a calibration. Unknown RSI lets the trade through. Switch: RSI_MIDZONE_BLOCK_ENABLED.
# Kill criterion: after about 20 blocked entries replay them; revert if they would have made more than they cost, or if Broker F is
# below -$40 from 28 Dec 2026. Review 11 Jan 2027.
RSI_MIDZONE_BLOCK_ENABLED = True
RSI_MIDZONE_BLOCK_MIN = 45.0
RSI_MIDZONE_BLOCK_MAX = 55.0

# Level-flip block (30 Dec 2026, user decision, Broker B and Broker F, fade rules only): no fade in the opposite direction at a level (within
# LEVEL_FLIP_DISTANCE dollars) that already had a fade trade earlier the same ET day. A support that breaks becomes resistance (or the reverse)
# and the opposite fade was stopped out every time: 6 level-days since 12 Oct, 6 of 6 flipped trades lost the full stop, -$90.35. Same-direction
# re-entries (a bounce that is tried again) are not affected. Breakouts are not affected. Fails open on a database error. Switch: LEVEL_FLIP_BLOCK_ENABLED.
# Kill criterion: after about 10 blocked flips replay them; revert if they would have made more than they cost.
LEVEL_FLIP_BLOCK_ENABLED = True
LEVEL_FLIP_DISTANCE = 3.0
