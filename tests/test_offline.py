"""Test offline (senza internet) su dati sintetici.  Uso: python -m tests.test_offline"""
import numpy as np
import pandas as pd

from scanner import indicators as ind
from scanner.scan import load_config, public_columns, run_setup


def make_channel_stock(days=750, slope_y=0.25, width=0.25, end_phase=0.5, seed=0, vol=600_000):
    """Prezzo che oscilla in un canale (sinusoide + rumore) con trend lineare in log."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end="2026-11-27", periods=days)
    t = np.arange(days)
    trend = np.log(50) + np.log(1 + slope_y) * t / 252
    # 4 oscillazioni complete; termina vicino al bordo superiore
    phase = 2 * np.pi * 4 * t / days + end_phase
    osc = (width / 2.4) * np.sin(phase)
    noise = rng.normal(0, 0.008, days).cumsum() * 0.15
    logc = trend + osc + noise
    close = np.exp(logc)
    high = close * (1 + np.abs(rng.normal(0, 0.008, days)))
    low = close * (1 - np.abs(rng.normal(0, 0.008, days)))
    openp = np.r_[close[0], close[:-1]]
    return pd.DataFrame({"Open": openp, "High": high, "Low": low, "Close": close,
                         "Volume": rng.integers(vol // 2, vol * 2, days)}, index=idx)


def make_random_walk(days=750, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end="2026-11-27", periods=days)
    c = 40 * np.exp(rng.normal(0.0006, 0.025, days).cumsum())
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c,
                         "Volume": rng.integers(400_000, 2_000_000, days)}, index=idx)


def make_base_stock(base_weeks=100, cycles=3, end_level=0.97, seed=0, vol=800_000, pre_days=400):
    """Rialzo iniziale, poi base orizzontale tra ~80 e ~100 per `base_weeks` settimane.
    end_level = ultimo prezzo in frazione della resistenza (0.97 = 3% sotto, 1.02 = breakout)."""
    rng = np.random.default_rng(seed)
    nb = base_weeks * 5
    days = pre_days + nb
    idx = pd.bdate_range(end="2026-11-27", periods=days)
    pre = np.linspace(np.log(45), np.log(90), pre_days) + rng.normal(0, 0.01, pre_days)
    t = np.arange(nb)
    osc = np.log(90) + 0.105 * np.sin(2 * np.pi * cycles * t / nb - np.pi / 2 + np.pi / 6)
    osc += rng.normal(0, 0.012, nb)
    logc = np.r_[pre, osc]
    logc[-5:] = np.log(100 * end_level) + rng.normal(0, 0.003, 5)  # ultima settimana
    close = np.exp(logc)
    high = close * (1 + np.abs(rng.normal(0, 0.006, days)))
    low = close * (1 - np.abs(rng.normal(0, 0.006, days)))
    openp = np.r_[close[0], close[:-1]]
    return pd.DataFrame({"Open": openp, "High": high, "Low": low, "Close": close,
                         "Volume": rng.integers(vol // 2, vol * 2, days)}, index=idx)


def test_base():
    days = 750
    peak = np.pi / 2 - 2 * np.pi * 4 * (days - 1) / days
    prices = {
        "BASE": make_base_stock(100, 3, 0.99, seed=1),             # base 100 sett., ~2.5% sotto la resistenza
        "LONG": make_base_stock(200, 5, 0.995, seed=2),             # base ~4 anni
        "BRKO": make_base_stock(90, 3, 1.04, seed=3),              # breakout ~+2% questa settimana
        "SHRT": make_base_stock(30, 2, 0.98, seed=4),              # base troppo corta (<52 sett.)
        "MIDB": make_base_stock(100, 3, 0.90, seed=5),             # base ma prezzo a metà
        "UPTR": make_channel_stock(slope_y=0.25, end_phase=peak, seed=6),  # trend rialzista, non base
        "RNDW": make_random_walk(seed=7),
    }
    setup = load_config()["setups"][0]
    res = run_setup(setup, prices)
    cols = ["symbol", "close", "base_weeks", "base_since", "resistance", "dist_to_res", "base_depth", "target", "swings"]
    print(public_columns(res)[cols].to_string() if len(res) else "vuoto")
    found = list(res["symbol"]) if len(res) else []
    assert {"BASE", "LONG", "BRKO"} <= set(found), found
    assert not ({"SHRT", "MIDB", "UPTR", "RNDW"} & set(found)), found
    # ordine: data del segnale dalla più recente, a parità di data le basi più lunghe
    order = list(zip(res["signal_date"], res["base_weeks"]))
    assert order == sorted(order, key=lambda x: (x[0], x[1]), reverse=True), order
    # data del segnale: il giorno prima il titolo non passava, da quel giorno in poi sì
    from scanner.scan import evaluate
    for sym, sd in zip(res["symbol"], res["signal_date"]):
        d = prices[sym]
        i = d.index.get_loc(pd.Timestamp(sd))
        assert evaluate(sym, d.iloc[:i], setup) is None, (sym, sd)
        assert all(evaluate(sym, d.iloc[: j + 1], setup) is not None for j in range(i, len(d))), (sym, sd)
    print("OK base")


def test_pricedb():
    """Database prezzi: primo scarico, aggiornamento incrementale, seduta parziale, split, titolo nuovo."""
    import tempfile
    from pathlib import Path

    from scanner import pricedb as db

    db.DB_PATH = Path(tempfile.mkdtemp()) / "prices.db"
    db.SNAPSHOT = db.DB_PATH.parent / "prices_snapshot.pkl"
    src = {"AAA": make_base_stock(200, 5, 0.995, seed=2), "BBB": make_base_stock(90, 3, 1.04, seed=3),
           "CCC": make_random_walk(seed=5), "DDD": make_random_walk(seed=9)}
    st = {"today": src["AAA"].index[-6]}

    def fake_fetch(batch, start=None, period=None):
        out = {}
        for t in batch:
            df = src[t][src[t].index <= st["today"]]
            out[t] = df[df.index >= pd.Timestamp(start)] if start else df
        return out

    db._fetch = fake_fetch
    univ = pd.DataFrame({"symbol": ["AAA", "BBB", "CCC"], "name": ["A", "B", "C"], "market_cap": [5e9, 3e9, 2e9]})
    s = db.update(["AAA", "BBB", "CCC"], univ, pause=0, log=lambda *a: None)
    assert s["new"] == 3
    st["today"] = src["AAA"].index[-3]
    s = db.update(["AAA", "BBB", "CCC"], univ, pause=0, log=lambda *a: None)
    P, _ = db.load_all()
    assert s["updated"] == 3 and s["refreshed"] == 0 and P["AAA"].index[-1] == st["today"]
    # split 2:1 su BBB + nuovo titolo DDD
    src["BBB"] = src["BBB"].assign(**{c: src["BBB"][c] / 2 for c in ["Open", "High", "Low", "Close"]})
    st["today"] = src["AAA"].index[-1]
    s = db.update(["AAA", "BBB", "CCC", "DDD"], univ, pause=0, log=lambda *a: None)
    P, _ = db.load_all_fast()
    assert s["refreshed"] == 1 and s["new"] == 1 and len(P) == 4
    assert np.allclose(P["BBB"]["Close"].values, src["BBB"]["Close"].loc[P["BBB"].index].values)
    print("OK database prezzi")


def main():
    test_pricedb()
    test_base()
    # end_phase scelto in modo che l'ultima barra sia vicino al picco della sinusoide
    days = 750
    peak_phase = np.pi / 2 - 2 * np.pi * 4 * (days - 1) / days
    prices = {
        "UPCH": make_channel_stock(slope_y=0.25, end_phase=peak_phase, seed=2),           # canale rialzista, al top
        "FLAT": make_channel_stock(slope_y=0.0, end_phase=peak_phase, seed=3),            # laterale, al top
        "LOWC": make_channel_stock(slope_y=0.25, end_phase=peak_phase + np.pi, seed=4),   # canale ma sul fondo
        "RNDW": make_random_walk(seed=5),
        "ILLQ": make_channel_stock(slope_y=0.25, end_phase=peak_phase, seed=6, vol=20_000),  # illiquido
    }
    univ = pd.DataFrame({"symbol": list(prices), "name": list(prices), "market_cap": [5e9] * len(prices), "sector": ""})

    for s, df in prices.items():
        ch = ind.longest_channel(ind.to_weekly(df), load_config()["setups"][1]["conditions"][1]["params"])
        dist = (ind.high_52w(df) - df["Close"].iloc[-1]) / ind.high_52w(df)
        print(f"{s}: dist52w={dist:.2%}  canale=" + (f"{ch.weeks}w slope={ch.slope_annual:+.0%} width={ch.width_pct:.0%} "
              f"pos={ch.position:.2f} touches={ch.upper_touches}/{ch.lower_touches} viol={ch.violations}" if ch else "nessuno"))

    setup = load_config()["setups"][1]
    res = run_setup(setup, prices, univ)
    print("\nRisultati setup:")
    print(public_columns(res)[["symbol", "close", "dist_52w_high", "channel_weeks", "channel_slope_y", "channel_pos"]] if len(res) else "vuoto")
    found = set(res["symbol"]) if len(res) else set()
    assert {"UPCH", "FLAT"} <= found, found
    assert not ({"LOWC", "RNDW", "ILLQ"} & found), found

    print("\nOK — tutti i test passati")


if __name__ == "__main__":
    main()


def test_generic_blocks():
    """Mattoni generici: trend al rialzo, bandierina, forza relativa e negazione."""
    import numpy as np
    import pandas as pd
    from scanner import indicators as ind, scan, setups as S
    idx = pd.bdate_range("2022-01-03", periods=900)
    rng = np.random.default_rng(1)

    def mk(c):
        c = np.asarray(c, float)
        o = np.r_[c[0], c[:-1]]
        return pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.01, "Low": np.minimum(o, c) * 0.99,
                             "Close": c, "Volume": 1e6}, index=idx[:len(c)])

    up = mk(50 * np.exp(np.cumsum(rng.normal(0.0012, 0.012, 900))))
    w = ind.to_weekly(up)
    assert S.CONDITIONS["ma_cross"](up, w, {"fast": 50, "slow": 200, "mode": "above"})[0]
    assert S.CONDITIONS["moving_average"](up, w, {"timeframe": "W", "length": 30, "position": "above"})[0]
    flag = mk(np.r_[np.full(860, 40.0), np.linspace(40, 64, 22)[1:], np.linspace(64, 60.5, 10)[1:]][:900])
    ok, m = S.CONDITIONS["flag"](flag, None, {**S.default_params("flag"), "max_below_high": 0.08})
    assert ok and m["pole_gain"] > 0.5
    prices = {f"S{i}": mk(50 * np.exp(np.cumsum(rng.normal(0.0004 * (i % 5 - 2), 0.015, 900)))) for i in range(60)}
    prices["UP"] = up
    res = scan.run_setup({"name": "rs", "filters": {}, "conditions": [
        {"type": "relative_strength", "params": {"min_rating": 95, "max_rating": 99}}]}, prices)
    best = max(prices, key=lambda k: S.rs_scores(prices[k]).iloc[-1])
    assert best in set(res.symbol) and res.rs_rating.min() >= 95 and res.rs_rating.max() == 99
    neg = scan.run_setup({"name": "n", "filters": {}, "conditions": [
        {"type": "ma_cross", "negate": True, "params": {"fast": 50, "slow": 200, "mode": "above"}}]}, prices,
        signal_dates=False)
    assert "UP" not in set(neg.symbol)


def test_training_archive_and_cases(tmp_path):
    """Archivio storico e casi del Training: nessun dato futuro nel caso, prezzi riscalati a 100."""
    import numpy as np
    import pandas as pd
    from scanner import history, training
    rng = np.random.default_rng(7)

    def fake(batch, start):
        out = {}
        for t in batch:
            idx = pd.bdate_range("2003-01-01", "2012-12-31")
            c = 30 * np.exp(np.cumsum(rng.normal(0.0004, 0.015, len(idx))))
            out[t] = pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 2e6}, index=idx)
        return out

    history._download = fake
    history.build(["AAA", "BBB", "CCC"], tmp_path, pd.DataFrame({"symbol": ["AAA"], "name": ["A Inc"]}), pause=0, log=lambda *_: None)
    arch = history.Archive(tmp_path)
    assert set(arch.index()["symbol"]) == {"AAA", "BBB", "CCC"} and arch.rs() is not None
    ep = training.pick_light(arch, {"min_price": 1, "min_dollar_volume": 0}, np.random.default_rng(1))
    assert ep and abs(ep["candles"][ep["start"]][4] - 100) < 1e-6
    df = arch.load(ep["symbol"])
    case_day = pd.Timestamp(ep["signal_date"])
    # le candele fino al caso corrispondono ai dati fino a quel giorno
    assert ep["dates"][ep["start"]] == ep["signal_date"] and df.index.get_loc(case_day) >= training.MIN_BEFORE
    cases = training.find_cases("AAA", df, {"name": "x", "filters": {"min_history_days": 300}, "conditions": [
        {"type": "ma_cross", "params": {"timeframe": "D", "fast": 20, "slow": 50, "mode": "cross_up", "within_bars": 1}}]})
    assert cases and all(c["pos"] >= training.MIN_BEFORE for c in cases)


def test_sessions_account():
    """Conto delle sessioni: interesse composto, drawdown, statistiche per setup, conversione del vecchio diario."""
    import json
    from scanner import sessions

    class Mem:
        def __init__(self): self.f = {}
        def read_text(self, p): return self.f.get(p)
        def write_text(self, p, txt, msg=""): self.f[p] = txt

    st_ = Mem()
    st_.f[sessions.OLD_JOURNAL] = json.dumps([{"id": "e1-1", "setup": "Base", "pct": 10.0, "r": 1.0, "days": 5},
                                              {"id": "e2-1", "setup": "Base", "pct": -5.0, "r": -0.5, "days": 3}])
    items = sessions.load(st_)
    assert len(items) == 1 and items[0]["legacy"] and abs(sessions.balance(items[0]) - 10450) < 0.01   # 10000*1.1*0.95
    s = sessions.start(items, "VCP", {}, (1999, 2026))
    ep = {"id": "ep9", "symbol": "X", "start": 0, "dates": ["2010-01-04", "2010-01-05", "2010-01-06"], "scale": 2.0}
    sessions.add_trades(s, ep, [{"id": "ep9-1", "entry_bar": 1, "exit_bar": 2, "pct": 20.0, "r": 2.0, "size_pct": 50}])
    assert abs(sessions.balance(s) - 11000) < 0.01          # 50% del conto, +20% → +$1.000
    sessions.add_trades(s, ep, [{"id": "ep9-1", "entry_bar": 1, "exit_bar": 2, "pct": 20.0, "r": 2.0, "size_pct": 50},
                                {"id": "ep9-2", "entry_bar": 1, "exit_bar": 2, "pct": -10.0, "r": -1.0, "size_pct": 100}])
    assert len(s["trades"]) == 2 and abs(sessions.balance(s) - 9900) < 0.01
    x = sessions.stats(s)
    assert abs(x["max_dd"] - (9900 / 11000 - 1)) < 1e-9 and x["win_rate"] == 0.5
    sessions.end(s, "", "note")
    assert s["status"] == "ended" and s["name"].startswith("VCP")
    assert sessions.setup_stats(items, "VCP")["sessions"] == 1
    assert sessions.best_trades(items, None)[0]["pct"] == 20.0
