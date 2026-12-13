"""
ALGO LAB SCREENER (cloud) - TradingView "Multi-Module Algo Lab" ka Python roop.
- Har symbol x har chart timeframe (15 / 60 / D) par Algo Lab ka poora hisaab:
  RSI x4, DMI-ADX x4, EMA x4, Volume-Price Flow, Buyer vs Seller Engine,
  bade TF ki BAND candle (no repaint), Entry ALL / At least N, Exit ANY / ALL,
  waitFresh, SL / Target / Trailing.
- Naya BUY / SELL / EXIT signal -> Telegram message.
Chalane ka tareeka:  python screener.py            (normal run, Telegram bhejega)
                     python screener.py --dry      (sirf screen par print)
"""
import os, sys, json, time, math, datetime as dt
import numpy as np, pandas as pd, yaml, requests

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(HERE, "state", "sent.json")
DRY = "--dry" in sys.argv

# ───────────────────────── indicators (Pine ke jaise) ─────────────────────────
def rma(x, n):
    x = pd.Series(x, dtype=float)
    out = np.full(len(x), np.nan); a = 1.0 / n; prev = np.nan; buf = []
    for i, v in enumerate(x.values):
        if np.isnan(prev):
            if not np.isnan(v):
                buf.append(v)
                if len(buf) == n:
                    prev = sum(buf) / n; out[i] = prev
            continue
        if not np.isnan(v):
            prev = a * v + (1 - a) * prev
        out[i] = prev
    return pd.Series(out, index=x.index)

def ema(x, n):
    x = pd.Series(x, dtype=float)
    if n <= 1:
        return x.copy()
    return x.ewm(span=n, adjust=False, min_periods=1).mean()

def sma(x, n):
    return pd.Series(x, dtype=float).rolling(n).mean()

def rsi(c, n):
    d = c.diff()
    up = rma(d.clip(lower=0), n); dn = rma((-d).clip(lower=0), n)
    rs = up / dn
    return 100 - 100 / (1 + rs)

def dmi(df, di_len, adx_len):
    h, l, c = df.high, df.low, df.close
    upm = h.diff(); dnm = -l.diff()
    plus = np.where((upm > dnm) & (upm > 0), upm, 0.0)
    minus = np.where((dnm > upm) & (dnm > 0), dnm, 0.0)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    trur = rma(tr, di_len)
    p = 100 * rma(pd.Series(plus, index=df.index), di_len) / trur
    m = 100 * rma(pd.Series(minus, index=df.index), di_len) / trur
    s = (p + m).replace(0, 1)
    adx = 100 * rma((p - m).abs() / s, adx_len)
    dx = np.where((p + m) > 0, 100 * (p - m).abs() / (p + m), 0.0)
    return p, m, adx, pd.Series(dx, index=df.index)

# ───────────────────────── module raw values on one timeframe ─────────────────────────
def mod_rsi(df, m):
    r = rsi(df.close, m["len"]); ma = ema(r, m["ma"])
    return pd.DataFrame({"r": r, "m": ma})

def mod_dmi(df, m):
    p, mi, a, dx = dmi(df, m["di"], m["adx"])
    return pd.DataFrame({"p": p, "m": mi, "a": a, "dx": dx})

def mod_ema(df, m):
    return pd.DataFrame({"f": ema(df.close, m["fast"]), "s": ema(df.close, m["slow"]), "c": df.close})

def mod_flow(df, m):
    rg = df.high - df.low
    vr = df.volume / sma(df.volume, m["len"]).shift(1)
    rr = rg / sma(rg, m["len"]).shift(1)
    return pd.DataFrame({"vr": vr, "rr": rr, "up": (df.close > df.open).astype(float)})

def mod_engine(df, m):
    rg = df.high - df.low
    bv = np.where(rg > 0, df.volume * (df.close - df.low) / rg.replace(0, np.nan), df.volume * 0.5)
    bv = pd.Series(bv, index=df.index)
    sv = df.volume - bv
    return pd.DataFrame({"b": ema(bv, m["len"]), "s": ema(sv, m["len"])})

