#!/usr/bin/env python3
"""주식 매매 타이밍 — 정적 GitHub Pages용 데이터 생성기.

같은 폴더의 app.py (미니앱 원본 mini-apps/stock-timing/app.py 복사본)의
DEFAULT_WATCHLIST / analyze_macro() / analyze_stock(symbol, "1d")를 그대로 재사용해
data.json 하나로 정적 페이지가 동작하도록 만든다.

- 의존성: requests 만 사용 (Flask 가 없으면 최소 스텁을 주입해 app.py 를 불러온다)
- 실행: python fetch_data.py   (OUT_PATH 로 출력 경로 변경 가능)
"""
import importlib.util
import json
import os
import sys
import tempfile
import types
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
KST = timezone(timedelta(hours=9))
OUT_PATH = Path(os.environ.get("OUT_PATH") or (HERE / "data.json"))
MAX_WORKERS = int(os.environ.get("MAX_WORKERS", "4"))


def find_app_py():
    candidates = [
        HERE / "app.py",
        HERE.parent / "mini-apps" / "stock-timing" / "app.py",
        HERE.parent.parent / "mini-apps" / "stock-timing" / "app.py",
        Path.cwd() / "mini-apps" / "stock-timing" / "app.py",
    ]
    for c in candidates:
        if c.is_file():
            return c
    raise FileNotFoundError(
        "app.py 를 찾지 못했습니다. fetch_data.py 와 같은 폴더에 app.py 를 두세요."
    )


def ensure_flask_stub():
    """Flask 가 설치되어 않아도 app.py 를 import 할 수 있게 최소 스텁을 넣는다."""
    try:
        import flask  # noqa: F401
        return
    except Exception:
        pass

    mod = types.ModuleType("flask")

    class _Flask:
        def __init__(self, *a, **k):
            pass

        def get(self, *a, **k):
            return lambda f: f

        def route(self, *a, **k):
            return lambda f: f

        def run(self, *a, **k):
            pass

    class _Request:
        args = {}

    mod.Flask = _Flask
    mod.jsonify = lambda *a, **k: {"ok": True}
    mod.request = _Request()
    sys.modules["flask"] = mod


def load_app():
    ensure_flask_stub()
    if "DATA_DIR" not in os.environ:
        os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="stock-timing-cache-")
    path = find_app_py()
    spec = importlib.util.spec_from_file_location("stock_timing_app", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["stock_timing_app"] = mod
    spec.loader.exec_module(mod)
    return mod


def main():
    app = load_app()
    prev = {}
    if OUT_PATH.is_file():
        try:
            prev = json.loads(OUT_PATH.read_text(encoding="utf-8"))
        except Exception:
            prev = {}

    watchlist = app.DEFAULT_WATCHLIST
    errors = {}

    # 1) 매크로 (지수 4종 + VIX/DXY/미10년물/BTC + 탈출/회복 + 5개 시장 공포탐욕)
    try:
        macro = app.analyze_macro()
    except Exception as e:  # 네트워크 전체 장애 등
        errors["macro"] = str(e)
        macro = prev.get("macro") or {}

    # 2) 13종 기본 종목 일봉
    def work(item):
        sym = item["symbol"]
        try:
            res = app.analyze_stock(sym, "1d")
        except Exception as e:
            return sym, {"error": str(e), "symbol": sym}
        return sym, res

    stocks = {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        for sym, res in ex.map(work, watchlist):
            if not isinstance(res, dict) or res.get("error") or not res.get("bars"):
                # 한 번 더 시도
                try:
                    res2 = app.analyze_stock(sym, "1d")
                    if isinstance(res2, dict) and not res2.get("error") and res2.get("bars"):
                        res = res2
                except Exception:
                    pass
            if isinstance(res, dict) and not res.get("error") and res.get("bars"):
                stocks[sym] = res
            else:
                msg = (res or {}).get("error") if isinstance(res, dict) else "알 수 없는 오류"
                old = (prev.get("stocks") or {}).get(sym)
                if old:
                    stocks[sym] = old
                    errors[sym] = f"{msg} (이전 데이터 유지)"
                else:
                    errors[sym] = str(msg)

    if not stocks:
        print("모든 종목 데이터를 가져오지 못했습니다.", file=sys.stderr)
        print(json.dumps(errors, ensure_ascii=False), file=sys.stderr)
        return 1

    now = datetime.now(tz=KST)
    out = {
        "generatedAt": now.strftime("%Y-%m-%d %H:%M KST"),
        "generatedAtIso": now.isoformat(timespec="seconds"),
        "generatedAtUnix": int(now.timestamp()),
        "initialSymbol": "GOOGL",
        "watchlist": watchlist,
        "macro": macro,
        "stocks": stocks,
        "errors": errors,
    }

    OUT_PATH.write_text(
        json.dumps(out, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )

    size_kb = OUT_PATH.stat().st_size / 1024.0
    print(f"wrote {OUT_PATH} ({size_kb:.0f} KB) · generatedAt {out['generatedAt']}")
    print(f"stocks: {len(stocks)}/{len(watchlist)} · errors: {errors or 'none'}")
    dates = sorted({s.get("date") for s in stocks.values() if s.get("date")})
    if dates:
        print(f"stock bar dates: {dates[0]} ~ {dates[-1]}")
    if macro:
        print(
            f"macro: escapeStage={macro.get('escapeStage')} recoveryStage={macro.get('recoveryStage')} "
            f"updatedAt={macro.get('updatedAt')}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
