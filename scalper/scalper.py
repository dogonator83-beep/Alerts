#!/usr/bin/env python3
"""Practice-mode microscalper. NO wallet, NO private key, NO real trades.

Run on an always-on server:  TOKEN=... ADMIN_USER_ID=... python3 scalper.py
Do not run a second copy, or anything else that reads this bot's updates.
"""
import csv, json, os, time, urllib.parse, urllib.request

BUY_USD = 1.10
START_USD = 7.00         # pretend wallet
RESERVE_USD = 1.50       # never spend below this
TAKE_PROFIT = 0.30
STOP_LOSS = 0.15
TIME_STOP = 240          # seconds
POLL = 3                 # seconds between price checks
COSTS = 0.05             # assumed fees and slippage, buy plus sell
DAILY_LOSS = 1.00        # lock buys after losing this much in a day
LOCK_HOURS = 12
MAX_ALERT_AGE = 600      # ignore buttons on alerts older than this (seconds)

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(HERE, "scalper_state.json")
CSV_FILE = os.path.join(HERE, "trades.csv")
DEX = "https://api.dexscreener.com"

def get(url, data=None, timeout=15):
    headers = {"User-Agent": "scalper"}
    if data is not None:
        data = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=timeout) as r:
        return json.load(r)

def tg(method, **params):
    return get(f"https://api.telegram.org/bot{os.environ['TOKEN']}/{method}", params)["result"]

def say(text, button=None):
    params = {"chat_id": os.environ["ADMIN_USER_ID"], "text": text}
    if button:
        params["reply_markup"] = {"inline_keyboard": [[{"text": button[0], "callback_data": button[1]}]]}
    try:
        tg("sendMessage", **params)
    except Exception as e:
        print("telegram send failed:", type(e).__name__)

def load():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"balance": START_USD, "open": {}, "killed": False, "lock_until": 0, "day": "", "day_pnl": 0.0}

def save(s):
    with open(STATE_FILE + ".tmp", "w") as f:
        json.dump(s, f)
    os.replace(STATE_FILE + ".tmp", STATE_FILE)

def usd_to_eur():
    try:
        return float(get("https://api.frankfurter.app/latest?from=USD&to=EUR", timeout=5)["rates"]["EUR"])
    except Exception:
        return None

def log_trade(pos, exit_price, fees, net, why):
    new = not os.path.exists(CSV_FILE)
    rate = usd_to_eur()
    with open(CSV_FILE, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["timestamp_utc", "mode", "token", "address", "entry_price_usd", "exit_price_usd",
                        "fees_usd", "net_pnl_usd", "net_pnl_eur", "reason"])
        w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), "PRACTICE", pos["symbol"], pos["ca"],
                    f"{pos['entry']:.10f}", f"{exit_price:.10f}", f"{fees:.4f}", f"{net:.4f}",
                    "" if rate is None else f"{net * rate:.4f}", why])

def buy(s, ca):
    now = time.time()
    if s["killed"]:
        return "Stopped. Send /resume to allow buys."
    if now < s["lock_until"]:
        return f"Daily loss limit hit. Locked for {(s['lock_until'] - now) / 3600:.1f} more hours."
    if ca in s["open"]:
        return "You already hold this one."
    if s["balance"] - BUY_USD < RESERVE_USD - 1e-9:
        return f"Rejected: balance ${s['balance']:.2f}, must keep ${RESERVE_USD:.2f}."
    try:
        pairs = [p for p in get(f"{DEX}/tokens/v1/solana/{ca}")
                 if p["baseToken"]["address"] == ca and float(p.get("priceUsd") or 0) > 0]
        p = max(pairs, key=lambda x: float((x.get("liquidity") or {}).get("usd") or 0))
    except Exception:
        return "No price found, nothing bought."
    symbol = "".join(c for c in p["baseToken"]["symbol"] if c.isalnum() or c in "_$")[:15] or "?"
    s["balance"] -= BUY_USD
    s["open"][ca] = {"ca": ca, "symbol": symbol, "pair": p["pairAddress"],
                     "entry": float(p["priceUsd"]), "last": float(p["priceUsd"]), "time": now}
    save(s)
    say(f"PRACTICE BUY {symbol}: ${BUY_USD:.2f}\nEntry ${float(p['priceUsd']):.10f}\n"
        f"Sells at +{TAKE_PROFIT:.0%}, -{STOP_LOSS:.0%} or after {TIME_STOP // 60} min",
        ("🚨 Panic Sell 100%", "p:" + ca))
    return "Practice buy done."