TF_MIN = {"1": 1, "3": 3, "5": 5, "10": 10, "15": 15, "30": 30, "60": 60, "120": 120, "240": 240, "D": 1440, "W": 10080, "M": 43200}

def tf_minutes(tf):
    return TF_MIN.get(str(tf).upper() if str(tf).upper() in ("D", "W", "M") else str(tf), None)

def align(chart, htf_df, vals, same_tf, confirmed):
    """Pine: request.security(tf, expr[1], lookahead_on) jaisa. Chart ke har bar par us HTF ki value."""
    v = vals.copy()
    v["_start"] = pd.to_datetime(htf_df["start"].values).astype("datetime64[ns]")
    if not same_tf and confirmed:
        cols = [c for c in v.columns if c != "_start"]
        v[cols] = v[cols].shift(1)                     # pichhli BAND HTF candle
    left = pd.DataFrame({"_start": pd.to_datetime(chart["start"].values).astype("datetime64[ns]")})
    out = pd.merge_asof(left.sort_values("_start"), v.sort_values("_start"), on="_start", direction="backward")
    out.index = chart.index
    return out.drop(columns="_start")

# ───────────────────────── Algo Lab engine on one chart timeframe ─────────────────────────
def run_algo(cfg, chart_tf, frames):
    """frames: dict tf -> OHLCV DataFrame with 'start' column. Returns events list + position."""
    chart = frames[chart_tf]
    g = cfg["general"]; confirmed = g.get("confirmed", True)
    n = len(chart)
    acc = {k: np.zeros(n, int) for k in ["nE", "nBL", "nBS", "nX", "nXL", "nXS"]}
    cmin = tf_minutes(chart_tf)

    def get(tf, fn, m):
        tf = str(tf) if tf else chart_tf
        if tf_minutes(tf) is None or tf_minutes(tf) < cmin:
            tf = chart_tf                              # chhota TF support nahi -> chart TF
        df = frames[tf]
        vals = fn(df, m)
        if tf == chart_tf:
            vals.index = chart.index
            return vals
        return align(chart, df, vals, False, confirmed)

    def add(role, bL, bS, xL, xS):
        isE = role in ("Entry", "Entry + Exit"); isX = role in ("Exit", "Entry + Exit")
        if isE:
            acc["nE"] += 1; acc["nBL"] += bL.astype(int); acc["nBS"] += bS.astype(int)
        if isX:
            acc["nX"] += 1; acc["nXL"] += xL.astype(int); acc["nXS"] += xS.astype(int)

    for m in cfg.get("rsi", []):
        if m["role"] == "Off": continue
        v = get(m["tf"], mod_rsi, m); r, mm = v.r, v.m; ok = r.notna() & mm.notna(); lv = m["level"]
        if m["mode"] == "Above level": bL, bS = r > lv, r < 100 - lv
        elif m["mode"] == "Above its MA": bL, bS = r > mm, r < mm
        else: bL, bS = (r > lv) & (r > mm), (r < 100 - lv) & (r < mm)
        bL, bS = ok & bL, ok & bS
        add(m["role"], bL.values, bS.values, (ok & ~bL).values, (ok & ~bS).values)
    for m in cfg.get("dmi", []):
        if m["role"] == "Off": continue
        v = get(m["tf"], mod_dmi, m); ok = v.p.notna() & v.a.notna()
        bL = ok & (v.p > v.m) & (v.a > m["min"]) & ((not m["use_dx"]) | (v.dx > v.m))
        bS = ok & (v.m > v.p) & (v.a > m["min"]) & ((not m["use_dx"]) | (v.dx > v.p))
        er = m["exit_rule"]
        if er == "-DI > +DI": xL, xS = v.m > v.p, v.p > v.m
        elif er == "+DI < ADX & DX < ADX": xL, xS = (v.p < v.a) & (v.dx < v.a), (v.m < v.a) & (v.dx < v.a)
        else: xL = xS = v.dx < v.a
        add(m["role"], bL.values, bS.values, (ok & xL).values, (ok & xS).values)
    for m in cfg.get("ema", []):
        if m["role"] == "Off": continue
        v = get(m["tf"], mod_ema, m); ok = v.f.notna() & v.s.notna()
        bL = ok & (v.f > v.s) & ((not m["px"]) | (v.c > v.f))
        bS = ok & (v.f < v.s) & ((not m["px"]) | (v.c < v.f))
        add(m["role"], bL.values, bS.values, (ok & (v.f < v.s)).values, (ok & (v.f > v.s)).values)
    f = cfg.get("flow")
    if f and f["role"] != "Off":
        v = get(f["tf"], mod_flow, f); ok = v.vr.notna() & v.rr.notna()
        base = ok & (v.vr >= f["vol"]) & (v.rr >= f["rng"])
        fX = ok & (v.vr < f["exit"])
        add(f["role"], (base & (v.up == 1)).values, (base & (v.up == 0)).values, fX.values, fX.values)
    e = cfg.get("engine")
    if e and e["role"] != "Off":
        v = get(e["tf"], mod_engine, e); ok = v.b.notna() & v.s.notna()
        gL, gS = ok & (v.b > v.s), ok & (v.s > v.b)
        add(e["role"], gL.values, gS.values, gS.values, gL.values)

    nE, nBL, nBS, nX, nXL, nXS = (acc[k] for k in ["nE", "nBL", "nBS", "nX", "nXL", "nXS"])
    need = nE if g["entry_logic"] == "ALL" else np.minimum(g["min_agree"], nE)
    longSig = (nE > 0) & (nBL >= need); shortSig = (nE > 0) & (nBS >= need)
    if g["exit_logic"] == "ANY":
        exitL = (nX > 0) & (nXL > 0); exitS = (nX > 0) & (nXS > 0)
    else:
        exitL = (nX > 0) & (nXL == nX); exitS = (nX > 0) & (nXS == nX)

    allowL = g["direction"] != "Short only"; allowS = g["direction"] != "Long only"
    sl, tp, tr = g.get("sl_pct", 0) / 100, g.get("tp_pct", 0) / 100, g.get("trail_pct", 0) / 100
    O, H, L, C = chart.open.values, chart.high.values, chart.low.values, chart.close.values
    pos = 0; need_reset = False; ent = np.nan; best = np.nan; pend = None; events = []; ei = -1
    for i in range(n):
        if pend is not None:                                  # market order agli candle ke open par
            if pend in ("XL", "XS"): pos = 0
            else:
                pos = 1 if pend == "L" else -1; ent = O[i]; best = H[i] if pos == 1 else L[i]; ei = i
            pend = None
        if pos != 0 and i > ei and (sl > 0 or tp > 0 or tr > 0):   # SL / Target / Trailing (entry ke baad wali candle se)
            hit = None
            if pos == 1:
                stop = ent * (1 - sl) if sl > 0 else -1
                if tr > 0 and best >= ent * (1 + tr): stop = max(stop, best * (1 - tr))
                if stop > 0 and L[i] <= stop: hit = "SL/Trail"
                elif tp > 0 and H[i] >= ent * (1 + tp): hit = "Target"
                best = max(best, H[i])
            else:
                stop = ent * (1 + sl) if sl > 0 else 1e18
                if tr > 0 and best <= ent * (1 - tr): stop = min(stop, best * (1 + tr))
                if stop < 1e17 and H[i] >= stop: hit = "SL/Trail"
                elif tp > 0 and L[i] <= ent * (1 - tp): hit = "Target"
                best = min(best, L[i])
            if hit:
                events.append((i, "EXIT BUY" if pos == 1 else "EXIT SELL", hit)); pos = 0
        p0 = pos
        if p0 > 0 and exitL[i]:
            events.append((i, "EXIT BUY", "Exit rule")); pend = "XL"; need_reset = g["wait_fresh"]
        if p0 < 0 and exitS[i]:
            events.append((i, "EXIT SELL", "Exit rule")); pend = "XS"; need_reset = g["wait_fresh"]
        if need_reset and not longSig[i] and not shortSig[i]:
            need_reset = False
        if p0 == 0 and not need_reset and pend is None:
            if allowL and longSig[i]:
                events.append((i, "BUY", "")); pend = "L"
            elif allowS and shortSig[i]:
                events.append((i, "SELL", "")); pend = "S"
    state = "LONG" if pos == 1 or pend == "L" else "SHORT" if pos == -1 or pend == "S" else "FLAT"
    if pend in ("XL", "XS"): state = "FLAT"
    return events, state, int(nBL[-1]), int(nBS[-1]), int(nE[-1])

