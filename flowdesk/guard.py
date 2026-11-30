"""Evidence gate (loss review 2026-11-25, research/loss_review.md): a strategy may only open a trade on a symbol when
there is POSITIVE OUT-OF-SAMPLE evidence for it and it is not losing in live paper trading.

  1. strategy level : validation AND the untouched test segment both positive after costs.
                      Full:    val >= min_val_n (30) and > +min_val_exp R, test >= min_test_n (10) and > 0R.
                      Probation: val >= prob_val_n (15) and > 0R, test >= prob_test_n (6) and > 0R, traded at ~1% risk.
                      A strategy the regime check switched on (positive pick AND check days) also passes, but only when
                      the untouched test is not already a clear loss (test n >= prob_test_n and exp <= 0: no bypass).
  2. symbol level   : held-out (validation + test) record of that strategy on THAT symbol.
                      Full: >= sym_min_n (8) trades and expectancy >= +sym_min_exp R (0.10).
                      Probation: >= prob_sym_min_n (5) trades and expectancy > 0R, traded at ~1% risk.
  3. live kill      : the strategy on that symbol in live paper trading: >= live_min_n closed trades with an average of
                      live_kill_exp R or worse -> off there (losing live AND not proven in the backtest = cut).
  4. strategy live  : closed trades since `clean_since` (after the closed-candle / management fixes) - >= strat_live_min_n
                      with an average at or below strat_live_kill_exp R -> the whole strategy is off.

  5. daily review    : the end-of-day mistakes review (review.py) can pause a strategy x symbol, block a feature bucket or raise
                      the core minimum score for a few days - restrictions only, they expire and never relax 1-4. They also
                      cannot pause every still-qualified combo at once (review.blocked fails open if they would).

The overall tier of a combo is the weaker of the strategy and symbol tiers (probation if either is probation).
Shared by the bot (bot._enter) and /signal (signalcall) so what /signal says is what the bot does."""
from __future__ import annotations

import time

from .config import get_config

DEFAULTS = {"enabled": True, "min_val_n": 30, "min_val_exp": 0.02, "min_test_n": 10, "min_test_exp": 0.0,
            "sym_min_n": 8, "sym_min_exp": 0.10, "live_min_n": 3, "live_kill_exp": -0.5,
            "clean_since": 1795632000, "strat_live_min_n": 15, "strat_live_kill_exp": -0.25,
            "prob_val_n": 15, "prob_val_exp": 0.0, "prob_test_n": 6, "prob_test_exp": 0.0,
            "prob_sym_min_n": 5, "prob_sym_min_exp": 0.0, "probation_risk_pct": 1.0}

_live_cache: dict = {"at": 0.0, "key": None, "val": None}


def cfg(c: dict | None = None) -> dict:
    g = dict(DEFAULTS)
    g.update(((c or get_config()).get("gate") or {}))
    return g


def stream_of(t: dict) -> str:
    from .learning import CORE, NAMES, SETUP_KEYS
    if t.get("strategy"):
        return t["strategy"]
    if t.get("setup"):
        return SETUP_KEYS.get(t["setup"]) or next((k for k, v in NAMES.items() if v == t["setup"]), CORE)
    return CORE


def live_stats(journal, since_clean: int = 0, ttl: float = 60.0) -> dict:
    """{"sym": {(strategy, symbol): [r, ...]}, "clean": {strategy: [r, ...]}} from closed paper trades (cached ttl s)."""
    key = (id(journal), since_clean)
    now = time.time()
    if _live_cache["key"] == key and now - _live_cache["at"] < ttl and _live_cache["val"] is not None:
        return _live_cache["val"]
    out: dict = {"sym": {}, "clean": {}}
    if journal is not None:
        for t in journal.q("SELECT id, symbol, strategy, setup, r_multiple, opened_ts FROM trades WHERE status='closed'"):
            s = stream_of(t)
            r = float(t.get("r_multiple") or 0)
            out["sym"].setdefault((s, t["symbol"]), []).append(r)
            if int(t.get("opened_ts") or 0) >= since_clean:
                out["clean"].setdefault(s, []).append(r)
    _live_cache.update(at=now, key=key, val=out)
    return out


