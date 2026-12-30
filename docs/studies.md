# Studies and tests log

A running list of the studies, backtests and tests run on this project, with what each found and what changed.
Compiled 17 Oct 2026 from `CLAUDE.md`, the other docs and the git log, so a study that was never written down is
missing. Add new ones at the bottom of their section (or under "Open / to repeat").

## Threshold and alert calibration
1. **Intrahour-swing frequency test** (`frequency_test.py`, `docs/frequency-test-thresholds.md`). Replaced the original
   event-rate target/tolerance search with the average companion swing over 30 days; reruns every weekday morning.
2. **Co-flagging study** (same doc). How often the indicators move together, for the seven Broker A indicators and all
   eight. Led to `Consensus6of8` becoming `Consensus5of7` (US10Y dropped).
3. **Data-source comparisons** (`docs/data-sources.md`). Why spot gold comes from Twelve Data, why DXY and US10Y stay on
   yfinance 5-minute bars, FRED versus FMP, the FMP history cap.

## Broker A and B entry filters (each came from a live loss)
4. **25 Sep, Broker A sell loss.** Added the RSI filter and the strict DXY confirmation.
5. **25 Sep, Broker B double loss** (9 pm ET). Added trading hours, the DXY check, and the RSI check on breakouts.
6. **25-30 Sep, phantom and stale-touch fixes.** Retreat-before-touch rule, no retroactive fills for a new forecast,
   blocked touches consumed in full, 7-minute touch-age limit.
7. **29 Sep, Twelve Data versus FOREX.com mismatch** (an $11 gap on a take-profit). Candle scans moved to FOREX.com bid/ask.
8. **1 Oct, ADX filters.** Textbook cutoffs, still to be calibrated.
9. **2 Oct end-of-day review** (5 trades, 1 win). Added the ATR cap and fade RSI gates on 3 Oct.
10. **6 Oct fixes.** Removed the ADX waiver after B #45; tried and dropped an ADX direction version (+DI/-DI); DXY gate
    needs 3 consecutive adverse polls.
11. **8-9 Oct, spike gate.** Replay of 35 trades: +$25.75 to +$76.89. Fade multiple raised from 2.5 to 3.0 after a 2.59x
    support fade bounced.

## Exit-rule studies
12. **2 Oct, trailing stop backtest** (28 trades). Trailing stop +$42.46 against +$40 for fixed $10/$10; tighter trails and
    early breakeven locks lost money.