# ───────────────────────── data ─────────────────────────
def mark_closed(df, tf, now):
    """Sirf BAND candles rakho (chalu candle hata do)."""
    if df.empty: return df
    if tf in ("D", "W"):
        today = now.date()
        is_mcx = df.attrs.get("mcx", False)
        close_t = dt.time(23, 30) if is_mcx else dt.time(15, 30)
        last = df.index[-1]
        if tf == "D" and last.date() == today and now.time() < close_t:
            df = df.iloc[:-1]
        return df
    mins = int(tf)
    end = df["start"] + pd.to_timedelta(mins, unit="m")
    # din ki aakhri candle market band hote hi (3:30 / MCX 11:30) close maani jaaye
    close_t = pd.Timedelta(hours=23, minutes=30) if df.attrs.get("mcx", False) else pd.Timedelta(hours=15, minutes=30)
    end = end.where(end <= df["start"].dt.normalize() + close_t, df["start"].dt.normalize() + close_t)
    return df[end <= now]

def yahoo_frames(sym, tfs, now):
    import yfinance as yf
    if not sym.startswith("NSE:"): return None
    t = sym.split(":")[1].replace("_", "&") + ".NS"
    frames = {}
    need = set(tfs) | {"D"}
    for tf in need:
        if tf == "15": d = yf.download(t, period="59d", interval="15m", progress=False, auto_adjust=False)
        elif tf == "60": d = yf.download(t, period="700d", interval="60m", progress=False, auto_adjust=False)
        elif tf == "D": d = yf.download(t, period="5y", interval="1d", progress=False, auto_adjust=False)
        else: continue
        if d is None or d.empty: return None
        if isinstance(d.columns, pd.MultiIndex): d.columns = d.columns.get_level_values(0)
        d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
        idx = d.index
        idx = idx.tz_convert(IST).tz_localize(None) if getattr(idx, "tz", None) is not None else idx
        d.index = idx
        frames[tf] = d
    return frames

