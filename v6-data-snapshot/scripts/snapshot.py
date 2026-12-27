#!/usr/bin/env python3
"""V6 籌碼與價量快照：從 FinMind 抓資料、計算指標，輸出 data/latest.json 與 data/latest.md。
只用 Python 標準函式庫。每個區塊各自 try/except，單一資料集失敗不影響其他區塊，失敗原因寫入 errors。"""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.finmindtrade.com/api/v4/data"
TOKEN = os.environ.get("FINMIND_TOKEN", "").strip()
TPE = dt.timezone(dt.timedelta(hours=8))
WATCH = [("2330", "台積電"), ("2317", "鴻海"), ("2454", "聯發科"), ("2308", "台達電"), ("2382", "廣達"),
         ("2881", "富邦金"), ("2882", "國泰金"), ("2303", "聯電"), ("2412", "中華電"), ("3711", "日月光投控")]


def fetch(dataset, data_id=None, days=10):
    start = (dt.datetime.now(TPE).date() - dt.timedelta(days=days)).isoformat()
    q = {"dataset": dataset, "start_date": start}
    if data_id:
        q["data_id"] = data_id
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(q))
    if TOKEN:
        req.add_header("Authorization", "Bearer " + TOKEN)
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = json.loads(r.read().decode("utf-8"))
            if body.get("status") != 200:
                raise RuntimeError("FinMind status %s: %s" % (body.get("status"), body.get("msg")))
            return body.get("data") or []
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (attempt + 1))
    raise last


def sma(xs, n):
    return round(sum(xs[-n:]) / n, 2) if len(xs) >= n else None


def rsi(closes, n=14):
    if len(closes) < n + 1:
        return None
    d = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    g = sum(max(x, 0) for x in d[:n]) / n
    l = sum(max(-x, 0) for x in d[:n]) / n
    for x in d[n:]:
        g = (g * (n - 1) + max(x, 0)) / n
        l = (l * (n - 1) + max(-x, 0)) / n
    return 100.0 if l == 0 else round(100 - 100 / (1 + g / l), 2)


def streak(vals):
    """vals 由舊到新；回傳最新一日方向已連續幾日（正數=連買/連增，負數=連賣/連減）。"""
    if not vals or vals[-1] == 0:
        return 0
    s = 1 if vals[-1] > 0 else -1
    n = 0
    for v in reversed(vals):
        if (v > 0) == (s > 0) and v != 0:
            n += 1
        else:
            break
    return s * n


def by_date(rows):
    out = {}
    for r in rows:
        out.setdefault(r["date"], []).append(r)
    return dict(sorted(out.items()))


def price_block(sid, name):
    rows = sorted(fetch("TaiwanStockPrice", sid, 200), key=lambda r: r["date"])
    rows = [r for r in rows if r.get("close")]
    closes = [float(r["close"]) for r in rows]
    vols = [float(r.get("Trading_Volume") or 0) for r in rows]
    last, prev = rows[-1], rows[-2]
    v20 = sum(vols[-20:]) / min(len(vols), 20)
    out = {"id": sid, "name": name, "date": last["date"], "close": closes[-1],
           "chg_pct": round((closes[-1] / closes[-2] - 1) * 100, 2),
           "open": last.get("open"), "high": last.get("max"), "low": last.get("min"),
           "volume_lots": round(vols[-1] / 1000), "vol_ratio_20d": round(vols[-1] / v20, 2) if v20 else None,
           "sma20": sma(closes, 20), "sma60": sma(closes, 60), "sma120": sma(closes, 120), "rsi14": rsi(closes),
           "prev_close": closes[-2], "prev_date": prev["date"]}
    if last.get("Trading_money"):
        m = [float(r.get("Trading_money") or 0) for r in rows]
        m20 = sum(m[-20:]) / min(len(m), 20)
        out["turnover_100m"] = round(m[-1] / 1e8, 2)
        out["turnover_ratio_20d"] = round(m[-1] / m20, 2) if m20 else None
    return out


GROUPS = {"foreign": ("Foreign_Investor", "Foreign_Dealer_Self"), "trust": ("Investment_Trust",),
          "dealer": ("Dealer_self", "Dealer_Hedging", "Dealer")}


def inst_net(rows):
    net = {k: 0.0 for k in GROUPS}
    for r in rows:
        for k, names in GROUPS.items():
            if r["name"] in names:
                net[k] += float(r.get("buy") or 0) - float(r.get("sell") or 0)
    net["total"] = sum(net[k] for k in GROUPS)
    return net


def stock_chip(sid):
    days = by_date(fetch("TaiwanStockInstitutionalInvestorsBuySell", sid, 30))
    series = [(d, inst_net(rs)) for d, rs in days.items()]
    d, n = series[-1]
    lots = lambda x: round(x / 1000)
    out = {"date": d, "foreign_lots": lots(n["foreign"]), "trust_lots": lots(n["trust"]),
           "dealer_lots": lots(n["dealer"]), "total_lots": lots(n["total"]),
           "foreign_streak_days": streak([x["foreign"] for _, x in series]),
           "foreign_5d_lots": lots(sum(x["foreign"] for _, x in series[-5:]))}
    return out


