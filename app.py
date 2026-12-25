import os
import json
import math
import time
import sqlite3
import concurrent.futures
from datetime import datetime, timezone, timedelta
from flask import Flask, jsonify, request
import requests

app = Flask(__name__)

DATA_DIR = os.environ.get("DATA_DIR", ".")
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "stock_cache.db")

KST = timezone(timedelta(hours=9))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}

DEFAULT_WATCHLIST = [
    {"symbol": "005930.KS", "name": "삼성전자", "ticker": "005930", "market": "KR", "currency": "KRW"},
    {"symbol": "000660.KS", "name": "SK하이닉스", "ticker": "000660", "market": "KR", "currency": "KRW"},
    {"symbol": "229200.KS", "name": "KODEX 코스닥150", "ticker": "229200", "market": "KR", "currency": "KRW"},
    {"symbol": "035420.KS", "name": "NAVER", "ticker": "035420", "market": "KR", "currency": "KRW"},
    {"symbol": "005380.KS", "name": "현대차", "ticker": "005380", "market": "KR", "currency": "KRW"},
    {"symbol": "007460.KS", "name": "에이프로젠", "ticker": "007460", "market": "KR", "currency": "KRW"},
    {"symbol": "GOOGL", "name": "알파벳 A", "ticker": "GOOGL", "market": "US", "currency": "USD"},
    {"symbol": "NVDA", "name": "엔비디아", "ticker": "NVDA", "market": "US", "currency": "USD"},
    {"symbol": "AAPL", "name": "애플", "ticker": "AAPL", "market": "US", "currency": "USD"},
    {"symbol": "MSFT", "name": "마이크로소프트", "ticker": "MSFT", "market": "US", "currency": "USD"},
    {"symbol": "TSLA", "name": "테슬라", "ticker": "TSLA", "market": "US", "currency": "USD"},
    {"symbol": "AMZN", "name": "아마존", "ticker": "AMZN", "market": "US", "currency": "USD"},
    {"symbol": "QQQ", "name": "나스닥100 QQQ", "ticker": "QQQ", "market": "US", "currency": "USD"},
]

KR_NAME_MAP = {
    "삼성전자": ("005930.KS", "삼성전자", "KR"),
    "sk하이닉스": ("000660.KS", "SK하이닉스", "KR"),
    "하이닉스": ("000660.KS", "SK하이닉스", "KR"),
    "kodex 코스닥150": ("229200.KS", "KODEX 코스닥150", "KR"),
    "naver": ("035420.KS", "NAVER", "KR"),
    "네이버": ("035420.KS", "NAVER", "KR"),
    "현대차": ("005380.KS", "현대차", "KR"),
    "에이프로젠": ("007460.KS", "에이프로젠", "KR"),
    "기아": ("000270.KS", "기아", "KR"),
    "카카오": ("035720.KS", "카카오", "KR"),
    "lg에너지솔루션": ("373220.KS", "LG에너지솔루션", "KR"),
    "셀트리온": ("068270.KS", "셀트리온", "KR"),
    "kb금융": ("105560.KS", "KB금융", "KR"),
    "신한지주": ("055550.KS", "신한지주", "KR"),
    "포스코홀딩스": ("005490.KS", "POSCO홀딩스", "KR"),
    "알파벳": ("GOOGL", "알파벳 A", "US"),
    "구글": ("GOOGL", "알파벳 A", "US"),
    "엔비디아": ("NVDA", "엔비디아", "US"),
    "애플": ("AAPL", "애플", "US"),
    "마이크로소프트": ("MSFT", "마이크로소프트", "US"),
    "테슬라": ("TSLA", "테슬라", "US"),
    "아마존": ("AMZN", "아마존", "US"),
    "메타": ("META", "메타", "US"),
    "비트코인": ("BTC-USD", "비트코인", "CRYPTO"),
    "이더리움": ("ETH-USD", "이더리움", "CRYPTO"),
    "qqq": ("QQQ", "나스닥100 QQQ", "US"),
    "spy": ("SPY", "S&P500 SPY", "US"),
}

SYMBOL_NAME_MAP = {item["symbol"]: item["name"] for item in DEFAULT_WATCHLIST}
SYMBOL_NAME_MAP.update({
    "000270.KS": "기아",
    "035720.KS": "카카오",
    "373220.KS": "LG에너지솔루션",
    "068270.KS": "셀트리온",
    "BTC-USD": "비트코인",
    "ETH-USD": "이더리움",
    "META": "메타",
    "SPY": "S&P500 SPY",
})


