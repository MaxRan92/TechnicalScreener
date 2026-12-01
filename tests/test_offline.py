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