def _avg(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _weaker(a: str, b: str) -> str:
    if a == "full" and b == "full":
        return "full"
    if a and b:
        return "probation"
    return ""


def evidence_tier(val: dict | None, test: dict | None, c: dict | None = None) -> str:
    """'full', 'probation' or '' from strategy-level validation and untouched-test summaries."""
    g, v, te = cfg(c), val or {}, test or {}
    vn, ve = int(v.get("n") or 0), v.get("exp_r")
    tn, tev = int(te.get("n") or 0), te.get("exp_r")
    if ve is None or tev is None:
        return ""
    if vn >= g["min_val_n"] and ve > g["min_val_exp"] and tn >= g["min_test_n"] and tev > g["min_test_exp"]:
        return "full"
    if vn >= g["prob_val_n"] and ve > g["prob_val_exp"] and tn >= g["prob_test_n"] and tev > g["prob_test_exp"]:
        return "probation"
    return ""


def heldout_tier(n: int, exp: float | None, c: dict | None = None) -> str:
    """'full', 'probation' or '' from a symbol's held-out (validation + test) record."""
    g = cfg(c)
    n = int(n or 0)
    if exp is None:
        return ""
    if n >= g["sym_min_n"] and exp >= g["sym_min_exp"]:
        return "full"
    if n >= g["prob_sym_min_n"] and exp > g["prob_sym_min_exp"]:
        return "probation"
    return ""


def _test_is_clear_loss(te: dict, g: dict) -> bool:
    return int(te.get("n") or 0) >= g["prob_test_n"] and te.get("exp_r") is not None and te["exp_r"] <= 0


def strategy_tier(rules: dict, name: str, live: dict | None = None, c: dict | None = None) -> tuple[str, str]:
    from . import learning, regime
    g = cfg(c)
    if not g.get("enabled", True):
        return "full", ""
    label = learning.NAMES.get(name, name)
    st = (rules.get("strategies") or {}).get(name) or {}
    stats = st.get("stats") or {}
    v, te = stats.get("val") or {}, stats.get("test") or {}
    tier = evidence_tier(v, te, c)
    if not tier:
        if regime.switched_on(rules, name) and not _test_is_clear_loss(te, g):
            tier = "probation"
        else:
            def seg(d, lab):
                return f"{lab} {d['exp_r']:+.2f}R over {d['n']}" if d.get("n") else f"no {lab} trades"
            need = (f"needs both positive with >= {g['min_val_n']} / {g['min_test_n']} trades "
                    f"(probation: >= {g['prob_val_n']} / {g['prob_test_n']} at > 0R)")
            if _test_is_clear_loss(te, g) and regime.switched_on(rules, name):
                return "", (f"gate: {label} has a losing untouched test ({seg(te, 'test')}) so the recent-regime switch-on does not apply; {need}")
            return "", (f"gate: {label} has no proven out-of-sample edge ({seg(v, 'validation')}, {seg(te, 'test')}; {need})")
    cl = (live or {}).get("clean", {}).get(name) or []
    if len(cl) >= g["strat_live_min_n"] and _avg(cl) <= g["strat_live_kill_exp"]:
        return "", f"gate: {label} is losing live ({_avg(cl):+.2f}R over {len(cl)} trades since the fixes)"
    return tier, ""


def symbol_tier(rules: dict, name: str, symbol: str, live: dict | None = None, c: dict | None = None) -> tuple[str, str]:
    from . import instruments, learning
    g = cfg(c)
    if not g.get("enabled", True):
        return "full", ""
    label, disp = learning.NAMES.get(name, name), instruments.display(symbol)
    ho = ((((rules.get("symbols") or {}).get(symbol) or {}).get("heldout") or {}).get(name)) or {}
    n, e = int(ho.get("n") or 0), ho.get("exp_r")
    tier = heldout_tier(n, e, c)
    if not tier:
        rec = f"{e:+.2f}R over {n}" if n and e is not None else "no trades"
        return "", (f"gate: {label} not proven on {disp} (held-out {rec}; needs >= {g['sym_min_n']} trades "
                    f"and >= {g['sym_min_exp']:+.2f}R, or probation >= {g['prob_sym_min_n']} trades at > "
                    f"{g['prob_sym_min_exp']:+.2f}R)")
    lv = (live or {}).get("sym", {}).get((name, symbol)) or []
    if len(lv) >= g["live_min_n"] and _avg(lv) <= g["live_kill_exp"]:
        return "", f"gate: {label} is losing live on {disp} ({_avg(lv):+.2f}R over {len(lv)} paper trades)"
    return tier, ""


def strategy_ok(rules: dict, name: str, live: dict | None = None, c: dict | None = None) -> tuple[bool, str]:
    t, why = strategy_tier(rules, name, live, c)
    return bool(t), why


def symbol_ok(rules: dict, name: str, symbol: str, live: dict | None = None, c: dict | None = None) -> tuple[bool, str]:
    t, why = symbol_tier(rules, name, symbol, live, c)
    return bool(t), why


def evaluate(rules: dict, name: str, symbol: str, journal=None, c: dict | None = None, feats: dict | None = None,
             score: float | None = None, review: bool = False) -> tuple[str, str]:
    """('full'|'probation'|'', why). review=True applies daily-review pauses (with fail-open if they would freeze the desk)."""
    g = cfg(c)
    tier, why = "full", ""
    if g.get("enabled", True):
        live = live_stats(journal, int(g.get("clean_since") or 0)) if journal is not None else None
        st, why = strategy_tier(rules, name, live, c)
        if not st:
            return "", why
        sm, why = symbol_tier(rules, name, symbol, live, c)
        if not sm:
            return "", why
        tier = _weaker(st, sm)
    if review and journal is not None:
        from . import review as R
        if R.cfg(c).get("enabled", True):
            blk, why_r = R.blocked(journal, name, symbol, feats, score, c=c)
            if blk:
                return "", why_r
    return tier, why


def check(rules: dict, name: str, symbol: str, journal=None, c: dict | None = None, feats: dict | None = None,
          score: float | None = None) -> tuple[bool, str]:
    t, why = evaluate(rules, name, symbol, journal, c, feats, score, review=True)
    return bool(t), why


def watch_symbols(c: dict | None = None) -> list[str]:
    from . import instruments
    return [instruments.normalize(w["symbol"]) for w in (c or get_config()).get("watchlist", [])]


def allowed_combos(rules: dict, journal=None, c: dict | None = None) -> list[dict]:
    """Strategy x symbol pairs that pass the evidence gate (full or probation), ignoring daily-review pauses."""
    from . import learning
    out = []
    names = list((rules.get("strategies") or {}).keys()) or [learning.CORE]
    for name in names:
        for sym in watch_symbols(c):
            t, why = evaluate(rules, name, sym, journal, c, review=False)
            if t:
                out.append({"strategy": name, "symbol": sym, "tier": t, "why": why,
                            "name": learning.NAMES.get(name, name)})
    return out
