# 2026-12-01 - paper balance reset to EUR 200, bigger trades

Owner request (2026-12-01 14:13 Vilnius): "the flow desk isnt doing anything or winning anything ... put the balance
to 200 and bigger trades, if bot losses it learns from mistakes". Paper only.

## Why it looked dead (verified from the server DB + journal, 2026-12-01 ~14:20 Vilnius)
- Services healthy (flowdesk-bot / flowdesk-api up since 2026-11-30 09:39), scanner running every 120 s.
- Balance EUR 48.50 (start 50 + 50 top-up, all-time closed P&L -104.47 over 105 trades, -40.8R, 34 wins).
- Since the 953d54a probation gate (2026-11-30 09:39): 3 entries - AUDUSD core and AUDJPY orb15 at 1% (both stopped,
  -1.05R / -1.06R = -EUR 0.52 each) and BTC cisd short at 2% (open). Risk per trade was EUR 0.50-1.00, so even a
  winner moved the balance by cents.
- Last 2 days: ~1,000 signals, nearly all from the core confluence engine and HVN Absorption, blocked by learned rules
  (core min score 65, losing buckets) or the evidence gate. Core is -6.27R over 17 trades since the 2026-11-25 fixes.
- After learning cycle v28 (2026-12-01 04:03) 12 strategy x symbol combos pass the gate (was 19): break_retest
  NQ/ES/GC/CL full + YM probation; cisd CL/BTC full + AUDUSD/NQ/YM probation; orb15 GC/CL probation.
- Stop handling re-checked: trades 104/105 were stopped inside their entry candle by moves after entry (fresh_range
  only counts entry -> close on the entry candle), i.e. real losses, not the old same-candle bug.

## Changes
| setting | before | after |
|---|---|---|
| paper balance | EUR 48.50 | EUR 200 (tools/reset_paper.py, DB backed up first; history kept) |
| P&L calendar | from 2026-11-24 | from the reset |
| sizing tiers (full tier, by backtest win %) | 60%+: 3, 50%+: 2.5, else 2 | 60%+: 5, 50%+: 4, else 3 |
| base risk (low sample / win rate not ready) | 1.5% | 2.5% |
| probation combos | 1% | 2% |
| hard cap per trade | 3% | 5% |
| total open risk | 8% | 12% |
| same-direction risk | 6% | 9% |
| daily loss limit | 6% | 9% (stops after two full-size 5% losers: 10 + 9.5 = 9.75% of the day start) |

Unchanged: evidence gate thresholds (30/10/8 @ +0.10R full, 15/6/5 @ >0R probation), live-loss kills (3 trades
<= -0.5R on a symbol, 15 trades <= -0.25R strategy-wide), skip <= 0R expectancy, 0.15R cost cap, 0.15R entry-drift
cap, closed-candle decisions, intra-candle management fix, 4 max positions, 2 same-direction, EOD flat + daily review.

No gate was loosened: no blocked combo has positive out-of-sample evidence that clears the probation bar
(e.g. break_retest EUR/AUD +0.05R over 4, asian_sweep validation -0.005R), so opening them would add losing trades.

## Learning loop
The daily review and nightly learning work in R, not euros, so bigger euro losses trigger the same pauses
(tests/test_balance200_size.py). The reset restarts the daily-loss window at EUR 200.

## Reset record
- 2026-12-01 14:48:15 Vilnius (ts 1796129295): balance EUR 48.50 -> EUR 200.00, P&L calendar restarted at the same
  moment, daily-loss window restarted. Backup: data/flowdesk.db.bak-reset-1796129295 (full DB incl. all 106 trades).
  The open BTC cisd short (#106, EUR 0.97 risk) stayed open.

## Update 2026-12-01 ~16:10 Vilnius - "higher risks and a lot bigger trades", ~EUR 50 per trade
Owner follow-ups: much higher risk, then "trades around EUR 50 on the EUR 200 balance". Balance NOT reset again.

| setting | 953d54a | 005a90e (14:56) | now |
|---|---|---|---|
| full-tier sizing (60%+ / 50%+ / else) | 3 / 2.5 / 2% | 5 / 4 / 3% | 25 / 22 / 20% |
| base risk (< 20 backtest trades / win rate not ready) | 1.5% | 2.5% | 12% |
| probation combos | 1% | 2% | 9% |
| hard cap per trade | 3% | 5% | 25% |
| total open risk | 8% | 12% | 50% |
| same-direction risk | 6% | 9% | 35% |
| daily loss limit | 6% | 9% | 40% (two 25% losers = 50 + 37.5 = 43.75% -> stops) |

On EUR 200 a full-size loser costs EUR 40-50 (25%: EUR 50, 22%: EUR 44, 20%: EUR 40); short-history 12%: EUR 24;
probation 9%: EUR 18. Risk is a % of current equity, so it shrinks after losses and grows after wins. Max 4
positions / 2 same-direction stay; two full-size trades fill the 50% open-risk cap.

Unchanged: evidence gate thresholds, live-loss kills, <= 0R skip, 0.15R cost and entry-drift caps, closed-candle
decisions, intra-candle management fix, max positions, EOD flat, daily review + nightly learning (both in R).

Risk note: at 20-25% per trade, 3 straight full-size losers leave ~EUR 84-102 and 5 leave ~EUR 47-66; the backtest
edges behind the allowed combos are small (+0.0 to +0.3R), so drawdowns this deep are likely. Paper money only.