def market_inst():
    days = by_date(fetch("TaiwanStockTotalInstitutionalInvestors", None, 30))
    series = [(d, inst_net(rs)) for d, rs in days.items()]
    d, n = series[-1]
    y = lambda x: round(x / 1e8, 2)
    return {"date": d, "unit": "億元", "foreign": y(n["foreign"]), "trust": y(n["trust"]), "dealer": y(n["dealer"]),
            "total": y(n["total"]), "foreign_streak_days": streak([x["foreign"] for _, x in series]),
            "foreign_5d": y(sum(x["foreign"] for _, x in series[-5:])),
            "trust_5d": y(sum(x["trust"] for _, x in series[-5:])),
            "total_5d": y(sum(x["total"] for _, x in series[-5:])),
            "history": [{"date": dd, "foreign": y(x["foreign"]), "trust": y(x["trust"]), "dealer": y(x["dealer"])}
                        for dd, x in series[-5:]]}


def market_margin():
    days = by_date(fetch("TaiwanStockTotalMarginPurchaseShortSale", None, 15))
    d, rs = list(days.items())[-1]
    out = {"date": d}
    for r in rs:
        if r["name"] == "MarginPurchaseMoney":
            out["margin_balance_100m"] = round(r["TodayBalance"] / 1e8, 2)
            out["margin_change_100m"] = round((r["TodayBalance"] - r["YesBalance"]) / 1e8, 2)
        elif r["name"] == "MarginPurchase":
            out["margin_balance_lots"] = r["TodayBalance"]
            out["margin_change_lots"] = r["TodayBalance"] - r["YesBalance"]
        elif r["name"] == "ShortSale":
            out["short_balance_lots"] = r["TodayBalance"]
            out["short_change_lots"] = r["TodayBalance"] - r["YesBalance"]
    return out


def stock_margin(sid):
    rows = sorted(fetch("TaiwanStockMarginPurchaseShortSale", sid, 15), key=lambda r: r["date"])
    r = rows[-1]
    g = lambda k: float(r.get(k) or 0)
    return {"date": r["date"], "margin_balance_lots": g("MarginPurchaseTodayBalance"),
            "margin_change_lots": g("MarginPurchaseTodayBalance") - g("MarginPurchaseYesterdayBalance"),
            "short_balance_lots": g("ShortSaleTodayBalance"),
            "short_change_lots": g("ShortSaleTodayBalance") - g("ShortSaleYesterdayBalance")}


def stock_foreign_ratio(sid):
    rows = sorted(fetch("TaiwanStockShareholding", sid, 15), key=lambda r: r["date"])
    r = rows[-1]
    return {"date": r["date"], "foreign_holding_pct": r.get("ForeignInvestmentSharesRatio")}


def futures_daily():
    rows = fetch("TaiwanFuturesDaily", "TX", 10)
    rows = [r for r in rows if "/" not in str(r.get("contract_date", "")) and len(str(r.get("contract_date", ""))) == 6]
    out = {}
    for sess, key in (("position", "day"), ("after_market", "night")):
        rs = [r for r in rows if r.get("trading_session") == sess]
        if not rs:
            continue
        d = max(r["date"] for r in rs)
        today = sorted([r for r in rs if r["date"] == d and float(r.get("volume") or 0) > 0],
                       key=lambda r: r["contract_date"])
        if not today:
            continue
        near = max(today, key=lambda r: float(r.get("volume") or 0))
        pick = lambda r: {"contract": r["contract_date"], "open": r["open"], "high": r["max"], "low": r["min"],
                          "close": r["close"], "change": r.get("spread"), "change_pct": r.get("spread_per"),
                          "volume": r["volume"], "settlement": r.get("settlement_price") or None,
                          "open_interest": r.get("open_interest") or None}
        out[key] = {"date": d, "main": pick(near), "others": [pick(r) for r in today if r is not near][:2]}
    if "night" in out:
        # FinMind/TAIFEX date a night session by the trading day it belongs to (the NEXT trading day).
        # It actually opens 15:00 on the previous trading day and closes 05:00 the following calendar day.
        prev = sorted({r["date"] for r in rows if r.get("trading_session") == "position" and r["date"] < out["night"]["date"]})
        if prev:
            o = dt.date.fromisoformat(prev[-1])
            out["night"]["open_date"] = o.isoformat()
            out["night"]["close_date"] = (o + dt.timedelta(days=1)).isoformat()
    if "day" not in out:
        raise RuntimeError("no day-session rows; sessions seen: %s" % sorted({str(r.get("trading_session")) for r in rows}))
    return out


