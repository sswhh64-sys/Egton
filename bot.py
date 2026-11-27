import asyncio, html, logging, os, re, sqlite3
import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import Message

BOT_TOKEN = os.getenv("9144394354:AAHsujr0iLrXBUEzh6uIkYXS5AibURqszi0", "")
TONAPI_KEY = os.getenv("AGE4K67U4SJALLQAAAAHKA2HLMK3QHN457TZXYV5H2UKEB5CR6OYXAX5IA7HW54JCJCSXOQ", "")  # اختياري لكن يُنصح به
STAR_USD = float(os.getenv("STAR_USD", "0.013"))  # سعر تقريبي للنجمة بالدولار
TONAPI = "https://tonapi.io/v2"

logging.basicConfig(level=logging.INFO)
bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

db = sqlite3.connect("bot.db")
db.execute("CREATE TABLE IF NOT EXISTS watches(user_id INT, address TEXT, last_event TEXT, PRIMARY KEY(user_id,address))")
db.execute("CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INT, direction TEXT, price REAL)")
db.commit()

ADDR_RE = re.compile(r"^[A-Za-z0-9_\-:]{40,70}$")
esc = html.escape


async def get_json(url, **kw):
    headers = {"Authorization": f"Bearer {TONAPI_KEY}"} if TONAPI_KEY else {}
    async with aiohttp.ClientSession() as s:
        async with s.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=20), **kw) as r:
            if r.status != 200:
                raise RuntimeError(f"HTTP {r.status}")
            return await r.json()


async def ton_price():
    d = await get_json(f"{TONAPI}/rates", params={"tokens": "ton", "currencies": "usd,eur"})
    p = d["rates"]["TON"]
    return p["prices"]["USD"], p["prices"].get("EUR"), p.get("diff_24h", {}).get("USD")


@dp.message(CommandStart())
@dp.message(Command("help"))
async def start(m: Message):
    await m.answer(
        "👋 <b>بوت TON الشامل</b>\n\n"
        "💰 /price — سعر TON\n"
        "🔄 /convert 10 — TON ↔ دولار ↔ Stars\n"
        "👛 /wallet ‎&lt;عنوان&gt; — الرصيد والهدايا واليوزرات\n"
        "👀 /watch ‎&lt;عنوان&gt; — إشعار عند أي حركة\n"
        "🛑 /unwatch ‎&lt;عنوان&gt; — إيقاف المراقبة\n"
        "📋 /watchlist — محافظك المراقبة\n"
        "🔔 /alert above 3.5 — تنبيه سعر (above/below)\n"
        "🗑 /alerts — عرض/حذف التنبيهات\n"
        "🏷 /username ‎&lt;اسم&gt; — حالة يوزر في Fragment"
    )


@dp.message(Command("price"))
async def price(m: Message):
    try:
        usd, eur, diff = await ton_price()
        await m.answer(f"💎 <b>TON</b>\n${usd:,.3f}  |  €{eur:,.3f}\nالتغير 24س: {esc(str(diff))}")
    except Exception as e:
        await m.answer(f"تعذر جلب السعر ({esc(str(e))})")


@dp.message(Command("convert"))
async def convert(m: Message):
    parts = (m.text or "").split()
    try:
        amount = float(parts[1])
    except Exception:
        return await m.answer("الاستخدام: /convert 10 (يعني 10 TON)")
    try:
        usd, _, _ = await ton_price()
    except Exception as e:
        return await m.answer(f"تعذر جلب السعر ({esc(str(e))})")
    val = amount * usd
    await m.answer(
        f"{amount:g} TON = <b>${val:,.2f}</b> ≈ <b>{val / STAR_USD:,.0f} ⭐</b>\n"
        f"<i>سعر النجمة تقريبي (${STAR_USD})</i>"
    )


async def wallet_report(addr):
    acc = await get_json(f"{TONAPI}/accounts/{addr}")
    bal = int(acc.get("balance", 0)) / 1e9
    usd, _, _ = await ton_price()
    lines = [f"👛 <b>{esc(acc.get('name') or addr[:6] + '…' + addr[-6:])}</b>",
             f"الرصيد: <b>{bal:,.3f} TON</b> (≈ ${bal * usd:,.2f})"]
    try:
        nfts = (await get_json(f"{TONAPI}/accounts/{addr}/nfts", params={"limit": 200}))["nft_items"]
    except Exception:
        nfts = []
    groups = {}
    for n in nfts:
        name = (n.get("collection") or {}).get("name") or "NFT"
        groups.setdefault(name, []).append((n.get("metadata") or {}).get("name") or "?")
    if groups:
        lines.append(f"\n🎁 <b>الأصول ({len(nfts)})</b>")
        for g, items in sorted(groups.items(), key=lambda x: -len(x[1]))[:15]:
            tag = "🏷" if "Usernames" in g else "📞" if "Numbers" in g else "🎁"
            sample = "، ".join(esc(i) for i in items[:3])
            lines.append(f"{tag} {esc(g)} × {len(items)}: {sample}")
    return "\n".join(lines)


@dp.message(Command("wallet"))
async def wallet(m: Message):
    parts = (m.text or "").split()
    if len(parts) < 2 or not ADDR_RE.match(parts[1]):
        return await m.answer("الاستخدام: /wallet ‎&lt;عنوان المحفظة&gt;")
    try:
        await m.answer(await wallet_report(parts[1]))
    except Exception as e:
        await m.answer(f"تعذر قراءة المحفظة ({esc(str(e))})")


