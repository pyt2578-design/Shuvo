"""
╔══════════════════════════════════════════════════════════╗
║         ADVANCED QUOTEX SIGNAL BOT  v3.0                ║
║         Telegram Channel Auto Signal System             ║
║         WIN/LOSS Sticker Support                        ║
╚══════════════════════════════════════════════════════════╝
"""

import requests
import asyncio
import sqlite3
import time
import logging
import concurrent.futures

from datetime import datetime, timedelta
from telegram import Bot
from telegram.error import NetworkError, TelegramError
from telegram.request import HTTPXRequest

# ══════════════════════════════════════════════════════════
#  LOGGING SETUP
# ══════════════════════════════════════════════════════════

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.FileHandler("bot.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

# ══════════════════════════════════════════════════════════
#  ⚙️  SETTINGS — শুধু এই সেকশন এডিট করুন
# ══════════════════════════════════════════════════════════

BOT_TOKEN   = "8775889620:AAGfpU7M4wyTp0q-gC3y9itJaIBSRHERvsQ"       # BotFather থেকে নেওয়া টোকেন
CHANNEL_ID  = "@shuvoooooo"    # চ্যানেল username যেমন @mysignals
                                          # অথবা numeric ID যেমন -1001234567890

# ══ স্টিকার ══
# Telegram স্টিকার file_id — নিজের পছন্দের স্টিকার সেট করুন
# কিভাবে file_id পাবেন: বটকে কোনো স্টিকার পাঠান, /getsticker কমান্ড দিন
WIN_STICKER_ID  = "CAACAgUAAxkBAAEROA1qBwABRWryK-KoJEcT6xU2g93Y8TMAAqQVAAJ-omFVxCz65gVGmb47BA"   # জয়ের স্টিকার file_id
LOSS_STICKER_ID = "CAACAgUAAxkBAAEROAtqBwABOJCIhFhfbVhTbdJoUzIWkt8AAqkVAALX7mFVutuTxm3GV8E7BA"   # হারের স্টিকার file_id

# ══ ট্রেডিং পেয়ার ══
PAIRS = [
    "BTCUSDT",
    "ETHUSDT",
    "BNBUSDT",
    "SOLUSDT",
    "XRPUSDT",
    "ADAUSDT",
    "DOGEUSDT",
]

# ══ স্ক্যান সেটিংস ══
TIMEFRAME       = "1m"    # 1m, 3m, 5m
LIMIT           = 150     # ক্যান্ডেল সংখ্যা
SIGNAL_COOLDOWN = 90      # সেকেন্ড (একই পেয়ারে পরবর্তী সিগনাল)
SCAN_INTERVAL   = 60      # সেকেন্ড (স্ক্যান ফ্রিকোয়েন্সি)
MAX_THREADS     = 30

# ══ মার্টিঙ্গেল ══
BASE_AMOUNT     = 1       # বেস ট্রেড অ্যামাউন্ট ($)

# ══════════════════════════════════════════════════════════
#  TELEGRAM BOT INIT
# ══════════════════════════════════════════════════════════

_request = HTTPXRequest(
    connect_timeout=60,
    read_timeout=60,
    write_timeout=60,
    pool_timeout=60,
)

bot = Bot(token=BOT_TOKEN, request=_request)

executor = concurrent.futures.ThreadPoolExecutor(max_workers=MAX_THREADS)

# ══════════════════════════════════════════════════════════
#  DATABASE
# ══════════════════════════════════════════════════════════

conn = sqlite3.connect("signals.db", check_same_thread=False)
conn.execute("PRAGMA journal_mode=WAL")
conn.commit()

conn.executescript("""
    CREATE TABLE IF NOT EXISTS signals (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        pair        TEXT    NOT NULL,
        signal      TEXT    NOT NULL,
        confidence  INTEGER NOT NULL,
        result      TEXT    DEFAULT 'PENDING',
        entry_price REAL,
        close_price REAL,
        time        TEXT,
        message_id  INTEGER
    );

    CREATE TABLE IF NOT EXISTS stats (
        id            INTEGER PRIMARY KEY,
        total_profit  REAL    DEFAULT 0,
        total_win     INTEGER DEFAULT 0,
        total_loss    INTEGER DEFAULT 0
    );

    INSERT OR IGNORE INTO stats (id) VALUES (1);
""")
conn.commit()

# ══════════════════════════════════════════════════════════
#  MARTINGALE STATE
# ══════════════════════════════════════════════════════════

martingale_step = 0


def get_martingale_amount() -> float:
    return BASE_AMOUNT * (2 ** martingale_step)


def reset_martingale():
    global martingale_step
    martingale_step = 0


def increase_martingale():
    global martingale_step
    martingale_step += 1

# ══════════════════════════════════════════════════════════
#  TELEGRAM HELPERS
# ══════════════════════════════════════════════════════════

async def safe_send_message(text: str, reply_to: int = None) -> object:
    """রিট্রাই সহ টেলিগ্রাম মেসেজ পাঠায়।"""
    for attempt in range(1, 6):
        try:
            kwargs = {"chat_id": CHANNEL_ID, "text": text, "parse_mode": "HTML"}
            if reply_to:
                kwargs["reply_to_message_id"] = reply_to
            sent = await bot.send_message(**kwargs)
            return sent
        except NetworkError as e:
            log.warning(f"Network Error (attempt {attempt}/5): {e}")
            await asyncio.sleep(5 * attempt)
        except TelegramError as e:
            log.error(f"Telegram Error: {e}")
            return None
    return None


async def safe_send_sticker(sticker_id: str, reply_to: int = None) -> None:
    """স্টিকার পাঠায়।"""
    if not sticker_id or sticker_id.startswith("CAACAgIAAxkBAAIBsWV..."):
        log.warning("স্টিকার ID সেট করা নেই — স্টিকার স্কিপ করা হলো।")
        return
    for attempt in range(1, 4):
        try:
            kwargs = {"chat_id": CHANNEL_ID, "sticker": sticker_id}
            if reply_to:
                kwargs["reply_to_message_id"] = reply_to
            await bot.send_sticker(**kwargs)
            return
        except NetworkError as e:
            log.warning(f"Sticker Network Error (attempt {attempt}/3): {e}")
            await asyncio.sleep(5)
        except TelegramError as e:
            log.error(f"Sticker Error: {e}")
            return

# ══════════════════════════════════════════════════════════
#  MARKET DATA
# ══════════════════════════════════════════════════════════

def get_market_data(symbol: str):
    """Binance থেকে OHLC ডেটা আনে।"""
    try:
        url = (
            "https://api.binance.com/api/v3/klines"
            f"?symbol={symbol}&interval={TIMEFRAME}&limit={LIMIT}"
        )
        resp = requests.get(url, timeout=20)
        resp.raise_for_status()
        data = resp.json()

        opens, highs, lows, closes, volumes = [], [], [], [], []
        for c in data:
            opens.append(float(c[1]))
            highs.append(float(c[2]))
            lows.append(float(c[3]))
            closes.append(float(c[4]))
            volumes.append(float(c[5]))

        return opens, highs, lows, closes, volumes

    except Exception as e:
        log.error(f"Market Data Error [{symbol}]: {e}")
        return [], [], [], [], []

# ══════════════════════════════════════════════════════════
#  TECHNICAL INDICATORS
# ══════════════════════════════════════════════════════════

def calc_ema(prices: list, period: int) -> float:
    if len(prices) < period:
        return 0.0
    k = 2 / (period + 1)
    val = sum(prices[:period]) / period
    for p in prices[period:]:
        val = (p - val) * k + val
    return val


def calc_rsi(prices: list, period: int = 14) -> float:
    if len(prices) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, period + 1):
        d = prices[-i] - prices[-i - 1]
        (gains if d >= 0 else losses).append(abs(d))
    avg_gain = sum(gains) / period if gains else 0.01
    avg_loss = sum(losses) / period if losses else 0.01
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def calc_macd(prices: list) -> tuple:
    fast  = calc_ema(prices, 12)
    slow  = calc_ema(prices, 26)
    macd  = fast - slow
    # Signal line approximation (EMA9 of last MACD values)
    signal = calc_ema(prices[-30:], 9) if len(prices) >= 30 else macd
    return macd, macd - signal   # macd, histogram