13. **5-7 Oct, re-arm rules.** Minimum win to re-arm a level set at $3 (after B #46/#47).
14. **9 Oct, fade exit replay** (60 trades). No trail +$62, plain trail +$148, lock plus ordinary trail +$187; a $15
    cutoff +$194.5.
15. **13 and 16 Oct, lock changes.** Dropped the floor at the level; added the near-lock trail ($5 once $10 in profit).
16. **12 Oct, exit-context backtest** (11 trades). Inconclusive for an RSI/ADX exit rule, so `exit_context` is now
    collected on every close for a later look.

## Tools these studies became
17. **SLA** (`stop_loss_analysis.py`). Parity with the live exit code checked on 4,000 random paths, 0 mismatches.
18. **BRA** (`block_rules_analysis.py`). From 4 Nov 2026 it also tunes the spike gate per family (fades and breakouts separately), each as a pair: ATR multiple x dollar ceiling, Broker B data only.
19. **`spike_gate_replay.py`.**
20. **End-of-day Broker review** (`broker_review.py`).

## Fundamental and TA research
21. **NFP** (12 releases), **ADP** (12 releases), **API crude oil** (52 weeks). ADP's 5-minute reaction followed the
    beat/miss direction 92% of the time, but that edge faded by +1h.
22. **Reference TA analyses** (collected 23 Sep, `technical-analyst-forecast-log.md`). Third-party analyses checked
    against Twelve Data to steer `ta_forecast_job.py`.
23. **Per-indicator logs** for GLD, IAU, GLDM, GDX, GDXJ, RING, DXY and US10Y (`docs/technical-analysts/`).

## Broker F and infrastructure tests
24. **FOREX.com demo checks.** The 22 Sep test buy, `forex_live_check.py` (attach, move, cancel, close), and
    `forex_watcher_sim.py` (two overlapping watchers on a scripted tick path).

## Studies 25 and up
Studies 25 and up (Broker B and F fades, levels, filters, exits, the TA bias study, the quiet-market study, Broker K, the DXY block study, the Broker R +$7/-$4 shadow exit, plus the 31 Oct review result) are in `docs/studies-25-plus.md`.

## Open / to repeat
**Monthly combined review, every last Saturday of the month (set 2 Nov 2026). Next: Saturday 28 Nov 2026.** Studies 25, 26, 27, 28, 35, 36, 37, 38, 39, 40, 41, 42 and 44 (everything from 25 up; 44, Broker A's blocked signals, was added 25 Nov 2026) run
together as **one study with one result**, on one shared data set and one replay engine, as on 31 Oct. They are not scheduled or reported separately. Studies 1-24 are not part of it.
New studies from 38 up join this review the same way. Items to cover each time (the first review's list):
1. Study 26: the effect of `spike_fade` 2.0 on trades since 31 Oct (blocked fades and what they would have done).
   Also the fade spike cutoff APPLIED 4 Nov (fade ceiling $10 -> $16, `spike_fade` 2.0 -> 3.0; breakouts unchanged) -- confirm or revert: replay fades with range $10-16 since 4 Nov, method in `docs/studies-25-plus.md` study 26.
2. Study 26: `shadow_bias_adx`: about 20 flagged fades? Then flagged vs unflagged; clearly losing = real block, else remove the flag.
3. Study 25: a new TA run against an open losing trade: add events until about 20 independent ones. Also the TA re-run shadow log (`ta_rerun_shadow`).
4. Study 27: breakout rules and the +$20 lock, rechecked with the new trades (both rest on a handful of winners).
5. Study 28: the lean on 'live' `ta_bias_grades` rows (about 3 weeks of runs by 28 Nov).
6. Study 35: the quiet-market rule (ATR < 6 and ADX < 20 -> trail activation +$10) and the looser trail after +$20 (D $12-15), on trades opened since 2 Nov; the
   `shadow_quiet_market` flag in `entry_context` marks them. Replay those trades, not the 136 of study 35.
7. Study 36: Broker K's settings (`python broker_k_study.py --fetch`, then `python broker_k_study.py`; method and the 3 Nov result in `docs/studies-25-plus.md`). Rerun on
   fresh 1-minute bars and the new live `broker_k_trades`: (a) the current rule's out-of-sample total since 22 Oct and its t-statistic; (b) the live record against the replay of
   the same days (does the engine still match?); (c) only the few ideas study 36 left open (ADX minimum 25-30, time stop 90, stop-loss 10, RSI cap, the cooldown and entry-hour
   findings) judged on the new weeks, not re-searched across the whole grid; (d) the live fill spread, since the result flips sign at a $1.20 spread, and how the two protections added on 3 Nov (spread cap $1.50, 2-stop-loss pause 30 min) behaved. Broker K is its own
   engine with its own table, so the Broker-F-only rule below does not apply to it.
8. Study 37: the DXY entry block (`broker_b_blocked` rows whose reason is DXY only). Replay the blocks since 3 Nov with the live exit rule, one at a time, minus the
   ~$0.68 spread, and add them to the study 37 result (+$19.1 over 4 touches before spread). Nothing is logged by a flag; the blocked table is the record.
9. Study 38: the Fibonacci levels (live in `ta_forecast_job.py` from the first TA run after PR #283 merged). Method in `docs/studies-25-plus.md`: how often a Fib-labelled zone was a fade
   entry level or a target, and Broker F's trades at Fib-labelled levels against the others (win rate, P/L, with the live exit rule). Keep, change the lookback, or remove.
    Also (added 9 Nov): the gap between the sell and buy fade entries per forecast, with and without the Fib candidates (TA2 of 9 Nov had them only $1.78 apart because a lone Fib 61.8% was the
    sell entry); decide on a minimum gap or keeping a lone Fib out of the fade-entry role. Details in study 38.
10. Study 39: `shadow_stretched` (log only, from 4 Nov 2026). Method in `docs/studies-25-plus.md`: flagged against unflagged Broker F trades, the raw `bb20_pos_1h` / `ext_sma20_1h_pct`
    values to pick better cutoffs, and whether the flag adds anything to the RSI/ADX blocks. Real block only if clearly losing on enough flagged trades; otherwise remove the flag.
11. Study 40: the TA levels against the next 2 hours (`python ta_levels_study.py --fetch`, then `python ta_levels_study.py`; method and the 5 Nov result in `docs/studies-25-plus.md`). Rerun on all
    forecasts since 23 Sep and compare with the 5 Nov table: do levels still beat the shifted-zones chance baseline (turns within $5 of a zone 45% vs 28%), is the nearest zone still the only one that
    matters, do the source categories keep their order (4h swing / pivot bounce best, prior-day / 20-day range worst), and do the first Fibonacci-labelled zones (study 38) bounce more or less than the
    rest. Observation only; reads no trades, so the Broker-F-only rule does not apply.
12. Study 42: analysis of all the Broker F daily reviews (saved in `broker_daily_reviews`, per the user 11 Nov 2026; `broker_f_daily_reviews` is also checked in case some are there). Each review judges that day's trades (good, bad, what to improve) and says no decision can be made on one trade, so read all of them as one data set and analyze everything in them (the good points, the bad ones, the suggested fixes, and what repeats):
    `SELECT review_date, trade_count, total_pnl, analysis, trade_reviews FROM broker_daily_reviews ORDER BY review_date` (plus the same on `broker_f_daily_reviews`). Method and the questions to answer are in `docs/studies-25-plus.md`
    study 42. Observation only; the reviews are Broker F's own, so the Broker-F-only rule is met.

13. Study 44 (added 25 Nov 2026 at the user's request): Broker A's blocked signals and how to change its block rules, the DXY confirmation first. Replay every `broker_a_blocked` signal as if it had opened (live exit rule, minus the spread),
    per block reason, then replay `Consensus5of7` under alternative DXY gates (none, Broker B's opposing-only/3-poll rule, a shorter window, a lower threshold) on the same signals, and read Broker A's real trades, including 25 Nov's large winner. Method, data and limits in `docs/studies-25-plus.md` study 44.
    **Reads Broker A's data, as the one exception below.** Observation only; any rule change needs the user's approval and its own PR.
14. Earlier studies that involved Broker A, to redo on Broker A's own data for the 28 Nov review (added 25 Nov 2026 at the user's request; each a short replay with today's exit rule, minus the spread, reported next to study 44):
    (a) study 2, the co-flagging study: with the 5-of-7 indicator set, how often do the seven co-flag, and would a different count (4, 6) or set (US10Y back in) have made more on Broker A's signals;
    (b) study 4, the 25 Sep sell loss: the RSI filter (Sell blocked at RSI <= 30, Buy at >= 70) replayed on every blocked and opened signal since (the strict DXY confirmation is study 44 itself);
    (c) study 8, the ADX filter (block when ADX < 20): replay the blocked signals and test 15/20/25 cutoffs, since the 20 was a textbook value never calibrated;
    (d) study 12, the trailing-stop backtest (28 trades, A and B): rerun on Broker A's trades only, stop loss and trail grid, with the +$20 lock (SLA's replay engine on `trades`, not `forex_b_trades`);
    (e) study 7, the FOREX.com against Twelve Data gap: check Broker A's exits and fills read FOREX.com bid/ask, and how large the gap is between the signal price and the real touch.
    Same limits as study 44: small samples, nothing changes without the user's approval.

**Broker A is excluded from every study (user rule, 3 Nov 2026), except study 44 (25 Nov 2026, the user's request: Broker A's blocked signals and the DXY gate).** No other study, replay, analysis or recorded total reads Broker A's trades, signals or blocked entries
(`trades`, `broker_a_blocked`), and nothing Broker A did feeds any setting. Broker B and Broker F run the same rules and are studied as below; a Broker K study uses Broker K's own
trades only. `get_closed_trades_for_analysis()` (SLA, BRA) now reads Broker B only.

**Studies use Broker F only (rule set 2 Nov 2026, replaces the pair-matching rule of the same day).** Broker B and Broker F trade the same levels, so using both would count a
level twice. From now on every study, replay and recorded total (the monthly combined review and any ad hoc study) uses **Broker F's trades only**
(`forex_b_trades`, `mode = 'live'`; the real demo fills and exits). Broker B's `broker_b_trades` is not read for studies, and no pairing or de-duplication between the two is
needed. Consequences to state in each result:
- Sample sizes are Broker F's alone (it has traded only since 10 Oct 2026, live since 12 Oct), so they are smaller than the Broker B + F figures quoted in studies 25-35.
- Touches blocked by the entry filters (`broker_b_blocked`) are shared bookkeeping and may still be used for what-if replays of the same levels; closed trades come from Broker F.
- Earlier results (studies 1-35) are not redone; they stay as written, with their own data source noted.

Results go into `docs/studies-25-plus.md` on a branch and PR, as for 31 Oct. The review changes no rule or setting by itself; any change needs the user's approval.
11. Study 41: Broker R's +$7/-$4 shadow exit (log only, from 6 Nov 2026). `python broker_r_tp_sl_study.py --shadow` (live +5/-5 against the logged shadow on the same entries, paired t-stat, by day, overlap count), then the
    grid replay (`--bidask` and the default mid mode) on all closed Broker R trades. Broker R has its own table, so the Broker-F-only rule does not apply. Switch only if the shadow is ahead with t about 2 or more on 100+ trades.

## Decisions of 29 Nov 2026 (user, after a full rerun of the studies on all brokers)
Data: 7 weeks, 12 Oct - 27 Nov. Broker F live 91 trades -$45.98; R live 147 -$110.84; R paper 144 -$19.92; K paper 55 +$22.11; A paper 9 +$22. Gold fell from about $4,330 to $3,655 in this period (buys lost, sells won on every broker). Broker F's per-trade standard deviation is about $12, so 91 trades can only show an edge of $5 or more per trade; 36 candidate splits (ADX, RSI, hour, weekday, ATR, spread, side) were tested against luck and none survived (best |t| 2.87 against 3.63 for the 5% level).
1. **R live off** (`config.R_LIVE_ENABLED = False`). Reason: arithmetic (win +$5.01 / loss -$4.96, 42% wins, $0.70 spread on a $5 risk needs about 57%). Check **Sat 12 Dec**: delete R if R paper is still at or below $0.
2. **Broker B/F fades need ADX >= 20; the ADX >= 28 fade block is off** (`broker_b._adx_confirms()`, `block_rules` row with `adx_trending` 99, start Mon 30 Nov). Reason: ADX < 20 fades -$142 on 41 trades; blocked high-ADX fade touches replay +$90 (27 touches). Check **after 20 new Broker F trades (about 19 Dec)**: keep if Broker F since 30 Nov is better than -$40, else revert. **Tripwire: revert at once if Broker F loses more than $60 in total since 30 Nov.**
3. **No trend filter.** Pooled counter-trend trades lose (permutation p 0.04) but the latest week flipped sign. Look again only if gold changes direction (check 12 Dec).
4. **Broker A and Broker K unchanged** (A keeps its DXY gate: the 68 DXY-only blocked signals replay at -$33). Next look: monthly review **Sat 26 Dec**.
5. **SLA and BRA paused** until **Mon 28 Dec** (`config.TUNING_PAUSED_UNTIL`). Resume only if the weekly scorecard shows a clear reason.
6. **Weekly scorecard** every Saturday from 5 Dec (scheduled task) and a daily tripwire check; the monthly review of 26 Dec only reports pass or fail on these rules, with no new pattern search.

## Results of the 12 Dec 2026 scorecard and decisions of 14 Dec 2026 (user)
- **Rule 1, R: DELETE.** R paper -$154.30 on 163 trades since 30 Nov (-$164 on 305 since 12 Oct). Done: `config.R_ENABLED = False` (no new entries, no short-range TA runs, history kept, R paper out of the totals).
- **Rule 2, fades need ADX >= 20: REVERT.** Broker F -$58.14 on 21 trades at the 12 Dec scorecard, -$44.22 on 22 on 14 Dec (line: -$40 at 20+ trades). The block ran as designed (no fade opened below ADX 20, about 12 touches blocked) but the removed high-ADX block did not produce the +$90 the study suggested (6 high-ADX fades: -$2). Done: `config.FADE_LOW_ADX_BLOCK = False` and a `block_rules` row with `adx_trending` 28.
- Unchanged: Broker K (-$8.59, 14 trades), Broker A (-$8.30, 2 trades), stop and trail 15 / 10 / 10, SLA/BRA paused until 28 Dec 2026. Jobs were down 8-10 Dec (GitHub Actions billing; fixed by making the repo public).
- Next check: the 26 Dec monthly pass/fail; the weekly scorecard and daily tripwire now run from a new start, Tue 15 Dec 2026 07:00 ET.

## Decisions of 26 Dec 2026 (user, after the monthly review rerun)
- **SLA/BRA pause extended** from 28 Dec 2026 to 11 Jan 2027 (`config.TUNING_PAUSED_UNTIL`): F has about 27 trades under the current rules, too few to tune on.
- **RSI mid-zone entry block** (Broker B and F, RSI(14) 45 to under 55; `config.RSI_MIDZONE_BLOCK_*`): Broker F's 47 trades in the band lost $216 (40% win) against +$143 for the other 99. Kill criterion: replay about 20 blocked entries and revert if they would have made more than they cost, or if F is below -$40 from 28 Dec; review 11 Jan 2027.
- **Not changed:** Broker A's DXY gate (replay t 0.8), a TA-bias direction filter (gap about $2.70 per trade, t 0.7), entry-hour limits, Fibonacci levels (stay off), Broker K, the spike gate, stop and trail settings.
- **Broker K first entry hour moved from 7 to 8 AM ET** (`config.K_ENTRY_START_HOUR`, study 36 rerun 26 Dec): 7 AM entries lost $69.57 on 10 live trades (8 stop-outs) and $34.70 on 11 replayed; starting at 8 replays at +$64 on 57 trades. K otherwise shows no real edge (replay +$2.90, t 0.04, negative at a $0.80 spread); its result is mostly gold's downtrend (always-sell +$147, always-buy -$236). Telegram `broker status` still shows K as TRADING from 7 AM (the Worker's hours check is shared); K simply does not enter before 8.

## Decisions of 30 Dec 2026 (user, after reading the 107 end-of-day reviews against Broker F's 154 live trades)

Recurring themes in the reviews were checked against the trades; three were acted on:

1. **Fade spike ceiling $16 -> $10** (Broker B and F). 33 fades with a 15-min entry range >= $10: -$156, 42% win, negative in both halves (-$74 / -$82). 88 fades below $10: +$10. `config.SPIKE_FADE_RANGE_MAX_DOLLARS` and a `block_rules` row. Kill: replay after about 15 blocked fades; revert if they would have made more than they cost.
2. **Level-flip block** (Broker B and F, fades only): no fade in the opposite direction at a level (+-$3) that already had a fade that ET day. 6 level-days since 12 Oct, 6 of 6 flipped trades lost the full stop: -$90.35 (21 Oct, 6 Nov, 26 Nov, 17 Dec, 28 Dec, 30 Dec). Kill: replay after about 10 blocks; revert if they would have made more than they cost.
3. **Review inputs**: `broker_review.py` now gives each B/F trade the stop settings and `block_rules` row in force when it opened (`settings_in_force`), because the reviews kept judging against code defaults.

Together 1 and 2 would have blocked 38 of 154 trades worth -$231; the remaining 116 made +$132 (halves: +$118 / +$14 -- in-sample, expect a fraction). Not acted on, only watched: 8:00-8:59 AM entries (-$151, one of about 20 hour buckets tried), DXY already moving against the trade (-$112 at 0.75x the threshold, almost all in the second half), buy fades against the TA bias (no signal: bearish-bias support buys -$44 on 43, neutral -$97 on 36). Correction: the earlier claim that Broker F's stops "fill past their level" (51 trades worse than -$10, mean -$15.68) was wrong -- it compared with the $10 default while the stop in force was $15 (fades) / $20 (breakouts, 7 Oct - 27 Nov); against the stop in force 55 losing trades averaged $0.27 beyond it (one $6.19 slip on 4 Dec). Review 11 Jan 2027 together with the RSI mid-zone block.