@dp.message(Command("watch"))
async def watch(m: Message):
    parts = (m.text or "").split()
    if len(parts) < 2 or not ADDR_RE.match(parts[1]):
        return await m.answer("الاستخدام: /watch ‎&lt;عنوان المحفظة&gt;")
    addr = parts[1]
    try:
        ev = (await get_json(f"{TONAPI}/accounts/{addr}/events", params={"limit": 1}))["events"]
    except Exception as e:
        return await m.answer(f"عنوان غير صالح أو خطأ ({esc(str(e))})")
    last = ev[0]["event_id"] if ev else ""
    db.execute("INSERT OR REPLACE INTO watches VALUES(?,?,?)", (m.from_user.id, addr, last))
    db.commit()
    await m.answer("✅ بدأت مراقبة المحفظة وسأرسل لك أي حركة جديدة.")


@dp.message(Command("unwatch"))
async def unwatch(m: Message):
    parts = (m.text or "").split()
    if len(parts) < 2:
        return await m.answer("الاستخدام: /unwatch ‎&lt;عنوان&gt;")
    db.execute("DELETE FROM watches WHERE user_id=? AND address=?", (m.from_user.id, parts[1]))
    db.commit()
    await m.answer("تم الإيقاف.")


@dp.message(Command("watchlist"))
async def watchlist(m: Message):
    rows = db.execute("SELECT address FROM watches WHERE user_id=?", (m.from_user.id,)).fetchall()
    await m.answer("\n".join(f"• <code>{esc(r[0])}</code>" for r in rows) or "لا توجد محافظ مراقبة.")


@dp.message(Command("alert"))
async def alert(m: Message):
    parts = (m.text or "").split()
    try:
        direction, target = parts[1].lower(), float(parts[2])
        assert direction in ("above", "below")
    except Exception:
        return await m.answer("الاستخدام: /alert above 3.5 أو /alert below 2.8")
    db.execute("INSERT INTO alerts(user_id,direction,price) VALUES(?,?,?)", (m.from_user.id, direction, target))
    db.commit()
    await m.answer(f"🔔 سأنبهك عندما يصبح TON {'أعلى' if direction == 'above' else 'أقل'} من ${target:g}")


@dp.message(Command("alerts"))
async def alerts(m: Message):
    parts = (m.text or "").split()
    if len(parts) > 1 and parts[1] == "clear":
        db.execute("DELETE FROM alerts WHERE user_id=?", (m.from_user.id,))
        db.commit()
        return await m.answer("تم حذف كل التنبيهات.")
    rows = db.execute("SELECT direction, price FROM alerts WHERE user_id=?", (m.from_user.id,)).fetchall()
    txt = "\n".join(f"• {d} ${p:g}" for d, p in rows) or "لا توجد تنبيهات."
    await m.answer(txt + "\n\nللحذف: /alerts clear")


@dp.message(Command("username"))
async def username(m: Message):
    parts = (m.text or "").split()
    if len(parts) < 2:
        return await m.answer("الاستخدام: /username ‎&lt;اسم&gt;")
    name = parts[1].lstrip("@").lower()
    if not re.match(r"^[a-z0-9_]{4,32}$", name):
        return await m.answer("اسم غير صالح.")
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(f"https://fragment.com/username/{name}",
                             headers={"User-Agent": "Mozilla/5.0"},
                             timeout=aiohttp.ClientTimeout(total=20)) as r:
                page = await r.text()
        st = re.search(r'tm-status-\w+">([^<]+)<', page)
        pr = re.search(r'icon-ton">([\d,\.]+)<', page)
        status = st.group(1).strip() if st else "غير معروف"
        out = f"🏷 <b>@{name}</b>\nالحالة: {esc(status)}"
        if pr:
            out += f"\nالسعر: {esc(pr.group(1))} TON"
        out += f"\nhttps://fragment.com/username/{name}"
        await m.answer(out)
    except Exception as e:
        await m.answer(f"تعذر الفحص ({esc(str(e))})")


# ---------- مهام الخلفية ----------
async def watch_loop():
    while True:
        try:
            for uid, addr, last in db.execute("SELECT user_id,address,last_event FROM watches").fetchall():
                evs = (await get_json(f"{TONAPI}/accounts/{addr}/events", params={"limit": 5}))["events"]
                new = []
                for e in evs:
                    if e["event_id"] == last:
                        break
                    new.append(e)
                if new:
                    db.execute("UPDATE watches SET last_event=? WHERE user_id=? AND address=?",
                               (new[0]["event_id"], uid, addr))
                    db.commit()
                    for e in reversed(new):
                        desc = "، ".join((a.get("simple_preview") or {}).get("description", a["type"])
                                         for a in e.get("actions", [])) or "حركة جديدة"
                        await bot.send_message(
                            uid, f"🔔 <code>{esc(addr[:6])}…{esc(addr[-6:])}</code>\n{esc(desc)}\n"
                                 f"https://tonviewer.com/transaction/{e['event_id']}")
                await asyncio.sleep(1)
        except Exception as ex:
            logging.warning("watch_loop: %s", ex)
        await asyncio.sleep(45)


async def alert_loop():
    while True:
        try:
            usd, _, _ = await ton_price()
            for aid, uid, d, p in db.execute("SELECT id,user_id,direction,price FROM alerts").fetchall():
                if (d == "above" and usd >= p) or (d == "below" and usd <= p):
                    await bot.send_message(uid, f"🔔 TON الآن <b>${usd:,.3f}</b> ({'أعلى' if d == 'above' else 'أقل'} من ${p:g})")
                    db.execute("DELETE FROM alerts WHERE id=?", (aid,))
                    db.commit()
        except Exception as ex:
            logging.warning("alert_loop: %s", ex)
        await asyncio.sleep(60)


async def main():
    asyncio.create_task(watch_loop())
    asyncio.create_task(alert_loop())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
