"""UI handlers for paid (toman) shop."""
from __future__ import annotations

import logging
from modules.ng.paid_shop import (
    PaidShopError,
    PaidShopService,
    PRODUCT_ATOM,
    PRODUCT_COUNTRY,
    PRODUCT_HP2000,
    PRODUCT_HP_FILL,
    PRODUCT_TREASURY,
    TREASURY_MAX,
    TREASURY_MIN,
    TREASURY_TOMAN_PER_UNIT,
    TREASURY_UNIT,
    HP2000_PRICE,
    HP_FILL_PRICE,
    ATOM_PRICE,
    COUNTRY_PRICE,
)

log = logging.getLogger(__name__)


def pshop_home_kb():
    return [
        [("💰 خرید خزانه", "ng:pshop:tre"), ("❤️ جون ۲۰۰۰", "ng:pshop:hp2")],
        [("💉 پر کردن جون", "ng:pshop:hpf"), ("☢️ بمب اتم", "ng:pshop:atom")],
        [("🏳️ کشور شخصی", "ng:pshop:cty")],
        [("🛒 سبد", "ng:pshop:cart"), ("💳 تسویه حساب", "ng:pshop:pay")],
        [("🔙 بازگشت", "ng:v4:more:hub"), ("🏠 خانه", "ng:home")],
    ]


def pshop_home_text():
    return (
        "🛍️ *فروشگاه آیتم پولی*\n"
        "━━━━━━━━━━━━\n"
        "خرید با تومان واقعی (کارت‌به‌کارت / پاکت هدیه)\n"
        "پس از پرداخت، مالک سفارش را بررسی و تحویل می‌دهد.\n\n"
        "حتی بدون کشور می‌توانید سبد بسازید؛ "
        "تحویل خزانه/جون/تجهیزات نیازمند کشور است."
    )