def calc_stochastic(prices: list, period: int = 14) -> float:
    if len(prices) < period:
        return 50.0
    hi = max(prices[-period:])
    lo = min(prices[-period:])
    if hi == lo:
        return 50.0
    return ((prices[-1] - lo) / (hi - lo)) * 100


def calc_momentum(prices: list, period: int = 10) -> float:
    if len(prices) < period:
        return 0.0
    return prices[-1] - prices[-period]


def calc_atr(highs: list, lows: list, closes: list, period: int = 14) -> float:
    """Average True Range — ভোলাটিলিটি মাপে।"""
    if len(closes) < period + 1:
        return 0.0
    trs = []
    for i in range(-period, 0):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1])
        )
        trs.append(tr)
    return sum(trs) / period


def calc_volume_spike(volumes: list) -> bool:
    """ভলিউম স্পাইক আছে কিনা চেক করে।"""
    if len(volumes) < 20:
        return False
    avg_vol = sum(volumes[-20:-1]) / 19
    return volumes[-1] > avg_vol * 1.5


def support_resistance(highs: list, lows: list) -> tuple:
    if len(highs) < 20:
        return 0.0, 0.0
    return min(lows[-20:]), max(highs[-20:])


def candle_pattern(opens, closes, highs, lows) -> str:
    if not opens:
        return "NONE"
    body = abs(closes[-1] - opens[-1])
    wick = highs[-1] - lows[-1]
    if body == 0:
        return "DOJI"
    if closes[-1] > opens[-1] and wick > body * 2:
        return "BULLISH"
    if opens[-1] > closes[-1] and wick > body * 2:
        return "BEARISH"
    # Engulfing pattern
    if len(closes) >= 2:
        prev_body = abs(closes[-2] - opens[-2])
        if closes[-1] > opens[-1] and closes[-1] > opens[-2] and opens[-1] < closes[-2] and body > prev_body:
            return "BULL_ENGULF"
        if opens[-1] > closes[-1] and opens[-1] > closes[-2] and closes[-1] < opens[-2] and body > prev_body:
            return "BEAR_ENGULF"
    return "NONE"

