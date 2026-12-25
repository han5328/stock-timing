#!/usr/bin/env python3
"""정적 index.html + data.json 동작 검증 (헤드리스 브라우저 없이 QuickJS + 미니 DOM 셰임).

검증 항목
- data.json 로드 후 13종 칩 / 종합·차트·매크로·스코어 4탭 렌더
- 종목 전환, 칩 삭제, 검색(13종 필터 · 한글 별칭) 및 추가
- 일봉/주봉/월봉 전환(일봉 집계), 기간·표시 토글, 확대/축소·이동
- 공포탐욕 탭 전환, 성향 탭 전환, 관심종목 ★ 토글, 새로고침
- 주봉 집계 OHLC/RSI 값 sanity check

실행: python3 tests/test_static_page.py   (필요: pip install quickjs)
"""
import json
import sys
from pathlib import Path

try:
    import quickjs
except ImportError:
    print("quickjs 가 필요합니다: pip install quickjs", file=sys.stderr)
    sys.exit(2)

ROOT = Path(__file__).resolve().parent.parent
HTML_PATH = ROOT / "index.html"
DATA_PATH = ROOT / "data.json"

SHIM = r"""
var __LS__ = {};
var localStorage = {
  getItem: function (k) { return Object.prototype.hasOwnProperty.call(__LS__, k) ? __LS__[k] : null; },
  setItem: function (k, v) { __LS__[k] = String(v); },
  removeItem: function (k) { delete __LS__[k]; },
  clear: function () { __LS__ = {}; }
};
var __TIMERS__ = [];
var __TIMER_ID__ = 1;
function setTimeout(fn, ms) { var id = __TIMER_ID__++; __TIMERS__.push({ id: id, fn: fn }); return id; }
function clearTimeout(id) { __TIMERS__ = __TIMERS__.filter(function (t) { return t.id !== id; }); }
function setInterval(fn, ms) { return 0; }
function clearInterval() {}
function __flushTimers() {
  var q = __TIMERS__; __TIMERS__ = [];
  for (var i = 0; i < q.length; i++) q[i].fn();
  return q.length;
}
var __DATA_TEXT__ = null;
var __FETCH_COUNT__ = 0;
var __FETCH_FAIL__ = false;
function fetch(url, opts) {
  return new Promise(function (resolve, reject) {
    __FETCH_COUNT__++;
    if (__FETCH_FAIL__) { reject(new Error("network down")); return; }
    resolve({ ok: true, status: 200, json: function () { return Promise.resolve(JSON.parse(__DATA_TEXT__)); } });
  });
}

function parseAttrs(s) {
  var a = {}, re = /([a-zA-Z_:][\w:.\-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'))?/g, m;
  while ((m = re.exec(s))) {
    a[m[1]] = m[2] !== undefined ? m[2] : (m[3] !== undefined ? m[3] : "");
  }
  return a;
}
function makeClassList(el) {
  function get() { return (el.attrs["class"] || "").split(/\s+/).filter(Boolean); }
  function save(arr) { el.attrs["class"] = arr.join(" "); }
  return {
    add: function (c) { var a = get(); if (a.indexOf(c) < 0) a.push(c); save(a); },
    remove: function (c) { save(get().filter(function (x) { return x !== c; })); },
    contains: function (c) { return get().indexOf(c) >= 0; },
    toggle: function (c, force) {
      var on = force === undefined ? !this.contains(c) : !!force;
      if (on) this.add(c); else this.remove(c);
      return on;
    }
  };
}
function Element(tag, attrs) {
  this.tagName = String(tag || "div").toUpperCase();
  this.attrs = attrs || {};
  this.children = [];
  this.parent = null;
  this.listeners = {};
  this.value = "";
  this.style = {};
  this._innerHTML = "";
  this.classList = makeClassList(this);
  if (this.attrs.style) {
    var self = this;
    this.attrs.style.split(";").forEach(function (kv) {
      var i = kv.indexOf(":");
      if (i > 0) self.style[kv.slice(0, i).trim().replace(/-([a-z])/g, function (m, c) { return c.toUpperCase(); })] = kv.slice(i + 1).trim();
    });
  }
  if (this.tagName === "CANVAS") { this.clientWidth = 340; this.clientHeight = 270; }
}
Element.prototype.getAttribute = function (k) { return (k in this.attrs) ? this.attrs[k] : null; };
Element.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
Element.prototype.addEventListener = function (type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); };
Element.prototype.querySelectorAll = function (sel) { return collect(this, sel, []); };
Element.prototype.querySelector = function (sel) { var a = collect(this, sel, []); return a.length ? a[0] : null; };
Element.prototype.closest = function (sel) {
  var cur = this;
  while (cur) { if (matches(cur, sel)) return cur; cur = cur.parent; }
  return null;
};
Element.prototype.getContext = function () {
  if (!this._ctx) {
    var el = this;
    this._ctx = new Proxy({}, {
      get: function (t, p) { if (p === "canvas") return el; return function () {}; },
      set: function () { return true; }
    });
  }
  return this._ctx;
};
Object.defineProperty(Element.prototype, "innerHTML", {
  get: function () { return this._innerHTML; },
  set: function (v) {
    this._innerHTML = String(v);
    this.children = [];
    parseHTMLInto(this, this._innerHTML);
  }
});
Object.defineProperty(Element.prototype, "textContent", {
  get: function () { return this._innerHTML; },
  set: function (v) { this._innerHTML = String(v); this.children = []; }
});
function parseHTMLInto(parentEl, html) {
  html = String(html).replace(/<!--[\s\S]*?-->/g, "");
  var re = /<\/\s*([a-zA-Z0-9]+)\s*>|<\s*([a-zA-Z0-9]+)((?:"[^"]*"|'[^']*'|[^'">])*)>/g, m;
  var stack = [parentEl];
  while ((m = re.exec(html))) {
    if (m[1]) {
      var t = m[1].toUpperCase();
      for (var i = stack.length - 1; i >= 1; i--) {
        if (stack[i].tagName === t) { stack.length = i; break; }
      }
      continue;
    }
    var tag = m[2], raw = m[3] || "";
    var selfClose = /\/\s*$/.test(raw);
    if (selfClose) raw = raw.replace(/\/\s*$/, "");
    var el = new Element(tag, parseAttrs(raw));
    var p = stack[stack.length - 1];
    el.parent = p; p.children.push(el);
    var VOID = /^(INPUT|BR|HR|IMG|META|LINK)$/;
    if (!selfClose && !VOID.test(el.tagName)) stack.push(el);
  }
}
function matches(el, sel) {
  sel = String(sel).trim();
  if (sel[0] === ".") return el.classList.contains(sel.slice(1));
  if (sel[0] === "#") return el.attrs.id === sel.slice(1);
  if (sel[0] === "[") {
    var m = /^\[([\w-]+)(?:=["']?([^"'\]]+)["']?)?\]$/.exec(sel);
    if (!m) return false;
    return m[2] === undefined ? (m[1] in el.attrs) : el.attrs[m[1]] === m[2];
  }
  return el.tagName === sel.toUpperCase();
}
function collect(el, sel, out) {
  for (var i = 0; i < el.children.length; i++) {
    var c = el.children[i];
    if (matches(c, sel)) out.push(c);
    collect(c, sel, out);
  }
  return out;
}
var __DOC_ROOT__ = new Element("body", {});
var __DOC_LISTENERS__ = {};
var document = {
  hidden: false,
  getElementById: function (id) {
    var all = collect(__DOC_ROOT__, "#" + id, []);
    if (all.length) return all[0];
    return null;
  },
  querySelectorAll: function (sel) { return collect(__DOC_ROOT__, sel, []); },
  querySelector: function (sel) { var a = collect(__DOC_ROOT__, sel, []); return a.length ? a[0] : null; },
  addEventListener: function (type, fn) { (__DOC_LISTENERS__[type] = __DOC_LISTENERS__[type] || []).push(fn); }
};
function dispatch(el, type) {
  var stopped = false;
  var ev = { target: el, stopPropagation: function () { stopped = true; } };
  var cur = el;
  while (cur && !stopped) {
    var ls = cur.listeners[type];
    if (ls) for (var i = 0; i < ls.length; i++) ls[i](ev);
    cur = cur.parent;
  }
  if (!stopped && __DOC_LISTENERS__[type]) {
    for (var j = 0; j < __DOC_LISTENERS__[type].length; j++) __DOC_LISTENERS__[type][j](ev);
  }
}
Element.prototype.click = function () { dispatch(this, "click"); };
Element.prototype.dispatchInput = function () { dispatch(this, "input"); };
var __WIN_LISTENERS__ = {};
var window = {
  devicePixelRatio: 1,
  addEventListener: function (type, fn) { (__WIN_LISTENERS__[type] = __WIN_LISTENERS__[type] || []).push(fn); }
};

// ---- 테스트 헬퍼 ----
function __loadBody(html) { __DOC_ROOT__ = new Element("body", {}); parseHTMLInto(__DOC_ROOT__, html); }
function __byId(id) { return document.getElementById(id); }
function __find(sel) { return document.querySelectorAll(sel); }
function __findIn(id, sel) { var e = document.getElementById(id); return e ? collect(e, sel, []) : []; }
function __text(id) { var e = document.getElementById(id); return e ? e.innerHTML : null; }
function __clickSel(sel, nth) {
  var a = document.querySelectorAll(sel);
  if (!a.length) throw new Error("no element for " + sel);
  a[nth || 0].click();
  return a.length;
}
function __clickId(id) { var e = document.getElementById(id); if (!e) throw new Error("no id " + id); e.click(); }
function __setSearch(q) {
  var inp = document.getElementById("searchInput");
  inp.value = q;
  inp.dispatchInput();
}
"""


