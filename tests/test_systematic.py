"""Simulatore della scheda Systematic: casi costruiti a mano con il risultato atteso."""
import numpy as np
import pandas as pd

from scanner import systematic as sy

S = sy.PRE


def make(bars: list[tuple], pre_close: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """Un percorso: barre prima del segnale piatte a 1, il segnale chiude a 1, poi le barre date (O,H,L,C)."""
    p = np.full((1, sy.T, 4), np.nan, np.float32)
    p[0, :S + 1] = [pre_close, pre_close * 1.01, pre_close * 0.99, pre_close]
    p[0, S] = [1.0, 1.01, 0.99, 1.0]
    for j, b in enumerate(bars[:sy.POST]):
        p[0, S + 1 + j] = b
    days = np.full((1, sy.T), -1, np.int32)
    ok = np.isfinite(p[0, :, 3])
    days[0, ok] = 10_000 + np.arange(ok.sum())
    return p, days


def run(bars, **rules):
    p, d = make(bars)
    base = {"direction": "long", "entry": "open", "cost": 0.0}
    return sy.simulate(p, d, {**base, **rules}).iloc[0]


FLAT = [(1.0, 1.01, 0.99, 1.0)] * 300


def test_stop_and_target():
    r = run([(1.0, 1.02, 0.94, 0.97)] + FLAT, sl_type="pct", sl=0.05)
    assert sy.REASONS[int(r.reason)] == "SL" and abs(r.exit - 0.95) < 1e-9 and abs(r.ret + 0.05) < 1e-9
    assert abs(r.r + 1) < 1e-9
    r = run([(1.0, 1.12, 0.99, 1.1)] + FLAT, sl_type="pct", sl=0.05, tp_type="r", tp=2)
    assert sy.REASONS[int(r.reason)] == "TP" and abs(r.ret - 0.10) < 1e-9 and abs(r.r - 2) < 1e-9


def test_gap_fills_at_open():
    r = run([(1.0, 1.0, 1.0, 1.0), (0.90, 0.92, 0.88, 0.91)] + FLAT, sl_type="pct", sl=0.05)
    assert sy.REASONS[int(r.reason)] == "SL" and abs(r.exit - 0.90) < 1e-6


def test_ambiguous_bar_order():
    up = (1.0, 1.12, 0.94, 1.05)        # rialzista: prima il minimo → stop
    down = (1.0, 1.12, 0.94, 0.96)      # ribassista: prima il massimo → target
    kw = dict(sl_type="pct", sl=0.05, tp_type="pct", tp=0.10)
    assert sy.REASONS[int(run([up] + FLAT, **kw).reason)] == "SL"
    assert sy.REASONS[int(run([down] + FLAT, **kw).reason)] == "TP"


def test_time_exit_and_horizon():
    bars = [(1.0 + 0.01 * i, 1.01 + 0.01 * i, 0.99 + 0.01 * i, 1.0 + 0.01 * i) for i in range(300)]
    r = run(bars, time_unit="d", time=5)
    assert sy.REASONS[int(r.reason)] == "Time" and r.bars == 5 and abs(r.exit - 1.04) < 1e-6
    r = run(bars, time_unit="w", time=2)
    assert r.bars == 10
    r = run(bars)
    assert sy.REASONS[int(r.reason)] == "Horizon" and r.exit_t == sy.T - 1


def test_trailing_stop():
    bars = [(1.0, 1.1, 0.99, 1.08), (1.08, 1.2, 1.07, 1.18), (1.18, 1.19, 1.05, 1.06)] + FLAT
    r = run(bars, trail_type="pct", trail=0.10)      # massimo 1.20 → trailing a 1.08
    assert sy.REASONS[int(r.reason)] == "Trail" and abs(r.exit - 1.08) < 1e-6


def test_short_mirror():
    r = run([(1.0, 1.06, 0.99, 1.05)] + FLAT, direction="short", sl_type="pct", sl=0.05)
    assert sy.REASONS[int(r.reason)] == "SL" and abs(r.ret + 0.05) < 1e-9
    r = run([(1.0, 1.0, 0.89, 0.9)] + FLAT, direction="short", tp_type="pct", tp=0.10)
    assert sy.REASONS[int(r.reason)] == "TP" and abs(r.ret - 0.10) < 1e-9


def test_stop_entry_and_costs():
    # rottura del massimo del segnale (1.01) alla seconda barra
    r = run([(1.0, 1.005, 0.99, 1.0), (1.0, 1.03, 0.995, 1.02)] + FLAT, entry="stop", entry_valid=3,
            time_unit="d", time=1, cost=0.001)
    assert abs(r.entry - 1.01) < 1e-6 and r.entry_t == S + 2
    assert abs(r.ret - (1.02 / 1.01 - 1 - 0.002)) < 1e-6
    r = run([(1.0, 1.005, 0.99, 1.0)] * 3 + FLAT, entry="stop", entry_valid=3)
    assert sy.REASONS[int(r.reason)] == "NoEntry"


def test_open_trade_at_end_of_data():
    r = run([(1.0, 1.01, 0.99, 1.02)] * 5)
    assert sy.REASONS[int(r.reason)] == "Open" and abs(r.exit - 1.02) < 1e-6


def test_stats_portfolio_one_per_ticker():
    tr = pd.DataFrame({"symbol": ["A", "A", "B", "C"], "entry_day": [1, 5, 2, 3], "exit_day": [10, 12, 4, 6],
                       "reason": [1, 0, 1, 0], "ret": [0.10, -0.05, 0.20, -0.10], "r": [2, -1, 4, -2],
                       "bars": [9, 7, 2, 3], "mfe": [.1, .01, .2, 0], "mae": [-.01, -.05, 0, -.1]})
    keep = sy.one_per_ticker(tr)
    assert keep.tolist() == [True, False, True, True]
    s = sy.stats(tr[keep])
    assert s["n"] == 3 and abs(s["win"] - 2 / 3) < 1e-9 and abs(s["pf"] - 3.0) < 1e-9
    pf = sy.portfolio(tr[keep], capital=1000, max_pos=2, size=0.5)
    # A (500, +10%) e B (500, +20%) aperti; C saltato (2 posizioni); finale 1000 + 50 + 100
    assert pf["taken"] == 2 and pf["skipped"] == 1 and abs(pf["final"] - 1150) < 1e-9


def test_fast_scan_matches_full_evaluation():
    """Il prefiltro non perde segnali: stessi segnali della valutazione completa seduta per seduta."""
    from scanner import library, scan, training
    from tests.test_offline import make_random_walk
    df = make_random_walk(seed=11)
    setups = [library.TEMPLATES[0], library.TEMPLATES[2], library.TEMPLATES[4],
              {"name": "x", "filters": {"min_history_days": 300}, "conditions": [
                  {"type": "new_high_low", "params": {"kind": "high", "timeframe": "D", "lookback": 60, "within_bars": 2}},
                  {"type": "rsi", "params": {"timeframe": "D", "length": 14, "min_value": 80, "max_value": 100}, "negate": True}]}]
    for st in setups:
        st = training._ordered({**st, "conditions": [c for c in st["conditions"] if c["type"] != "relative_strength"]})
        sig, _ = sy.scan_ticker("TEST", df, st)
        lo, hi = 320, min(len(df), 620)
        ok = np.zeros(len(df), bool)
        for pos in range(lo - 1, hi):
            ok[pos] = scan.evaluate("TEST", df.iloc[:pos + 1], st) is not None
        brute = set(np.flatnonzero(ok & ~np.r_[False, ok[:-1]])) & set(range(lo, hi))
        assert brute == {int(x) for x in sig if lo <= x < hi}, st["name"]


def test_low_stop_uses_saved_sessions_only():
    # minimo degli ultimi N giorni: con N oltre le sedute salvate si usano tutte quelle disponibili (0.99)
    r = run([(1.0, 1.01, 0.97, 0.98)] + FLAT, sl_type="low", sl=60)
    assert abs(r.stop0 - 0.99) < 1e-6 and sy.REASONS[int(r.reason)] == "SL"


def test_exposure_and_monte_carlo():
    tr = pd.DataFrame({"symbol": ["A"], "entry_day": [0], "exit_day": [10], "reason": [1], "ret": [0.1]})
    pf = sy.portfolio(tr, capital=1000, max_pos=2, size=0.5)
    assert abs(pf["exposure"] - 0.5) < 1e-9 and abs(pf["final"] - 1050) < 1e-9
    # due segnali lo stesso giorno, una sola posizione: chi entra dipende dall'ordine
    tr = pd.DataFrame({"symbol": ["A", "B"], "entry_day": [0, 0], "exit_day": [10, 10], "reason": [1, 0],
                       "ret": [0.2, -0.1]})
    mc = sy.portfolio_mc(tr, capital=1000, max_pos=1, size=1.0, runs=200)
    finals = set(np.round(mc["runs"]["final"], 6))
    assert finals == {1200.0, 900.0} and mc["ties"] == 1.0 and len(mc["band"]) >= 1


def test_archive_universe_and_rs_only_tradable():
    from scanner import data, history
    u = pd.DataFrame({"symbol": ["AAPL", "XYZW", "ABCU", "TSM"],
                      "name": ["Apple Inc. Common Stock", "XYZ Corp Warrants", "ABC Acquisition Corp Units",
                               "Taiwan Semiconductor Manufacturing Company Ltd."]})
    assert data.shares_only(u)["symbol"].tolist() == ["AAPL", "TSM"]
    idx = pd.bdate_range("2015-01-01", periods=400)
    rng = np.random.default_rng(0)

    def stock(price, vol):
        c = price * np.exp(np.cumsum(rng.normal(0, 0.01, len(idx))))
        return pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": vol}, index=idx)
    prices = {"BIG1": stock(50, 1e6), "BIG2": stock(80, 1e6), "PENNY": stock(1, 1e6), "THIN": stock(50, 1000)}
    rs = history.rs_weekly(prices)
    assert rs[["PENNY", "THIN"]].isna().all().all() if {"PENNY", "THIN"} <= set(rs.columns) else True
    assert rs[["BIG1", "BIG2"]].notna().any().all()


def test_max_loss_cap_and_skip():
    # stop a 3 ATR molto lontano: con il limite al 10% esce a -10%; con "salta" il trade non si fa
    p, d = make([(1.0, 1.0, 0.85, 0.86)] + FLAT)
    p[0, :S + 1, 1], p[0, :S + 1, 2] = 1.15, 0.85         # prima del segnale escursioni del 30%: ATR ~0.30
    base = {"direction": "long", "entry": "open", "cost": 0.0, "sl_type": "atr", "sl": 3}
    r = sy.simulate(p, d, base).iloc[0]
    assert sy.REASONS[int(r.reason)] != "SL"               # stop a ~-90%: non scatta
    r = sy.simulate(p, d, {**base, "max_loss_mode": "cap", "max_loss": 0.10}).iloc[0]
    assert sy.REASONS[int(r.reason)] == "SL" and abs(r.ret + 0.10) < 1e-6 and abs(r.r + 1) < 1e-6
    r = sy.simulate(p, d, {**base, "max_loss_mode": "skip", "max_loss": 0.10}).iloc[0]
    assert sy.REASONS[int(r.reason)] == "Wide"
    # senza stop loss il limite fa da stop
    r = sy.simulate(p, d, {"direction": "long", "entry": "open", "cost": 0.0, "max_loss_mode": "cap", "max_loss": 0.05}).iloc[0]
    assert sy.REASONS[int(r.reason)] == "SL" and abs(r.ret + 0.05) < 1e-6


def test_interest_on_cash():
    # un trade a rendimento zero con metà del capitale per 365 giorni: l'altra metà matura il 4% annuo
    tr = pd.DataFrame({"symbol": ["A"], "entry_day": [0], "exit_day": [365], "reason": [3], "ret": [0.0]})
    pf = sy.portfolio(tr, capital=1000, max_pos=1, size=0.5, fixed=0.04)
    exp = 500 * ((1 + 0.04 / 365) ** 365 - 1)
    assert abs(pf["interest"] - exp) < 1e-6 and abs(pf["final"] - 1000 - exp) < 1e-6
    assert abs(pf["cash_only"] - 1000 * (1 + 0.04 / 365) ** 365) < 1e-6
    # tasso storico: 2% per 6 mesi poi 6%; in media ~4%
    days = pd.date_range(pd.Timestamp(0, unit="D"), periods=400, freq="D")
    rates = pd.Series(np.where(np.arange(400) < 182, 2.0, 6.0), index=days)
    pf2 = sy.portfolio(tr, capital=1000, max_pos=1, size=0.0001, rates=rates)
    assert 35 < pf2["interest"] < 45
    # senza tassi nessun interesse
    assert sy.portfolio(tr, capital=1000, max_pos=1, size=0.5)["interest"] == 0.0


def test_three_point_divergence_is_stricter_and_consistent():
    import copy
    from scanner import scan, setups as S
    from tests.test_offline import make_random_walk
    p = {**S.default_params("rsi_divergence"), "timeframe": "D", "min_gap": 10, "max_gap": 120, "rsi_zone": 45.0,
         "line_tolerance": 0.03, "min_price_diff": 0.03, "min_rsi_diff": 3.0, "within_bars": 10}
    two = {"name": "2", "filters": {"min_history_days": 100}, "conditions": [{"type": "rsi_divergence", "params": p}]}
    three = copy.deepcopy(two)
    three["conditions"][0]["params"].update(points="3", mid_tolerance=0.04, mid_rsi_tolerance=5.0)
    n3 = 0
    for seed in range(6):
        df = make_random_walk(seed=seed)
        s2, _ = sy.scan_ticker("X", df, two)
        s3, _ = sy.scan_ticker("X", df, three)
        for pos in s3:
            r3, r2 = scan.evaluate("X", df.iloc[:pos + 1], three), scan.evaluate("X", df.iloc[:pos + 1], two)
            assert r3 is not None and r2 is not None              # 3 punti ⇒ anche 2 punti
            ov = r3["_overlay"]
            assert ov.tm is not None and ov.p1 > ov.pm > ov.p2 and ov.r1 < ov.rm < ov.r2
        n3 += len(s3)
        assert len(s3) <= len(s2) + 2


def test_pdf_report_both_languages():
    """Il report PDF si crea in inglese e in italiano, anche senza event study né confronto con l'S&P 500."""
    from scanner import i18n, library, report
    rng = np.random.default_rng(3)
    n = 120
    entry = np.sort(rng.integers(12_000, 20_000, n))
    tr = pd.DataFrame({"symbol": [f"T{i % 9}" for i in range(n)], "sig_day": entry - 1, "entry_day": entry,
                       "exit_day": entry + rng.integers(3, 40, n), "entry_px": rng.uniform(5, 300, n),
                       "reason": rng.choice([0, 1, 3], n), "ret": rng.normal(0.01, 0.08, n)})
    tr["exit_px"] = tr["entry_px"] * (1 + tr["ret"])
    tr["r"], tr["bars"] = tr["ret"] / 0.05, tr["exit_day"] - tr["entry_day"]
    tr["mfe"], tr["mae"] = tr["ret"].clip(lower=0) + 0.02, tr["ret"].clip(upper=0) - 0.02
    port = {"capital": 10_000, "max_pos": 5, "size": 0.2, "cash": "none"}
    bt = {"trades": tr, "stats": sy.stats(tr), "port": sy.portfolio(tr, 10_000, 5, 0.2),
          "mc": sy.portfolio_mc(tr, 10_000, 5, 0.2, runs=20), "years": sy.by_year(tr), "drift": None, "ctrl_drift": None,
          "ctrl_stats": {}, "after": {}, "n_symbols": 9, "dropped": 0, "n_noentry": 0}
    rules = {"direction": "long", "entry": "open", "sl_type": "pct", "sl": 0.05, "tp_type": "none", "trail_type": "none",
             "time_unit": "d", "time": 30, "cost": 0.001}
    sample = {"from": 0, "to": 99_999, "mode": "all"}
    for lang in ("en", "it"):
        with i18n.forced_lang(lang):
            pdf = report.build_pdf(library.TEMPLATES[0], bt, rules, sample, port, True, {"n": n})
        assert pdf[:5] == b"%PDF-" and len(pdf) > 20_000