_fy = None
def fyers_client():
    global _fy
    if _fy is None:
        from fyers_apiv3 import fyersModel
        from fyers_login import get_access_token
        app_id = os.environ["FYERS_APP_ID"]
        _fy = fyersModel.FyersModel(client_id=app_id, token=get_access_token(), is_async=False, log_path="")
    return _fy

_mcx_map = {}
def fyers_symbol(sym):
    ex, s = sym.split(":")
    if ex == "MCX" and s.endswith("1!"):
        base = s[:-2]
        if base not in _mcx_map:
            m = pd.read_csv("https://public.fyers.in/sym_details/MCX_COM.csv", header=None)
            fut = m[(m[13] == base) & (m[9].astype(str).str.endswith("FUT"))]
            fut = fut[fut[8] > time.time()].sort_values(8)
            _mcx_map[base] = fut.iloc[0][9]
        return _mcx_map[base]
    if ex == "NSE": return f"NSE:{s.replace('_', '&')}-EQ"
    return sym

_calls = []
def _throttle():
    # Fyers Standard plan limit: 50/min. Hum 45/min rakhte hain.
    while True:
        t = time.time()
        while _calls and t - _calls[0] > 60: _calls.pop(0)
        if len(_calls) < 45 and (not _calls or t - _calls[-1] >= 0.25): break
        time.sleep(0.25 if len(_calls) < 45 else 60 - (t - _calls[0]) + 0.5)
    _calls.append(time.time())