# ══════════════════════════════════════════════════════════
#  SIGNAL ANALYSIS
# ══════════════════════════════════════════════════════════

def analyze_pair(pair: str) -> dict | None:
    opens, highs, lows, closes, volumes = get_market_data(pair)

    if len(closes) < 50:
        return None

    price = closes[-1]

    # ── Indicators ──
    ema9  = calc_ema(closes, 9)
    ema21 = calc_ema(closes, 21)
    ema50 = calc_ema(closes, 50)

    rsi_val   = calc_rsi(closes)
    macd_val, macd_hist = calc_macd(closes)
    stoch_val = calc_stochastic(closes)
    mom_val   = calc_momentum(closes)
    atr_val   = calc_atr(highs, lows, closes)
    vol_spike = calc_volume_spike(volumes)
    support, resistance = support_resistance(highs, lows)
    pattern = candle_pattern(opens, closes, highs, lows)

    # ── Trend Strength Filter ──
    trend_pct = (abs(ema9 - ema21) / price) * 100
    if trend_pct < 0.03:
        return None

    # ── Scoring ──
    buy_score  = 0
    sell_score = 0

    # EMA alignment
    if ema9 > ema21 > ema50:
        buy_score += 2
    elif ema9 < ema21 < ema50:
        sell_score += 2
    elif ema9 > ema21:
        buy_score += 1
    elif ema9 < ema21:
        sell_score += 1

    # RSI
    if rsi_val < 30:
        buy_score += 2
    elif rsi_val < 40:
        buy_score += 1
    elif rsi_val > 70:
        sell_score += 2
    elif rsi_val > 60:
        sell_score += 1

    # MACD
    if macd_val > 0 and macd_hist > 0:
        buy_score += 2
    elif macd_val > 0:
        buy_score += 1
    elif macd_val < 0 and macd_hist < 0:
        sell_score += 2
    elif macd_val < 0:
        sell_score += 1

    # Stochastic
    if stoch_val < 20:
        buy_score += 2
    elif stoch_val < 40:
        buy_score += 1
    elif stoch_val > 80:
        sell_score += 2
    elif stoch_val > 60:
        sell_score += 1

    # Momentum
    if mom_val > 0:
        buy_score += 1
    elif mom_val < 0:
        sell_score += 1

    # Volume spike bonus
    if vol_spike:
        if buy_score > sell_score:
            buy_score += 1
        elif sell_score > buy_score:
            sell_score += 1

    # Candle pattern
    if pattern in ("BULLISH", "BULL_ENGULF"):
        buy_score += 2 if pattern == "BULL_ENGULF" else 1
    elif pattern in ("BEARISH", "BEAR_ENGULF"):
        sell_score += 2 if pattern == "BEAR_ENGULF" else 1

    # Support/Resistance proximity
    sr_range = resistance - support
    if sr_range > 0:
        pos = (price - support) / sr_range
        if pos < 0.15:
            buy_score += 1   # কাছে support-এ
        elif pos > 0.85:
            sell_score += 1  # কাছে resistance-এ

    # ── Signal Decision (মিনিমাম স্কোর ৬) ──
    max_score = 13  # সর্বোচ্চ সম্ভাব্য স্কোর

    if buy_score >= 6 and buy_score > sell_score:
        signal = "BUY"
        confidence = min(95, int((buy_score / max_score) * 100))
    elif sell_score >= 6 and sell_score > buy_score:
        signal = "SELL"
        confidence = min(95, int((sell_score / max_score) * 100))
    else:
        return None

    return {
        "pair"       : pair,
        "signal"     : signal,
        "confidence" : confidence,
        "rsi"        : round(rsi_val, 1),
        "stoch"      : round(stoch_val, 1),
        "macd"       : round(macd_val, 6),
        "momentum"   : round(mom_val, 4),
        "atr"        : round(atr_val, 4),
        "pattern"    : pattern,
        "vol_spike"  : vol_spike,
        "support"    : round(support, 4),
        "resistance" : round(resistance, 4),
        "price"      : price,
        "ema9"       : round(ema9, 4),
        "ema21"      : round(ema21, 4),
    }