def _db():
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, val TEXT, ts REAL)"
    )
    return conn


def cache_get(key, max_age=300):
    try:
        conn = _db()
        row = conn.execute("SELECT val, ts FROM cache WHERE key=?", (key,)).fetchone()
        conn.close()
        if row and (time.time() - row[1]) <= max_age:
            return json.loads(row[0])
    except Exception:
        pass
    return None


def cache_get_stale(key):
    try:
        conn = _db()
        row = conn.execute("SELECT val, ts FROM cache WHERE key=?", (key,)).fetchone()
        conn.close()
        if row:
            return json.loads(row[0])
    except Exception:
        pass
    return None


def cache_set(key, val):
    try:
        conn = _db()
        conn.execute(
            "INSERT OR REPLACE INTO cache (key, val, ts) VALUES (?, ?, ?)",
            (key, json.dumps(val, ensure_ascii=False), time.time()),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass


def fetch_yahoo_chart(symbol, interval="1d", range_str="2y"):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(symbol, safe='')}"
    r = requests.get(
        url,
        params={"interval": interval, "range": range_str, "includePrePost": "false"},
        headers=HEADERS,
        timeout=7,
    )
    r.raise_for_status()
    data = r.json()
    result = data.get("chart", {}).get("result")
    if not result:
        return None
    res = result[0]
    meta = res.get("meta", {})
    timestamps = res.get("timestamp") or []
    quote = (res.get("indicators", {}).get("quote") or [{}])[0]
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []

    bars = []
    for i, ts in enumerate(timestamps):
        if i >= len(closes):
            break
        o = opens[i] if i < len(opens) else None
        h = highs[i] if i < len(highs) else None
        l = lows[i] if i < len(lows) else None
        c = closes[i]
        v = volumes[i] if i < len(volumes) else 0
        if c is None or o is None or h is None or l is None:
            continue
        dt = datetime.fromtimestamp(ts, tz=KST).strftime("%Y-%m-%d")
        bars.append({
            "t": dt,
            "o": round(float(o), 4),
            "h": round(float(h), 4),
            "l": round(float(l), 4),
            "c": round(float(c), 4),
            "v": int(v or 0),
        })
    return {"meta": meta, "bars": bars}


def calc_sma(values, period):
    out = [None] * len(values)
    if len(values) < period:
        return out
    s = 0.0
    for i, v in enumerate(values):
        s += v
        if i >= period:
            s -= values[i - period]
        if i >= period - 1:
            out[i] = s / period
    return out


def calc_bollinger(closes, period=20, mult=2.0):
    mid = [None] * len(closes)
    up = [None] * len(closes)
    low = [None] * len(closes)
    pb = [None] * len(closes)
    for i in range(period - 1, len(closes)):
        w = closes[i - period + 1:i + 1]
        m = sum(w) / period
        var = sum((x - m) ** 2 for x in w) / period
        sd = math.sqrt(var)
        u = m + mult * sd
        lo = m - mult * sd
        mid[i] = m
        up[i] = u
        low[i] = lo
        if u - lo > 0:
            pb[i] = (closes[i] - lo) / (u - lo) * 100.0
        else:
            pb[i] = 50.0
    return mid, up, low, pb


def calc_rsi(closes, period=14):
    out = [None] * len(closes)
    if len(closes) <= period:
        return out
    gains = []
    losses = []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    out[period] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    for i in range(period, len(gains)):
        avg_g = (avg_g * (period - 1) + gains[i]) / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
        out[i + 1] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


def calc_stoch_k(bars, period=14):
    out = [None] * len(bars)
    for i in range(period - 1, len(bars)):
        w = bars[i - period + 1:i + 1]
        lo = min(b["l"] for b in w)
        hi = max(b["h"] for b in w)
        out[i] = 50.0 if hi == lo else (bars[i]["c"] - lo) / (hi - lo) * 100.0
    return out


def calc_cci(bars, period=20):
    out = [None] * len(bars)
    tps = [(b["h"] + b["l"] + b["c"]) / 3.0 for b in bars]
    for i in range(period - 1, len(bars)):
        w = tps[i - period + 1:i + 1]
        m = sum(w) / period
        md = sum(abs(x - m) for x in w) / period
        out[i] = 0.0 if md == 0 else (tps[i] - m) / (0.015 * md)
    return out