async def handle_pshop_callback(game, pid, data, out, ik, _set_pending, _clear_pending, _get_pending, message=None):
    shop: PaidShopService = game.paid_shop
    parts = data.split(":")
    # ng:pshop:xxx
    action = parts[2] if len(parts) > 2 else "home"

    if action in ("home", ""):
        await out(pshop_home_text(), ik(pshop_home_kb()))
        return True

    if action == "tre":
        await _set_pending(game, pid, "pshop_tre", amount=TREASURY_MIN)
        amt = TREASURY_MIN
        cost = (amt // TREASURY_UNIT) * TREASURY_TOMAN_PER_UNIT
        await out(
            f"💰 خرید خزانه\nحداقل {TREASURY_MIN:,} / حداکثر {TREASURY_MAX:,}\n"
            f"هر ۱ میلیون = {TREASURY_TOMAN_PER_UNIT:,} تومان\n\n"
            f"مقدار: {amt:,}\nهزینه: {cost:,} تومان",
            ik([
                [("➖۱M", "ng:pshop:tre:-1"), ("➕۱M", "ng:pshop:tre:+1")],
                [("➖۱۰M", "ng:pshop:tre:-10"), ("➕۱۰M", "ng:pshop:tre:+10")],
                [("✅ افزودن به سبد", "ng:pshop:tre:add"), ("🔄 ریست", "ng:pshop:tre:rst")],
                [("🔙 فروشگاه", "ng:pshop:home")],
            ]),
        )
        return True

    if action == "tre" or (len(parts) > 3 and parts[2] == "tre"):
        pass

    # treasury subactions: ng:pshop:tre:+1
    if len(parts) >= 4 and parts[2] == "tre":
        sub = parts[3]
        st = await _get_pending(game, pid) or {}
        amt = int(st.get("amount") or TREASURY_MIN) if st.get("kind") == "pshop_tre" else TREASURY_MIN
        if sub == "+1":
            amt = min(TREASURY_MAX, amt + TREASURY_UNIT)
        elif sub == "+10":
            amt = min(TREASURY_MAX, amt + 10 * TREASURY_UNIT)
        elif sub == "-1":
            amt = max(TREASURY_MIN, amt - TREASURY_UNIT)
        elif sub == "-10":
            amt = max(TREASURY_MIN, amt - 10 * TREASURY_UNIT)
        elif sub == "rst":
            amt = TREASURY_MIN
        elif sub == "add":
            try:
                msg = await shop.add_treasury(pid, amt)
                await _clear_pending(game, pid)
                await out(msg + "\n\n" + pshop_home_text(), ik(pshop_home_kb()))
            except PaidShopError as e:
                await out(str(e), ik([[("🔙 فروشگاه", "ng:pshop:home")]]))
            return True
        await _set_pending(game, pid, "pshop_tre", amount=amt)
        cost = (amt // TREASURY_UNIT) * TREASURY_TOMAN_PER_UNIT
        await out(
            f"💰 خرید خزانه\nمقدار: {amt:,}\nهزینه: {cost:,} تومان",
            ik([
                [("➖۱M", "ng:pshop:tre:-1"), ("➕۱M", "ng:pshop:tre:+1")],
                [("➖۱۰M", "ng:pshop:tre:-10"), ("➕۱۰M", "ng:pshop:tre:+10")],
                [("✅ افزودن به سبد", "ng:pshop:tre:add"), ("🔄 ریست", "ng:pshop:tre:rst")],
                [("🔙 فروشگاه", "ng:pshop:home")],
            ]),
        )
        return True

    if action == "hp2":
        try:
            msg = await shop.add_hp2000(pid)
            await out(msg, ik([[("🛒 سبد", "ng:pshop:cart"), ("🔙 فروشگاه", "ng:pshop:home")]]))
        except PaidShopError as e:
            await out(str(e), ik([[("🔙 فروشگاه", "ng:pshop:home")]]))
        return True

    if action == "hpf":
        try:
            msg = await shop.add_hp_fill(pid)
            await out(msg, ik([[("🛒 سبد", "ng:pshop:cart"), ("🔙 فروشگاه", "ng:pshop:home")]]))
        except PaidShopError as e:
            await out(str(e), ik([[("🔙 فروشگاه", "ng:pshop:home")]]))
        return True

    if action == "atom" or (len(parts) >= 4 and parts[2] == "atom"):
        sub = parts[3] if len(parts) >= 4 else "open"
        st = await _get_pending(game, pid) or {}
        qty = int(st.get("qty") or 1) if st.get("kind") == "pshop_atom" else 1
        if sub == "open":
            qty = 1
        elif sub == "+1":
            qty = min(1000, qty + 1)
        elif sub == "+10":
            qty = min(1000, qty + 10)
        elif sub == "-1":
            qty = max(1, qty - 1)
        elif sub == "-10":
            qty = max(1, qty - 10)
        elif sub == "add":
            try:
                msg = await shop.add_atoms(pid, qty)
                await _clear_pending(game, pid)
                await out(msg, ik([[("🛒 سبد", "ng:pshop:cart"), ("🔙 فروشگاه", "ng:pshop:home")]]))
            except PaidShopError as e:
                await out(str(e), ik([[("🔙 فروشگاه", "ng:pshop:home")]]))
            return True
        await _set_pending(game, pid, "pshop_atom", qty=qty)
        await out(
            f"☢️ بمب اتم\nهر عدد: {ATOM_PRICE:,} تومان\nتعداد: {qty}\nجمع: {qty * ATOM_PRICE:,} تومان",
            ik([
                [("➖۱", "ng:pshop:atom:-1"), ("➕۱", "ng:pshop:atom:+1")],
                [("➖۱۰", "ng:pshop:atom:-10"), ("➕۱۰", "ng:pshop:atom:+10")],
                [("✅ افزودن به سبد", "ng:pshop:atom:add")],
                [("🔙 فروشگاه", "ng:pshop:home")],
            ]),
        )
        return True

    if action == "cty":
        await _set_pending(game, pid, "pshop_cty_name")
        await out(
            f"🏳️ کشور شخصی — {COUNTRY_PRICE:,} تومان\n"
            "شامل: نام اختصاصی، رهبر، ۳ اتم رایگان، خزانه بالای ۵۰۰ میلیون\n"
            "(ساخت نهایی دستی توسط مالک پس از تأیید پرداخت)\n\n"
            "نام کشور را بفرستید (۱ تا ۱۶ کاراکتر):",
            ik([[("❌ انصراف", "ng:pshop:home")]]),
        )
        return True

    if action == "cart":
        items = await shop.cart_list(pid)
        rows = []
        for it in items:
            code = it["product_code"]
            rows.append([(f"🗑 حذف {code}", f"ng:pshop:rm:{code}")])
        rows.append([("💳 تسویه", "ng:pshop:pay"), ("🗑 خالی کردن", "ng:pshop:clear")])
        rows.append([("🔙 فروشگاه", "ng:pshop:home")])
        await out(shop.format_cart(items), ik(rows))
        return True

    if action == "rm" and len(parts) >= 4:
        await shop.cart_remove(pid, parts[3])
        items = await shop.cart_list(pid)
        await out(shop.format_cart(items), ik([
            [("💳 تسویه", "ng:pshop:pay")],
            [("🔙 فروشگاه", "ng:pshop:home")],
        ]))
        return True

    if action == "clear":
        await shop.cart_clear(pid)
        await out("سبد خالی شد.", ik(pshop_home_kb()))
        return True

    if action == "pay":
        items = await shop.cart_list(pid)
        if not items:
            await out("سبد خالی است.", ik(pshop_home_kb()))
            return True
        await out(
            shop.format_cart(items) + "\n\nروش پرداخت را انتخاب کنید:",
            ik([
                [("💳 کارت‌به‌کارت", "ng:pshop:method:card")],
                [("🎁 پاکت هدیه", "ng:pshop:method:packet")],
                [("🔙 سبد", "ng:pshop:cart")],
            ]),
        )
        return True

    if action == "method" and len(parts) >= 4:
        method = parts[3]
        try:
            order = await shop.create_order(pid, method)
        except PaidShopError as e:
            await out(str(e), ik(pshop_home_kb()))
            return True
        await _set_pending(game, pid, "pshop_pay", order_id=order["id"], method=method)
        text = shop.payment_text(order)
        if method == "packet":
            kb = [[("✅ پرداخت کردم", f"ng:pshop:paid:{order['id']}")], [("🔙 فروشگاه", "ng:pshop:home")]]
        else:
            kb = [[("✅ پرداخت کردم و ادامه", f"ng:pshop:paid:{order['id']}")], [("🔙 فروشگاه", "ng:pshop:home")]]
        await out(text, ik(kb))
        return True

    if action == "paid" and len(parts) >= 4:
        oid = int(parts[3])
        order = await shop.get_order(oid)
        if not order or int(order["player_id"]) != int(pid):
            await out("سفارش یافت نشد.", ik(pshop_home_kb()))
            return True
        method = order.get("payment_method") or "card"
        if method == "packet":
            order = await shop.mark_awaiting_review(oid, pid)
            await _notify_owner_order(game, order, out)
            await _clear_pending(game, pid)
            await out(
                f"سفارش #{oid} برای بررسی مالک ثبت شد. پس از تأیید، آیتم‌ها اعمال می‌شوند.",
                ik(pshop_home_kb()),
            )
        else:
            await _set_pending(game, pid, "pshop_receipt", order_id=oid)
            await out(
                "📸 لطفاً *عکس رسید واریزی* را همین‌جا ارسال کنید.",
                ik([[("❌ انصراف", "ng:pshop:home")]]),
            )
        return True

    # Owner actions
    if action == "own" and len(parts) >= 5:
        sub = parts[3]
        oid = int(parts[4])
        owner_ok = False
        try:
            if game.owner_id and int(pid) == int(game.owner_id):
                owner_ok = True
            if int(pid) in set(int(x) for x in (getattr(game, "_extra_owner_ids", set()) or set())):
                owner_ok = True
        except Exception:
            pass
        if not owner_ok:
            await out("⛔ فقط مالک.")
            return True
        if sub == "ok":
            try:
                notes = await shop.approve_order(oid, pid)
                order = await shop.get_order(oid)
                try:
                    await game.db  # noop
                    # notify player
                    from bot.ng_ui import _send_private  # may not exist
                except Exception:
                    pass
                await out(notes)
                # try notify player
                try:
                    pl = int(order["player_id"])
                    bot = getattr(game, "_bot_ref", None)
                except Exception:
                    pass
                await _notify_player(game, int(order["player_id"]), notes)
            except PaidShopError as e:
                await out(str(e))
            return True
        if sub == "no":
            await _set_pending(game, pid, "pshop_reject", order_id=oid)
            await out(f"دلیل رد سفارش #{oid} را بنویسید:")
            return True
        if sub == "rcpt":
            order = await shop.get_order(oid)
            fid = order.get("receipt_file_id") if order else None
            if not fid:
                await out("رسیدی ثبت نشده است.")
            else:
                await out(f"file_id رسید سفارش #{oid}:\n`{fid}`\n(از چت با کاربر/فیش ارسال‌شده مشاهده کنید)")
            return True

    await out(pshop_home_text(), ik(pshop_home_kb()))
    return True


async def _notify_owner_order(game, order, out=None):
    shop = game.paid_shop
    pid = int(order["player_id"])
    try:
        pl = await game.db.fetchrow("SELECT username, display_name FROM ng_players WHERE player_id=$1", (pid,))
    except Exception:
        pl = None
    uname = (pl or {}).get("username") if pl else None
    dname = (pl or {}).get("display_name") if pl else None
    label = f"{dname or ''} @{uname} ({pid})".strip() if pl else str(pid)
    text = shop.owner_order_text(order, label)
    oids = set()
    if game.owner_id:
        oids.add(int(game.owner_id))
    for x in getattr(game, "_extra_owner_ids", set()) or set():
        try:
            oids.add(int(x))
        except Exception:
            pass
    bot = getattr(game, "_bot_ref", None)
    kb_rows = [
        [("✅ تأیید", f"ng:pshop:own:ok:{order['id']}"), ("❌ رد", f"ng:pshop:own:no:{order['id']}")],
        [("🖼 رسید", f"ng:pshop:own:rcpt:{order['id']}")],
    ]
    if bot is None:
        log.warning("paid_shop: no bot ref for owner notify")
        return
    from bot.ng_ui import ik
    for oid in oids:
        try:
            try:
                await bot.send_message(oid, text[:3500], components=ik(kb_rows))
            except TypeError:
                try:
                    await bot.send_message(oid, text[:3500], reply_markup=ik(kb_rows))
                except Exception:
                    await bot.send_message(oid, text[:3500])
            fid = order.get("receipt_file_id")
            if fid:
                try:
                    await bot.send_photo(oid, photo=fid, caption=f"رسید سفارش #{order['id']}")
                except Exception:
                    try:
                        await bot.send_message(oid, f"ارسال عکس رسید ناموفق — file_id={fid}")
                    except Exception:
                        pass
        except Exception:
            log.exception("notify owner %s", oid)


async def _notify_player(game, pid, text):
    bot = getattr(game, "_bot_ref", None)
    if not bot:
        return
    try:
        await bot.send_message(int(pid), text[:3500])
    except Exception:
        log.exception("notify player %s", pid)


async def handle_pshop_text(game, pid, text, reply, ik, _set_pending, _clear_pending, _get_pending, message=None):
    """Return True if consumed."""
    st = await _get_pending(game, pid)
    if not st:
        return False
    kind = st.get("kind")
    shop = game.paid_shop
    if kind == "pshop_cty_name":
        name = (text or "").strip()
        if not (1 <= len(name) <= 16):
            await reply(message, "نام کشور ۱ تا ۱۶ کاراکتر.", ik([[("❌ انصراف", "ng:pshop:home")]]))
            return True
        await _set_pending(game, pid, "pshop_cty_leader", country_name=name)
        await reply(message, "نام رهبر را بفرستید (۱ تا ۱۶ کاراکتر):", ik([[("❌ انصراف", "ng:pshop:home")]]))
        return True
    if kind == "pshop_cty_leader":
        leader = (text or "").strip()
        if not (1 <= len(leader) <= 16):
            await reply(message, "نام رهبر ۱ تا ۱۶ کاراکتر.", ik([[("❌ انصراف", "ng:pshop:home")]]))
            return True
        try:
            msg = await shop.add_country(pid, st.get("country_name"), leader)
            await _clear_pending(game, pid)
            await reply(message, msg, ik(pshop_home_kb()))
        except PaidShopError as e:
            await reply(message, str(e), ik(pshop_home_kb()))
        return True
    if kind == "pshop_reject":
        oid = int(st.get("order_id") or 0)
        try:
            order = await shop.reject_order(oid, pid, text)
            await _clear_pending(game, pid)
            await reply(message, f"سفارش #{oid} رد شد.")
            await _notify_player(
                game,
                int(order["player_id"]),
                f"❌ سفارش #{oid} رد شد.\nدلیل: {order.get('reject_reason')}",
            )
        except PaidShopError as e:
            await reply(message, str(e))
        return True
    return False


async def handle_pshop_photo(game, pid, message, reply, ik, _set_pending, _clear_pending, _get_pending):
    st = await _get_pending(game, pid)
    if not st or st.get("kind") != "pshop_receipt":
        return False
    oid = int(st.get("order_id") or 0)
    # extract file_id
    file_id = None
    photos = message.get("photo") if isinstance(message, dict) else getattr(message, "photo", None)
    if photos:
        if isinstance(photos, list) and photos:
            last = photos[-1]
            file_id = last.get("file_id") if isinstance(last, dict) else getattr(last, "file_id", None)
        elif isinstance(photos, dict):
            file_id = photos.get("file_id")
    if not file_id and isinstance(message, dict):
        doc = message.get("document") or {}
        file_id = doc.get("file_id")
    if not file_id:
        await reply(message, "عکس رسید معتبر نیست. دوباره ارسال کنید.")
        return True
    shop = game.paid_shop
    try:
        order = await shop.mark_awaiting_review(oid, pid, receipt_file_id=str(file_id))
        await _clear_pending(game, pid)
        await _notify_owner_order(game, order)
        await reply(
            message,
            f"✅ رسید ثبت شد. سفارش #{oid} برای بررسی مالک ارسال شد.",
            ik(pshop_home_kb()),
        )
    except PaidShopError as e:
        await reply(message, str(e))
    return True