def futures_inst(fid):
    days = by_date(fetch("TaiwanFuturesInstitutionalInvestors", fid, 20))
    series = []
    for d, rs in days.items():
        row = {}
        for r in rs:
            who = {"外資": "foreign", "投信": "trust", "自營商": "dealer"}.get(r["institutional_investors"])
            if who:
                lo, sh = r["long_open_interest_balance_volume"], r["short_open_interest_balance_volume"]
                row[who] = {"long_oi": lo, "short_oi": sh, "net_oi": lo - sh}
        series.append((d, row))
    d, row = series[-1]
    out = {"date": d, "contract": fid, "unit": "口"}
    out.update(row)
    nets = [x["foreign"]["net_oi"] for _, x in series if "foreign" in x]
    if len(nets) >= 2 and "foreign" in row:
        ch = [nets[i] - nets[i - 1] for i in range(1, len(nets))]
        f = out["foreign"]
        f["net_oi_change"] = ch[-1]
        f["net_oi_change_streak_days"] = streak(ch)
        f["short_long_ratio"] = round(f["short_oi"] / f["long_oi"], 2) if f["long_oi"] else None
        out["foreign_net_oi_history"] = [{"date": dd, "net_oi": x["foreign"]["net_oi"]} for dd, x in series[-6:] if "foreign" in x]
    return out


def taifex_pcr():
    """Official put/call ratio table from TAIFEX. Returns {date: (volume_pcr, oi_pcr)}; raises on failure."""
    import re
    end = dt.datetime.now(TPE).date()
    start = end - dt.timedelta(days=12)
    form = urllib.parse.urlencode({"queryStartDate": start.strftime("%Y/%m/%d"), "queryEndDate": end.strftime("%Y/%m/%d")}).encode()
    hdr = {"User-Agent": "Mozilla/5.0 (v6-data-snapshot)"}
    last = None
    for url, data in (("https://www.taifex.com.tw/cht/3/pcRatioDown", form), ("https://www.taifex.com.tw/cht/3/pcRatio", None)):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=hdr), timeout=30) as r:
                raw = r.read()
            text = None
            for enc in ("utf-8", "big5", "cp950"):
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            if text is None:
                text = raw.decode("utf-8", "replace")
            text = re.sub(r"<[^>]+>", " ", text)
            out = {}
            pat = r"(\d{4})/(\d{1,2})/(\d{1,2})[\s,]+([\d,]+)[\s,]+([\d,]+)[\s,]+([\d.]+)[\s,]+([\d,]+)[\s,]+([\d,]+)[\s,]+([\d.]+)"
            for m in re.finditer(pat, text):
                d = "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))
                out[d] = (float(m.group(6)), float(m.group(9)))
            if out:
                return out
            last = RuntimeError("no rows parsed from %s" % url.rsplit("/", 1)[-1])
        except Exception as e:  # noqa: BLE001
            last = e
    raise last


def options_pcr():
    rows = [r for r in fetch("TaiwanOptionDaily", "TXO", 4) if r.get("trading_session") == "position"]
    if not rows:
        raise RuntimeError("no day-session rows")
    d = max(r["date"] for r in rows)
    v = {"call": 0.0, "put": 0.0}
    oi = {"call": 0.0, "put": 0.0}
    by_strike = {}
    for r in rows:
        if r["date"] != d:
            continue
        cp = str(r.get("call_put", "")).lower()
        if cp not in v:
            continue
        v[cp] += float(r.get("volume") or 0)
        o = float(r.get("open_interest") or 0)
        oi[cp] += o
        k = (cp, r.get("contract_date"), r.get("strike_price"))
        by_strike[k] = by_strike.get(k, 0) + o
    top = lambda cp: [{"contract": k[1], "strike": k[2], "oi": int(o)} for k, o in
                      sorted(((k, o) for k, o in by_strike.items() if k[0] == cp), key=lambda x: -x[1])[:3]]
    res = {"date": d, "volume_pcr_pct": round(v["put"] / v["call"] * 100, 2) if v["call"] else None,
           "oi_pcr_pct": round(oi["put"] / oi["call"] * 100, 2) if oi["call"] else None,
           "top_call_oi": top("call"), "top_put_oi": top("put"), "source": "computed"}
    res["computed_volume_pcr_pct"], res["computed_oi_pcr_pct"] = res["volume_pcr_pct"], res["oi_pcr_pct"]
    try:
        off = taifex_pcr()
        if d in off:
            res["volume_pcr_pct"], res["oi_pcr_pct"] = off[d]
            res["source"] = "taifex"
        else:
            res["source_note"] = "TAIFEX has no row for %s (latest %s)" % (d, max(off))
    except Exception as e:  # noqa: BLE001
        res["source_note"] = "TAIFEX: %s" % (type(e).__name__ if not str(e) else str(e)[:80])
    return res