def calc_atr(bars, period=14):
    out = [None] * len(bars)
    if len(bars) < period + 1:
        return out
    trs = [0.0]
    for i in range(1, len(bars)):
        b = bars[i]
        pc = bars[i - 1]["c"]
        trs.append(max(b["h"] - b["l"], abs(b["h"] - pc), abs(b["l"] - pc)))
    atr = sum(trs[1:period + 1]) / period
    out[period] = atr
    for i in range(period + 1, len(bars)):
        atr = (atr * (period - 1) + trs[i]) / period
        out[i] = atr
    return out


def clamp(v, lo=0.0, hi=100.0):
    return max(lo, min(hi, v))


def fg_label(score):
    if score <= 24:
        return "극단 공포"
    if score <= 44:
        return "공포"
    if score <= 55:
        return "중립"
    if score <= 75:
        return "탐욕"
    return "극단 탐욕"


def calc_fear_greed_from_bars(bars):
    if not bars or len(bars) < 60:
        return None
    closes = [b["c"] for b in bars]
    ma20 = calc_sma(closes, 20)
    ma100 = calc_sma(closes, 100)
    rsi = calc_rsi(closes, 14)

    def score_at(idx):
        if idx < 20 or closes[idx] <= 0:
            return 50, {
                "momentum": 50,
                "volatility": 50,
                "rsi": 50,
                "high52": 50,
                "shortTrend": 50,
                "longTrend": 50,
            }
        # 1. 지수 모멘텀 (20봉 수익률)
        mom20 = (closes[idx] / closes[max(0, idx - 20)] - 1.0) * 100.0
        s_mom = clamp(50 + mom20 * 4.5)
        # 2. 하락 변동성 (최근 20봉 변동성 낮을수록 탐욕)
        rets = []
        for j in range(max(1, idx - 19), idx + 1):
            if closes[j - 1] > 0:
                rets.append((closes[j] / closes[j - 1] - 1.0))
        if rets:
            mean_r = sum(rets) / len(rets)
            vol = math.sqrt(sum((r - mean_r) ** 2 for r in rets) / len(rets)) * math.sqrt(252) * 100.0
        else:
            vol = 20.0
        s_vol = clamp(100 - (vol - 10.0) * 2.4)
        # 3. RSI
        s_rsi = clamp(rsi[idx] if rsi[idx] is not None else 50.0)
        # 4. 52주 고점 대비 위치
        w252 = closes[max(0, idx - 251):idx + 1]
        hi = max(w252)
        lo = min(w252)
        s_pos = clamp(((closes[idx] - lo) / (hi - lo) * 100.0) if hi > lo else 50.0)
        # 5. 단기 추세 (MA20 대비)
        m20 = ma20[idx] if ma20[idx] is not None else closes[idx]
        s_st = clamp(50 + ((closes[idx] / m20 - 1.0) * 100.0) * 6.5)
        # 6. 장기 추세 (MA100 대비)
        m100 = ma100[idx] if ma100[idx] is not None else (sum(closes[max(0, idx - 99):idx + 1]) / len(closes[max(0, idx - 99):idx + 1]))
        s_lt = clamp(50 + ((closes[idx] / m100 - 1.0) * 100.0) * 4.0)
        total = (s_mom + s_vol + s_rsi + s_pos + s_st + s_lt) / 6.0
        return round(total), {
            "momentum": round(s_mom),
            "volatility": round(s_vol),
            "rsi": round(s_rsi),
            "high52": round(s_pos),
            "shortTrend": round(s_st),
            "longTrend": round(s_lt),
        }

    n = len(bars) - 1
    score, axes = score_at(n)
    prev1 = score_at(max(0, n - 1))[0]
    prev5 = score_at(max(0, n - 5))[0]
    prev21 = score_at(max(0, n - 21))[0]
    prev252 = score_at(max(0, n - 252))[0]

    series = []
    start_i = max(20, n - 29)
    for i in range(start_i, n + 1):
        sc, _ = score_at(i)
        series.append({"t": bars[i]["t"], "v": sc})
    vals = [x["v"] for x in series]
    return {
        "score": score,
        "label": fg_label(score),
        "date": bars[n]["t"],
        "compare": {
            "prev": prev1,
            "week": prev5,
            "month": prev21,
            "year": prev252,
        },
        "axes": axes,
        "series": series,
        "min": min(vals) if vals else score,
        "avg": round(sum(vals) / len(vals), 1) if vals else score,
        "max": max(vals) if vals else score,
    }