# ══════════════════════════════════════════════════════════
#  DATABASE HELPERS
# ══════════════════════════════════════════════════════════

def db_save_signal(pair, signal, confidence, price) -> int:
    c = conn.cursor()
    c.execute(
        "INSERT INTO signals (pair, signal, confidence, result, entry_price, time) "
        "VALUES (?, ?, ?, 'PENDING', ?, ?)",
        (pair, signal, confidence, price, str(datetime.now()))
    )
    conn.commit()
    return c.lastrowid


def db_update_message_id(signal_id, message_id):
    conn.execute(
        "UPDATE signals SET message_id=? WHERE id=?",
        (message_id, signal_id)
    )
    conn.commit()


def db_update_result(signal_id, result, close_price):
    conn.execute(
        "UPDATE signals SET result=?, close_price=? WHERE id=?",
        (result, close_price, signal_id)
    )
    conn.commit()


def db_update_profit(result: str):
    global martingale_step
    if result == "WIN":
        conn.execute(
            "UPDATE stats SET total_profit=total_profit+0.85, total_win=total_win+1 WHERE id=1"
        )
        reset_martingale()
    else:
        conn.execute(
            "UPDATE stats SET total_profit=total_profit-1, total_loss=total_loss+1 WHERE id=1"
        )
        increase_martingale()
    conn.commit()


def db_get_stats() -> dict:
    row = conn.execute(
        "SELECT total_profit, total_win, total_loss FROM stats WHERE id=1"
    ).fetchone()
    wins, losses = row[1], row[2]
    total = wins + losses
    win_rate = round((wins / total) * 100, 1) if total > 0 else 0.0
    return {
        "profit"   : round(row[0], 2),
        "wins"     : wins,
        "losses"   : losses,
        "total"    : total,
        "win_rate" : win_rate,
    }

# ══════════════════════════════════════════════════════════
#  MESSAGE FORMATTERS
# ══════════════════════════════════════════════════════════

def _signal_emoji(signal: str) -> str:
    return "🟢" if signal == "BUY" else "🔴"


def _confidence_bar(confidence: int) -> str:
    filled = round(confidence / 10)
    return "█" * filled + "░" * (10 - filled)