US_INDEX = [("^GSPC", "S&P 500"), ("^DJI", "Dow"), ("^IXIC", "Nasdaq"), ("^VIX", "VIX"), ("^SOX", "費半 SOX")]
US_STOCKS = ["TSM", "NVDA", "AMD", "AVGO", "MU", "MSFT", "META", "GOOGL", "AAPL", "AMZN"]
US_YIELDS = [("United States 2-Year", "美 2 年"), ("United States 10-Year", "美 10 年"), ("United States 30-Year", "美 30 年")]


def us_quote(sid, name):
    rows = sorted(fetch("USStockPrice", sid, 15), key=lambda r: r["date"])
    rows = [r for r in rows if r.get("Close")]
    last, prev = rows[-1], rows[-2]
    c, p0 = float(last["Close"]), float(prev["Close"])
    return {"id": sid, "name": name, "date": last["date"], "close": round(c, 2), "prev_close": round(p0, 2),
            "chg": round(c - p0, 2), "chg_pct": round((c / p0 - 1) * 100, 2),
            "high": last.get("High"), "low": last.get("Low")}


def us_yield(data_id, name):
    rows = sorted(fetch("GovernmentBondsYield", data_id, 15), key=lambda r: r["date"])
    last, prev = rows[-1], rows[-2]
    return {"name": name, "date": last["date"], "value": last["value"],
            "chg_bp": round((float(last["value"]) - float(prev["value"])) * 100, 1)}


def gold_spot():
    rows = sorted(fetch("GoldPrice", None, 2), key=lambda r: r["date"])
    last = rows[-1]
    return {"time_utc": last["date"], "price": last["Price"]}


def stock_sbl(sid):
    rows = sorted(fetch("TaiwanDailyShortSaleBalances", sid, 12), key=lambda r: r["date"])
    r = rows[-1]
    cur, prev = float(r.get("SBLShortSalesCurrentDayBalance") or 0), float(r.get("SBLShortSalesPreviousDayBalance") or 0)
    return {"date": r["date"], "sbl_balance_lots": round(cur / 1000), "sbl_change_lots": round((cur - prev) / 1000)}


def month_revenue(sid):
    rows = sorted(fetch("TaiwanStockMonthRevenue", sid, 430), key=lambda r: (r["revenue_year"], r["revenue_month"]))
    last, prev = rows[-1], rows[-2]
    yoy = [r for r in rows if r["revenue_year"] == last["revenue_year"] - 1 and r["revenue_month"] == last["revenue_month"]]
    out = {"period": "%d-%02d" % (last["revenue_year"], last["revenue_month"]), "announced": last.get("create_time"),
           "revenue_100m": round(last["revenue"] / 1e8, 2), "mom_pct": round((last["revenue"] / prev["revenue"] - 1) * 100, 2)}
    if yoy:
        out["yoy_pct"] = round((last["revenue"] / yoy[0]["revenue"] - 1) * 100, 2)
    return out


FMP_KEY = os.environ.get("FMP_API_KEY", "").strip()
FMP = "https://financialmodelingprep.com/stable/"
FMP_QUOTES = [("^GSPC", "S&P 500", "指數"), ("^DJI", "Dow", "指數"), ("^IXIC", "Nasdaq", "指數"), ("^RUT", "Russell 2000", "指數"), ("^VIX", "VIX", "指數"), ("^N225", "日經 225", "指數"), ("^HSI", "恆生", "指數"),
              ("ESUSD", "E-mini S&P 500 期貨", "期貨"),
              ("BZUSD", "Brent 原油期貨（近月）", "期貨"), ("GCUSD", "黃金期貨（近月）", "期貨"), ("XAUUSD", "黃金現貨", "現貨"),
              ("USDTWD", "USD/TWD", "外匯"), ("USDJPY", "USD/JPY", "外匯"), ("USDCNH", "USD/CNH", "外匯"), ("USDKRW", "USD/KRW", "外匯"),
              ("EURUSD", "EUR/USD", "外匯"), ("GBPUSD", "GBP/USD", "外匯"), ("USDCAD", "USD/CAD", "外匯"),
              ("USDSEK", "USD/SEK", "外匯"), ("USDCHF", "USD/CHF", "外匯")] + [(x, x, "美股") for x in US_STOCKS]
FMP_EARN = ["NVDA", "AVGO", "MU", "AMD", "TSM", "MSFT", "GOOGL", "AMZN", "META", "AAPL", "NKE", "FDX", "COST", "WMT", "TGT"]


def fmp_get(path, **q):
    q["apikey"] = FMP_KEY
    req = urllib.request.Request(FMP + path + "?" + urllib.parse.urlencode(q))
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError("HTTP %s" % e.code) from None
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(type(e).__name__) from None


def tpe_time(ts):
    return dt.datetime.fromtimestamp(int(ts), TPE).strftime("%m/%d %H:%M")