def analyze_macro():
    cached = cache_get("macro_v1", max_age=600)
    if cached and request.args.get("force") != "1":
        return cached

    tickers = {
        "kospi": ("^KS11", "1y"),
        "kosdaq": ("^KQ11", "1y"),
        "nasdaq": ("^IXIC", "1y"),
        "sp500": ("^GSPC", "1y"),
        "dow": ("^DJI", "1y"),
        "qqq": ("QQQ", "1y"),
        "vix": ("^VIX", "3mo"),
        "dxy": ("DX-Y.NYB", "3mo"),
        "us10y": ("^TNX", "3mo"),
        "btc": ("BTC-USD", "1y"),
        "usdkrw": ("KRW=X", "1mo"),
    }

    raw = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futs = {k: ex.submit(fetch_yahoo_chart, sym, "1d", rng) for k, (sym, rng) in tickers.items()}
        for k, f in futs.items():
            try:
                raw[k] = f.result()
            except Exception:
                raw[k] = None

    def summarize(res, decimals=2):
        if not res or not res["bars"]:
            return None
        bars = res["bars"]
        meta = res["meta"]
        last = bars[-1]["c"]
        prev = bars[-2]["c"] if len(bars) >= 2 else meta.get("previousClose") or last
        chg = last - prev
        pct = (chg / prev * 100.0) if prev else 0.0
        return {
            "price": round(last, decimals),
            "change": round(chg, decimals),
            "pct": round(pct, 2),
            "date": bars[-1]["t"],
        }

    usdkrw_info = summarize(raw.get("usdkrw"), 1)
    fx = usdkrw_info["price"] if usdkrw_info else 1338.0

    vix_info = summarize(raw.get("vix"), 2)
    dxy_info = summarize(raw.get("dxy"), 2)
    us10y_info = summarize(raw.get("us10y"), 3)
    btc_info = summarize(raw.get("btc"), 0)
    if btc_info:
        btc_info["krw"] = round(btc_info["price"] * fx)
        btc_info["fx"] = fx

    # 탈출 단계 4조건
    qqq_bars = (raw.get("qqq") or {}).get("bars") or []
    qqq_closes = [b["c"] for b in qqq_bars]
    qqq_ma20 = calc_sma(qqq_closes, 20)[-1] if len(qqq_closes) >= 20 else None
    qqq_ma100 = calc_sma(qqq_closes, 100)[-1] if len(qqq_closes) >= 100 else None
    qqq_ma200 = calc_sma(qqq_closes, 200)[-1] if len(qqq_closes) >= 200 else None
    qqq_last = qqq_closes[-1] if qqq_closes else None

    escape_reasons = []
    if vix_info and vix_info["price"] >= 22:
        escape_reasons.append(f"VIX {vix_info['price']}≥22")
    if dxy_info and dxy_info["price"] >= 106:
        escape_reasons.append(f"DXY {dxy_info['price']}≥106")
    if us10y_info and us10y_info["price"] >= 5.0:
        escape_reasons.append(f"미10년물 {us10y_info['price']}%≥5%")
    if qqq_last and qqq_ma200 and qqq_last < qqq_ma200:
        escape_reasons.append("QQQ 200일선 하회")
    elif qqq_last and qqq_ma100 and qqq_last < qqq_ma100:
        escape_reasons.append("QQQ 100일선 하회")

    escape_stage = min(4, len(escape_reasons))

    # 회복 단계 3조건
    recovery_hits = 0
    if len(qqq_closes) >= 23:
        m20_list = calc_sma(qqq_closes, 20)
        if all(qqq_closes[-i] >= (m20_list[-i] or 0) for i in (1, 2, 3)):
            recovery_hits += 1
    vix_bars = (raw.get("vix") or {}).get("bars") or []
    if len(vix_bars) >= 5 and all(b["c"] < 18 for b in vix_bars[-5:]):
        recovery_hits += 1
    if len(qqq_bars) >= 21:
        avg_vol = sum(b["v"] for b in qqq_bars[-21:-1]) / 20.0
        if qqq_bars[-1]["c"] > qqq_bars[-2]["c"] and avg_vol > 0 and qqq_bars[-1]["v"] >= avg_vol * 1.2:
            recovery_hits += 1

    # 방어 문구
    if escape_stage >= 4:
        defense_badge = "전면 방어 · 현금화 검토"
        defense_guide = "신규·추가 매수 전면 금지 · 현금화 검토"
    elif escape_stage == 3:
        defense_badge = "강력 방어 · 현금 확대"
        defense_guide = "현금 60~70% · 신규 매수 금지 · 반등은 익절 기회"
    elif escape_stage == 2:
        defense_badge = "방어 경계 · 현금 비중 확대"
        defense_guide = "현금 50% 이상 · 신규 비중 30% 이하"
    else:
        defense_badge = "관찰 우위 · 정상 대응" if recovery_hits >= 2 else "현금 방어 대기 · 분할 관찰"
        defense_guide = "현금 30~50% 유지 · 지지 확인된 종목만 분할"

    env_score = clamp(round(78 - escape_stage * 14 + recovery_hits * 7 - (max(0, (vix_info["price"] - 16) * 1.5) if vix_info else 0)))

    fg_map = {
        "kospi": calc_fear_greed_from_bars((raw.get("kospi") or {}).get("bars")),
        "kosdaq": calc_fear_greed_from_bars((raw.get("kosdaq") or {}).get("bars")),
        "crypto": calc_fear_greed_from_bars((raw.get("btc") or {}).get("bars")),
        "nasdaq": calc_fear_greed_from_bars((raw.get("nasdaq") or {}).get("bars")),
        "dow": calc_fear_greed_from_bars((raw.get("dow") or {}).get("bars")),
    }
    sp500_fg = calc_fear_greed_from_bars((raw.get("sp500") or {}).get("bars"))

    out = {
        "updatedAt": datetime.now(tz=KST).strftime("%Y-%m-%d %H:%M KST"),
        "indices": [
            {"id": "kospi", "name": "코스피", "market": "KR", **(summarize(raw.get("kospi"), 2) or {})},
            {"id": "kosdaq", "name": "코스닥", "market": "KR", **(summarize(raw.get("kosdaq"), 2) or {})},
            {"id": "nasdaq", "name": "나스닥 종합", "market": "US", **(summarize(raw.get("nasdaq"), 2) or {})},
            {"id": "sp500", "name": "S&P 500", "market": "US", **(summarize(raw.get("sp500"), 2) or {})},
        ],
        "vix": vix_info,
        "dxy": dxy_info,
        "us10y": us10y_info,
        "btc": btc_info,
        "qqq": {
            "price": round(qqq_last, 2) if qqq_last else None,
            "ma100": round(qqq_ma100, 2) if qqq_ma100 else None,
            "ma200": round(qqq_ma200, 2) if qqq_ma200 else None,
            "below100": bool(qqq_last and qqq_ma100 and qqq_last < qqq_ma100),
            "below200": bool(qqq_last and qqq_ma200 and qqq_last < qqq_ma200),
        },
        "escapeStage": escape_stage,
        "escapeReasons": escape_reasons,
        "recoveryStage": recovery_hits,
        "defenseBadge": defense_badge,
        "defenseGuide": defense_guide,
        "envScore": env_score,
        "fearGreed": fg_map,
        "sp500Ref": {"score": sp500_fg["score"], "label": sp500_fg["label"], "date": sp500_fg["date"]} if sp500_fg else None,
    }
    cache_set("macro_v1", out)
    return out