FY_ERRS = []
def _fy_history(fy, q):
    for attempt in range(4):
        _throttle()
        try:
            r = fy.history(q)
        except Exception as ex:
            r = {"s": "error", "message": str(ex)}
        if isinstance(r, dict) and r.get("s") == "ok":
            return r.get("candles", [])
        if isinstance(r, dict) and r.get("s") == "no_data":
            return []
        msg = str(r.get("message", r) if isinstance(r, dict) else r)
        if len(FY_ERRS) < 5: FY_ERRS.append(f"{q['symbol']} {q['resolution']}: {msg[:120]}")
        if any(k in msg.lower() for k in ("limit", "429", "too many", "throttl")):
            time.sleep(65)   # minute limit khatam hone do
        else:
            time.sleep(2)
    return []

def fyers_hist(fsym, res, days):
    fy = fyers_client(); out = []
    end = dt.datetime.now(IST).date(); chunk = 99 if res != "D" else 365
    start = end - dt.timedelta(days=days)
    while start < end:
        stop = min(start + dt.timedelta(days=chunk), end)
        out += _fy_history(fy, {"symbol": fsym, "resolution": res, "date_format": "1",
                                "range_from": start.isoformat(), "range_to": stop.isoformat(), "cont_flag": "1"})
        start = stop + dt.timedelta(days=1)
    if not out: return pd.DataFrame()
    d = pd.DataFrame(out, columns=["t", "open", "high", "low", "close", "volume"]).drop_duplicates("t")
    d.index = pd.to_datetime(d.t, unit="s", utc=True).dt.tz_convert(IST).dt.tz_localize(None)
    return d.drop(columns="t").sort_index()