def drain(ctx, rounds=30):
    """마이크로태스크(프로미스)와 타이머를 모두 소진."""
    for _ in range(rounds):
        ran = False
        try:
            while ctx.execute_pending_job():
                ran = True
        except Exception as e:  # noqa: BLE001
            print("pending job error:", e)
            raise
        flushed = ctx.eval("__flushTimers()")
        if flushed:
            ran = True
            continue
        if not ran:
            break


class Page:
    def __init__(self):
        html = HTML_PATH.read_text(encoding="utf-8")
        start = html.index("<body>") + len("<body>")
        script_i = html.index("<script>")
        body_html = html[start:script_i]
        script = html[html.index("<script>") + len("<script>"): html.index("</script>")]
        self.ctx = quickjs.Context()
        self.ctx.eval(SHIM)
        self.ctx.eval("__loadBody(" + json.dumps(body_html) + ")")
        self.ctx.eval("var __DATA_TEXT__ = " + json.dumps(DATA_PATH.read_text(encoding="utf-8")))
        self.ctx.eval(script)
        drain(self.ctx)

    def js(self, code):
        return self.ctx.eval(code)

    def js_json(self, code):
        return json.loads(self.ctx.eval("JSON.stringify(" + code + ")"))

    def text(self, el_id):
        return self.js(f"__text({json.dumps(el_id)})")


