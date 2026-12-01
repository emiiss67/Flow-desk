"""2026-12-01 owner requests: paper balance reset to EUR 200, then "higher risks and a lot bigger trades" (~EUR 50 per trade = 20-25%), while the safety rails and the
loss-learning loop stay in place (research/size_200_reset.md)."""
import time
from pathlib import Path

import pytest
import yaml

from flowdesk import guard, quality, review, sizing
from flowdesk.broker import PaperBroker
from flowdesk.journal import Journal

import test_eod_review as E

CFG = yaml.safe_load((Path(__file__).resolve().parent.parent / "config.yaml").read_text())
BR = dict(CFG["broker"], spread_bps={"futures": 0, "forex": 0, "commodities": 0}, slippage_bps=0)
WR = lambda win, exp, n=40: {"status": "ok", "direction": "LONG", "band": [55, 75], "n": n, "win_rate": win, "avg_r": exp}


def test_new_size_numbers():
    s, b, g = CFG["sizing"], CFG["broker"], CFG["gate"]
    assert s["tiers"] == [[60, 25.0], [50, 22.0], [0, 20.0]] and s["base_risk_pct"] == 12.0
    assert g["probation_risk_pct"] == 9.0
    assert b["max_risk_per_trade_pct"] == 25.0 and b["max_open_risk_pct"] == 50.0
    assert b["max_same_direction_risk_pct"] == 35.0 and b["daily_loss_limit_pct"] == 40.0 and b["max_positions"] == 4


def test_safety_rails_unchanged():
    g, q, s = CFG["gate"], CFG["quality"], CFG["sizing"]
    assert (g["min_val_n"], g["min_test_n"], g["sym_min_n"], g["sym_min_exp"]) == (30, 10, 8, 0.10)
    assert (g["prob_val_n"], g["prob_test_n"], g["prob_sym_min_n"]) == (15, 6, 5)
    assert g["live_min_n"] == 3 and g["live_kill_exp"] == -0.5 and g["strat_live_kill_exp"] == -0.25
    assert q["max_cost_r"] == 0.15 and q["max_entry_drift_r"] == 0.15 and q["closed_bars_only"] is True
    assert s["skip_expectancy_r"] == 0.0 and CFG["eod"]["enabled"] and CFG["eod"]["review"]["enabled"]
    assert CFG["mode"] == "paper"


def test_full_tier_strong_setup_gets_25pct_probation_9pct():
    sz = sizing.choose(WR(62, 0.3), CFG)
    assert sz["risk_pct"] == 25.0
    assert sizing.apply_tier(sz, "full", CFG)["risk_pct"] == 25.0
    p = sizing.apply_tier(sz, "probation", CFG)
    assert p["risk_pct"] == 9.0 and "probation" in p["reason"]
    assert sizing.choose(WR(55, 0.2), CFG)["risk_pct"] == 22.0
    assert sizing.choose(WR(47, 0.2), CFG)["risk_pct"] == 20.0
    assert sizing.choose(WR(55, 0.2, n=10), CFG)["risk_pct"] == 12.0          # short history
    assert sizing.choose(WR(55, -0.1), CFG)["skip"]                         # <= 0R with 20+ trades still skipped


def test_reset_to_200_and_bigger_trade_sizes():
    j = Journal(":memory:")
    b = PaperBroker(j, BR)
    rec = b.reset_paper(200, "owner: fresh 200")
    assert rec["balance"] == 200 and b.balance == 200 and j.get("equity_reset")["balance"] == 200
    t = b.open("NQ=F", "LONG", 20000, 19900, 20150, 20300, tf="15m", risk_pct=25.0)
    assert t["risk_usd"] == pytest.approx(50.0, abs=0.01)                              # 25% of EUR 200 = EUR 50
    t2 = b.open("ES=F", "SHORT", 6000, 6030, 5950, 5900, tf="15m", risk_pct=40.0)
    assert t2["risk_usd"] == pytest.approx(50.0, abs=0.01) and "capped at 25% per trade" in t2["risk_reason"]


def test_daily_loss_limit_still_stops_after_two_full_losers():
    j = Journal(":memory:")
    b = PaperBroker(j, BR)
    b.reset_paper(200)
    now = int(time.time())
    for sym in ("NQ=F", "GC=F"):
        t = b.open(sym, "LONG", 100, 95, 110, 120, tf="15m", risk_pct=25.0, ts=now)
        b.close(t["id"], 95, "stop loss", ts=now + 1)
    assert b.daily_limit_hit()
    ok, why = b.can_open("CL=F", "x", "LONG")
    assert not ok and "daily loss limit" in why


def test_open_risk_cap_limits_stacking():
    b = PaperBroker(Journal(":memory:"), BR)
    b.reset_paper(200)
    assert b.open("NQ=F", "LONG", 100, 95, 110, 120, risk_pct=25.0)
    assert b.open("GC=F", "SHORT", 100, 105, 90, 80, risk_pct=25.0)
    t = b.open("CL=F", "LONG", 100, 95, 110, 120, risk_pct=25.0, setup="y")
    assert t is None                                                          # 50% open-risk cap full


def test_loss_learning_still_pauses_with_bigger_eur_losses():
    """The daily review works in R, so EUR 50 losses on EUR 200 still trigger the same pauses."""
    j = Journal(":memory:")
    E.add_trade(j, feats={"htf_align": "against"}, closed=E.NOW - 7000)
    E.add_trade(j, feats={"htf_align": "against"}, closed=E.NOW - 3000)
    j.x("UPDATE trades SET pnl_usd = -50.0, risk_usd = 50.0")
    s = review.run(j, None, None, now=E.NOW, events=[], c=E.CFG, write_file=False)
    assert any(a["kind"] == "pause" and a["symbol"] == "EURUSD=X" for a in s["actions"])
    assert review.blocked(j, "core", "EURUSD=X", {}, None, E.NOW + 60)[0]