def fmp_block(snap):
    out = {"quotes": [], "earnings": [], "calendar": []}
    px = {}
    for sym, name, kind in FMP_QUOTES:
        try:
            d = fmp_get("quote", symbol=sym)
            d = d[0] if isinstance(d, list) and d else None
            if not d or d.get("price") is None:
                raise RuntimeError("empty")
            px[sym] = float(d["price"])
            out["quotes"].append({"symbol": sym, "name": name, "kind": kind, "price": d["price"], "prev_close": d.get("previousClose"),
                                  "chg": d.get("change"), "chg_pct": d.get("changePercentage"), "low": d.get("dayLow"),
                                  "high": d.get("dayHigh"), "time_taipei": tpe_time(d["timestamp"]) if d.get("timestamp") else None})
        except Exception as e:  # noqa: BLE001
            snap["errors"].append("FMP %s: %s" % (sym, e))
    need = ["EURUSD", "USDJPY", "GBPUSD", "USDCAD", "USDSEK", "USDCHF"]
    if all(k in px for k in need):
        out["dxy_calc"] = round(50.14348112 * px["EURUSD"] ** -0.576 * px["USDJPY"] ** 0.136 * px["GBPUSD"] ** -0.119
                                * px["USDCAD"] ** 0.091 * px["USDSEK"] ** 0.042 * px["USDCHF"] ** 0.036, 2)
    today = dt.datetime.now(TPE).date()
    try:
        rows = fmp_get("treasury-rates", **{"from": (today - dt.timedelta(days=10)).isoformat(), "to": today.isoformat()})
        rows = sorted(rows, key=lambda r: r["date"])
        if len(rows) >= 2:
            a, b = rows[-1], rows[-2]
            out["treasury"] = {"date": a["date"], "prev_date": b["date"],
                               "rates": {k: {"value": a[k], "chg_bp": round((a[k] - b[k]) * 100, 1)} for k in ("month3", "year2", "year5", "year10", "year30") if a.get(k) is not None and b.get(k) is not None}}
    except Exception as e:  # noqa: BLE001
        snap["errors"].append("FMP treasury: %s" % e)
    for sym in FMP_EARN:
        try:
            rows = fmp_get("earnings", symbol=sym, limit=4) or []
            nxt = sorted([r for r in rows if r.get("epsActual") is None and r.get("date", "") >= today.isoformat()], key=lambda r: r["date"])
            last = sorted([r for r in rows if r.get("epsActual") is not None], key=lambda r: r["date"])
            item = {"symbol": sym}
            if nxt:
                item.update(next_date=nxt[0]["date"], eps_est=nxt[0].get("epsEstimated"), rev_est=nxt[0].get("revenueEstimated"))
            if last:
                l = last[-1]
                item.update(last_date=l["date"], eps_actual=l.get("epsActual"), eps_est_last=l.get("epsEstimated"),
                            rev_actual=l.get("revenueActual"), rev_est_last=l.get("revenueEstimated"))
            out["earnings"].append(item)
        except Exception as e:  # noqa: BLE001
            snap["errors"].append("FMP earnings %s: %s" % (sym, e))
    try:
        rows = fmp_get("economic-calendar", **{"from": (today - dt.timedelta(days=3)).isoformat(), "to": (today + dt.timedelta(days=8)).isoformat()})
        for r in rows or []:
            if r.get("country") != "US" or r.get("impact") not in ("High", "Medium"):
                continue
            try:
                t = dt.datetime.strptime(r["date"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc).astimezone(TPE)
            except Exception:  # noqa: BLE001
                continue
            out["calendar"].append({"time_taipei": t.strftime("%m/%d %H:%M"), "sort": t.isoformat(), "event": r.get("event"), "impact": r.get("impact"),
                                    "actual": r.get("actual"), "estimate": r.get("estimate"), "previous": r.get("previous"), "unit": r.get("unit")})
        out["calendar"].sort(key=lambda x: x["sort"])
    except Exception as e:  # noqa: BLE001
        snap["errors"].append("FMP calendar: %s" % e)
    return out


def build():
    now = dt.datetime.now(TPE)
    snap = {"generated_at_taipei": now.strftime("%Y-%m-%d %H:%M"), "source": "FinMind API v4（源 TWSE／TPEx／TAIFEX）",
            "errors": []}

    def run(key, fn, *a):
        try:
            snap[key] = fn(*a)
        except Exception as e:  # noqa: BLE001
            snap["errors"].append("%s: %s" % (key, str(e)[:200]))

    run("taiex", price_block, "TAIEX", "加權指數")
    run("market_institutional", market_inst)
    run("market_margin", market_margin)
    run("tx_futures", futures_daily)
    run("tx_institutional", futures_inst, "TX")
    run("mtx_institutional", futures_inst, "MTX")
    run("tmf_institutional", futures_inst, "TMF")
    run("txo_pcr", options_pcr)
    run("tsmc_revenue", month_revenue, "2330")
    run("gold_spot", gold_spot)
    us = []
    for sid, name in US_INDEX + [(x, x) for x in US_STOCKS]:
        try:
            us.append(us_quote(sid, name))
        except Exception as e:  # noqa: BLE001
            snap["errors"].append("US %s: %s" % (sid, str(e)[:120]))
    snap["us_quotes"] = us
    ys = []
    for did, name in US_YIELDS:
        try:
            ys.append(us_yield(did, name))
        except Exception as e:  # noqa: BLE001
            snap["errors"].append("%s: %s" % (name, str(e)[:120]))
    snap["us_yields"] = ys
    if FMP_KEY:
        try:
            snap["fmp"] = fmp_block(snap)
        except Exception as e:  # noqa: BLE001
            snap["errors"].append("FMP: %s" % type(e).__name__)
    else:
        snap["errors"].append("FMP：未設定 FMP_API_KEY，本次略過 FMP 區塊")
    stocks = []
    for sid, name in WATCH:
        s = {"id": sid, "name": name}
        for key, fn in (("price", lambda: price_block(sid, name)), ("chip", lambda: stock_chip(sid)),
                        ("margin", lambda: stock_margin(sid)), ("holding", lambda: stock_foreign_ratio(sid)),
                        ("sbl", lambda: stock_sbl(sid))):
            try:
                s[key] = fn()
            except Exception as e:  # noqa: BLE001
                snap["errors"].append("%s.%s: %s" % (sid, key, str(e)[:200]))
        stocks.append(s)
    snap["stocks"] = stocks
    return snap


def fmt(x, nd=2, sign=False):
    if x is None:
        return "—"
    if isinstance(x, (int, float)):
        s = ("{:+,.%df}" if sign else "{:,.%df}") % nd
        return s.format(x)
    return str(x)


def to_markdown(s):
    L = ["# V6 籌碼與價量快照", "", "產生時間（台灣）：%s｜來源：%s" % (s["generated_at_taipei"], s["source"]),
         "", "每個區塊各自標示資料日期；日期不是最新交易日代表該資料集尚未更新，不得當成最新資料。",
         "美股、殖利率、黃金、借券、月營收與 FMP 區塊為 2026-12-19 新增；FinMind 的美股資料通常在美股收盤後數小時才更新。", ""]
    t = s.get("taiex")
    if t:
        L += ["## 加權指數（%s）" % t["date"], "",
              "收盤 %s｜漲跌 %s%%｜成交金額 %s 億元｜20 日均額比 %s｜SMA20 %s｜SMA60 %s｜SMA120 %s｜RSI14 %s" % (
                  fmt(t["close"]), fmt(t["chg_pct"], 2, True), fmt(t.get("turnover_100m")), fmt(t.get("turnover_ratio_20d")),
                  fmt(t["sma20"]), fmt(t["sma60"]), fmt(t["sma120"]), fmt(t["rsi14"])), ""]
    m = s.get("market_institutional")
    if m:
        L += ["## 上市三大法人買賣超（%s，億元）" % m["date"], "",
              "外資 %s（連續 %s 日；5 日累計 %s）｜投信 %s（5 日累計 %s）｜自營 %s｜合計 %s（5 日累計 %s）" % (
                  fmt(m["foreign"], 2, True), m["foreign_streak_days"], fmt(m["foreign_5d"], 2, True), fmt(m["trust"], 2, True),
                  fmt(m["trust_5d"], 2, True), fmt(m["dealer"], 2, True), fmt(m["total"], 2, True), fmt(m["total_5d"], 2, True)), ""]
    g = s.get("market_margin")
    if g:
        L += ["## 上市融資融券（%s）" % g["date"], "",
              "融資餘額 %s 億元（日變化 %s）｜融券餘額 %s 張（日變化 %s）" % (
                  fmt(g.get("margin_balance_100m")), fmt(g.get("margin_change_100m"), 2, True),
                  fmt(g.get("short_balance_lots"), 0), fmt(g.get("short_change_lots"), 0, True)), ""]
    f = s.get("tx_futures") or {}
    for key, title in (("day", "日盤"), ("night", "夜盤")):
        if key in f:
            x = f[key]["main"]
            when = f[key]["date"]
            if key == "night" and f[key].get("open_date"):
                when = "%s 15:00 開盤～%s 05:00 收盤；期交所歸屬交易日 %s" % (f[key]["open_date"], f[key]["close_date"], f[key]["date"])
            L += ["## 台指期%s（%s，合約 %s）" % (title, when, x["contract"]), "",
                  "開 %s｜高 %s｜低 %s｜收 %s｜漲跌 %s（%s%%）｜成交量 %s 口｜結算價 %s｜未平倉 %s" % (
                      fmt(x["open"], 0), fmt(x["high"], 0), fmt(x["low"], 0), fmt(x["close"], 0), fmt(x["change"], 0, True),
                      fmt(x["change_pct"], 2, True), fmt(x["volume"], 0), fmt(x["settlement"], 0), fmt(x["open_interest"], 0)), ""]
    for key, title in (("tx_institutional", "大台 TX"), ("mtx_institutional", "小台 MTX"), ("tmf_institutional", "微台 TMF")):
        x = s.get(key)
        if not x:
            continue
        L += ["## 期貨法人未平倉：%s（%s，口）" % (title, x["date"]), "", "| 身分 | 多單 | 空單 | 淨額 |", "| --- | --- | --- | --- |"]
        for who, zh in (("foreign", "外資"), ("trust", "投信"), ("dealer", "自營商")):
            if who in x:
                L.append("| %s | %s | %s | %s |" % (zh, fmt(x[who]["long_oi"], 0), fmt(x[who]["short_oi"], 0), fmt(x[who]["net_oi"], 0, True)))
        fo = x.get("foreign", {})
        if "net_oi_change" in fo:
            L += ["", "外資淨額日變化 %s 口（同向連續 %s 日；負數=淨空增加或淨多減少）｜空多口數比 %s" % (
                fmt(fo["net_oi_change"], 0, True), fo["net_oi_change_streak_days"], fmt(fo.get("short_long_ratio")))]
        L.append("")
    p = s.get("txo_pcr")
    if p:
        src = "來源：期交所官網" if p.get("source") == "taifex" else "計算值：FinMind 逐筆加總，期交所官網本次未讀到，數值可能與官網不同，引用時須標 [估]"
        L += ["## 台指選擇權 PCR（%s）" % p["date"], "", "成交量 PCR %s%%｜未平倉 PCR %s%%（%s）" % (fmt(p["volume_pcr_pct"]), fmt(p["oi_pcr_pct"]), src),
              "買權 OI 前三：" + "、".join("%s %s（%s 口）" % (x["contract"], fmt(x["strike"], 0), fmt(x["oi"], 0)) for x in p["top_call_oi"]),
              "賣權 OI 前三：" + "、".join("%s %s（%s 口）" % (x["contract"], fmt(x["strike"], 0), fmt(x["oi"], 0)) for x in p["top_put_oi"]), ""]
    L += ["## 權值股價量", "", "| 代號 名稱 | 日期 | 收盤 | 漲跌% | 成交量(張) | 量比 | SMA20 | SMA60 | RSI14 |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for st in s.get("stocks", []):
        x = st.get("price")
        if x:
            L.append("| %s %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (st["id"], st["name"], x["date"], fmt(x["close"]), fmt(x["chg_pct"], 2, True),
                     fmt(x["volume_lots"], 0), fmt(x["vol_ratio_20d"]), fmt(x["sma20"]), fmt(x["sma60"]), fmt(x["rsi14"])))
    L += ["", "## 權值股籌碼", "", "| 代號 名稱 | 法人日期 | 外資(張) | 投信(張) | 自營(張) | 合計(張) | 外資連續日 | 外資5日(張) | 外資持股% | 融資日變化(張) | 借券賣出餘額(張) | 借券日變化(張) |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for st in s.get("stocks", []):
        c, h, mg, sb = st.get("chip"), st.get("holding") or {}, st.get("margin") or {}, st.get("sbl") or {}
        if c:
            L.append("| %s %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (st["id"], st["name"], c["date"], fmt(c["foreign_lots"], 0, True), fmt(c["trust_lots"], 0, True),
                     fmt(c["dealer_lots"], 0, True), fmt(c["total_lots"], 0, True), c["foreign_streak_days"], fmt(c["foreign_5d_lots"], 0, True),
                     fmt(h.get("foreign_holding_pct")), fmt(mg.get("margin_change_lots"), 0, True),
                     fmt(sb.get("sbl_balance_lots"), 0), fmt(sb.get("sbl_change_lots"), 0, True)))
    rv = s.get("tsmc_revenue")
    if rv:
        L += ["", "## 台積電月營收（%s，公告日 %s）" % (rv["period"], rv.get("announced")), "",
              "營收 %s 億元｜月增 %s%%｜年增 %s%%" % (fmt(rv["revenue_100m"]), fmt(rv["mom_pct"], 2, True), fmt(rv.get("yoy_pct"), 2, True))]
    uq = s.get("us_quotes") or []
    if uq:
        L += ["", "## 美股指數與個股（正式收盤；各列自帶日期，美東交易日）", "",
              "| 代號 名稱 | 日期 | 收盤 | 漲跌 | 漲跌% | 前收 |", "| --- | --- | --- | --- | --- | --- |"]
        for x in uq:
            L.append("| %s %s | %s | %s | %s | %s | %s |" % (x["id"], "" if x["name"] == x["id"] else x["name"], x["date"], fmt(x["close"]),
                     fmt(x["chg"], 2, True), fmt(x["chg_pct"], 2, True), fmt(x["prev_close"])))
    uy = s.get("us_yields") or []
    if uy:
        L += ["", "## 美國公債殖利率（各列自帶日期）", ""]
        L.append("｜".join("%s %s%%（%s，日變化 %s bp）" % (x["name"], fmt(x["value"]), x["date"], fmt(x["chg_bp"], 1, True)) for x in uy))
    g = s.get("gold_spot")
    if g:
        L += ["", "## 黃金現貨（盤中報價，非收盤）", "", "%s 美元／盎司｜報價時間 %s（FinMind 時戳，時區以 UTC 判讀前請與其他來源核對）" % (fmt(g["price"]), g["time_utc"])]
    F = s.get("fmp")
    if F:
        num = lambda x: "—" if x is None else ("{:,.4f}".format(x) if abs(x) < 20 else "{:,.2f}".format(x))
        L += ["", "## 即時報價快照（FMP；抓取當下的報價。報價時間在該市場收盤之後者即為當日收盤，否則為盤中價）", "",
              "| 代號 名稱 | 類別 | 報價 | 漲跌% | 前收（正式） | 日低 | 日高 | 報價時間（台灣） |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for q in F["quotes"]:
            nf = (lambda x: "—" if x is None else ("{:,.4f}".format(x) if abs(x) < 20 else "{:,.3f}".format(x))) if q["kind"] == "外匯" else (lambda x: "—" if x is None else "{:,.2f}".format(x))
            L.append("| %s %s | %s | %s | %s | %s | %s | %s | %s |" % (q["symbol"], q["name"], q["kind"], nf(q["price"]), fmt(q["chg_pct"], 2, True),
                     nf(q["prev_close"]), nf(q["low"]), nf(q["high"]), q["time_taipei"] or "—"))
        if F.get("dxy_calc"):
            L += ["", "美元指數 DXY（計算值，非 ICE 官方值）：%s。由上表六組匯率依 ICE 公式計算，引用時標 [估]。" % fmt(F["dxy_calc"])]
        L += ["", "週末與休市時段的報價時間會停在最後一筆成交；「前收」欄是前一交易日正式收盤，可作為 [收] 引用。"]
        T = F.get("treasury")
        if T:
            zh = {"month3": "3 個月", "year2": "2 年", "year5": "5 年", "year10": "10 年", "year30": "30 年"}
            L += ["", "## 美國公債殖利率（FMP，%s 收盤；日變化較 %s）" % (T["date"], T["prev_date"]), "",
                  "｜".join("%s %s%%（%s bp）" % (zh[k], fmt(v["value"]), fmt(v["chg_bp"], 1, True)) for k, v in T["rates"].items())]
        if F["earnings"]:
            bn = lambda x: "—" if x is None else "{:,.2f}".format(x / 1e8)
            L += ["", "## 美股財報日期與共識（FMP；日期為美東日期，營收單位億美元）", "",
                  "| 代號 | 下次財報日 | 預估 EPS | 預估營收 | 最近一次財報日 | 實際 EPS／預估 | 實際營收／預估 |", "| --- | --- | --- | --- | --- | --- | --- |"]
            for e in F["earnings"]:
                L.append("| %s | %s | %s | %s | %s | %s／%s | %s／%s |" % (e["symbol"], e.get("next_date") or "—", fmt(e.get("eps_est")), bn(e.get("rev_est")),
                         e.get("last_date") or "—", fmt(e.get("eps_actual")), fmt(e.get("eps_est_last")), bn(e.get("rev_actual")), bn(e.get("rev_est_last"))))
        if F["calendar"]:
            L += ["", "## 美國經濟數據日曆（FMP；過去 3 天與未來 8 天，重要性中與高）", "",
                  "| 時間（台灣） | 指標 | 重要性 | 實際 | 預期 | 前值 |", "| --- | --- | --- | --- | --- | --- |"]
            for c in F["calendar"][:70]:
                L.append("| %s | %s | %s | %s | %s | %s |" % (c["time_taipei"], c["event"], c["impact"], fmt(c["actual"]), fmt(c["estimate"]), fmt(c["previous"])))
    L += ["", "## 未取得", "", ("；".join(s["errors"]) if s["errors"] else "無")]
    return "\n".join(L) + "\n"


def main():
    snap = build()
    os.makedirs("data/history", exist_ok=True)
    with open("data/latest.json", "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    with open("data/latest.md", "w", encoding="utf-8") as f:
        f.write(to_markdown(snap))
    day = (snap.get("taiex") or {}).get("date") or snap["generated_at_taipei"][:10]
    with open("data/history/%s.json" % day, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    print("errors:", len(snap["errors"]))
    for e in snap["errors"]:
        print(" -", e)
    if len(snap["errors"]) > 25:
        sys.exit(1)


if __name__ == "__main__":
    main()
