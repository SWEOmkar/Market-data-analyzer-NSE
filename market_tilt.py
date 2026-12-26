"""Market Tilt: Nifty, Bank Nifty (NSE) and Sensex (BSE) option chain dashboard.

Install:  pip install flask curl_cffi
Run:      python market_tilt.py   then open http://127.0.0.1:5000
"""
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone

from curl_cffi import requests
from flask import Flask, jsonify, render_template

IST = timezone(timedelta(hours=5, minutes=30))
INDICES = ["NIFTY", "BANKNIFTY", "SENSEX"]
TIMEFRAMES = {"3m": 3, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "Day": None}
STRIKES_EACH_SIDE = 10
REFRESH_SECONDS = 30

history = {name: deque(maxlen=1000) for name in INDICES}
errors = {}
vix = {}
lock = threading.Lock()


def num(value):
    try:
        return float(str(value).replace(",", "") or 0)
    except ValueError:
        return 0.0


class NSE:
    BASE = "https://www.nseindia.com"

    def __init__(self):
        self.session = None

    def get(self, path):
        for _ in range(2):
            if self.session is None:
                self.session = requests.Session(impersonate="chrome")
                self.session.get(self.BASE + "/option-chain", timeout=10)
            r = self.session.get(self.BASE + path, timeout=10,
                                 headers={"Referer": self.BASE + "/option-chain"})
            if r.status_code == 200:
                return r.json()
            self.session = None  # cookies expired or blocked, retry once
        raise RuntimeError(f"NSE returned HTTP {r.status_code}")

    def chain(self, symbol):
        info = self.get(f"/api/option-chain-contract-info?symbol={symbol}")
        today = datetime.now(IST).date()
        expiry = next(e for e in info["expiryDates"]
                      if datetime.strptime(e, "%d-%b-%Y").date() >= today)
        data = self.get(f"/api/option-chain-v3?type=Indices&symbol={symbol}&expiry={expiry}")
        records = data["records"]
        rows = {}
        for item in records["data"]:
            ce, pe = item.get("CE") or {}, item.get("PE") or {}
            rows[num(item["strikePrice"])] = (
                num(ce.get("openInterest")), num(pe.get("openInterest")),
                num(ce.get("changeinOpenInterest")), num(pe.get("changeinOpenInterest")),
                num(ce.get("lastPrice")), num(pe.get("lastPrice")))
        return expiry, num(records["underlyingValue"]), rows


class BSE:
    URL = "https://api.bseindia.com/BseIndiaAPI/api/DerivOptionChain_IV/w"
    HEADERS = {"Referer": "https://www.bseindia.com/", "Origin": "https://www.bseindia.com"}

    def __init__(self):
        self.expiry = None

    def fetch(self, expiry):
        r = requests.get(self.URL, impersonate="chrome", headers=self.HEADERS, timeout=10,
                         params={"Expiry": expiry, "scrip_cd": 1, "strprice": 0})
        r.raise_for_status()
        return r.json().get("Table") or []

    def chain(self, _symbol):
        today = datetime.now(IST).date()
        if self.expiry and datetime.strptime(self.expiry, "%d %b %Y").date() >= today:
            table = self.fetch(self.expiry)
        else:
            table = []
        if not table:  # BSE has no simple expiry list, so try upcoming dates
            for offset in range(15):
                self.expiry = (today + timedelta(days=offset)).strftime("%d %b %Y")
                table = self.fetch(self.expiry)
                if table:
                    break
        if not table:
            raise RuntimeError("No Sensex expiry found on BSE")
        rows, spot = {}, 0
        for x in table:
            strike = num(x.get("Strike_Price") or x.get("Strike_Price1"))
            rows[strike] = (num(x["C_Open_Interest"]), num(x["Open_Interest"]),
                            num(x.get("C_Absolute_Change_OI")), num(x.get("Absolute_Change_OI")),
                            num(x.get("C_Last_Trd_Price")), num(x.get("Last_Trd_Price")))
            spot = num(x.get("UlaValue")) or spot
        return self.expiry, spot, rows


nse, bse = NSE(), BSE()


def volatility(name, expiry, spot, rows):
    """Annual volatility %. Nifty: India VIX. Others: estimated from the ATM straddle."""
    if name == "NIFTY":
        return vix.get("value")
    fmt = "%d %b %Y" if name == "SENSEX" else "%d-%b-%Y"
    end = datetime.strptime(expiry, fmt).replace(hour=15, minute=30, tzinfo=IST)
    years = max((end - datetime.now(IST)).total_seconds() / 86400, 1) / 365
    row = rows[min(rows, key=lambda k: abs(k - spot))]
    if not row[4] or not row[5]:
        return None
    return round((row[4] + row[5]) / (0.798 * spot * years ** 0.5) * 100, 2)


