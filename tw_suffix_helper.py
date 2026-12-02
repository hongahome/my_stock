import json, ssl, urllib.request, os

CACHE_FILE = "./tw_market_suffix.json"

def get_suffix_map():
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if len(data) > 1500:
                    return data
        except Exception:
            pass
    s_map = {}
    ctx = ssl._create_unverified_context()
    # 1. 證交所上市清單 (.TW)
    try:
        req = urllib.request.Request("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL", headers={"User-Agent": "Mozilla/5.0"})
        for r in json.loads(urllib.request.urlopen(req, context=ctx, timeout=15).read().decode("utf-8-sig")):
            c = str(r.get("Code", "")).strip()
            if c: s_map[c] = ".TW"
    except Exception:
        pass
    # 2. 櫃買中心上櫃清單 (.TWO)
    try:
        req2 = urllib.request.Request("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes", headers={"User-Agent": "Mozilla/5.0"})
        for r in json.loads(urllib.request.urlopen(req2, context=ctx, timeout=15).read().decode("utf-8-sig")):
            c = str(r.get("SecuritiesCompanyCode", "")).strip()
            if c: s_map[c] = ".TWO"
    except Exception:
        pass
    if len(s_map) > 1000:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(s_map, f)
    return s_map

_SUFFIX_MAP = get_suffix_map()

def fix_tw_ticker(sym):
    s = str(sym).strip()
    m = __import__("re").match(r"^(\d{4,6})\.(TW|TWO)$", s, __import__("re").I)
    if m:
        code = m.group(1)
        if code in _SUFFIX_MAP:
            return code + _SUFFIX_MAP[code]
    return s