def format_signal_message(data: dict, signal_id: int, amount: float) -> str:
    sig  = data['signal']
    emoji = _signal_emoji(sig)
    bar  = _confidence_bar(data['confidence'])
    stats = db_get_stats()

    entry_time = datetime.now() + timedelta(minutes=1)
    entry_str  = entry_time.strftime("%I:%M %p")
    candle_str = entry_time.strftime("%H:%M")

    vol_tag = "⚡ <b>VOLUME SPIKE</b>" if data['vol_spike'] else ""
    pattern_map = {
        "BULLISH"    : "🕯 Bullish Wick",
        "BEARISH"    : "🕯 Bearish Wick",
        "BULL_ENGULF": "🕯 Bull Engulfing",
        "BEAR_ENGULF": "🕯 Bear Engulfing",
        "DOJI"       : "🕯 Doji",
        "NONE"       : "—",
    }
    pattern_str = pattern_map.get(data['pattern'], data['pattern'])

    return (
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 <b>QUOTEX SIGNAL</b>  •  #{signal_id}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"{emoji} <b>Direction :</b>  <b>{sig}</b>\n"
        f"💹 <b>Pair      :</b>  {data['pair']}\n"
        f"💵 <b>Price     :</b>  {data['price']}\n\n"
        f"🎯 <b>Confidence:</b>  {data['confidence']}%\n"
        f"    <code>[{bar}]</code>\n\n"
        f"── Indicators ──────────\n"
        f"📈 RSI        :  {data['rsi']}\n"
        f"📉 Stochastic :  {data['stoch']}\n"
        f"⚡ MACD       :  {data['macd']}\n"
        f"🔄 Momentum   :  {data['momentum']}\n"
        f"📐 ATR        :  {data['atr']}\n\n"
        f"── Levels ──────────────\n"
        f"🟢 Support    :  {data['support']}\n"
        f"🔴 Resistance :  {data['resistance']}\n"
        f"📊 EMA 9/21   :  {data['ema9']} / {data['ema21']}\n\n"
        f"── Pattern ─────────────\n"
        f"{pattern_str}\n"
        f"{vol_tag}\n\n"
        f"── Trade Info ──────────\n"
        f"⏰ Timeframe  :  1 Minute\n"
        f"🕒 Entry Time :  {entry_str}\n"
        f"🕯 Entry Candle: {candle_str}\n"
        f"💰 Amount     :  ${amount:.2f}  (Martingale Step {martingale_step})\n\n"
        f"── Stats ───────────────\n"
        f"🏆 Wins       :  {stats['wins']}\n"
        f"❌ Losses     :  {stats['losses']}\n"
        f"📊 Win Rate   :  {stats['win_rate']}%\n"
        f"💰 Total P/L  :  ${stats['profit']}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━"
    )


def format_result_message(
    signal_id, pair, signal, entry, close, result, stats
) -> str:
    if result == "WIN":
        icon  = "✅"
        title = "SIGNAL WIN"
        diff  = f"+{round(((close - entry) / entry) * 100, 3)}%" if signal == "BUY" else f"+{round(((entry - close) / entry) * 100, 3)}%"
    else:
        icon  = "❌"
        title = "SIGNAL LOSS"
        diff  = f"{round(((close - entry) / entry) * 100, 3)}%"

    return (
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{icon} <b>{title}</b>  •  #{signal_id}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"💹 <b>Pair     :</b>  {pair}\n"
        f"📈 <b>Signal   :</b>  {signal}\n"
        f"📍 <b>Entry    :</b>  {entry}\n"
        f"📍 <b>Close    :</b>  {close}\n"
        f"📊 <b>Change   :</b>  {diff}\n\n"
        f"── Updated Stats ───────\n"
        f"🏆 Wins      :  {stats['wins']}\n"
        f"❌ Losses    :  {stats['losses']}\n"
        f"📊 Win Rate  :  {stats['win_rate']}%\n"
        f"💰 Total P/L :  ${stats['profit']}\n"
        f"🎲 Martingale: Step {martingale_step}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━"
    )

# ══════════════════════════════════════════════════════════
#  RESULT CHECKER  (Thread Pool এ চলে)
# ══════════════════════════════════════════════════════════

def check_result_thread(signal_id, pair, signal, entry_price, message_id):
    """পরবর্তী ক্যান্ডেল ক্লোজ হওয়া পর্যন্ত অপেক্ষা করে রেজাল্ট চেক করে।"""
    try:
        now = datetime.now()
        wait = (60 - now.second) + 2
        log.info(f"[{pair}] Result check in {wait}s ...")
        time.sleep(wait)

        url = (
            f"https://api.binance.com/api/v3/klines"
            f"?symbol={pair}&interval=1m&limit=1"
        )
        resp  = requests.get(url, timeout=20)
        close_price = float(resp.json()[0][4])

        result = "LOSS"
        if signal == "BUY"  and close_price > entry_price:
            result = "WIN"
        elif signal == "SELL" and close_price < entry_price:
            result = "WIN"

        db_update_result(signal_id, result, close_price)
        db_update_profit(result)

        stats = db_get_stats()
        text  = format_result_message(
            signal_id, pair, signal,
            entry_price, close_price, result, stats
        )

        # ── New event loop for async calls inside thread ──
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def _send():
            sent = await safe_send_message(text, reply_to=message_id)
            sticker_id = WIN_STICKER_ID if result == "WIN" else LOSS_STICKER_ID
            if sent:
                await safe_send_sticker(sticker_id, reply_to=sent.message_id)
            else:
                await safe_send_sticker(sticker_id)

        loop.run_until_complete(_send())
        loop.close()

        log.info(f"[{pair}] Signal #{signal_id} → {result}")

    except Exception as e:
        log.error(f"Result Thread Error [{pair}]: {e}")