def analyze_stock(symbol, interval="1d"):
    if interval not in ("1d", "1wk", "1mo"):
        interval = "1d"
    range_str = "2y" if interval == "1d" else ("5y" if interval == "1wk" else "10y")
    ckey = f"stock_{symbol}_{interval}_v1"
    cached = cache_get(ckey, max_age=300)
    if cached and request.args.get("force") != "1":
        return cached

    res = fetch_yahoo_chart(symbol, interval=interval, range_str=range_str)
    if not res or len(res["bars"]) < 30:
        stale = cache_get_stale(ckey)
        if stale:
            return stale
        return {"error": "시세 데이터를 가져오지 못했습니다.", "symbol": symbol}

    meta = res["meta"]
    bars = res["bars"]
    closes = [b["c"] for b in bars]
    n = len(bars) - 1
    last_bar = bars[n]
    prev_bar = bars[n - 1] if n >= 1 else last_bar

    price = last_bar["c"]
    prev_close = prev_bar["c"]
    change = price - prev_close
    change_pct = (change / prev_close * 100.0) if prev_close else 0.0

    currency = meta.get("currency") or ("KRW" if symbol.endswith(".KS") or symbol.endswith(".KQ") else "USD")
    is_kr = currency == "KRW"
    exchange = meta.get("exchangeName") or ("KRX" if is_kr else "US")
    name = SYMBOL_NAME_MAP.get(symbol) or meta.get("longName") or meta.get("shortName") or symbol
    ticker = symbol.replace(".KS", "").replace(".KQ", "")

    ma5 = calc_sma(closes, 5)
    ma20 = calc_sma(closes, 20)
    ma60 = calc_sma(closes, 60)
    ma100 = calc_sma(closes, 100)
    bb_mid, bb_up, bb_low, bb_pb = calc_bollinger(closes, 20, 2.0)
    rsi14 = calc_rsi(closes, 14)
    stoch_k = calc_stoch_k(bars, 14)
    cci20 = calc_cci(bars, 20)
    atr14 = calc_atr(bars, 14)

    def rval(v):
        if v is None:
            return None
        return round(v, 0 if is_kr else 2)

    cur_ma5 = ma5[n]
    cur_ma20 = ma20[n]
    cur_ma60 = ma60[n]
    cur_ma100 = ma100[n] if ma100[n] is not None else (sum(closes[max(0, n - 99):n + 1]) / len(closes[max(0, n - 99):n + 1]))
    cur_bb_up = bb_up[n] or price * 1.08
    cur_bb_low = bb_low[n] or price * 0.92
    cur_pb = round(bb_pb[n], 1) if bb_pb[n] is not None else 50.0
    cur_rsi = round(rsi14[n], 1) if rsi14[n] is not None else 50.0
    cur_k = round(stoch_k[n], 1) if stoch_k[n] is not None else 50.0
    cur_cci = round(cci20[n], 1) if cci20[n] is not None else 0.0
    cur_atr = atr14[n] if atr14[n] is not None else price * 0.03
    atr_pct = (cur_atr / price * 100.0) if price > 0 else 3.0

    below100 = price < cur_ma100
    diff100_pct = ((price / cur_ma100 - 1.0) * 100.0) if cur_ma100 else 0.0

    # 매수/매도 기준
    buy_conds = [
        {"label": "볼린저 %B ≤ 2", "current": cur_pb, "pass": cur_pb <= 2},
        {"label": "스토캐스틱 ≤ 15", "current": cur_k, "pass": cur_k <= 15},
        {"label": "CCI ≤ -130", "current": cur_cci, "pass": cur_cci <= -130},
        {"label": "RSI ≤ 28", "current": cur_rsi, "pass": cur_rsi <= 28},
    ]
    sell_conds = [
        {"label": "볼린저 %B ≥ 96", "current": cur_pb, "pass": cur_pb >= 96},
        {"label": "스토캐스틱 ≥ 88", "current": cur_k, "pass": cur_k >= 88},
        {"label": "CCI ≥ +140", "current": cur_cci, "pass": cur_cci >= 140},
        {"label": "RSI ≥ 75", "current": cur_rsi, "pass": cur_rsi >= 75},
    ]
    buy_hits = sum(1 for c in buy_conds if c["pass"])
    sell_hits = sum(1 for c in sell_conds if c["pass"])

    # 과거 타점 신호 리스트 (최근 6건)
    signals = []
    cooldown_buy = 0
    cooldown_sell = 0
    for i in range(25, len(bars)):
        if cooldown_buy > 0:
            cooldown_buy -= 1
        if cooldown_sell > 0:
            cooldown_sell -= 1
        pb_i = bb_pb[i]
        k_i = stoch_k[i]
        cci_i = cci20[i]
        r_i = rsi14[i]
        if None in (pb_i, k_i, cci_i, r_i):
            continue
        bh = int(pb_i <= 12) + int(k_i <= 22) + int(cci_i <= -100) + int(r_i <= 36)
        sh = int(pb_i >= 96) + int(k_i >= 88) + int(cci_i >= 140) + int(r_i >= 75)
        if bh == 4 and cooldown_buy == 0:
            signals.append({"type": "buy", "label": "매수(패닉)", "date": bars[i]["t"], "price": rval(bars[i]["c"]), "idx": i})
            cooldown_buy = 10
        elif sh >= 3 and cooldown_sell == 0:
            signals.append({"type": "sell", "label": "매도(과열)", "date": bars[i]["t"], "price": rval(bars[i]["c"]), "idx": i})
            cooldown_sell = 10

    # 가격 안전장치 4
    w20_high = max(b["h"] for b in bars[max(0, n - 19):n + 1])
    w60_high = max(b["h"] for b in bars[max(0, n - 59):n + 1])
    buy1 = min(cur_bb_low, price * 0.96)
    buy2 = buy1 * 0.90
    stop_loss = buy2 - cur_atr * 0.5
    tp1 = max(w20_high, buy1 * 1.12)
    breakout = max(w60_high, cur_bb_up)
    if buy1 - stop_loss > 0:
        rr_entry = round((tp1 - buy1) / (buy1 - stop_loss), 1)
    else:
        rr_entry = 1.0
    if price - stop_loss > 0:
        rr_now = round((tp1 - price) / (price - stop_loss), 1)
    else:
        rr_now = 0.0

    # ATR 기반 권장 비중 (허용 손실 1% / (2 * ATR%), 상한 15%)
    rec_weight = min(15, max(3, round(1.0 / max(0.02, 2.0 * (atr_pct / 100.0)) * 100 / 100)))
    raw_weight = 1.0 / max(0.01, (2.0 * atr_pct)) * 100.0
    rec_weight = min(15, max(3, round(raw_weight)))

    # 4관점 스코어카드
    macro = cache_get("macro_v1", max_age=1800) or {}
    esc = macro.get("escapeStage", 2)
    rec = macro.get("recoveryStage", 1)

    trend_score = 50
    if cur_ma20 and price > cur_ma20:
        trend_score += 14
    else:
        trend_score -= 10
    if cur_ma60 and price > cur_ma60:
        trend_score += 12
    else:
        trend_score -= 8
    if not below100:
        trend_score += 14
    else:
        trend_score -= 14
    trend_score = round(clamp(trend_score))

    reversion_score = round(clamp(50 + (50 - cur_rsi) * 0.9 + (50 - cur_pb) * 0.35 + buy_hits * 8 - sell_hits * 10))
    vol20 = sum(b["v"] for b in bars[max(0, n - 20):n]) / max(1, min(20, n))
    vol_ratio = (last_bar["v"] / vol20) if vol20 > 0 else 1.0
    supply_score = round(clamp(48 + (10 if change_pct > 0 and vol_ratio >= 1.1 else (-8 if change_pct < 0 and vol_ratio >= 1.2 else 0)) + (8 if cur_ma20 and price > cur_ma20 else -6)))
    macro_score = round(clamp(75 - esc * 14 + rec * 6))

    def stance(sc):
        if sc >= 65:
            return "매수"
        if sc >= 40:
            return "대기"
        return "회피"

    total_score = round(trend_score * 0.25 + reversion_score * 0.25 + supply_score * 0.20 + macro_score * 0.30)
    if total_score >= 80:
        summary_label = "매수 우위"
        hero_status = "분할 매수"
    elif total_score >= 60:
        summary_label = "분할 관찰"
        hero_status = "분할 관찰"
    elif total_score >= 40:
        summary_label = "매수·매도 팽팽"
        hero_status = "관망 · 현금 사수"
    else:
        summary_label = "관망 · 현금 사수"
        hero_status = "관망 · 현금 사수" if esc >= 2 else "회피"

    perspectives = [
        {"name": "추세 추종", "score": trend_score, "status": stance(trend_score)},
        {"name": "평균 회귀·역발상", "score": reversion_score, "status": stance(reversion_score)},
        {"name": "수급·가격행동", "score": supply_score, "status": stance(supply_score)},
        {"name": "매크로·리스크", "score": macro_score, "status": stance(macro_score)},
    ]
    wait_cnt = sum(1 for p in perspectives if p["status"] == "대기")
    buy_cnt = sum(1 for p in perspectives if p["status"] == "매수")
    avoid_cnt = sum(1 for p in perspectives if p["status"] == "회피")
    maj_cnt = max(wait_cnt, buy_cnt, avoid_cnt)
    maj_label = "대기 (관망)" if wait_cnt == maj_cnt else ("매수 우위" if buy_cnt == maj_cnt else "회피 (방어)")
    consensus_pct = round(maj_cnt / 4 * 100)

    # 최근 60봉 평균 단가 & 구조 진단
    avg60 = sum(b["c"] for b in bars[max(0, n - 59):n + 1]) / len(bars[max(0, n - 59):n + 1])
    fake_breakout = any(
        b["h"] >= w20_high * 0.995 and (b["h"] - max(b["o"], b["c"])) > (b["h"] - b["l"]) * 0.55
        for b in bars[max(0, n - 5):n + 1]
    )

    # 차트용 최근 250봉 슬림화
    slice_start = max(0, len(bars) - 250)
    chart_bars = []
    for i in range(slice_start, len(bars)):
        b = bars[i]
        chart_bars.append({
            "t": b["t"],
            "o": rval(b["o"]),
            "h": rval(b["h"]),
            "l": rval(b["l"]),
            "c": rval(b["c"]),
            "v": b["v"],
            "m5": rval(ma5[i]),
            "m20": rval(ma20[i]),
            "m60": rval(ma60[i]),
            "m100": rval(ma100[i]),
            "bu": rval(bb_up[i]),
            "bl": rval(bb_low[i]),
            "rsi": round(rsi14[i], 1) if rsi14[i] is not None else None,
        })

    recent_sigs = [s for s in reversed(signals) if s["idx"] >= slice_start][:6]
    for s in recent_sigs:
        s["barIdx"] = s["idx"] - slice_start

    out = {
        "symbol": symbol,
        "ticker": ticker,
        "name": name,
        "exchange": exchange,
        "currency": currency,
        "market": "KR" if is_kr else "US",
        "interval": interval,
        "date": last_bar["t"],
        "price": rval(price),
        "prevClose": rval(prev_close),
        "change": rval(change),
        "changePct": round(change_pct, 2),
        "open": rval(last_bar["o"]),
        "high": rval(last_bar["h"]),
        "low": rval(last_bar["l"]),
        "volume": last_bar["v"],
        "totalScore": total_score,
        "summaryLabel": summary_label,
        "heroStatus": hero_status,
        "ma100": rval(cur_ma100),
        "diff100Pct": round(diff100_pct, 1),
        "below100": below100,
        "atrPct": round(atr_pct, 1),
        "recWeight": rec_weight,
        "levels": {
            "breakout": rval(breakout),
            "breakoutPct": round((breakout / price - 1) * 100, 1),
            "tp1": rval(tp1),
            "tp1PctFromBuy": round((tp1 / buy1 - 1) * 100, 1) if buy1 else 0,
            "buy1": rval(buy1),
            "buy1Pct": round((buy1 / price - 1) * 100, 1),
            "buy2": rval(buy2),
            "stop": rval(stop_loss),
            "stopPct": round((stop_loss / price - 1) * 100, 1),
            "rrEntry": rr_entry,
            "rrNow": rr_now,
        },
        "buyConds": buy_conds,
        "buyHits": buy_hits,
        "sellConds": sell_conds,
        "sellHits": sell_hits,
        "scorecard": {
            "consensusPct": consensus_pct,
            "majorityLabel": maj_label,
            "waitCount": wait_cnt,
            "buyCount": buy_cnt,
            "avoidCount": avoid_cnt,
            "perspectives": perspectives,
            "avg60": rval(avg60),
            "aboveAvg60": price >= avg60,
            "fakeBreakout": fake_breakout,
        },
        "signals": recent_sigs,
        "bars": chart_bars,
    }
    cache_set(ckey, out)
    return out