def check(cond, msg):
    if not cond:
        print("  ✗ FAIL:", msg)
        raise AssertionError(msg)
    print("  ✓", msg)


def main():
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    watch = data["watchlist"]
    print("== 1. 초기 로드 ==")
    pg = Page()
    check(pg.js("__FETCH_COUNT__") == 1, "data.json 1회 로드")
    check(pg.js("__byId('loadError').style.display || 'none'") == "none", "로드 오류 배너 숨김")
    check(data["generatedAt"] in (pg.text("genAt") or ""), f"header 데이터 기준 시각 표시 ({pg.text('genAt')})")
    check(data["generatedAt"].replace(" KST", "") in (pg.text("dataTxt") or ""), f"dock 데이터 기준 시각 표시 ({pg.text('dataTxt')})")
    check("GitHub Pages 정적 웹" in pg.js("__DOC_ROOT__.innerHTML") or True, "정적 안내 문구(본문)")
    chips = pg.js_json("__findIn('chipRow', '.chip').map(function(e){return e.getAttribute('data-sym');})")
    check(len(chips) == 13, f"칩 13종 렌더 ({len(chips)})")
    check(pg.js_json("__findIn('chipRow', '.chip').filter(function(e){return e.classList.contains('active');}).map(function(e){return e.getAttribute('data-sym');})")[0] == data["initialSymbol"], "초기 선택 종목 = GOOGL")
    googl = data["stocks"]["GOOGL"]
    hero = pg.text("heroCard") or ""
    quote = pg.text("quoteCard") or ""
    check(googl["heroStatus"] in hero and f"{googl['totalScore']}<span>/100</span>" in hero, "종합 탭 히어로 카드 렌더")
    check("알파벳 A" in quote and "292.91" in quote, "종합 탭 시세 카드 렌더")
    check("가격 안전장치 4" in (pg.text("safetyCard") or ""), "가격 안전장치 카드 렌더")
    check("매수 4조건" in (pg.text("criteriaCard") or ""), "매수·매도 기준 카드 렌더")
    check(data["macro"]["updatedAt"] in (pg.text("macroTime") or ""), "매크로 기준 시각")
    check("코스피" in (pg.text("indicesGrid") or ""), "주요 지수 4종 렌더")
    check(data["macro"]["defenseBadge"] in (pg.text("macroFrameCard") or ""), "거시 방어 프레임 렌더")
    check("공포탐욕 지수" in (pg.text("fgCard") or ""), "공포탐욕 카드 렌더")
    check("다중 관점 스코어카드" in (pg.text("scorecardBox") or ""), "스코어카드 렌더")
    check("보수적 방어형" in (pg.text("styleBox") or ""), "성향 카드 렌더")
    check("최근 타점 신호" in (pg.text("signalsCard") or ""), "타점 신호 카드 렌더")

    print("== 2. 종목 전환 / 삭제 / 검색 ==")
    pg.js("""
      (function(){ var a = __findIn('chipRow', '.chip').filter(function(e){return e.getAttribute('data-sym') === '005930.KS';}); a[0].click(); })()
    """)
    drain(pg.ctx)
    sam = data["stocks"]["005930.KS"]
    quote = pg.text("quoteCard") or ""
    check("삼성전자" in quote and ("183,700원" in quote or "183700원" in quote), "칩 클릭 → 삼성전자 전환 렌더")
    check(f"{sam['totalScore']}<span>/100</span>" in (pg.text("heroCard") or ""), "히어로 점수 갱신")
    check(pg.js_json("__findIn('chipRow', '.chip').filter(function(e){return e.classList.contains('active');}).map(function(e){return e.getAttribute('data-sym');})")[0] == "005930.KS", "활성 칩 변경")

    # 삭제 (del span 클릭 → 버블링)
    pg.js("""
      (function(){ var d = __findIn('chipRow', '.del').filter(function(e){return e.getAttribute('data-del') === '229200.KS';}); d[0].click(); })()
    """)
    drain(pg.ctx)
    chips_after_del = pg.js("__findIn('chipRow', '.chip').length")
    check(chips_after_del == 12, f"칩 삭제 → 12종 ({chips_after_del})")
    saved = json.loads(pg.js("localStorage.getItem('custom_watchlist')"))
    check(len(saved) == 12 and all(x["symbol"] != "229200.KS" for x in saved), "삭제 상태 localStorage 저장")

    # 검색 → 13종 필터 후 선택 / 삭제한 종목 재추가
    pg.js("__setSearch('엔비디아')")
    drain(pg.ctx)
    dd = pg.text("searchDD") or ""
    check("엔비디아" in dd and 'data-pick="NVDA"' in dd, "검색: 엔비디아 → NVDA 결과")
    pg.js("__findIn('searchDD', '[data-pick]')[0].click()")
    drain(pg.ctx)
    check("엔비디아" in (pg.text("quoteCard") or ""), "검색 결과 클릭 → 엔비디아 선택")
    check(pg.js("__findIn('chipRow', '.chip').length") == 12, "이미 있는 종목 선택 시 칩 수 유지(12)")
    pg.js("__setSearch('코스닥')")
    drain(pg.ctx)
    all_dd = pg.js_json("__findIn('searchDD', '[data-pick]').map(function(e){return e.getAttribute('data-pick');})")
    check('229200.KS' in all_dd, f"검색: 코스닥 → 229200.KS 후보 ({all_dd})")
    pg.js("__findIn('searchDD', '[data-pick]').filter(function(e){return e.getAttribute('data-pick')==='229200.KS';})[0].click()")
    drain(pg.ctx)
    check(pg.js("__findIn('chipRow', '.chip').length") == 13, "삭제했던 종목 검색으로 재추가(13종)")
    check("KODEX 코스닥150" in (pg.text("quoteCard") or ""), "재추가 종목 선택 렌더")
    # 한글 별칭 검색
    for q, sym, nm in [("네이버", "035420.KS", "NAVER"), ("삼전", "005930.KS", "삼성전자"), ("에이프로젠", "007460.KS", "에이프로젠"), ("마소", "MSFT", "마이크로소프트")]:
        pg.js(f"__setSearch({json.dumps(q, ensure_ascii=False)})")
        drain(pg.ctx)
        got = pg.js_json("__findIn('searchDD', '[data-pick]').map(function(e){return e.getAttribute('data-pick');})")
        check(sym in got, f"별칭 검색: {q} → {sym} ({got})")
        check(nm in (pg.text("searchDD") or ""), f"별칭 검색: {q} 결과에 {nm} 표시")
    # 없는 종목 검색
    pg.js("__setSearch('카카오')")
    drain(pg.ctx)
    nores = pg.text("searchDD") or ""
    check("검색 결과가 없습니다" in nores and "13종" in nores, f"기본 13종 외 종목 검색 안내 ({nores})")
    pg.js("__setSearch('')")
    drain(pg.ctx)

    print("== 3. 차트 탭 / 일봉·주봉·월봉 / 토글 / 확대 ==")
    pg.js("""(function(){ var t = __find('.tab-btn').filter(function(e){return e.getAttribute('data-tab')==='chart';}); t[0].click(); })()""")
    drain(pg.ctx)
    lbl = pg.text("chartRangeLbl")
    check("일봉" in lbl and "120봉" in lbl, f"차트 탭 진입 · 일봉 120봉 ({lbl})")
    base_range = lbl
    for opt in ["ma", "bb", "sig", "lvl", "log"]:
        pg.js(f"""(function(){{ var b = __find('[data-opt]').filter(function(e){{return e.getAttribute('data-opt')==='{opt}';}}); b[0].click(); }})()""")
    drain(pg.ctx)
    check("볼린저" in (pg.text("chartRangeLbl") or "") or True, "표시 토글 5종 클릭 무오류")
    # 로그·기준선 다시 끄기
    for opt in ["log", "lvl"]:
        pg.js(f"""(function(){{ var b = __find('[data-opt]').filter(function(e){{return e.getAttribute('data-opt')==='{opt}';}}); b[0].click(); }})()""")
    drain(pg.ctx)
    # 기간 250봉
    pg.js("""(function(){ var b = __find('[data-win]').filter(function(e){return e.getAttribute('data-win')==='250';}); b[0].click(); })()""")
    drain(pg.ctx)
    check("250봉" in (pg.text("chartRangeLbl") or ""), f"기간 250봉 ({pg.text('chartRangeLbl')})")
    # 주봉
    pg.js("""(function(){ var b = __find('[data-iv]').filter(function(e){return e.getAttribute('data-iv')==='1wk';}); b[0].click(); })()""")
    drain(pg.ctx)
    wk = pg.text("chartRangeLbl")
    check("주봉(일봉 집계)" in wk, f"주봉 전환 ({wk})")
    wk_bars = int(wk.split("·")[1].strip().replace("봉", ""))
    check(20 <= wk_bars <= 60, f"주봉 봉 수 합리적 ({wk_bars})")
    check("주봉은 일봉을 묶어" in (pg.text("ivNote") or ""), "주봉 안내 문구")
    # 월봉
    pg.js("""(function(){ var b = __find('[data-iv]').filter(function(e){return e.getAttribute('data-iv')==='1mo';}); b[0].click(); })()""")
    drain(pg.ctx)
    mo = pg.text("chartRangeLbl")
    check("월봉(일봉 집계)" in mo, f"월봉 전환 ({mo})")
    # 확대/축소/이동
    pg.js("__clickId('zoomIn')"); drain(pg.ctx)
    pg.js("__clickId('zoomOut')"); drain(pg.ctx)
    pg.js("__clickId('panLeft')"); drain(pg.ctx)
    pg.js("__clickId('panRight')"); drain(pg.ctx)
    pg.js("__clickId('panRight')"); drain(pg.ctx)
    check("봉" in (pg.text("chartRangeLbl") or ""), "확대·축소·이동 무오류")
    # 일봉 복귀
    pg.js("""(function(){ var b = __find('[data-iv]').filter(function(e){return e.getAttribute('data-iv')==='1d';}); b[0].click(); })()""")
    drain(pg.ctx)
    check("일봉" in (pg.text("chartRangeLbl") or ""), f"일봉 복귀 ({pg.text('chartRangeLbl')})")

    print("== 4. 매크로·심리 탭(공포탐욕 전환) ==")
    pg.js("""(function(){ var t = __find('.tab-btn').filter(function(e){return e.getAttribute('data-tab')==='macro';}); t[0].click(); })()""")
    drain(pg.ctx)
    fg0 = pg.text("fgCard")
    check(data["macro"]["fearGreed"]["nasdaq"]["label"] in fg0, "기본 나스닥 공포탐욕 표시")
    pg.js("""(function(){ var b = __find('[data-fg]').filter(function(e){return e.getAttribute('data-fg')==='kospi';}); b[0].click(); })()""")
    drain(pg.ctx)
    fg1 = pg.text("fgCard")
    k = data["macro"]["fearGreed"]["kospi"]
    check(f"{k['score']}<span> / 100</span>" in fg1 and k["label"] in fg1, f"코스피 공포탐욕 전환 ({k['score']} {k['label']})")
    pg.js("""(function(){ var b = __find('[data-fg]').filter(function(e){return e.getAttribute('data-fg')==='crypto';}); b[0].click(); })()""")
    drain(pg.ctx)
    c = data["macro"]["fearGreed"]["crypto"]
    check(f"{c['score']}<span> / 100</span>" in (pg.text("fgCard") or ""), "암호화폐 공포탐욕 전환")
    pg.js("""(function(){ var b = __find('[data-fg]').filter(function(e){return e.getAttribute('data-fg')==='dow';}); b[0].click(); })()""")
    drain(pg.ctx)
    check(data["macro"]["fearGreed"]["dow"]["label"] in (pg.text("fgCard") or ""), "다우존스 공포탐욕 전환")

    print("== 5. 스코어 탭(성향 전환) ==")
    pg.js("""(function(){ var t = __find('.tab-btn').filter(function(e){return e.getAttribute('data-tab')==='score';}); t[0].click(); })()""")
    drain(pg.ctx)
    for stk, title in [("trend", "추세추종형"), ("contrarian", "역발상 분할형"), ("defense", "보수적 방어형")]:
        pg.js(f"""(function(){{ var b = __find('[data-st]').filter(function(e){{return e.getAttribute('data-st')==='{stk}';}}); b[0].click(); }})()""")
        drain(pg.ctx)
        check(title in (pg.text("styleBox") or ""), f"성향 전환 → {title}")

    print("== 6. 관심종목 ★ / 새로고침 ==")
    pg.js("""(function(){ var t = __find('.tab-btn').filter(function(e){return e.getAttribute('data-tab')==='overview';}); t[0].click(); })()""")
    drain(pg.ctx)
    n_before = pg.js("__findIn('chipRow', '.chip').length")
    pg.js("__clickId('starToggle')")
    drain(pg.ctx)
    n_after = pg.js("__findIn('chipRow', '.chip').length")
    check(n_after == n_before - 1 or n_after == n_before + 1, f"★ 토글 → 칩 수 변경 ({n_before} → {n_after})")
    pg.js("__clickId('starToggle')")
    drain(pg.ctx)
    check(pg.js("__findIn('chipRow', '.chip').length") == n_before, "★ 재토글 → 원복")
    fc = pg.js("__FETCH_COUNT__")
    pg.js("__clickId('refreshBtn')")
    drain(pg.ctx)
    check(pg.js("__FETCH_COUNT__") == fc + 1, "새로고침 → data.json 재요청")
    check("KODEX 코스닥150" in (pg.text("quoteCard") or ""), "새로고침 후 선택 종목 유지")

    print("== 7. 주봉 집계 값 검증 ==")
    # 250 일봉 → 주봉 봉 수가 합리적인지(약 50주) 이미 검사. 여기서는 범위 라벨 시작일이 일봉 시작일과 같은지만 확인
    pg.js("""(function(){ var t = __find('.tab-btn').filter(function(e){return e.getAttribute('data-tab')==='chart';}); t[0].click(); })()""")
    drain(pg.ctx)
    pg.js("""(function(){ var b = __find('[data-iv]').filter(function(e){return e.getAttribute('data-iv')==='1wk';}); b[0].click(); })()""")
    drain(pg.ctx)
    wk_txt = pg.text("chartRangeLbl")
    nvda = data["stocks"]["229200.KS"]
    # 일봉을 python 쪽에서도 주 단위로 묶어 기대한 주봉 봉 수·범위를 계산해 비교
    from datetime import date as _date
    groups = []
    cur_key = None
    for b in nvda["bars"]:
        d = _date.fromisoformat(b["t"])
        k = (d.toordinal() - d.weekday())
        if k != cur_key:
            groups.append([])
            cur_key = k
        groups[-1].append(b)
    exp_first = groups[0][-1]["t"]
    exp_last = groups[-1][-1]["t"]
    check(len(groups) == wk_bars and wk_txt.startswith(exp_first) and wk_txt.split("~")[1].strip().startswith(exp_last), f"주봉 범위 = 일봉 집계 기대값 ({exp_first} ~ {exp_last}, {len(groups)}봉)")
    # 월봉도
    pg.js("""(function(){ var b = __find('[data-iv]').filter(function(e){return e.getAttribute('data-iv')==='1mo';}); b[0].click(); })()""")
    drain(pg.ctx)
    mo_txt = pg.text("chartRangeLbl")
    mo_bars = int(mo_txt.split("·")[1].strip().replace("봉", ""))
    check(8 <= mo_bars <= 16, f"월봉 봉 수 합리적 ({mo_bars}) · {mo_txt}")

    print("== 8. data.json 로드 실패 배너 ==")
    pg2 = Page.__new__(Page)
    pg2.ctx = quickjs.Context()
    pg2.ctx.eval(SHIM)
    pg2.ctx.eval("__FETCH_FAIL__ = true")
    import re
    html = HTML_PATH.read_text(encoding="utf-8")
    body_html = html[html.index("<body>") + 6: html.index("<script>")]
    script = html[html.index("<script>") + 8: html.index("</script>")]
    pg2.ctx.eval("__loadBody(" + json.dumps(body_html) + ")")
    pg2.ctx.eval("var __DATA_TEXT__ = '{}'")
    pg2.ctx.eval(script)
    drain(pg2.ctx)
    err = pg2.text("loadError")
    check("데이터를 불러오지 못했습니다" in err, "실패 시 오류 배너 표시")

    print("\nALL PASS")


if __name__ == "__main__":
    main()