def fyers_frames(sym, tfs, now):
    # Sirf 2 request per stock: 15 min (90 din) + Daily (1 saal).
    # 1 ghanta = 15 min candles jod kar; Weekly = Daily se (finish_frames me).
    fsym = fyers_symbol(sym); frames = {}
    need15 = any(t in ("15", "60") for t in tfs)
    if need15:
        m15 = fyers_hist(fsym, "15", 90)
        if m15.empty: return None
        if "15" in tfs: frames["15"] = m15
        if "60" in tfs:
            off = "0min" if sym.startswith("MCX:") else "15min"
            h = m15.resample("60min", offset=off, label="left", closed="left").agg(
                {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
            frames["60"] = h
    d = fyers_hist(fsym, "D", 365)
    if d.empty: return None
    d.index = d.index.normalize()
    frames["D"] = d
    return frames

def finish_frames(frames, tfs, now, mcx):
    for tf, d in list(frames.items()):
        d = d.copy(); d.attrs["mcx"] = mcx
        d.index = pd.DatetimeIndex(d.index).tz_localize(None).astype("datetime64[ns]") if getattr(d.index, "tz", None) is None else pd.DatetimeIndex(d.index).tz_convert(IST).tz_localize(None).astype("datetime64[ns]")
        d["start"] = d.index
        frames[tf] = mark_closed(d, tf, now)
    dd = frames["D"]
    w = dd.drop(columns="start").resample("W-MON", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
    w["start"] = w.index
    frames["W"] = w
    return frames

# ───────────────────────── telegram + state ─────────────────────────
def tg_send(text):
    if DRY:
        print(text); return
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print("TELEGRAM secrets missing\n" + text); return
    for i in range(0, len(text), 3800):
        requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                      data={"chat_id": chat, "text": text[i:i + 3800]}, timeout=20)

def load_state():
    try: return json.load(open(STATE_FILE))
    except Exception: return {"sent": {}, "summary_day": ""}

def save_state(st):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    cutoff = (dt.datetime.now(IST) - dt.timedelta(days=10)).isoformat()
    st["sent"] = {k: v for k, v in st["sent"].items() if v >= cutoff}
    json.dump(st, open(STATE_FILE, "w"), indent=0)

TF_NAME = {"15": "15 min", "60": "1 ghanta", "D": "Daily", "W": "Weekly"}
ICON = {"BUY": "🟢 BUY", "SELL": "🔴 SELL", "EXIT BUY": "🟠 EXIT BUY", "EXIT SELL": "🟠 EXIT SELL"}

def main():
    cfg = yaml.safe_load(open(os.path.join(HERE, "config.yaml")))
    syms = [l.strip() for l in open(os.path.join(HERE, cfg.get("symbols_file", "symbols.txt")))
            if l.strip() and not l.startswith("#")]
    tfs = [str(t) for t in cfg["chart_timeframes"]]
    now = dt.datetime.now(IST).replace(tzinfo=None)
    st = load_state(); msgs = []; positions = []; errors = []
    src = cfg.get("data_source", "yahoo")
    if src == "fyers":
        try:
            fyers_client()
            print("Fyers login OK")
        except Exception as ex:
            err = f"{type(ex).__name__}: {str(ex)[:300]}"
            print("Fyers login FAILED ->", err)
            hour_key = now.strftime("%Y-%m-%d %H")
            if st.get("login_err_hour") != hour_key:
                st["login_err_hour"] = hour_key
                tg_send("⚠️ Fyers login nahi hua. Abhi NSE stocks Yahoo se scan ho rahe hain (Gold/Silver nahi).\nError: " + err)
            src = "yahoo"
    lookback = dt.timedelta(days=3)          # itne purane naye signal bhi bhejo (agar pehle nahi gaye)
    for sym in syms:
        try:
            frames = fyers_frames(sym, tfs, now) if src == "fyers" else yahoo_frames(sym, tfs, now)
            if not frames and src == "fyers" and sym.startswith("NSE:"):
                frames = yahoo_frames(sym, tfs, now)   # Fyers se na mile to Yahoo se
            if not frames:
                errors.append(sym); continue
            frames = finish_frames(frames, tfs, now, sym.startswith("MCX:"))
            for tf in tfs:
                ch = frames.get(tf)
                if ch is None or len(ch) < 30: continue
                events, state, nbl, nbs, ne = run_algo(cfg, tf, frames)
                if state != "FLAT":
                    positions.append(f"{sym.split(':')[1]} {TF_NAME.get(tf, tf)}: {state}")
                for i, kind, why in events:
                    bar_t = ch["start"].iloc[i]
                    if now - bar_t.to_pydatetime() > lookback: continue
                    key = f"{sym}|{tf}|{bar_t.isoformat()}|{kind}"
                    if key in st["sent"]: continue
                    st["sent"][key] = now.isoformat()
                    px = ch.close.iloc[i]
                    msgs.append(f"{ICON[kind]} | {sym.split(':')[1]} | {TF_NAME.get(tf, tf)} | ₹{px:,.2f} | {bar_t.strftime('%d-%b' if tf in ('D','W') else '%d-%b %H:%M')}")
        except Exception as ex:
            errors.append(f"{sym} ({type(ex).__name__}: {str(ex)[:80]})")
            if len(errors) <= 3:
                import traceback; traceback.print_exc()
    if msgs:
        tg_send("\n".join(msgs))
    summ = cfg.get("telegram", {}).get("send_positions_summary_at", "")
    if summ:
        hh, mm = map(int, summ.split(":"))
        if now.time() >= dt.time(hh, mm) and st.get("summary_day") != now.date().isoformat():
            st["summary_day"] = now.date().isoformat()
            tg_send("📋 Chalu positions (" + now.strftime("%d-%b") + ")\n" + ("\n".join(positions) if positions else "Koi nahi")
                    + (("\n\n⚠️ Data nahi mila: " + ", ".join(errors[:30])) if errors else ""))
    real_err = [e for e in errors if not (src == "yahoo" and e.startswith("MCX:"))]
    if len(real_err) > max(5, len(syms) // 3) and st.get("err_day") != now.date().isoformat():
        st["err_day"] = now.date().isoformat()
        tg_send(f"⚠️ {len(real_err)} / {len(syms)} symbols ka data nahi mila.\nPehle kuch: " + "; ".join(real_err[:3])
                + (("\nFyers ne kaha: " + " | ".join(FY_ERRS[:2])) if FY_ERRS else ""))
    save_state(st)
    if FY_ERRS: print("Fyers errors:", FY_ERRS)
    print(f"done: {len(syms)} symbols, {len(msgs)} new signals, {len(errors)} errors")

if __name__ == "__main__":
    main()
