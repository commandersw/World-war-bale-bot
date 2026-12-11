"""Paid (toman) item shop for World War — cart, checkout, owner review, fulfillment."""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

log = logging.getLogger(__name__)

# Pricing (toman)
TREASURY_UNIT = 1_000_000  # 1M treasury
TREASURY_TOMAN_PER_UNIT = 2_000  # 2000t per 1M
TREASURY_MIN = 1_000_000
TREASURY_MAX = 10_000_000_000
HP2000_PRICE = 5_000
HP_FILL_PRICE = 3_000
ATOM_PRICE = 1_500
COUNTRY_PRICE = 15_000
ATOM_ITEM_CODE = "nuke_bomb"

CARD_NUMBER = "6219861958356742"
CARD_HOLDER = "آرتین گلستانی"
PACKET_USERNAME = "commander04"

STATUS_PENDING_PAYMENT = "pending_payment"
STATUS_AWAITING_REVIEW = "awaiting_review"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"

PRODUCT_TREASURY = "treasury"
PRODUCT_HP2000 = "hp2000"
PRODUCT_HP_FILL = "hp_fill"
PRODUCT_ATOM = "atom"
PRODUCT_COUNTRY = "country"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def refund_window_minutes(total_toman: int) -> int:
    return 15 if int(total_toman) < 50_000 else 30


class PaidShopError(Exception):
    pass