@app.get("/api/load")
def api_load():
    macro = cache_get("macro_v1", max_age=3600)
    stock = cache_get("stock_GOOGL_1d_v1", max_age=3600)
    if not macro:
        macro = analyze_macro()
    if not stock:
        stock = analyze_stock("GOOGL", "1d")
    return jsonify(
        watchlist=DEFAULT_WATCHLIST,
        initialSymbol="GOOGL",
        macro=macro,
        stock=stock,
    )


@app.get("/api/macro")
def api_macro():
    return jsonify(analyze_macro())


@app.get("/api/stock")
def api_stock():
    symbol = (request.args.get("symbol") or "GOOGL").strip().upper()
    interval = (request.args.get("interval") or "1d").strip()
    return jsonify(analyze_stock(symbol, interval))


@app.get("/api/search")
def api_search():
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify(results=[])
    ql = q.lower()
    results = []
    seen = set()
    for k, (sym, name, mkt) in KR_NAME_MAP.items():
        if ql in k or ql in sym.lower() or ql in name.lower():
            if sym not in seen:
                seen.add(sym)
                results.append({"symbol": sym, "name": name, "ticker": sym.replace(".KS", "").replace(".KQ", ""), "market": mkt})
    if len(results) < 6:
        try:
            r = requests.get(
                "https://query1.finance.yahoo.com/v1/finance/search",
                params={"q": q, "quotesCount": 6, "newsCount": 0},
                headers=HEADERS,
                timeout=4,
            )
            if r.ok:
                for it in r.json().get("quotes", []):
                    sym = it.get("symbol")
                    if not sym or sym in seen:
                        continue
                    qtype = it.get("quoteType", "")
                    if qtype not in ("EQUITY", "ETF", "CRYPTOCURRENCY", "INDEX"):
                        continue
                    seen.add(sym)
                    mkt = "KR" if sym.endswith(".KS") or sym.endswith(".KQ") else ("CRYPTO" if qtype == "CRYPTOCURRENCY" else "US")
                    results.append({
                        "symbol": sym,
                        "name": it.get("shortname") or it.get("longname") or sym,
                        "ticker": sym.replace(".KS", "").replace(".KQ", ""),
                        "market": mkt,
                    })
        except Exception:
            pass
    return jsonify(results=results[:8])


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