# ══════════════════════════════════════════════════════════
#  SEND SIGNAL
# ══════════════════════════════════════════════════════════

async def send_signal(data: dict, signal_id: int):
    amount  = get_martingale_amount()
    message = format_signal_message(data, signal_id, amount)
    sent    = await safe_send_message(message)

    if sent is None:
        log.error(f"Signal #{signal_id} পাঠানো যায়নি।")
        return

    db_update_message_id(signal_id, sent.message_id)

    # Background thread-এ result check শুরু
    executor.submit(
        check_result_thread,
        signal_id,
        data['pair'],
        data['signal'],
        data['price'],
        sent.message_id,
    )

# ══════════════════════════════════════════════════════════
#  STARTUP & DASHBOARD
# ══════════════════════════════════════════════════════════

async def send_startup_message():
    stats = db_get_stats()
    msg = (
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "🤖 <b>QUOTEX SIGNAL BOT v3.0</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "✅ Status     : <b>ACTIVE</b>\n"
        f"📡 Pairs      : {len(PAIRS)} pairs\n"
        f"⏱ Timeframe  : {TIMEFRAME}\n"
        f"🔄 Scan Every : {SCAN_INTERVAL}s\n"
        f"⏳ Cooldown   : {SIGNAL_COOLDOWN}s\n\n"
        "── Session Stats ───────\n"
        f"🏆 Wins      : {stats['wins']}\n"
        f"❌ Losses    : {stats['losses']}\n"
        f"📊 Win Rate  : {stats['win_rate']}%\n"
        f"💰 Total P/L : ${stats['profit']}\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "🔥 <b>LIVE SIGNAL ENGINE STARTED</b>"
    )
    await safe_send_message(msg)


def print_dashboard():
    stats = db_get_stats()
    total_signals = conn.execute(
        "SELECT COUNT(*) FROM signals"
    ).fetchone()[0]
    print(
        f"\n{'═'*45}\n"
        f"  📊 DASHBOARD\n"
        f"{'═'*45}\n"
        f"  Total Signals : {total_signals}\n"
        f"  Wins          : {stats['wins']}\n"
        f"  Losses        : {stats['losses']}\n"
        f"  Win Rate      : {stats['win_rate']}%\n"
        f"  Total P/L     : ${stats['profit']}\n"
        f"  Martingale    : Step {martingale_step} (${get_martingale_amount():.2f})\n"
        f"{'═'*45}\n"
    )

# ══════════════════════════════════════════════════════════
#  MAIN LOOP
# ══════════════════════════════════════════════════════════

async def main():
    log.info("Bot starting...")
    await send_startup_message()

    last_signal_time      = {}
    last_signal_direction = {}

    while True:
        try:
            for pair in PAIRS:
                result = analyze_pair(pair)

                if result is None:
                    log.info(f"No signal: {pair}")
                    continue

                now       = time.time()
                last_time = last_signal_time.get(pair, 0)
                last_dir  = last_signal_direction.get(pair)

                cooldown_ok   = (now - last_time) >= SIGNAL_COOLDOWN
                direction_ok  = result['signal'] != last_dir

                if cooldown_ok and direction_ok:
                    signal_id = db_save_signal(
                        pair,
                        result['signal'],
                        result['confidence'],
                        result['price'],
                    )
                    await send_signal(result, signal_id)

                    last_signal_time[pair]      = now
                    last_signal_direction[pair] = result['signal']

                    log.info(
                        f"Signal Sent → {pair} "
                        f"{result['signal']} "
                        f"({result['confidence']}%)"
                    )
                else:
                    reason = "cooldown" if not cooldown_ok else "same direction"
                    log.info(f"Skipped [{reason}]: {pair}")

            print_dashboard()

        except Exception as e:
            log.error(f"Main Loop Error: {e}")

        await asyncio.sleep(SCAN_INTERVAL)


# ══════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════

if __name__ == "__main__":
    asyncio.run(main())