class PaidShopService:
    def __init__(self, db, game=None):
        self.db = db
        self.game = game

    async def ensure_schema(self) -> None:
        stmts = [
            """
            CREATE TABLE IF NOT EXISTS ng_paid_cart (
                player_id BIGINT NOT NULL,
                product_code TEXT NOT NULL,
                qty REAL NOT NULL DEFAULT 1,
                meta_json TEXT NOT NULL DEFAULT '{}',
                unit_price_toman INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (player_id, product_code)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS ng_paid_orders (
                id BIGSERIAL PRIMARY KEY,
                player_id BIGINT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending_payment',
                payment_method TEXT,
                total_toman INTEGER NOT NULL DEFAULT 0,
                items_json TEXT NOT NULL DEFAULT '[]',
                receipt_file_id TEXT,
                receipt_unique_id TEXT,
                reject_reason TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                reviewed_by BIGINT,
                reviewed_at TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS ng_paid_country_queue (
                id BIGSERIAL PRIMARY KEY,
                order_id BIGINT NOT NULL,
                player_id BIGINT NOT NULL,
                country_name TEXT NOT NULL,
                leader_name TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending_build',
                created_at TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT ''
            )
            """,
        ]
        for s in stmts:
            try:
                await self.db.execute(s)
            except Exception:
                log.exception("paid_shop schema")
        # SQLite-compatible fallback without BIGSERIAL
        try:
            await self.db.execute(
                """
                CREATE TABLE IF NOT EXISTS ng_paid_orders_seq (
                    id INTEGER PRIMARY KEY
                )
                """
            )
        except Exception:
            pass

    async def _next_order_id(self) -> int:
        try:
            row = await self.db.fetchrow("SELECT COALESCE(MAX(id),0)+1 AS id FROM ng_paid_orders")
            return int(row["id"]) if row else int(time.time())
        except Exception:
            return int(time.time() * 1000) % 2_000_000_000

    async def get_player_country(self, pid: int) -> dict | None:
        row = await self.db.fetchrow(
            "SELECT * FROM ng_countries WHERE owner_player_id=$1 LIMIT 1",
            (int(pid),),
        )
        return dict(row) if row else None

    async def cart_list(self, pid: int) -> list[dict]:
        rows = await self.db.fetch(
            "SELECT * FROM ng_paid_cart WHERE player_id=$1 ORDER BY product_code",
            (int(pid),),
        )
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["meta"] = json.loads(d.get("meta_json") or "{}")
            except Exception:
                d["meta"] = {}
            d["line_total"] = int(float(d.get("qty") or 0) * int(d.get("unit_price_toman") or 0))
            out.append(d)
        return out

    def cart_total(self, items: list[dict]) -> int:
        return sum(int(i.get("line_total") or 0) for i in items)

    async def cart_clear(self, pid: int) -> None:
        await self.db.execute("DELETE FROM ng_paid_cart WHERE player_id=$1", (int(pid),))

    async def cart_remove(self, pid: int, product_code: str) -> None:
        await self.db.execute(
            "DELETE FROM ng_paid_cart WHERE player_id=$1 AND product_code=$2",
            (int(pid), product_code),
        )

    async def cart_set(
        self,
        pid: int,
        product_code: str,
        qty: float,
        unit_price: int,
        meta: dict | None = None,
    ) -> None:
        meta = meta or {}
        await self.db.execute(
            """
            INSERT INTO ng_paid_cart (player_id, product_code, qty, meta_json, unit_price_toman, updated_at)
            VALUES ($1,$2,$3,$4,$5,$6)
            ON CONFLICT (player_id, product_code) DO UPDATE SET
              qty=EXCLUDED.qty,
              meta_json=EXCLUDED.meta_json,
              unit_price_toman=EXCLUDED.unit_price_toman,
              updated_at=EXCLUDED.updated_at
            """,
            (
                int(pid),
                product_code,
                float(qty),
                json.dumps(meta, ensure_ascii=False),
                int(unit_price),
                _now_iso(),
            ),
        )

    async def add_treasury(self, pid: int, amount: int) -> str:
        amount = int(amount)
        if amount < TREASURY_MIN or amount > TREASURY_MAX:
            raise PaidShopError(
                f"مبلغ خزانه باید بین {TREASURY_MIN:,} و {TREASURY_MAX:,} باشد."
            )
        if amount % TREASURY_UNIT != 0:
            raise PaidShopError("خزانه باید مضرب ۱ میلیون باشد.")
        units = amount // TREASURY_UNIT
        price = units * TREASURY_TOMAN_PER_UNIT
        await self.cart_set(pid, PRODUCT_TREASURY, float(amount), price // units if units else price, {"amount": amount})
        # store qty as amount, unit_price as toman per 1 treasury unit... simpler: qty=units, unit=2000
        await self.cart_set(pid, PRODUCT_TREASURY, float(units), TREASURY_TOMAN_PER_UNIT, {"amount": amount})
        return f"✅ {amount:,} خزانه ({price:,} تومان) به سبد اضافه شد."

    async def add_hp2000(self, pid: int) -> str:
        c = await self.get_player_country(pid)
        if not c:
            raise PaidShopError("برای خرید ظرفیت جون باید کشور داشته باشید.")
        max_hp = int(float(c.get("max_hp") or 1000))
        if max_hp >= 2000:
            raise PaidShopError("ظرفیت جون شما از قبل ۲۰۰۰ است؛ خرید ممکن نیست.")
        await self.cart_set(pid, PRODUCT_HP2000, 1, HP2000_PRICE, {})
        return f"✅ ارتقای ظرفیت جون به ۲۰۰۰ ({HP2000_PRICE:,} تومان) به سبد اضافه شد."

    async def add_hp_fill(self, pid: int) -> str:
        c = await self.get_player_country(pid)
        if not c:
            raise PaidShopError("برای پر کردن جون باید کشور داشته باشید.")
        hp = float(c.get("hp") or 0)
        max_hp = float(c.get("max_hp") or 1000) or 1000
        if hp + 1e-6 >= max_hp:
            raise PaidShopError("جون شما کامل است؛ خرید پر کردن ممکن نیست.")
        await self.cart_set(pid, PRODUCT_HP_FILL, 1, HP_FILL_PRICE, {})
        return f"✅ پر کردن جون ({HP_FILL_PRICE:,} تومان) به سبد اضافه شد."

    async def add_atoms(self, pid: int, count: int) -> str:
        count = int(count)
        if count < 1 or count > 1000:
            raise PaidShopError("تعداد بمب اتم باید بین ۱ تا ۱۰۰۰ باشد.")
        await self.cart_set(pid, PRODUCT_ATOM, float(count), ATOM_PRICE, {})
        return f"✅ {count} بمب اتم ({count * ATOM_PRICE:,} تومان) به سبد اضافه شد."

    async def add_country(self, pid: int, country_name: str, leader_name: str) -> str:
        cn = (country_name or "").strip()
        ln = (leader_name or "").strip()
        if not (1 <= len(cn) <= 16):
            raise PaidShopError("نام کشور باید ۱ تا ۱۶ کاراکتر باشد.")
        if not (1 <= len(ln) <= 16):
            raise PaidShopError("نام رهبر باید ۱ تا ۱۶ کاراکتر باشد.")
        await self.cart_set(
            pid,
            PRODUCT_COUNTRY,
            1,
            COUNTRY_PRICE,
            {"country_name": cn, "leader_name": ln},
        )
        return f"✅ کشور شخصی «{cn}» / رهبر «{ln}» ({COUNTRY_PRICE:,} تومان) به سبد اضافه شد."

    def format_cart(self, items: list[dict]) -> str:
        if not items:
            return "🛒 سبد خرید خالی است."
        lines = ["🛒 *سبد خرید پولی*", ""]
        labels = {
            PRODUCT_TREASURY: "💰 خزانه",
            PRODUCT_HP2000: "❤️ ظرفیت جون ۲۰۰۰",
            PRODUCT_HP_FILL: "💉 پر کردن جون",
            PRODUCT_ATOM: "☢️ بمب اتم",
            PRODUCT_COUNTRY: "🏳️ کشور شخصی",
        }
        for it in items:
            code = it.get("product_code")
            label = labels.get(code, code)
            qty = it.get("qty")
            meta = it.get("meta") or {}
            if code == PRODUCT_TREASURY:
                amt = int(meta.get("amount") or float(qty) * TREASURY_UNIT)
                lines.append(f"• {label}: {amt:,} — {it['line_total']:,} تومان")
            elif code == PRODUCT_ATOM:
                lines.append(f"• {label} × {int(float(qty))} — {it['line_total']:,} تومان")
            elif code == PRODUCT_COUNTRY:
                lines.append(
                    f"• {label}: {meta.get('country_name')} / {meta.get('leader_name')} — {it['line_total']:,} تومان"
                )
            else:
                lines.append(f"• {label} — {it['line_total']:,} تومان")
        total = self.cart_total(items)
        lines.append("")
        lines.append(f"💵 جمع کل: *{total:,}* تومان")
        return "\n".join(lines)

    async def create_order(self, pid: int, payment_method: str) -> dict:
        items = await self.cart_list(pid)
        if not items:
            raise PaidShopError("سبد خرید خالی است.")
        total = self.cart_total(items)
        if total <= 0:
            raise PaidShopError("مبلغ سفارش نامعتبر است.")
        payload = []
        for it in items:
            payload.append(
                {
                    "product_code": it["product_code"],
                    "qty": float(it["qty"]),
                    "unit_price_toman": int(it["unit_price_toman"]),
                    "line_total": int(it["line_total"]),
                    "meta": it.get("meta") or {},
                }
            )
        oid = await self._next_order_id()
        now = _now_iso()
        try:
            await self.db.execute(
                """
                INSERT INTO ng_paid_orders
                  (id, player_id, status, payment_method, total_toman, items_json, created_at, updated_at)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
                """,
                (
                    oid,
                    int(pid),
                    STATUS_PENDING_PAYMENT,
                    payment_method,
                    int(total),
                    json.dumps(payload, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        except Exception:
            # fallback without explicit id
            await self.db.execute(
                """
                INSERT INTO ng_paid_orders
                  (player_id, status, payment_method, total_toman, items_json, created_at, updated_at)
                VALUES ($1,$2,$3,$4,$5,$6,$7)
                """,
                (
                    int(pid),
                    STATUS_PENDING_PAYMENT,
                    payment_method,
                    int(total),
                    json.dumps(payload, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            row = await self.db.fetchrow(
                "SELECT id FROM ng_paid_orders WHERE player_id=$1 ORDER BY id DESC LIMIT 1",
                (int(pid),),
            )
            oid = int(row["id"])
        await self.cart_clear(pid)
        return {
            "id": oid,
            "total_toman": total,
            "items": payload,
            "payment_method": payment_method,
            "refund_minutes": refund_window_minutes(total),
        }

    async def get_order(self, order_id: int) -> dict | None:
        row = await self.db.fetchrow("SELECT * FROM ng_paid_orders WHERE id=$1", (int(order_id),))
        if not row:
            return None
        d = dict(row)
        try:
            d["items"] = json.loads(d.get("items_json") or "[]")
        except Exception:
            d["items"] = []
        return d

    async def mark_awaiting_review(
        self, order_id: int, pid: int, receipt_file_id: str | None = None, receipt_unique_id: str | None = None
    ) -> dict:
        order = await self.get_order(order_id)
        if not order or int(order["player_id"]) != int(pid):
            raise PaidShopError("سفارش یافت نشد.")
        if order["status"] not in (STATUS_PENDING_PAYMENT, STATUS_AWAITING_REVIEW):
            raise PaidShopError("این سفارش قابل ارسال برای بررسی نیست.")
        await self.db.execute(
            """
            UPDATE ng_paid_orders SET
              status=$1,
              receipt_file_id=COALESCE($2, receipt_file_id),
              receipt_unique_id=COALESCE($3, receipt_unique_id),
              updated_at=$4
            WHERE id=$5 AND player_id=$6
            """,
            (
                STATUS_AWAITING_REVIEW,
                receipt_file_id,
                receipt_unique_id,
                _now_iso(),
                int(order_id),
                int(pid),
            ),
        )
        return await self.get_order(order_id)

    async def reject_order(self, order_id: int, owner_id: int, reason: str) -> dict:
        reason = (reason or "").strip()[:500]
        if not reason:
            raise PaidShopError("دلیل رد الزامی است.")
        order = await self.get_order(order_id)
        if not order:
            raise PaidShopError("سفارش یافت نشد.")
        if order["status"] != STATUS_AWAITING_REVIEW:
            raise PaidShopError("فقط سفارش در انتظار بررسی قابل رد است.")
        await self.db.execute(
            """
            UPDATE ng_paid_orders SET
              status=$1, reject_reason=$2, reviewed_by=$3, reviewed_at=$4, updated_at=$4
            WHERE id=$5 AND status=$6
            """,
            (
                STATUS_REJECTED,
                reason,
                int(owner_id),
                _now_iso(),
                int(order_id),
                STATUS_AWAITING_REVIEW,
            ),
        )
        return await self.get_order(order_id)

    async def approve_order(self, order_id: int, owner_id: int) -> str:
        """Atomic-ish approve: only one transition from awaiting_review → approved, then fulfill."""
        order = await self.get_order(order_id)
        if not order:
            raise PaidShopError("سفارش یافت نشد.")
        if order["status"] != STATUS_AWAITING_REVIEW:
            raise PaidShopError("این سفارش در وضعیت قابل تأیید نیست (یا قبلاً بررسی شده).")

        # Pre-validate items against current player state
        pid = int(order["player_id"])
        items = order.get("items") or []
        await self._validate_fulfillment(pid, items)

        # Lock status
        await self.db.execute(
            """
            UPDATE ng_paid_orders SET
              status=$1, reviewed_by=$2, reviewed_at=$3, updated_at=$3
            WHERE id=$4 AND status=$5
            """,
            (
                STATUS_APPROVED,
                int(owner_id),
                _now_iso(),
                int(order_id),
                STATUS_AWAITING_REVIEW,
            ),
        )
        check = await self.get_order(order_id)
        if not check or check["status"] != STATUS_APPROVED:
            raise PaidShopError("تأیید سفارش انجام نشد (تداخل یا وضعیت نامعتبر).")

        notes = await self._fulfill(pid, int(order_id), items)
        return notes

    async def _validate_fulfillment(self, pid: int, items: list[dict]) -> None:
        c = await self.get_player_country(pid)
        for it in items:
            code = it.get("product_code")
            if code in (PRODUCT_TREASURY, PRODUCT_HP2000, PRODUCT_HP_FILL, PRODUCT_ATOM):
                if not c:
                    raise PaidShopError("بازیکن کشور ندارد؛ تحویل این سفارش ممکن نیست.")
            if code == PRODUCT_HP2000:
                max_hp = int(float(c.get("max_hp") or 1000))
                if max_hp >= 2000:
                    raise PaidShopError("ظرفیت جون بازیکن از قبل ۲۰۰۰ است؛ تأیید لغو شد.")
            if code == PRODUCT_HP_FILL:
                hp = float(c.get("hp") or 0)
                max_hp = float(c.get("max_hp") or 1000) or 1000
                if hp + 1e-6 >= max_hp:
                    raise PaidShopError("جون بازیکن کامل است؛ تأیید پر کردن لغو شد.")
            if code == PRODUCT_TREASURY:
                units = float(it.get("qty") or 0)
                amount = int((it.get("meta") or {}).get("amount") or units * TREASURY_UNIT)
                if amount < TREASURY_MIN or amount > TREASURY_MAX:
                    raise PaidShopError("مقدار خزانه سفارش خارج از محدوده مجاز است.")

    async def _fulfill(self, pid: int, order_id: int, items: list[dict]) -> str:
        c = await self.get_player_country(pid)
        notes = [f"✅ سفارش #{order_id} تأیید و تحویل شد."]
        for it in items:
            code = it.get("product_code")
            meta = it.get("meta") or {}
            if code == PRODUCT_TREASURY and c:
                units = float(it.get("qty") or 0)
                amount = int(meta.get("amount") or units * TREASURY_UNIT)
                amount = max(0, min(amount, TREASURY_MAX))
                await self.db.execute(
                    "UPDATE ng_countries SET treasury = COALESCE(treasury,0) + $1 WHERE country_code=$2",
                    (float(amount), c["country_code"]),
                )
                notes.append(f"• خزانه +{amount:,}")
            elif code == PRODUCT_HP2000 and c:
                await self.db.execute(
                    """
                    UPDATE ng_countries SET max_hp = CASE
                      WHEN COALESCE(max_hp,1000) < 2000 THEN 2000
                      WHEN COALESCE(max_hp,1000) > 2000 THEN 2000
                      ELSE max_hp END
                    WHERE country_code=$1
                    """,
                    (c["country_code"],),
                )
                # Cap max at 2000 hard
                await self.db.execute(
                    "UPDATE ng_countries SET max_hp=2000 WHERE country_code=$1 AND max_hp > 2000",
                    (c["country_code"],),
                )
                notes.append("• ظرفیت جون → ۲۰۰۰")
            elif code == PRODUCT_HP_FILL and c:
                await self.db.execute(
                    "UPDATE ng_countries SET hp = LEAST(COALESCE(max_hp,1000), COALESCE(max_hp,1000)) WHERE country_code=$1",
                    (c["country_code"],),
                )
                # portable: set hp = max_hp
                row = await self.db.fetchrow(
                    "SELECT max_hp FROM ng_countries WHERE country_code=$1",
                    (c["country_code"],),
                )
                mh = float(row["max_hp"]) if row else 1000
                mh = min(mh, 2000)
                await self.db.execute(
                    "UPDATE ng_countries SET hp=$1, max_hp=LEAST(COALESCE(max_hp,1000),2000) WHERE country_code=$2",
                    (mh, c["country_code"]),
                )
                notes.append("• جون پر شد")
            elif code == PRODUCT_ATOM and c:
                qty = int(float(it.get("qty") or 0))
                if qty > 0:
                    inv = await self.db.fetchrow(
                        "SELECT quantity FROM ng_inventory WHERE country_code=$1 AND item_code=$2",
                        (c["country_code"], ATOM_ITEM_CODE),
                    )
                    have = float(inv["quantity"]) if inv else 0.0
                    if inv:
                        await self.db.execute(
                            "UPDATE ng_inventory SET quantity=$1 WHERE country_code=$2 AND item_code=$3",
                            (have + qty, c["country_code"], ATOM_ITEM_CODE),
                        )
                    else:
                        await self.db.execute(
                            """
                            INSERT INTO ng_inventory (country_code, item_code, quantity)
                            VALUES ($1,$2,$3)
                            """,
                            (c["country_code"], ATOM_ITEM_CODE, float(qty)),
                        )
                    notes.append(f"• بمب اتم +{qty}")
            elif code == PRODUCT_COUNTRY:
                cn = (meta.get("country_name") or "")[:16]
                ln = (meta.get("leader_name") or "")[:16]
                await self.db.execute(
                    """
                    INSERT INTO ng_paid_country_queue
                      (order_id, player_id, country_name, leader_name, status, created_at)
                    VALUES ($1,$2,$3,$4,'pending_build',$5)
                    """,
                    (int(order_id), int(pid), cn, ln, _now_iso()),
                )
                notes.append(f"• کشور شخصی «{cn}» در صف ساخت دستی مالک ثبت شد (+۳ اتم و خزانه>۵۰۰M هنگام ساخت)")
        # sync cash if game available
        if self.game and c:
            try:
                await self.game.sync_cash_from_country(c["country_code"])
            except Exception:
                pass
        return "\n".join(notes)

    def payment_text(self, order: dict) -> str:
        total = int(order.get("total_toman") or 0)
        method = order.get("payment_method") or "card"
        mins = refund_window_minutes(total)
        lines = [
            f"🧾 سفارش #{order.get('id')}",
            f"مبلغ قابل پرداخت: *{total:,}* تومان",
            f"مهلت پیگیری بازگشت وجه (در صورت عدم استفاده): {mins} دقیقه",
            "",
        ]
        if method == "packet":
            lines += [
                "🎁 پرداخت با پاکت هدیه",
                f"مبلغ سفارش را به‌صورت پاکت هدیه برای @{PACKET_USERNAME} ارسال کنید.",
                "",
                "سپس دکمه «پرداخت کردم» را بزنید.",
            ]
        else:
            lines += [
                "💳 کارت‌به‌کارت",
                f"شماره کارت: `{CARD_NUMBER}`",
                f"به نام: {CARD_HOLDER}",
                "",
                "⚠️ مبلغ واریزی باید دقیقاً برابر مبلغ سفارش باشد.",
                "پس از واریز، «پرداخت کردم و ادامه» را بزنید و عکس رسید را ارسال کنید.",
            ]
        return "\n".join(lines)

    def owner_order_text(self, order: dict, player_label: str) -> str:
        items = order.get("items") or []
        lines = [
            f"🛍️ سفارش پولی #{order.get('id')}",
            f"کاربر: {player_label}",
            f"روش: {order.get('payment_method')}",
            f"مبلغ: {int(order.get('total_toman') or 0):,} تومان",
            f"وضعیت: {order.get('status')}",
            "محصولات:",
        ]
        for it in items:
            meta = it.get("meta") or {}
            code = it.get("product_code")
            if code == PRODUCT_TREASURY:
                lines.append(f"• خزانه {int(meta.get('amount') or float(it.get('qty',0))*TREASURY_UNIT):,}")
            elif code == PRODUCT_ATOM:
                lines.append(f"• اتم × {int(float(it.get('qty') or 0))}")
            elif code == PRODUCT_COUNTRY:
                lines.append(f"• کشور {meta.get('country_name')} / رهبر {meta.get('leader_name')}")
            else:
                lines.append(f"• {code}")
        if order.get("receipt_file_id"):
            lines.append("📎 رسید: دارد")
        else:
            lines.append("📎 رسید: ندارد / پاکت")
        return "\n".join(lines)