def poll():
    while True:
        try:
            for item in nse.get("/api/allIndices")["data"]:
                if item["index"] == "INDIA VIX":
                    vix["value"] = num(item["last"])
        except Exception:
            vix.pop("value", None)
        for name in INDICES:
            try:
                expiry, spot, rows = (bse if name == "SENSEX" else nse).chain(name)
                if not rows or not spot:
                    raise RuntimeError("Empty option chain")
                with lock:
                    history[name].append((time.time(), expiry, spot, rows))
                    errors.pop(name, None)
            except Exception as exc:
                with lock:
                    errors[name] = f"{type(exc).__name__}: {exc}"
        time.sleep(REFRESH_SECONDS)


def clamp(x):
    return max(-1.0, min(1.0, x))


def label(score):
    if score >= 40: return "Strong bullish"
    if score >= 15: return "Bullish"
    if score > -15: return "Neutral"
    if score > -40: return "Bearish"
    return "Strong bearish"


def analyse(snaps, minutes):
    """Score from -100 (bearish) to +100 (bullish), or None if history is too short."""
    now, expiry, spot, rows = snaps[-1]
    day = datetime.fromtimestamp(now, IST).date()
    same = [s for s in snaps if s[1] == expiry
            and datetime.fromtimestamp(s[0], IST).date() == day]
    atm = sorted(rows, key=lambda k: abs(k - spot))[:2 * STRIKES_EACH_SIDE + 1]
    call_oi = sum(rows[k][0] for k in atm)
    put_oi = sum(rows[k][1] for k in atm)
    past = None
    if minutes:
        target = now - minutes * 60
        older = [s for s in same if target - 150 <= s[0] <= target + 15]
        if not older:
            return None
        past = older[-1]
    else:
        d_call = sum(rows[k][2] for k in atm)
        d_put = sum(rows[k][3] for k in atm)
        if not d_call and not d_put:  # BSE can publish zero change intraday
            if len(same) < 2:
                return None
            past = same[0]
    if past:
        common = [k for k in atm if k in past[3]]
        d_call = sum(rows[k][0] - past[3][k][0] for k in common)
        d_put = sum(rows[k][1] - past[3][k][1] for k in common)

    pcr = put_oi / call_oi if call_oi else 0
    total = abs(d_call) + abs(d_put)
    flow = (d_put - d_call) / total if total else 0
    # Day view uses the first reading seen today for the price move
    ref = (past or same[0])[2]
    move = (spot - ref) / ref * 100
    full_scale = 0.8 if not minutes else 0.25  # % move that counts as maximum
    score = round(100 * (0.35 * clamp((pcr - 1) / 0.4)
                         + 0.45 * flow + 0.20 * clamp(move / full_scale)))
    return {"score": score, "label": label(score), "pcr": round(pcr, 2),
            "d_call": d_call, "d_put": d_put, "move": round(move, 2)}


def summary(name):
    snaps = list(history[name])
    if not snaps:
        return {"error": errors.get(name, "Waiting for first reading")}
    ts, expiry, spot, rows = snaps[-1]

    def max_pain(settle):
        return sum(r[0] * max(settle - k, 0) + r[1] * max(k - settle, 0)
                   for k, r in rows.items())

    call_oi = sum(r[0] for r in rows.values())
    put_oi = sum(r[1] for r in rows.values())
    return {
        "expiry": expiry, "spot": spot, "vol": volatility(name, expiry, spot, rows), "call_oi": call_oi, "put_oi": put_oi,
        "pcr": round(put_oi / call_oi, 2) if call_oi else 0,
        "resistance": max(rows, key=lambda k: rows[k][0]),
        "support": max(rows, key=lambda k: rows[k][1]),
        "max_pain": min(rows, key=max_pain),
        "updated": datetime.fromtimestamp(ts, IST).strftime("%d %b %H:%M:%S"),
        "error": errors.get(name),
        "frames": {tf: analyse(snaps, m) for tf, m in TIMEFRAMES.items()},
    }


app = Flask(__name__)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/tilt")
def api():
    with lock:
        return jsonify(timeframes=list(TIMEFRAMES),
                       indices={n: summary(n) for n in INDICES})


threading.Thread(target=poll, daemon=True).start()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