def close(s, ca, price, why):
    pos = s["open"].pop(ca, None)
    if not pos:
        return "No open position."
    change = price / pos["entry"] - 1
    fees = BUY_USD * COSTS
    net = max(BUY_USD * change - fees, -BUY_USD)
    s["balance"] += BUY_USD + net
    today = time.strftime("%Y-%m-%d", time.gmtime())
    if s["day"] != today:
        s["day"], s["day_pnl"] = today, 0.0
    s["day_pnl"] += net
    save(s)
    log_trade(pos, price, fees, net, why)
    say(f"PRACTICE SELL {pos['symbol']} ({why})\nPrice {change * 100:+.0f}%\n"
        f"Net {net:+.2f} USD\nPretend balance ${s['balance']:.2f}")
    if s["day_pnl"] <= -DAILY_LOSS:
        s["lock_until"] = time.time() + LOCK_HOURS * 3600
        s["day_pnl"] = 0.0
        save(s)
        say(f"Daily loss limit reached. New buys are locked for {LOCK_HOURS} hours.")
    return "Sold."

def price_of(pos):
    """Current price, 0 if the pool has no data, None if the request failed."""
    try:
        for p in get(f"{DEX}/tokens/v1/solana/{pos['ca']}", timeout=5):
            if p["pairAddress"] == pos["pair"]:
                return float(p.get("priceUsd") or 0)
        return 0
    except Exception:
        return None

def check(s):
    for ca, pos in list(s["open"].items()):
        price = price_of(pos)
        age = time.time() - pos["time"]
        if price is None:
            continue
        if not price:
            if age > TIME_STOP + 60:
                close(s, ca, 0, "no market data, counted as total loss")
            continue
        pos["last"] = price
        change = price / pos["entry"] - 1
        if change >= TAKE_PROFIT:
            close(s, ca, price, "take profit")
        elif change <= -STOP_LOSS:
            close(s, ca, price, "stop loss")
        elif age >= TIME_STOP:
            close(s, ca, price, "time stop")

def panic(s, ca):
    pos = s["open"].get(ca)
    if not pos:
        return "Already sold."
    price = price_of(pos)
    return close(s, ca, pos["last"] if price is None else price, "panic sell")

def handle(s, update):
    cb, msg = update.get("callback_query"), update.get("message")
    sender = ((cb or msg or {}).get("from") or {}).get("id")
    if str(sender) != os.environ["ADMIN_USER_ID"]:
        return
    if cb:
        kind, _, ca = cb.get("data", "").partition(":")
        sent_at = (cb.get("message") or {}).get("date", 0)
        if kind == "p":
            answer = panic(s, ca)
        elif kind == "s" and time.time() - sent_at > MAX_ALERT_AGE:
            answer = "This alert is too old."
        elif kind == "s" and ca.isalnum():
            answer = buy(s, ca)
        else:
            answer = "Unknown button."
        try:
            tg("answerCallbackQuery", callback_query_id=cb["id"], text=answer)
        except Exception:
            pass
        if kind == "s" and answer != "Practice buy done.":
            say(answer)
        return
    words = (msg.get("text") or "").split()
    command = words[0].split("@")[0] if words else ""
    if command == "/scalp" and len(words) == 2 and words[1].isalnum():
        answer = buy(s, words[1])
        if answer != "Practice buy done.":
            say(answer)
    elif command == "/positions":
        if not s["open"]:
            say(f"No open positions. Pretend balance ${s['balance']:.2f}")
        for ca, pos in s["open"].items():
            say(f"{pos['symbol']}: {(pos['last'] / pos['entry'] - 1) * 100:+.0f}%, "
                f"{time.time() - pos['time']:.0f}s old", ("🚨 Panic Sell 100%", "p:" + ca))
    elif command == "/kill":
        s["killed"] = True
        save(s)
        for ca in list(s["open"]):
            panic(s, ca)
        say("Emergency stop on. No new buys until /resume.")
    elif command == "/resume":
        s["killed"] = False
        save(s)
        say("Buys allowed again (the daily loss lock still applies).")

def main():
    for name in ("TOKEN", "ADMIN_USER_ID"):
        if not os.environ.get(name):
            raise SystemExit("Set " + name)
    s, offset = load(), 0
    # Throw away old taps so a restart never buys something stale
    old = tg("getUpdates", offset=-1, timeout=0)
    if old:
        offset = old[-1]["update_id"] + 1
    say("Practice scalper is running. No real money is used.")
    last_check = 0
    while True:
        try:
            for u in tg_updates(offset):
                offset = u["update_id"] + 1
                handle(s, u)
            if time.time() - last_check >= POLL:
                last_check = time.time()
                check(s)
        except Exception as e:
            print("error, continuing:", type(e).__name__, str(e)[:200].replace(os.environ["TOKEN"], "***"))
            time.sleep(POLL)

def tg_updates(offset):
    return get(f"https://api.telegram.org/bot{os.environ['TOKEN']}/getUpdates?"
               + urllib.parse.urlencode({"offset": offset, "timeout": 2}))["result"]

if __name__ == "__main__":
    main()
