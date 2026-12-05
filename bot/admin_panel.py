"""Staff duty panel + owner admin management UI (Bale inline)."""
from __future__ import annotations

import logging
from modules.ng.admin_system import RANK_FA, RANK_ORDER, rank_label, parse_jail_duration, has_perm, format_duty_duration

log = logging.getLogger(__name__)


def _ik(rows):
    from bot.ng_ui import ik
    return ik(rows)


async def _ensure_admin_sys(game):
    """Lazy-init admin_sys if bootstrap missed it."""
    adm = getattr(game, "admin_sys", None)
    if adm is not None:
        return adm
    try:
        from modules.ng.admin_system import AdminSystem
        game.admin_sys = AdminSystem(game.db, game)
        await game.admin_sys.ensure_schema()
        return game.admin_sys
    except Exception:
        log.exception("lazy admin_sys init")
        return None


async def _staff_blocked_by_jail(adm, pid: int) -> str | None:
    """If staff/player is jailed, return FA message; else None."""
    if not adm:
        return None
    try:
        j = await adm.get_jail(int(pid))
    except Exception:
        j = None
    if not j:
        return None
    left = "—"
    try:
        from modules.ng.admin_system import parse_iso, now_utc
        end = parse_iso(j.get("end_at"))
        if end:
            sec = max(0, int((end - now_utc()).total_seconds()))
            h, m = divmod(sec // 60, 60)
            s = sec % 60
            if h:
                left = f"{h} ساعت و {m} دقیقه"
            else:
                left = f"{m} دقیقه و {s} ثانیه"
    except Exception:
        pass
    reason = (j.get("reason") or "").strip()
    extra = f"\nدلیل: {reason}" if reason else ""
    return (
        "🔒 شما در جیل هستید.\n"
        f"⏳ زمان باقی‌مانده: {left}"
        f"{extra}\n\n"
        "تا پایان جیل نمی‌توانید از /admin ، /aduty و پنل مدیریت استفاده کنید."
    )


async def handle_admin_text(game, bot, message, pid, text, reply, out=None) -> bool:

    """Return True if handled."""
    t = (text or "").strip()
    low = t.lower().lstrip("/")
    # accept /admin /aduty admin aduty with optional @bot suffix
    base = low.split("@")[0].strip()
    if base not in ("admin", "aduty"):
        # Known admin pending prefix but no handler — keep pending and guide user
    if str(kind).startswith("ad_"):
        log.warning("unhandled admin pending kind=%s pid=%s", kind, pid)
        await reply(
            message,
            f"این مرحله (`{kind}`) هنوز کامل نیست یا کد اشتباه است.\nاز /aduty دوباره اقدام کنید. برای لغو: /cancel",
        )
        return True
    return False
    adm = await _ensure_admin_sys(game)
    if not adm:
        await reply(message, "❌ سیستم ادمین در دسترس نیست. چند لحظه بعد دوباره /aduty را بزنید.")
        return True
    blocked = await _staff_blocked_by_jail(adm, pid)
    if blocked:
        await reply(message, blocked)
        return True
    # Creator/primary owner always has access even without staff row
    rank = await adm.get_rank(pid)
    is_creator = bool(getattr(game, "is_primary_owner", lambda x: False)(pid))
    if not rank and is_creator:
        rank = "creator"
        # ensure staff row exists for duty tracking
        try:
            await adm.add_staff(pid, pid, "creator")
        except Exception:
            try:
                now = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
                await game.db.execute(
                    """
                    INSERT INTO ng_staff (player_id, rank, joined_at, duty_status, active, staff_setup)
                    VALUES ($1,'creator',$2,'off',1,0)
                    ON CONFLICT (player_id) DO UPDATE SET rank='creator', active=1
                    """,
                    (int(pid), now),
                )
            except Exception:
                log.exception("ensure creator staff row")
        rank = "creator"
    if not rank:
        await reply(message, "❌ شما عضو تیم مدیریت نیستید.\nاگر Creator هستید، OWNER_ID را در تنظیمات بررسی کنید.")
        return True
    try:
        msg, newly = await adm.go_on_duty(pid)
    except PermissionError as e:
        await reply(message, f"❌ {e}")
        return True
    except Exception as e:
        log.exception("on duty")
        await reply(message, f"❌ {e}")
        return True
    body = msg + "\n\n" + await adm.duty_status_text(pid) + "\n\nپنل مدیریت:"
    rows = adm.main_panel_rows(rank)
    # Creator: emphasize owner panel entry
    if rank == "creator" or is_creator:
        body += "\n\n👑 برای مدیریت تیم: دکمه «پنل مالک»"
    await reply(message, body, _ik(rows))
    if newly:
        try:
            name = None
            p = await game.db.fetchrow("SELECT display_name, username FROM ng_players WHERE player_id=$1", (int(pid),))
            if p:
                name = p.get("display_name") or p.get("username")
            name = name or str(pid)
            await adm.publish_log(
                "admin",
                f"🟢 On Duty\nادمین {name} ({pid}) تایم کاری خود را آغاز کرد.",
            )
        except Exception:
            log.exception("duty announce on")
    return True


async def handle_admin_callback(game, bot, cq, pid, data, out, reply_message=None) -> bool:
    if not data or not str(data).startswith("ad:"):
        # Known admin pending prefix but no handler — keep pending and guide user
    if str(kind).startswith("ad_"):
        log.warning("unhandled admin pending kind=%s pid=%s", kind, pid)
        await reply(
            message,
            f"این مرحله (`{kind}`) هنوز کامل نیست یا کد اشتباه است.\nاز /aduty دوباره اقدام کنید. برای لغو: /cancel",
        )
        return True
    return False
    data = str(data).strip()
    adm = await _ensure_admin_sys(game)
    if not adm:
        await out("❌ سیستم ادمین آماده نیست.")
        return True
    blocked = await _staff_blocked_by_jail(adm, pid)
    if blocked:
        # alert-style if possible
        try:
            if hasattr(cq, "answer"):
                await cq.answer(text=blocked[:180], show_alert=True)
        except Exception:
            pass
        await out(blocked)
        return True
    rank = await adm.get_rank(pid)
    st = await adm.get_staff(pid)
    # Owner/creator can use without duty for owner panel; others need on duty for most
    on_duty = st and str(st.get("duty_status")) == "on"
    if data == "ad:offduty":
        try:
            msg = await adm.go_off_duty(pid)
        except Exception as e:
            msg = f"❌ {e}"
        await out(msg)
        try:
            p = await game.db.fetchrow("SELECT display_name, username FROM ng_players WHERE player_id=$1", (int(pid),))
            name = (p or {}).get("display_name") or (p or {}).get("username") or str(pid)
            await adm.publish_log("admin", f"🔴 Off Duty | ادمین {name} ({pid}) تایم را تمام کرد.")
        except Exception:
            log.exception("duty announce off")
        return True

    if data == "ad:home" or data == "ad:status":
        if not rank:
            await out("❌ رنک مدیریتی ندارید.")
            return True
        body = await adm.duty_status_text(pid)
        await out(body + "\n\nپنل:", _ik(adm.main_panel_rows(rank)))
        return True

    if not rank:
        await out("❌ دسترسی ندارید.")
        return True

    # require duty for staff tools (creator may bypass)
    if not on_duty and rank != "creator" and not data.startswith("ad:owner"):
        await out("ابتدا با /admin یا /aduty وارد On Duty شوید.")
        return True

    if data == "ad:players":
        # full paginated list for all ranks
        if not await adm.check_perm(pid, "players.view"):
            await out("❌ مجوز ندارید.")
            return True
        # reuse plist handler by rewriting data
        data = "ad:plist:0"
        # fall through intentionally not possible; call inline:
        page = 0
        rows, total = await adm.list_players_page(page, 10)
        pages = max(1, (total + 9) // 10)
        btns = []
        for r in rows:
            tid = int(r["player_id"])
            un = (r.get("username") or "").strip()
            name = (r.get("display_name") or un or str(tid))
            cname = (r.get("country_name") or "").strip()
            flag = (r.get("country_flag") or "")
            code = (r.get("country_code") or "").strip()
            if not code:
                try:
                    live = await game.resolve_country_for_player(tid)
                    if live:
                        crow = await game.db.fetchrow(
                            "SELECT name_fa, flag FROM ng_countries WHERE country_code=$1", (live,)
                        )
                        cname = (crow or {}).get("name_fa") or live
                        flag = (crow or {}).get("flag") or ""
                        code = live
                except Exception:
                    pass
            cshow = "بدون کشور" if not code else f"{flag} {cname}".strip()
            label = f"{name} | {tid} | {cshow}"
            if len(label) > 60:
                label = label[:57] + "…"
            btns.append([(label, f"ad:player:{tid}")])
        nav = []
        if page + 1 < pages:
            nav.append(("▶️ بعدی", f"ad:plist:{page+1}"))
        if nav:
            btns.append(nav)
        btns.append([("🔍 سرچ", "ad:psearch"), ("↩️ پنل", "ad:home")])
        await out(f"👤 لیست بازیکنان — صفحه 1/{pages} (کل: {total})\nروی هر بازیکن بزنید:", _ik(btns))
        return True


    if data == "ad:psearch":
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_player_search")
        await out(
            "🔍 جستجوی بازیکن\n━━━━━━━━━━━━\n"
            "یکی از این‌ها را بفرستید:\n"
            "• آیدی عددی (مثال: 123456789)\n"
            "• یوزرنیم با @ (مثال: @username)\n"
            "• نام نمایشی",
            _ik([cancel_row(), [("↩️", "ad:home")]]),
        )
        return True

    if data.startswith("ad:pv:"):
        tid = int(data.split(":")[-1])
        await _show_player_admin(game, adm, pid, tid, out)
        return True

    if data.startswith("ad:warn:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "players.warn"):
            await out("❌ مجوز Warning ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_warn", target=tid)
        await out(f"متن اخطار برای `{tid}` را بفرستید:", _ik([cancel_row(), [("↩️ پنل", "ad:home")]]))
        return True

    if data.startswith("ad:jail:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "players.jail"):
            await out("❌ مجوز جیل ندارید.")
            return True
        my_rank = (await adm.get_rank(pid) or "").lower()
        max_h = adm.jail_max_hours(my_rank)
        max_txt = "بدون سقف" if max_h is None else f"{max_h} ساعت"
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_jail_dur", target=tid)
        await out(
            f"🔒 جیل بازیکن `{tid}`\nمدت را به دقیقه بفرستید (حداقل ۱۵).\nسقف رنک شما: {max_txt}",
            _ik([cancel_row()]),
        )
        return True
        from bot.ng_ui import _set_pending, cancel_row
        my_rank = (await adm.get_rank(pid) or "").lower()
        max_h = adm.jail_max_hours(my_rank)
        max_txt = "۱۰ ساعت" if max_h is None else f"{max_h} ساعت"
        await _set_pending(game, pid, "ad_jail_dur", target=tid)
        # message updated below if out follows
        await out(
            f"مدت Jail برای `{tid}` را بفرستید.\nمثال: `15 د` یا `2 س`\nحداقل ۱۵ دقیقه، حداکثر ۵ ساعت.",
            _ik([cancel_row(), [("↩️ پنل", "ad:home")]]),
        )
        return True

    if data.startswith("ad:unjail:"):
        tid = int(data.split(":")[-1])
        try:
            msg = await adm.unjail_player(pid, tid)
        except Exception as e:
            msg = f"❌ {e}"
        await out(msg, _ik([[("👤 پروفایل", f"ad:pv:{tid}")], [("↩️ پنل", "ad:home")]]))
        try:
            await adm.publish_log("admin", f"🔓 Unjail | پلیر {tid} توسط ادمین {pid}")
            await adm.log_public("unjail", f"🔓 پلیر {tid} توسط ادمین {pid} از حبس موقت خارج شد.")
        except Exception:
            pass
        return True

    if data == "ad:tickets":
        if not await adm.check_perm(pid, "tickets.handle"):
            await out("❌ مجوز تیکت ندارید.")
            return True
        try:
            rows = await game.list_open_tickets()
        except Exception:
            log.exception("list_open_tickets")
            rows = []
        lines = ["🎫 تیکت‌های باز:", ""]
        btns = []
        if not rows:
            lines.append("موردی نیست.")
        for r in rows or []:
            try:
                ident = await game.format_player_identity(int(r.get("player_id") or 0))
            except Exception:
                ident = str(r.get("player_id"))
            subj = (r.get("subject") or "")[:32]
            lines.append(f"#{r['id']} — {ident} — {subj}")
            btn_lab = f"#{r['id']} | {ident}"[:60]
            btns.append([(btn_lab, f"ad:tix:{r['id']}")])
        btns.append([("🗂 تیکت‌های بسته‌شده", "ad:tickets_closed")])
        btns.append([("↩️ پنل اصلی", "ad:home")])
        await out("\n".join(lines), _ik(btns))
        return True

    if data == "ad:tickets_closed":
        if not await adm.check_perm(pid, "tickets.handle"):
            await out("❌ مجوز تیکت ندارید.")
            return True
        try:
            rows = await game.list_closed_tickets(30)
        except Exception:
            log.exception("list_closed_tickets")
            rows = []
        lines = ["🗂 تیکت‌های بسته‌شده:", ""]
        btns = []
        if not rows:
            lines.append("موردی نیست.")
        for r in rows or []:
            try:
                ident = await game.format_player_identity(int(r.get("player_id") or 0))
            except Exception:
                ident = str(r.get("player_id"))
            lines.append(f"#{r['id']} — {ident}")
            btns.append([(f"#{r['id']} | {ident}"[:55], f"ad:tix:{r['id']}")])
        btns.append([("🎫 تیکت‌های باز", "ad:tickets"), ("↩️", "ad:home")])
        await out("\n".join(lines), _ik(btns))
        return True

    if data.startswith("ad:tix:") and not data.startswith("ad:tixok:") and not data.startswith("ad:tixreply:") and not data.startswith("ad:tixclose:") and not data.startswith("ad:tixdel:"):
        tid = int(data.split(":")[-1])
        try:
            row = await game.get_ticket(tid)
        except Exception:
            row = None
        if not row:
            await out("تیکت پیدا نشد.", _ik([[("↩️", "ad:tickets")]]))
            return True
        try:
            msgs = await game.ticket_messages(tid, limit=10)
        except Exception:
            msgs = []
        try:
            ident = await game.format_player_identity(int(row.get("player_id") or 0))
        except Exception:
            ident = str(row.get("player_id"))
        try:
            acceptor = row.get("accepted_by") or row.get("handled_by")
            acceptor_s = await game.format_player_identity(int(acceptor)) if acceptor else "—"
        except Exception:
            acceptor_s = str(row.get("accepted_by") or row.get("handled_by") or "—")
        lines = [
            f"🎫 تیکت #{tid}",
            f"کاربر: {ident}",
            f"وضعیت: {row.get('status')}",
            f"موضوع: {row.get('subject') or '—'}",
            f"پذیرش‌کننده: {acceptor_s}",
            "",
            "آخرین پیام‌ها:",
        ]
        for m in msgs or []:
            who = "ادمین" if int(m.get("is_admin") or 0) else "کاربر"
            lines.append(f"• [{who}] {(m.get('body') or '')[:200]}")
        kb_rows = []
        st_t = (row.get("status") or "").lower()
        if st_t == "open":
            kb_rows.append([("✅ قبول", f"ad:tixok:{tid}")])
            kb_rows.append([("💬 پاسخ", f"ad:tixreply:{tid}")])
            kb_rows.append([("🔒 بستن", f"ad:tixclose:{tid}")])
        else:
            kb_rows.append([("🗑 حذف از لیست", f"ad:tixdel:{tid}")])
        kb_rows.append([("🗂 بسته‌شده‌ها", "ad:tickets_closed"), ("🎫 باز", "ad:tickets")])
        kb_rows.append([("↩️ پنل", "ad:home")])
        await out("\n".join(lines), _ik(kb_rows))
        return True

    if data.startswith("ad:tixok:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "tickets.handle"):
            await out("❌ مجوز ندارید.")
            return True
        row = await game.get_ticket(tid)
        if not row:
            await out("تیکت نیست.")
            return True
        acc = row.get("accepted_by")
        if acc and int(acc) != int(pid) and str(row.get("status")) == "open":
            await out(f"این تیکت توسط {acc} پذیرفته شده است.")
            return True
        now = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
        try:
            await game.db.execute(
                "UPDATE ng_tickets SET accepted_by=$1, accepted_at=$2, handled_by=$1, updated_at=$2 WHERE id=$3",
                (int(pid), now, tid),
            )
        except Exception:
            try:
                await game.db.execute(
                    "UPDATE ng_tickets SET handled_by=$1, updated_at=$2 WHERE id=$3",
                    (int(pid), now, tid),
                )
            except Exception:
                log.exception("accept ticket")
        await adm._bump_stat(pid, "tickets")
        await adm.log_action(pid, "ticket_accept", tid, "")
        await adm.publish_log("admin", f"ادمین {pid} تیکت #{tid} را پذیرفت.")
        await out(f"✅ تیکت #{tid} به شما اختصاص یافت.", _ik([[("🎫 باز کردن", f"ad:tix:{tid}")], [("↩️", "ad:tickets")]]))
        return True

    if data.startswith("ad:tixreply:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "tickets.handle"):
            await out("❌ مجوز ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_tix_reply", ticket_id=tid)
        await out(f"پاسخ تیکت #{tid} را بنویسید:", _ik([cancel_row(), [("↩️", f"ad:tix:{tid}")]]))
        return True

    if data.startswith("ad:tixdel:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "tickets.handle"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            msg = await game.delete_ticket_admin(tid, pid)
        except Exception as e:
            msg = f"❌ {e}"
        await out(msg, _ik([[("🗂 بسته‌شده‌ها", "ad:tickets_closed"), ("🎫 باز", "ad:tickets")]]))
        return True

    if data.startswith("ad:tixclose:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "tickets.handle"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            msg = await game.close_ticket(tid, pid)
        except Exception as e:
            msg = f"❌ {e}"
            # still try review if ticket is already closed
            try:
                trow = await game.get_ticket(tid)
                if trow and str(trow.get("status")) == "closed" and trow.get("player_id"):
                    await game.notify_ticket_closed_and_review(tid, int(trow["player_id"]))
            except Exception:
                log.exception("fallback notify+review")
        await adm.log_action(pid, "ticket_close", tid, "")
        await adm.publish_log("admin", f"ادمین {pid} تیکت #{tid} را بست.")
        # close_ticket already sent the user notice + official askReview
        await out(msg if isinstance(msg, str) else f"✅ تیکت #{tid} بسته شد.", _ik([[("↩️", "ad:tickets")]]))
        return True

    if data == "ad:rules":
        if not await adm.check_perm(pid, "rules.handle"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            rows = await game.control.pending_laws()
        except Exception:
            log.exception("pending_laws")
            rows = []
        lines = ["📜 قوانین در انتظار:", ""]
        btns = []
        if not rows:
            lines.append("موردی نیست.")
        for r in rows or []:
            lines.append(f"#{r['id']} — {r.get('country_code')} — {(r.get('title') or '')[:40]}")
            btns.append([(f"#{r['id']}", f"ad:law:{r['id']}")])
        btns.append([("↩️ پنل", "ad:home")])
        await out("\n".join(lines), _ik(btns))
        return True

    if data.startswith("ad:law:") and data.count(":") == 2:
        lid = int(data.split(":")[-1])
        try:
            law = await game.db.fetchrow("SELECT * FROM ng_laws WHERE id=$1", (lid,))
        except Exception:
            law = None
        if not law:
            await out("قانون پیدا نشد.", _ik([[("↩️", "ad:rules")]]))
            return True
        body = (
            f"📜 قانون #{lid}\n"
            f"کشور: {law.get('country_code')}\n"
            f"عنوان: {law.get('title')}\n"
            f"وضعیت: {law.get('status')}\n"
            f"متن: {(law.get('body') or law.get('text') or '')[:800]}"
        )
        rows = []
        if str(law.get("status")) == "pending":
            rows.append([("✅ تأیید", f"ad:lawok:{lid}"), ("❌ رد", f"ad:lawno:{lid}")])
        rows.append([("↩️ قوانین", "ad:rules"), ("↩️ پنل", "ad:home")])
        await out(body, _ik(rows))
        return True

    if data.startswith("ad:lawok:") or data.startswith("ad:lawno:"):
        lid = int(data.split(":")[-1])
        approve = data.startswith("ad:lawok:")
        if not await adm.check_perm(pid, "rules.handle"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            if hasattr(game.control, "review_law"):
                msg = await game.control.review_law(lid, pid, approve)
            else:
                status = "approved" if approve else "rejected"
                await game.db.execute(
                    "UPDATE ng_laws SET status=$1, reviewed_at=$2, reviewed_by=$3 WHERE id=$4 AND status='pending'",
                    (status, __import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(), int(pid), lid),
                )
                msg = f"✅ قانون #{lid} → {status}"
        except Exception as e:
            log.exception("review law")
            msg = f"❌ {e}"
        await adm._bump_stat(pid, "rules")
        await adm.log_action(pid, "law_approve" if approve else "law_reject", lid, "")
        await adm.publish_log("admin", f"ادمین {pid} قانون #{lid} را {'تأیید' if approve else 'رد'} کرد.")
        await out(str(msg), _ik([[("↩️ قوانین", "ad:rules")]]))
        return True

    if data == "ad:statements":
        if not await adm.check_perm(pid, "statements.handle"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            rows = await game.db.fetch(
                "SELECT * FROM ng_statements WHERE status='pending' ORDER BY id DESC LIMIT 30"
            )
        except Exception:
            rows = []
        lines = ["📢 بیانیه‌های در انتظار:", ""]
        btns = []
        if not rows:
            lines.append("موردی نیست.")
        for r in rows or []:
            lines.append(f"#{r['id']} — {r.get('country_code')} — {(r.get('body') or '')[:40]}")
            btns.append([(f"#{r['id']}", f"ad:stmt:{r['id']}")])
        btns.append([("↩️ پنل", "ad:home")])
        await out("\n".join(lines), _ik(btns))
        return True

    if data.startswith("ad:stmt:") and data.count(":") == 2:
        sid = int(data.split(":")[-1])
        try:
            s = await game.db.fetchrow("SELECT * FROM ng_statements WHERE id=$1", (sid,))
        except Exception:
            s = None
        if not s:
            await out("بیانیه نیست.", _ik([[("↩️", "ad:statements")]]))
            return True
        body = (
            f"📢 بیانیه #{sid}\nکشور: {s.get('country_code')}\nوضعیت: {s.get('status')}\n\n{(s.get('body') or '')[:1000]}"
        )
        rows = []
        if str(s.get("status")) == "pending":
            rows.append([("✅ تأیید", f"ad:stmtok:{sid}"), ("❌ رد", f"ad:stmtno:{sid}")])
        rows.append([("↩️", "ad:statements"), ("↩️ پنل", "ad:home")])
        await out(body, _ik(rows))
        return True

    if data.startswith("ad:stmtok:") or data.startswith("ad:stmtno:"):
        sid = int(data.split(":")[-1])
        approve = data.startswith("ad:stmtok:")
        if not await adm.check_perm(pid, "statements.handle"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            msg = await game.review_statement(sid, approve, pid)
        except Exception as e:
            msg = f"❌ {e}"
        await adm._bump_stat(pid, "statements")
        await adm.log_action(pid, "stmt_approve" if approve else "stmt_reject", sid, "")
        await adm.publish_log("admin", f"ادمین {pid} بیانیه #{sid} را {'تأیید' if approve else 'رد'} کرد.")
        await out(str(msg), _ik([[("↩️", "ad:statements")]]))
        return True

    if data == "ad:countries":
        try:
            rows = await game.db.fetch(
                """
                SELECT country_code, name_fa, owner_player_id, treasury, daily_income, hp
                FROM ng_countries
                WHERE owner_player_id IS NOT NULL AND COALESCE(is_destroyed,0)=0
                ORDER BY name_fa LIMIT 25
                """
            )
        except Exception:
            rows = []
        lines = ["🌍 کشورهای فعال:", ""]
        for r in rows or []:
            lines.append(
                f"• {r.get('name_fa') or r.get('country_code')} | owner={r.get('owner_player_id')} | "
                f"💰{int(float(r.get('treasury') or 0)):,}"
            )
        await out("\n".join(lines), _ik([[("↩️ پنل", "ad:home")]]))
        return True

    if data == "ad:cm:home":
        code = await adm.staff_country(pid)
        if not code:
            await out("کشور مدیریتی تخصیص داده نشده.", _ik([[("↩️", "ad:home")]]))
            return True
        c = await game.db.fetchrow("SELECT * FROM ng_countries WHERE country_code=$1", (code,))
        players = await game.db.fetch(
            "SELECT player_id, username, display_name FROM ng_players WHERE country_code=$1 LIMIT 30",
            (code,),
        )
        lines = [
            f"🏛 مدیریت کشور {code}",
            f"نام: {(c or {}).get('name_fa')}",
            f"خزانه: {int(float((c or {}).get('treasury') or 0)):,}",
            f"درآمد: {int(float((c or {}).get('daily_income') or 0)):,}",
            "",
            "بازیکنان:",
        ]
        btns = []
        for p in players or []:
            lines.append(f"• {p.get('display_name') or p.get('username') or p['player_id']}")
            btns.append([(str(p['player_id']), f"ad:pv:{p['player_id']}")])
        btns.append([("↩️ پنل", "ad:home")])
        await out("\n".join(lines), _ik(btns))
        return True

    if data == "ad:moderation":
        if not await adm.check_perm(pid, "players.ban") and not await adm.check_perm(pid, "players.jail"):
            await out("❌ مجوز ندارید.")
            return True
        await out(
            "🛡 ابزار مدیریت بازیکن\n━━━━━━━━━━━━\n"
            "ابتدا بازیکن را سرچ کنید، سپس از پروفایل:\n"
            "بن / آن‌بن / جیل / پول / HP",
            _ik([
                [("🔍 سرچ بازیکن", "ad:psearch")],
                [("🚫 بن با ID/@", "ad:banstart"), ("✅ آن‌بن", "ad:unbanstart")],
                [("↩️ پنل", "ad:home")],
            ]),
        )
        return True

    if data == "ad:banstart":
        if not await adm.check_perm(pid, "players.ban"):
            await out("❌ مجوز بن ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_ban_target")
        await out("شناسه یا @یوزرنیم بازیکن برای بن را بفرستید:", _ik([cancel_row()]))
        return True

    if data == "ad:unbanstart":
        if not await adm.check_perm(pid, "players.unban"):
            await out("❌ مجوز آن‌بن ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_unban_target")
        await out("شناسه یا @یوزرنیم برای آن‌بن را بفرستید:", _ik([cancel_row()]))
        return True

    if data == "ad:helpers":
        if not await adm.check_perm(pid, "helpers.manage"):
            await out("❌ مجوز ندارید.")
            return True
        staff = await adm.list_staff()
        helpers = [s for s in (staff or []) if s.get("rank") in ("helper", "helper_manager")]
        lines = ["🛡 Helperها:", ""]
        btns = []
        for s in helpers:
            lines.append(f"• {s['player_id']} — {rank_label(s.get('rank'))} — {s.get('duty_status')}")
            try:
                lab = await adm.format_staff_list_line(s)
            except Exception:
                lab = str(s.get("player_id"))
            btns.append([(lab[:60], f"ad:staff:{s['player_id']}")])
        btns.append([("↩️ پنل", "ad:home")])
        await out("\n".join(lines) if helpers else "Helperای ثبت نشده.", _ik(btns))
        return True

    if data.startswith("ad:staff:"):
        tid = int(data.split(":")[-1])
        try:
            body = await adm.format_staff_profile_full(tid)
        except Exception:
            body = await adm.format_staff_profile(tid)
        try:
            stt = await adm.staff_lifetime_stats(tid)
            body += (
                "\n\n📊 سوابق مدیریتی:\n"
                f"• تیکت‌های قبول‌شده: {stt.get('tickets', 0)}\n"
                f"• قوانین قبول‌شده: {stt.get('rules', 0)}\n"
                f"• بیانیه‌های قبول‌شده: {stt.get('statements', 0)}\n"
                f"• درخواست آموزش فرستاده‌شده: {stt.get('train_sent', 0)}\n"
                f"• درخواست آموزش قبول‌شده توسط پلیر: {stt.get('train_accepted', 0)}\n"
                f"• تایم کل On Duty: {format_duty_duration(stt.get('duty_seconds', 0))}"
            )
        except Exception:
            log.exception("staff stats append")
        rows = [[("↩️", "ad:staffmgmt"), ("↩️ پنل", "ad:home")]]
        if await adm.check_perm(pid, "staff.warn"):
            rows.insert(0, [("⚠️ اخطار مدیریتی", f"ad:staffwarn:{tid}")])
        if await adm.check_perm(pid, "staff.manage") or (hasattr(game, "is_primary_owner") and game.is_primary_owner(pid)):
            rows.insert(0, [("📨 پیام به ادمین", f"ad:staffmsg:{tid}"), ("⏱ تنظیم تایم", f"ad:stafftime:{tid}")])
        await out(body, _ik(rows))
        return True

    if data.startswith("ad:staffmsg:"):
        tid = int(data.split(":")[-1])
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_owner_msg", target=tid)
        await out(f"متن پیام برای ادمین `{tid}` را بفرستید:", _ik([cancel_row()]))
        return True

    if data.startswith("ad:stafftime:"):
        tid = int(data.split(":")[-1])
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_duty_adjust", target=tid)
        await out(
            f"تغییر تایم امروز برای `{tid}` را به دقیقه بفرستید.\n"
            f"مثال: 30  یا  -15",
            _ik([cancel_row()]),
        )
        return True

    if data.startswith("ad:staffwarn:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "staff.warn"):
            await out("❌ مجوز ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_staff_warn", target=tid)
        await out(f"متن اخطار مدیریتی برای استاف `{tid}` را بفرستید:", _ik([cancel_row()]))
        return True



    if data.startswith("ad:addrank:"):
        # ad:addrank:{tid}:{rank}
        parts = data.split(":")
        if len(parts) < 4:
            await out("داده نامعتبر")
            return True
        tid = int(parts[2])
        rank = parts[3]
        from bot.ng_ui import _set_pending
        # show confirm
        p = await game.db.fetchrow("SELECT display_name, username FROM ng_players WHERE player_id=$1", (tid,))
        name = (p or {}).get("display_name") or (p or {}).get("username") or str(tid)
        tok = adm.create_confirm_token(pid, {"op": "add_staff", "target": tid, "rank": rank, "name": name})
        await out(
            f"⚠️ تأیید افزودن ادمین\n"
            f"نام: {name}\nID: {tid}\nرنک: {rank_label(rank)}\n\nتأیید می‌کنید؟",
            _ik([
                [("✅ تأیید", f"ad:confirm:{tok}"), ("❌ لغو", "ad:owner")],
            ]),
        )
        return True

    if data.startswith("ad:confirm:"):
        tok = data.split(":", 2)[-1]
        payload = adm.pop_confirm_token(pid, tok)
        if not payload:
            await out("❌ این تأیید منقضی شده یا قبلاً استفاده شده.")
            return True
        op = payload.get("op")
        tid = int(payload.get("target"))
        reason = payload.get("reason") or ""
        try:
            await adm.assert_country_scope(pid, tid)
        except PermissionError as e:
            await out(f"❌ {e}")
            return True
        try:
            if op == "money":
                msg = await adm.admin_money(pid, tid, payload.get("mode"), float(payload.get("amount") or 0))
            elif op == "income":
                msg = await adm.admin_set_income(pid, tid, float(payload.get("amount") or 0))
            elif op == "hp":
                msg = await adm.admin_set_hp(pid, tid, float(payload.get("hp") or 1))
            elif op == "add_staff":
                msg = await adm.add_staff(pid, tid, payload.get("rank") or "helper")
                try:
                    if hasattr(bot, "send_message"):
                        await bot.send_message(
                            int(tid),
                            f"شما با رنک {rank_label(payload.get('rank') or 'helper')} به تیم مدیریت WORLD WAR اضافه شدید.\nبا /aduty وارد پنل شوید.",
                        )
                except Exception:
                    pass
            else:
                msg = "عملیات نامعتبر"
            await adm.log_action(pid, f"confirm_{op}", tid, f"{reason}|{payload.get('before')}->{payload.get('after')}")
        except Exception as e:
            msg = f"❌ {e}"
        await out(str(msg), _ik([[("👤 پروفایل", f"ad:pv:{tid}")], [("↩️", "ad:home")]]))
        return True

    if data.startswith("ad:money:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "players.money"):
            await out("❌ مجوز مالی ندارید.")
            return True
        try:
            await adm.assert_country_scope(pid, tid)
        except PermissionError as e:
            await out(f"❌ {e}")
            return True
        await out(
            f"💰 مدیریت پول بازیکن {tid}",
            _ik([
                [("➕ دادن", f"ad:moneygive:{tid}"), ("➖ گرفتن", f"ad:moneytake:{tid}")],
                [("⚙️ ست کردن", f"ad:moneyset:{tid}")],
                [("📈 ست درآمد", f"ad:incset:{tid}")],
                [("👤 پروفایل", f"ad:pv:{tid}"), ("↩️ پنل", "ad:home")],
            ]),
        )
        return True

    if data.startswith("ad:moneygive:") or data.startswith("ad:moneytake:") or data.startswith("ad:moneyset:"):
        tid = int(data.split(":")[-1])
        mode = "give" if "give" in data else ("take" if "take" in data else "set")
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_money", target=tid, mode=mode)
        await out(f"مبلغ را برای mode={mode} بازیکن {tid} بفرستید:", _ik([cancel_row()]))
        return True

    if data.startswith("ad:incset:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "players.income"):
            await out("❌ مجوز ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_income", target=tid)
        await out(f"درآمد روزانه جدید برای {tid} را بفرستید:", _ik([cancel_row()]))
        return True

    if data.startswith("ad:hp:") and data.count(":") == 2:
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "players.hp"):
            await out("❌ مجوز HP ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_hp", target=tid)
        await out(
            f"HP جدید برای {tid} را بفرستید.\nحداقل ۱ — حداکثر برای غیراصلی: 2000",
            _ik([cancel_row()]),
        )
        return True

    if data == "ad:owner" or data.startswith("ad:owner:"):
        if not await adm.check_perm(pid, "owner.panel") and not game.is_primary_owner(pid):
            await out("❌ فقط Creator")
            return True
        if data == "ad:owner":
            await out("👑 پنل مالک — مدیریت تیم و بازی", _ik(adm.owner_panel_rows()))
            return True
        sub = data.split(":")[2] if len(data.split(":")) > 2 else ""
        if sub == "list":
            staff = await adm.list_staff()
            lines = ["📋 تیم مدیریت:", ""]
            btns = []
            for s in staff or []:
                try:
                    lab = await adm.format_staff_list_line(s)
                except Exception:
                    lab = f"#{s.get('player_id')} | {rank_label(s.get('rank'))}"
                duty = "🟢 On" if s.get("duty_status") == "on" else "⚪ Off"
                lines.append(f"• {lab} — {duty}")
                btns.append([(lab[:60], f"ad:staff:{s['player_id']}")])
            btns.append([("↩️", "ad:owner")])
            await out("\n".join(lines) if staff else "خالی", _ik(btns))
            return True
        if sub == "syncstaff":
            n = await adm.sync_all_staff_countries()
            await out(f"✅ همگام‌سازی انجام شد. اصلاح‌شده: {n}", _ik([[("↩️", "ad:owner")]]))
            return True
        if sub == "setcountry":
            from bot.ng_ui import _set_pending, cancel_row
            await _set_pending(game, pid, "ad_force_country")
            await out(
                "🏳️ تنظیم کشور بازیکن (فقط مالک)\n"
                "فرمت: <آیدی یا @یوزرنیم> <کد کشور>\n"
                "مثال: 123456 HELPER\n"
                "کدهای استاف: HELPER | MSTAFF | ASTAFF | COSTAFF",
                _ik([cancel_row(), [("↩️", "ad:owner")]]),
            )
            return True
        if sub == "add":
            from bot.ng_ui import _set_pending, cancel_row
            await _set_pending(game, pid, "ad_owner_add")
            await out(
                "➕ افزودن ادمین\n━━━━━━━━━━━━\n"
                "شناسه عددی (Bale ID) بازیکن را بفرستید.\n"
                "مثال: 123456789",
                _ik([cancel_row(), [("↩️ پنل مالک", "ad:owner")]]),
            )
            return True
        if sub == "remove":
            from bot.ng_ui import _set_pending, cancel_row
            await _set_pending(game, pid, "ad_owner_remove")
            await out("ID ادمینی که باید حذف شود را بفرستید:", _ik([cancel_row(), [("↩️", "ad:owner")]]))
            return True
        if sub == "bc":
            from bot.ng_ui import _set_pending, cancel_row
            await _set_pending(game, pid, "ad_owner_bc")
            await out("متن پیام همگانی به ادمین‌ها را بفرستید:", _ik([cancel_row()]))
            return True
        if sub == "cm":
            from bot.ng_ui import _set_pending, cancel_row
            await _set_pending(game, pid, "ad_cm_assign")
            await out(
                "🌍 تخصیص Country Manager\nفرمت: <ID ادمین> <کد کشور>\nمثال: 123456 IR\nحذف: <ID> -",
                _ik([cancel_row(), [("↩️", "ad:owner")]]),
            )
            return True
        if sub in ("search", "jail", "eco", "mod", "rank"):
            await out(
                f"بخش {sub}: از سرچ بازیکن / لیست ادمین استفاده کنید.\n"
                f"تغییر رنک: ابتدا ادمین را از لیست انتخاب کنید.",
                _ik([[("📋 لیست", "ad:owner:list"), ("↩️", "ad:owner")]]),
            )
            return True


    # ── Player list (paginated) ──
    if data.startswith("ad:plist:"):
        if not await adm.check_perm(pid, "players.view"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            page = int(data.split(":")[-1])
        except Exception:
            page = 0
        rows, total = await adm.list_players_page(page, 10)
        pages = max(1, (total + 9) // 10)
        page = max(0, min(page, pages - 1))
        if page != int(data.split(":")[-1] or 0):
            rows, total = await adm.list_players_page(page, 10)
        lines = [f"👤 لیست بازیکنان — صفحه {page+1}/{pages} (کل: {total})", ""]
        btns = []
        for r in rows:
            tid = int(r["player_id"])
            un = (r.get("username") or "").strip()
            name = (r.get("display_name") or un or str(tid))
            cname = (r.get("country_name") or "").strip()
            flag = (r.get("country_flag") or "")
            code = (r.get("country_code") or "").strip()
            if not code or not cname:
                # resolve live
                try:
                    live = await game.resolve_country_for_player(tid)
                    if live:
                        crow = await game.db.fetchrow(
                            "SELECT name_fa, flag FROM ng_countries WHERE country_code=$1", (live,)
                        )
                        cname = (crow or {}).get("name_fa") or live
                        flag = (crow or {}).get("flag") or ""
                        code = live
                except Exception:
                    pass
            if not code:
                cshow = "بدون کشور"
            else:
                cshow = f"{flag} {cname}".strip()
            label = f"{name} | {tid} | {cshow}"
            if len(label) > 60:
                label = label[:57] + "…"
            btns.append([(label, f"ad:player:{tid}")])
        nav = []
        if page > 0:
            nav.append(("◀️ قبلی", f"ad:plist:{page-1}"))
        if page + 1 < pages:
            nav.append(("▶️ بعدی", f"ad:plist:{page+1}"))
        if nav:
            btns.append(nav)
        btns.append([("🔍 سرچ", "ad:psearch"), ("↩️ پنل", "ad:home")])
        await out(
            f"👤 لیست بازیکنان — صفحه {page+1}/{pages} (کل: {total})\nروی هر بازیکن بزنید:",
            _ik(btns),
        )
        return True

    if data.startswith("ad:player:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "players.view"):
            await out("❌ مجوز ندارید.")
            return True
        card = await _format_player_admin_card(game, adm, tid)
        rows = await _player_action_rows(game, adm, pid, tid)
        await out(card, _ik(rows))
        return True

    if data.startswith("ad:pmsg:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "players.message"):
            await out("❌ مجوز ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_player_msg", target=tid)
        await out(f"متن پیام برای بازیکن `{tid}` را بفرستید:", _ik([cancel_row()]))
        return True

    # Staff management hub
    if data == "ad:staffmgmt" or data == "ad:helpers":
        if not (
            await adm.check_perm(pid, "helpers.manage")
            or await adm.check_perm(pid, "staff.add_helper")
            or await adm.check_perm(pid, "staff.manage")
            or await adm.check_perm(pid, "staff.promote_limited")
            or (hasattr(game, "is_primary_owner") and game.is_primary_owner(pid))
        ):
            await out("❌ مجوز مدیریت استاف ندارید.")
            return True
        my_rank = (await adm.get_rank(pid) or "helper").lower()
        ranks = adm.assignable_ranks_for(my_rank)
        rows = []
        if ranks:
            for rk in ranks:
                rows.append([(f"➕ افزودن {rank_label(rk)}", f"ad:staffadd:{rk}")])
            rows.append([("➖ حذف استاف (در محدوده رنک شما)", "ad:staffrm")])
        else:
            rows.append([("— رنکی برای اعطا ندارید —", "ad:home")])
        rows.append([("📋 لیست استاف", "ad:owner:list"), ("↩️", "ad:home")])
        await out(
            "🛡 مدیریت استاف\n"
            "افزودن/حذف با @یوزرنیم یا آیدی عددی\n"
            f"رنک‌های قابل‌اعطا برای شما: {', '.join(rank_label(r) for r in ranks) or '—'}",
            _ik(rows),
        )
        return True

    if data.startswith("ad:staffadd:"):
        rk = data.split(":")[-1]
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_staff_add_id", rank=rk)
        await out(f"برای رنک «{rank_label(rk)}» آیدی عددی یا @یوزرنیم را بفرستید:\nمثال: 123456789 یا @username", _ik([cancel_row()]))
        return True

    if data == "ad:staffrm":
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_staff_remove_id")
        await out("آیدی عددی یا @یوزرنیم استاف برای حذف را بفرستید:\nمثال: 123456789 یا @username", _ik([cancel_row()]))
        return True

    if data.startswith("ad:staffrmgo:"):
        tid = int(data.split(":")[-1])
        try:
            msg = await adm.remove_staff(pid, tid)
        except Exception as e:
            await out(f"❌ {e}")
            return True
        await out(msg if isinstance(msg, str) else "✅ حذف شد", _ik([[("🛡", "ad:staffmgmt")]]))
        return True

    # Rank tools: daily pay / war / nuclear / shields / mass
    if data == "ad:paydaily":
        if not await adm.check_perm(pid, "economy.pay_daily"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            if hasattr(game, "daily_payout_all"):
                n = await game.daily_payout_all(force=True)
                msg = f"✅ پرداخت حقوق روزانه انجام شد.\nتعداد کشور/حساب پرداخت‌شده: {int(n or 0)}"
            elif hasattr(game, "pay_all_daily_income"):
                msg = await game.pay_all_daily_income(pid)
            elif hasattr(game, "run_daily_payout"):
                msg = await game.run_daily_payout(force=True)
            else:
                msg = "متد پرداخت روزانه در دسترس نیست."
        except Exception as e:
            log.exception("paydaily")
            msg = f"❌ {e}"
        await out(str(msg)[:3500], _ik([[("↩️", "ad:home")]]))
        return True

    if data == "ad:wartoggle":
        if not await adm.check_perm(pid, "war.toggle"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            meta = await game.db.fetchrow("SELECT war_enabled FROM world_meta WHERE id=1")
            cur = int((meta or {}).get("war_enabled") or 0)
            newv = 0 if cur else 1
            await game.db.execute("UPDATE world_meta SET war_enabled=$1 WHERE id=1", (newv,))
            await adm.log_action(pid, "war_toggle", 0, str(newv))
            await out("✅ جنگ " + ("باز شد" if newv else "بسته شد"), _ik([[("↩️", "ad:home")]]))
        except Exception as e:
            await out(f"❌ {e}")
        return True

    if data == "ad:nuketoggle":
        if not await adm.check_perm(pid, "nuclear.toggle"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            meta = await game.db.fetchrow("SELECT nuclear_enabled FROM world_meta WHERE id=1")
            cur = int((meta or {}).get("nuclear_enabled") or 0)
            newv = 0 if cur else 1
            await game.db.execute("UPDATE world_meta SET nuclear_enabled=$1 WHERE id=1", (newv,))
            await adm.log_action(pid, "nuclear_toggle", 0, str(newv))
            await out("✅ هسته‌ای " + ("فعال" if newv else "غیرفعال"), _ik([[("↩️", "ad:home")]]))
        except Exception as e:
            await out(f"❌ {e}")
        return True

    if data == "ad:wipe_shields":
        if not await adm.check_perm(pid, "shield.wipe"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            if hasattr(game, "wipe_all_nuke_shields"):
                # may require owner - call internal clear
                await game.db.execute("DELETE FROM ng_inventory WHERE item_code='d_nuke_shield'")
                try:
                    await game.db.execute("DELETE FROM ng_nuke_shield_meta")
                except Exception:
                    pass
                msg = "✅ تمام ضداتمی‌ها باطل شد."
            else:
                msg = "متد در دسترس نیست."
            await adm.log_action(pid, "wipe_shields", 0, "ok")
        except Exception as e:
            msg = f"❌ {e}"
        await out(msg, _ik([[("↩️", "ad:home")]]))
        return True

    if data in ("ad:masstax", "ad:tax", "ad:tax_all") or data.startswith("ad:masstax"):
        if not await adm.check_perm(pid, "mass.tax"):
            await out("❌ مجوز ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_mass_tax_amt")
        cap = ""
        rk = (await adm.get_rank(pid) or "").lower()
        if rk == "admin":
            cap = "\nسقف شما: ۱ میلیارد"
        await out(
            "💸 مالیات همگانی\nمبلغ مالیات (از خزانه هر کشور زنده‌ی دارای مالک) را به عدد بفرستید:" + cap,
            _ik([cancel_row()]),
        )
        return True

    if data.startswith("ad:taxone:"):
        if not await adm.check_perm(pid, "players.tax"):
            await out("❌ مجوز ندارید.")
            return True
        tid = int(data.split(":")[-1])
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_tax_one_amt", target=tid)
        await out(
            f"💸 مالیات از بازیکن `{tid}`\nمبلغ را به عدد بفرستید:",
            _ik([cancel_row(), [("↩️", f"ad:player:{tid}")]]),
        )
        return True

    if data == "ad:massmoney" or data.startswith("ad:massmoney"):
        if not await adm.check_perm(pid, "mass.money"):
            await out("❌ مجوز ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_mass_money_amt")
        await out(
            "💵 پول همگانی\n"
            "مبلغی که باید به خزانهٔ همه کشورهای زنده‌ی دارای مالک اضافه شود را به عدد بفرستید.\n"
            "مثال: 50000000",
            _ik([cancel_row()]),
        )
        return True

    if data == "ad:masshp" or data.startswith("ad:masshp"):
        if not await adm.check_perm(pid, "mass.hp"):
            await out("❌ مجوز ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_mass_hp_amt")
        await out(
            "❤️ اچ‌پی همگانی\n"
            "مقدار اچ‌پی که به همه کشورهای زنده اضافه می‌شود را بفرستید.\n"
            "از سقف max_hp کشور بیشتر نمی‌شود.\n"
            "مثال: 200",
            _ik([cancel_row()]),
        )
        return True

    if data == "ad:shopwar":
        if not await adm.check_perm(pid, "shop.war_policy"):
            await out("❌ مجوز ندارید.")
            return True
        await out(
            "سیاست خرید هنگام جنگ:",
            _ik([
                [("✅ خرید باز هنگام جنگ", "ad:shopwar:open")],
                [("🔒 خرید بسته هنگام جنگ", "ad:shopwar:close")],
                [("↩️", "ad:home")],
            ]),
        )
        return True

    if data.startswith("ad:shopwar:"):
        if not await adm.check_perm(pid, "shop.war_policy"):
            await out("❌ مجوز ندارید.")
            return True
        mode = data.split(":")[-1]
        val = 1 if mode == "open" else 0
        try:
            await game.db.execute(
                "INSERT INTO ng_bot_settings (key, value) VALUES ('shop_during_war', $1) ON CONFLICT (key) DO UPDATE SET value=$1",
                (str(val),),
            )
        except Exception:
            try:
                await game._write_setting_raw("shop_during_war", str(val))
            except Exception as e:
                await out(f"❌ {e}")
                return True
        await out("✅ تنظیم ذخیره شد.", _ik([[("↩️", "ad:home")]]))
        return True


    if data.startswith("ad:ban:") or data.startswith("ad:banp:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "players.ban"):
            await out("❌ مجوز بن ندارید.")
            return True
        my_rank = (await adm.get_rank(pid) or "").lower()
        cap = adm.ban_day_cap(my_rank)
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_ban_code", target=tid)
        cap_txt = "بدون سقف" if cap is None else f"حداکثر {cap} روز"
        await out(
            f"🚫 بن بازیکن `{tid}`\n"
            f"مرحله ۱/۴ — کد بن را وارد کنید (فقط عدد):\n"
            f"سقف مدت رنک شما: {cap_txt}",
            _ik([cancel_row()]),
        )
        return True

    if data.startswith("ad:unban:") or data.startswith("ad:unbanp:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "players.unban"):
            await out("❌ مجوز آن‌بن ندارید.")
            return True
        try:
            msg = await game.unban(pid, tid)
            await adm.log_action(pid, "unban", tid, "ok")
        except Exception as e:
            msg = f"❌ {e}"
        await out(str(msg), _ik([[("👤", f"ad:player:{tid}")]]))
        return True

    if data.startswith("ad:setcountry:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "players.country"):
            await out("❌ مجوز ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_set_country", target=tid)
        await out(f"کد کشور برای بازیکن `{tid}` را بفرستید (مثال: IR). برای حذف کشور: -", _ik([cancel_row()]))
        return True

    if data.startswith("ad:resetp:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "players.reset"):
            await out("❌ مجوز ریست بازیکن ندارید.")
            return True
        await out(
            f"⚠️ ریست بازیکن `{tid}`؟ کشور/موجودی بازی ریست می‌شود (طبق منطق ربات).",
            _ik([[("✅ تأیید ریست", f"ad:resetpgo:{tid}"), ("❌", f"ad:player:{tid}")]]),
        )
        return True

    if data.startswith("ad:resetpgo:"):
        tid = int(data.split(":")[-1])
        if not await adm.check_perm(pid, "players.reset"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            if hasattr(game, "admin_reset_player"):
                msg = await game.admin_reset_player(pid, tid)
            else:
                # free country ownership soft
                code = await game.resolve_country_for_player(tid)
                if code and not game.is_hidden_country(code):
                    await game.db.execute(
                        "UPDATE ng_countries SET owner_player_id=NULL WHERE country_code=$1",
                        (code,),
                    )
                await game.db.execute(
                    "UPDATE ng_players SET country_code=NULL WHERE player_id=$1",
                    (tid,),
                )
                msg = f"✅ بازیکن {tid} ریست شد (کشور آزاد)."
            await adm.log_action(pid, "player_reset", tid, "ok")
        except Exception as e:
            msg = f"❌ {e}"
        await out(str(msg), _ik([[("👤", f"ad:player:{tid}")]]))
        return True

    if data == "ad:bansearch":
        if not await adm.check_perm(pid, "players.ban"):
            await out("❌ مجوز ندارید.")
            return True
        from bot.ng_ui import _set_pending, cancel_row
        await _set_pending(game, pid, "ad_ban_search")
        await out("کد بن را بفرستید (مثال: #123 یا 123):", _ik([cancel_row()]))
        return True

    if data == "ad:worldreset":
        if not await adm.check_perm(pid, "world.reset"):
            await out("❌ مجوز ریست جهان ندارید.")
            return True
        await out(
            "⚠️ ریست جهان مثل مالک — تأیید نهایی؟",
            _ik([[("✅ تأیید ریست جهان", "ad:worldresetgo"), ("❌", "ad:home")]]),
        )
        return True

    if data == "ad:worldresetgo":
        if not await adm.check_perm(pid, "world.reset"):
            await out("❌ مجوز ندارید.")
            return True
        try:
            if hasattr(game, "full_world_reset"):
                msg = await game.full_world_reset(pid)
            elif hasattr(game, "owner_reset_world"):
                msg = await game.owner_reset_world(pid)
            else:
                msg = "متد ریست جهان در دسترس نیست."
            await adm.log_action(pid, "world_reset", 0, "ok")
        except Exception as e:
            msg = f"❌ {e}"
        await out(str(msg)[:3500], _ik([[("↩️", "ad:home")]]))
        return True

    # Last-chance aliases for mass economy buttons
    low = data.lower().replace(" ", "")
    if "masstax" in low or low in ("ad:tax", "ad:taxes"):
        if await adm.check_perm(pid, "mass.tax"):
            from bot.ng_ui import _set_pending, cancel_row
            await _set_pending(game, pid, "ad_mass_tax_amt")
            await out("💸 مبلغ مالیات همگانی را بفرستید:", _ik([cancel_row()]))
            return True
    if "massmoney" in low:
        if await adm.check_perm(pid, "mass.money"):
            from bot.ng_ui import _set_pending, cancel_row
            await _set_pending(game, pid, "ad_mass_money_amt")
            await out("💵 مبلغ پول همگانی را بفرستید:", _ik([cancel_row()]))
            return True
    if "masshp" in low:
        if await adm.check_perm(pid, "mass.hp"):
            from bot.ng_ui import _set_pending, cancel_row
            await _set_pending(game, pid, "ad_mass_hp_amt")
            await out("❤️ مقدار اچ‌پی همگانی را بفرستید:", _ik([cancel_row()]))
            return True
    log.warning("admin unknown callback pid=%s data=%r", pid, data)
    await out(
        f"دکمه نامعتبر یا هنوز پیاده‌سازی نشده.\nکد: `{data}`",
        _ik([[("↩️ پنل", "ad:home")]]),
    )
    return True



async def _player_action_rows(game, adm, admin_pid: int, tid: int) -> list:
    """Permission-filtered action buttons for a player card."""
    rows = []
    tid = int(tid)
    if await adm.check_perm(admin_pid, "players.warn"):
        rows.append([("⚠️ اخطار", f"ad:warn:{tid}")])
    if await adm.check_perm(admin_pid, "players.message"):
        rows.append([("📨 پیام پیوی", f"ad:pmsg:{tid}")])
    if await adm.check_perm(admin_pid, "players.jail"):
        rows.append([("🔒 جیل", f"ad:jail:{tid}"), ("🔓 آزاد", f"ad:unjail:{tid}")])
    if await adm.check_perm(admin_pid, "players.ban"):
        rows.append([("🚫 بن", f"ad:ban:{tid}"), ("✅ آن‌بن", f"ad:unban:{tid}")])
        rows.append([("🔎 کد بن", "ad:bansearch")])
    if await adm.check_perm(admin_pid, "players.country"):
        rows.append([("🏳️ تنظیم کشور", f"ad:setcountry:{tid}")])
    if await adm.check_perm(admin_pid, "players.money"):
        rows.append([("💰 پول", f"ad:money:{tid}")])
    if await adm.check_perm(admin_pid, "players.hp"):
        rows.append([("❤️ اچ‌پی", f"ad:hp:{tid}")])
    if await adm.check_perm(admin_pid, "players.tax"):
        rows.append([("💸 مالیات از این کشور", f"ad:taxone:{tid}")])
    if await adm.check_perm(admin_pid, "players.reset"):
        rows.append([("♻️ ریست بازیکن", f"ad:resetp:{tid}")])
    rows.append([("↩️ لیست", "ad:plist:0"), ("↩️ پنل", "ad:home")])
    return rows

async def _format_player_admin_card(game, adm, tid: int) -> str:
    """Full player+country card for admin panel."""
    tid = int(tid)
    p = await game.db.fetchrow("SELECT * FROM ng_players WHERE player_id=$1", (tid,))
    # Resolve live country (ownership may differ from cached country_code)
    code = None
    try:
        code = await game.resolve_country_for_player(tid)
    except Exception:
        code = (p or {}).get("country_code")
    if not code and p:
        code = p.get("country_code")
    c = None
    if code:
        try:
            await game.recalc_income(code)
        except Exception:
            pass
        c = await game.db.fetchrow("SELECT * FROM ng_countries WHERE country_code=$1", (code,))
    ban = None
    try:
        ban = await game.get_ban_info(tid)
    except Exception:
        pass
    jail = None
    try:
        jail = await adm.get_jail(tid)
    except Exception:
        pass
    warns = []
    try:
        warns = await adm.list_player_warnings(tid, limit=5)
    except Exception:
        pass
    # staff?
    staff = None
    try:
        staff = await adm.get_staff(tid)
    except Exception:
        pass
    # oil
    oil = 0
    try:
        if code and hasattr(game, "get_oil_stock"):
            oil = float(await game.get_oil_stock(code) or 0)
        elif c is not None:
            oil = float(c.get("oil_stock") or c.get("oil") or 0)
    except Exception:
        oil = float((c or {}).get("oil_stock") or 0)
    # inventory count
    inv_n = 0
    try:
        if code:
            row = await game.db.fetchrow(
                "SELECT COUNT(*) AS n, COALESCE(SUM(quantity),0) AS q FROM ng_inventory WHERE country_code=$1 AND quantity>0",
                (code,),
            )
            inv_n = int((row or {}).get("n") or 0)
    except Exception:
        pass
    name = (p or {}).get("display_name") or (p or {}).get("username") or str(tid)
    un = (p or {}).get("username") or "—"
    cname = (c or {}).get("name_fa") or code or "—"
    flag = (c or {}).get("flag") or ""
    treasury = int(float((c or {}).get("treasury") or 0))
    daily = int(float((c or {}).get("daily_income") or 0))
    expense = int(float((c or {}).get("daily_expense") or 0))
    income_cut = int(float((c or {}).get("income_cut") or 0))
    hp = int(float((c or {}).get("hp") or 0))
    max_hp = int(float((c or {}).get("max_hp") or 0))
    sat = (c or {}).get("satisfaction")
    try:
        sat_s = f"{int(float(sat))}/100" if sat is not None else "—"
    except Exception:
        sat_s = "—"
    cash = 0
    try:
        cash = int(float((p or {}).get("cash") or 0))
    except Exception:
        pass
    last_seen = (p or {}).get("last_seen_at") or "—"
    joined = (p or {}).get("joined_at") or "—"
    destroyed = int((c or {}).get("is_destroyed") or 0) == 1 if c else False
    owner_id = (c or {}).get("owner_player_id")
    lines = [
        "👤 پروفایل بازیکن",
        "━━━━━━━━━━━━",
        f"نام: {name}",
        f"یوزرنیم: @{un}" if un != "—" else "یوزرنیم: —",
        f"آیدی: `{tid}`",
        f"عضویت: {joined}",
        f"آخرین فعالیت: {last_seen}",
        "",
        f"🏳️ کشور: {flag} {cname}",
        f"کد کشور: {code or '—'}",
        f"مالک کشور: {owner_id or '—'}",
        f"وضعیت کشور: {'💥 نابود شده' if destroyed else '✅ فعال' if code else '— بدون کشور'}",
        "",
        "💰 اقتصاد",
        f"• خزانه: {treasury:,}",
        f"• درآمد روزانه (لحظه‌ای): {daily:,}",
        f"• هزینه روزانه: {expense:,}",
        f"• کسر درآمد (owner cut): {income_cut:,}",
        f"• موجودی نقدی پلیر: {cash:,}",
        f"• نفت ذخیره: {int(oil):,} بشکه",
        f"• اقلام انبار (نوع): {inv_n}",
        "",
        f"❤️ HP: {hp}/{max_hp}",
        f"😊 رضایت: {sat_s}",
        "",
        f"🚫 بن: {'بله' if ban else 'خیر'}",
    ]
    if ban:
        lines.append(f"  کد بن: #{ban.get('ban_code') or '—'}")
        lines.append(f"  دلیل: {(ban.get('ban_reason') or '—')[:80]}")
        lines.append(f"  تا: {ban.get('banned_until') or ('دائم' if ban.get('ban_permanent') else '—')}")
    lines.append(f"🔒 Jail: {'فعال' if jail else 'خیر'}")
    if jail:
        lines.append(f"  تا: {jail.get('end_at')}")
        lines.append(f"  دلیل: {(jail.get('reason') or '—')[:80]}")
    if warns:
        lines.append(f"⚠️ اخطارها: {len(warns)}")
        for w in warns[:3]:
            lines.append(f"  • {(w.get('reason') or '')[:50]}")
    if staff and int(staff.get("active") or 0) == 1:
        from modules.ng.admin_system import rank_label
        lines.append(f"🛡 استاف: {rank_label(staff.get('rank'))} | duty={staff.get('duty_status')}")
    return "\n".join(lines)


async def _show_player_admin(game, adm, admin_pid, tid, out):
    try:
        await adm.assert_country_scope(admin_pid, tid)
    except PermissionError as e:
        await out(f"❌ {e}", _ik([[("↩️", "ad:home")]]))
        return
    p = await game.db.fetchrow("SELECT * FROM ng_players WHERE player_id=$1", (int(tid),))
    if not p:
        # still allow profile if country owned
        try:
            code = await game.resolve_country_for_player(int(tid))
        except Exception:
            code = None
        if not code:
            await out("بازیکن پیدا نشد.", _ik([[("↩️", "ad:home")]]))
            return
    try:
        body = await _format_player_admin_card(game, adm, int(tid))
    except Exception as e:
        log.exception("player card")
        body = f"❌ خطا در ساخت پروفایل: {e}"
    rows = await _player_action_rows(game, adm, admin_pid, int(tid))
    await out(body, _ik(rows))




async def handle_admin_pending(game, bot, message, pid, text, st, reply) -> bool:
    kind = (st or {}).get("kind") or ""
    if not kind.startswith("ad_"):
        # Known admin pending prefix but no handler — keep pending and guide user
    if str(kind).startswith("ad_"):
        log.warning("unhandled admin pending kind=%s pid=%s", kind, pid)
        await reply(
            message,
            f"این مرحله (`{kind}`) هنوز کامل نیست یا کد اشتباه است.\nاز /aduty دوباره اقدام کنید. برای لغو: /cancel",
        )
        return True
    return False
    from bot.ng_ui import _clear_pending, _set_pending, cancel_row, ik
    adm = await _ensure_admin_sys(game)
    if not adm:
        await _clear_pending(game, pid)
        await reply(message, "سیستم ادمین آماده نیست.")
        return True
    blocked = await _staff_blocked_by_jail(adm, pid)
    if blocked:
        await _clear_pending(game, pid)
        await reply(message, blocked)
        return True

    if kind == "ad_force_country":
        parts = (text or "").strip().split()
        if len(parts) < 2:
            await reply(message, "فرمت: <آیدی/@یوزرنیم> <کد کشور>")
            return True
        tid = await game.resolve_player_id(parts[0])
        code = parts[1].upper()
        if not tid:
            await reply(message, "بازیکن پیدا نشد.")
            return True
        await _clear_pending(game, pid)
        try:
            msg = await game.owner_force_country(pid, int(tid), code)
        except Exception as e:
            msg = f"❌ {e}"
        await reply(message, msg, ik([[("↩️", "ad:owner")]]))
        return True

    if kind == "ad_player_search":
        raw = (text or "").strip()
        try:
            tid = await game.resolve_player_id(raw)
        except Exception:
            log.exception("resolve_player_id")
            tid = None
        if not tid:
            await reply(
                message,
                "بازیکن پیدا نشد.\n"
                "می‌توانید بفرستید:\n"
                "• آیدی عددی\n"
                "• @یوزرنیم\n"
                "• نام نمایشی",
                ik([[("🔍 دوباره", "ad:psearch"), ("↩️ پنل", "ad:home")]]),
            )
            return True
        await _clear_pending(game, pid)
        # Full profile as text + open button
        try:
            body = await _format_player_admin_card(game, adm, int(tid))
        except Exception:
            log.exception("format player card")
            body = f"بازیکن `{tid}` پیدا شد."
        await reply(
            message,
            body,
            ik([
                [("👤 پنل کامل", f"ad:pv:{tid}")],
                [("🔍 سرچ دوباره", "ad:psearch"), ("↩️ پنل", "ad:home")],
            ]),
        )
        return True

    if kind == "ad_warn":
        tid = int(st.get("target"))
        reason = (text or "").strip()
        try:
            msg = await adm.warn_player(pid, tid, reason)
        except Exception as e:
            await reply(message, f"❌ {e}")
            return True
        await _clear_pending(game, pid)
        await reply(message, msg + "\n(برای بازیکن در PV ارسال می‌شود)", ik([[("👤 پروفایل", f"ad:pv:{tid}")]]))
        try:
            if hasattr(bot, "send_message"):
                await bot.send_message(int(tid), f"⚠️ اخطار مدیریتی:\n{reason}")
        except Exception:
            pass
        return True

    if kind == "ad_jail_dur":
        tid = int(st.get("target"))
        try:
            minutes = parse_jail_duration(text)
        except ValueError as e:
            await reply(message, f"❌ {e}")
            return True
        await _set_pending(game, pid, "ad_jail_reason", target=tid, minutes=minutes)
        await reply(message, f"مدت: {minutes} دقیقه.\nحالا دلیل Jail را بفرستید:")
        return True

    if kind == "ad_jail_reason":
        tid = int(st.get("target"))
        minutes = int(st.get("minutes") or 15)
        reason = (text or "").strip()
        await _set_pending(game, pid, "ad_jail_confirm", target=tid, minutes=minutes, reason=reason)
        await reply(
            message,
            f"پیش‌نمایش Jail:\nبازیکن: {tid}\nمدت: {minutes} دقیقه\nدلیل: {reason}\n\nبرای تأیید بنویسید: تأیید",
            ik([[("❌ لغو", "ad:home")]]),
        )
        return True

    if kind == "ad_jail_confirm":
        if (text or "").strip() not in ("تأیید", "تایید", "ok", "OK", "yes"):
            await reply(message, "برای تأیید کلمه «تأیید» را بفرستید یا لغو کنید.")
            return True
        tid = int(st.get("target"))
        minutes = int(st.get("minutes") or 15)
        reason = st.get("reason") or ""
        try:
            msg = await adm.jail_player(pid, tid, minutes, reason)
        except Exception as e:
            await _clear_pending(game, pid)
            await reply(message, f"❌ {e}")
            return True
        await _clear_pending(game, pid)
        await reply(message, msg, ik([[("👤", f"ad:pv:{tid}")], [("↩️", "ad:home")]]))
        try:
            await adm.publish_log("admin", f"🔒 Jail | پلیر {tid} توسط {pid} — {minutes} دقیقه | {reason}")
            # public summary without internal detail dump
            await adm.log_public(
                "jail",
                f"🔒 پلیر {tid} توسط ادمین {pid} به مدت {minutes} دقیقه در حبس موقت قرار گرفت.",
            )
            if hasattr(bot, "send_message"):
                await bot.send_message(int(tid), f"🔒 شما در حبس موقت قرار دارید.\nمدت: {minutes} دقیقه\nدلیل: {reason}")
        except Exception:
            log.exception("jail notify")
        return True

    if kind == "ad_owner_add":
        raw = (text or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        try:
            tid = int(raw.replace(" ", "").replace(",", ""))
        except Exception:
            await reply(message, "ID عددی معتبر بفرستید.")
            return True
        await _clear_pending(game, pid)
        p = await game.db.fetchrow("SELECT display_name, username, player_id FROM ng_players WHERE player_id=$1", (tid,))
        name = (p or {}).get("display_name") or (p or {}).get("username") or "(هنوز در بازی ثبت نشده)"
        note = "" if p else "\n⚠️ این ID هنوز در ng_players نیست؛ با افزودن، ردیف staff ساخته می‌شود."
        # rank buttons
        rank_rows = []
        row = []
        for r in RANK_ORDER:
            if r == "creator":
                continue
            row.append((rank_label(r)[:18], f"ad:addrank:{tid}:{r}"))
            if len(row) == 2:
                rank_rows.append(row)
                row = []
        if row:
            rank_rows.append(row)
        rank_rows.append([("↩️ پنل مالک", "ad:owner")])
        await reply(
            message,
            f"بازیکن: {name}\nID: {tid}{note}\n\nرنک را انتخاب کنید:",
            ik(rank_rows),
        )
        return True

    if kind == "ad_owner_remove":
        raw = (text or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        try:
            tid = int(raw.replace(" ", "").replace(",", ""))
        except Exception:
            await reply(message, "ID عددی معتبر بفرستید.")
            return True
        try:
            msg = await adm.remove_staff(pid, tid)
        except Exception as e:
            msg = f"❌ {e}"
        await _clear_pending(game, pid)
        await reply(message, msg, ik([[("📋 لیست", "ad:owner:list")], [("↩️", "ad:owner")]]))
        return True

    if kind == "ad_owner_bc":
        body = (text or "").strip()
        if len(body) < 2:
            await reply(message, "متن کوتاه است.")
            return True
        staff = await adm.list_staff()
        ok = 0
        for s in staff:
            try:
                if hasattr(bot, "send_message"):
                    await bot.send_message(int(s["player_id"]), f"📨 پیام مدیریت:\n{body}")
                    ok += 1
            except Exception:
                pass
        await _clear_pending(game, pid)
        await adm.log_action(pid, "staff_broadcast", 0, body[:200])
        await reply(message, f"✅ ارسال به {ok} ادمین.")
        return True


    if kind == "ad_tix_reply":
        tid = int(st.get("ticket_id"))
        try:
            msg = await game.reply_ticket(tid, pid, text, is_admin=True)
        except Exception as e:
            await reply(message, f"❌ {e}")
            return True
        await _clear_pending(game, pid)
        await adm.log_action(pid, "ticket_reply", tid, (text or "")[:120])
        await reply(message, msg if isinstance(msg, str) else "✅ پاسخ ثبت شد.", ik([[("🎫", f"ad:tix:{tid}")]]))
        try:
            trow = await game.get_ticket(tid)
            if trow and hasattr(bot, "send_message"):
                await bot.send_message(
                    int(trow["player_id"]),
                    (
                        f"📩 ادمین در مورد تیکت #{tid} به شما گفت:\n\n"
                        f"{text}\n\n"
                        f"برای مشاهده کامل‌تر برو به بخش تیکت و «تیکت‌های من»."
                    )[:3500],
                )
        except Exception:
            pass
        return True

    if kind == "ad_staff_warn":
        tid = int(st.get("target"))
        try:
            msg = await adm.warn_staff(pid, tid, text)
        except Exception as e:
            await reply(message, f"❌ {e}")
            return True
        await _clear_pending(game, pid)
        await reply(message, msg, ik([[("👤", f"ad:staff:{tid}")]]))
        return True

    if kind == "ad_cm_assign":
        parts = (text or "").strip().split()
        if len(parts) < 2:
            await reply(message, "فرمت: ID کدکشور")
            return True
        try:
            tid = int(parts[0].translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")))
        except Exception:
            await reply(message, "ID نامعتبر")
            return True
        code = parts[1].strip().upper()
        try:
            if code in ("-", "NONE", "NULL", "حذف"):
                await game.db.execute("UPDATE ng_staff SET country_code=NULL WHERE player_id=$1", (tid,))
                await adm.log_action(pid, "cm_clear", tid, "")
                msg = f"✅ تخصیص کشور برای {tid} حذف شد."
            else:
                msg = await adm.set_staff_country(pid, tid, code)
        except Exception as e:
            await reply(message, f"❌ {e}")
            return True
        await _clear_pending(game, pid)
        await reply(message, msg, ik([[("↩️", "ad:owner")]]))
        return True

    if kind == "ad_money":
        tid = int(st.get("target"))
        mode = st.get("mode") or "give"
        raw = (text or "").replace(",", "").replace(" ", "").strip()
        raw = raw.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        try:
            amount = float(raw)
        except Exception:
            await reply(message, "عدد معتبر بفرستید.")
            return True
        if amount < 0:
            await reply(message, "مبلغ منفی مجاز نیست.")
            return True
        await _set_pending(game, pid, "ad_money_reason", target=tid, mode=mode, amount=amount)
        await reply(message, "دلیل این عملیات را بنویسید:")
        return True

    if kind == "ad_money_reason":
        tid = int(st.get("target"))
        mode = st.get("mode") or "give"
        amount = float(st.get("amount") or 0)
        reason = (text or "").strip()[:300] or "—"
        try:
            code = await game.resolve_country_for_player(tid)
            row = await game.db.fetchrow("SELECT treasury FROM ng_countries WHERE country_code=$1", (code,)) if code else None
            before = float((row or {}).get("treasury") or 0)
        except Exception:
            before = 0.0
        after = before + amount if mode == "give" else (max(0.0, before - amount) if mode == "take" else amount)
        tok = adm.create_confirm_token(pid, {"op": "money", "target": tid, "mode": mode, "amount": amount, "reason": reason, "before": before, "after": after})
        await _clear_pending(game, pid)
        await reply(message, f"⚠️ تأیید عملیات مالی\nبازیکن: {tid}\nعملیات: {mode}\nفعلی: {int(before):,}\nپیشنهادی: {int(after):,}\nدلیل: {reason}", ik([[("✅ تأیید", f"ad:confirm:{tok}"), ("❌ لغو", "ad:home")]]))
        return True

    if kind == "ad_income":
        tid = int(st.get("target"))
        raw = (text or "").replace(",", "").replace(" ", "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        try:
            amount = float(raw)
        except Exception:
            await reply(message, "عدد معتبر بفرستید.")
            return True
        await _set_pending(game, pid, "ad_income_reason", target=tid, amount=amount)
        await reply(message, "دلیل تغییر درآمد را بنویسید:")
        return True

    if kind == "ad_income_reason":
        tid = int(st.get("target"))
        amount = float(st.get("amount") or 0)
        reason = (text or "").strip()[:300] or "—"
        try:
            code = await game.resolve_country_for_player(tid)
            row = await game.db.fetchrow("SELECT daily_income FROM ng_countries WHERE country_code=$1", (code,)) if code else None
            before = float((row or {}).get("daily_income") or 0)
        except Exception:
            before = 0.0
        tok = adm.create_confirm_token(pid, {"op": "income", "target": tid, "amount": amount, "reason": reason, "before": before, "after": amount})
        await _clear_pending(game, pid)
        await reply(message, f"⚠️ تأیید تغییر درآمد\nبازیکن: {tid}\nفعلی: {int(before):,}\nجدید: {int(amount):,}\nدلیل: {reason}", ik([[("✅ تأیید", f"ad:confirm:{tok}"), ("❌ لغو", "ad:home")]]))
        return True

    if kind == "ad_hp":
        tid = int(st.get("target"))
        # rank HP cap checked after parse below
        raw = (text or "").replace(",", "").replace(" ", "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        try:
            hp = float(raw)
        except Exception:
            await reply(message, "عدد معتبر بفرستید.")
            return True
        my_rank = (await adm.get_rank(pid) or "").lower()
        from modules.ng.admin_system import HP_SET_CAPS
        cap = HP_SET_CAPS.get(my_rank, 1000)
        if cap is not None and float(hp) > float(cap):
            await reply(message, f"سقف HP رنک شما {int(cap)} است.")
            return True
        await _set_pending(game, pid, "ad_hp_reason", target=tid, hp=hp)
        await reply(message, "دلیل تغییر HP را بنویسید:")
        return True

    if kind == "ad_hp_reason":
        tid = int(st.get("target"))
        hp = float(st.get("hp") or 1)
        reason = (text or "").strip()[:300] or "—"
        try:
            code = await game.resolve_country_for_player(tid)
            row = await game.db.fetchrow("SELECT hp FROM ng_countries WHERE country_code=$1", (code,)) if code else None
            before = float((row or {}).get("hp") or 0)
        except Exception:
            before = 0.0
        tok = adm.create_confirm_token(pid, {"op": "hp", "target": tid, "hp": hp, "reason": reason, "before": before, "after": hp})
        await _clear_pending(game, pid)
        await reply(message, f"⚠️ تأیید تغییر HP\nبازیکن: {tid}\nفعلی: {int(before)}\nجدید: {int(hp)}\nدلیل: {reason}", ik([[("✅ تأیید", f"ad:confirm:{tok}"), ("❌ لغو", "ad:home")]]))
        return True


    if kind == "ad_duty_adjust":
        tid = int(st.get("target") or 0)
        raw = (text or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        try:
            minutes = int(float(raw.replace("+", "").strip()))
            if str(raw).strip().startswith("-") or minutes < 0:
                minutes = -abs(minutes)
        except Exception:
            await reply(message, "یک عدد دقیقه بفرستید (مثال: 30 یا -15).", ik([[("↩️", f"ad:staff:{tid}")]]))
            return True
        try:
            msg = await adm.adjust_duty_seconds(pid, tid, int(minutes) * 60)
        except Exception as e:
            await reply(message, f"❌ {e}")
            return True
        await _clear_pending(game, pid)
        await reply(message, msg, ik([[("👤 پروفایل", f"ad:staff:{tid}"), ("↩️", "ad:owner:list")]]))
        return True

    if kind == "ad_owner_msg":
        tid = int(st.get("target") or 0)
        body = (text or "").strip()
        if len(body) < 1:
            await reply(message, "متن پیام خالی است.")
            return True
        try:
            if hasattr(bot, "send_message"):
                await bot.send_message(int(tid), f"📨 پیام مدیریت:\n{body}"[:3500])
            await adm.log_action(pid, "staff_dm", tid, body[:200])
            await _clear_pending(game, pid)
            await reply(message, f"✅ پیام به ادمین `{tid}` ارسال شد.", ik([[("👤", f"ad:staff:{tid}")]]))
        except Exception as e:
            log.exception("staff dm")
            await reply(message, f"❌ ارسال ناموفق: {e}")
        return True

    if kind == "ad_player_msg":
        tid = int(st.get("target") or 0)
        body = (text or "").strip()
        if len(body) < 1:
            await reply(message, "متن پیام خالی است.")
            return True
        if not await adm.check_perm(pid, "players.message"):
            await reply(message, "❌ مجوز ندارید.")
            return True
        try:
            if hasattr(bot, "send_message"):
                await bot.send_message(int(tid), f"📨 پیام از پشتیبانی بازی:\n{body}"[:3500])
            await adm.log_action(pid, "player_dm", tid, body[:200])
            await _clear_pending(game, pid)
            await reply(message, f"✅ پیام به بازیکن `{tid}` ارسال شد.", ik([[("👤", f"ad:player:{tid}")]]))
        except Exception as e:
            await reply(message, f"❌ ارسال ناموفق: {e}")
        return True

    if kind == "ad_staff_add_id":
        rank_to = (st.get("rank") or "helper").lower()
        token = (text or "").strip()
        pl = await game.resolve_player_ref(token) if hasattr(game, "resolve_player_ref") else None
        if not pl:
            # try numeric
            try:
                digits = token.lstrip("@").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
                tid = int(digits)
                pl = {"player_id": tid}
            except Exception:
                await reply(message, "ایدی عددی یا @یوزرنیم معتبر بفرستید.")
                return True
        tid = int(pl["player_id"])
        my_rank = await adm.get_rank(pid)
        allowed = adm.assignable_ranks_for(my_rank or "")
        if rank_to not in allowed and not (hasattr(game, "is_primary_owner") and game.is_primary_owner(pid)):
            await reply(message, f"❌ رنک شما اجازه اعطای {rank_to} را ندارد.")
            return True
        try:
            msg = await adm.add_staff(pid, tid, rank_to)
        except Exception as e:
            await reply(message, f"❌ {e}")
            return True
        await _clear_pending(game, pid)
        await reply(message, msg if isinstance(msg, str) else f"✅ {tid} → {rank_to}", ik([[("🛡 استاف", "ad:staffmgmt")]]))
        return True

    if kind == "ad_staff_remove_id":
        token = (text or "").strip()
        pl = await game.resolve_player_ref(token) if hasattr(game, "resolve_player_ref") else None
        if not pl:
            try:
                digits = token.lstrip("@").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
                tid = int(digits)
            except Exception:
                await reply(message, "ایدی معتبر بفرستید.")
                return True
        else:
            tid = int(pl["player_id"])
        stf = await adm.get_staff(tid)
        if not stf or not int(stf.get("active") or 0):
            await reply(message, "این کاربر استاف فعال نیست.")
            return True
        my_rank = await adm.get_rank(pid)
        target_rank = str(stf.get("rank") or "")
        allowed = adm.assignable_ranks_for(my_rank or "")
        if target_rank not in allowed and not (hasattr(game, "is_primary_owner") and game.is_primary_owner(pid)):
            await reply(message, "❌ اجازه حذف این رنک را ندارید.")
            return True
        await _set_pending(game, pid, "ad_staff_remove_confirm", target=tid, rank=target_rank)
        await reply(
            message,
            f"حذف استاف؟\nID: {tid}\nرنک فعلی: {rank_label(target_rank)}\nکشور استاف پاک و بازیکن بدون کشور می‌شود.",
            ik([[("✅ تأیید حذف", f"ad:staffrmgo:{tid}"), ("❌ لغو", "ad:staffmgmt")]]),
        )
        return True

    if kind == "ad_tax_one_amt":
        raw = (text or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        try:
            amt = float(raw.replace(",", "").replace("_", ""))
        except Exception:
            await reply(message, "مبلغ عددی بفرستید.")
            return True
        if amt <= 0:
            await reply(message, "مبلغ باید مثبت باشد.")
            return True
        if not await adm.check_perm(pid, "players.tax"):
            await reply(message, "❌ مجوز ندارید.")
            return True
        tid = int(st.get("target") or 0)
        try:
            row = await game.db.fetchrow(
                "SELECT country_code FROM ng_countries WHERE owner_player_id=$1 LIMIT 1",
                (tid,),
            )
            code = (row or {}).get("country_code")
            if not code:
                msg = "این بازیکن کشور فعالی ندارد."
            elif hasattr(game, "admin_tax_user"):
                msg = await game.admin_tax_user(pid, str(code), amt)
            else:
                msg = "متد مالیات کاربر در دسترس نیست."
        except Exception as e:
            msg = f"❌ {e}"
        await _clear_pending(game, pid)
        await reply(message, str(msg)[:3500], ik([[("↩️", f"ad:player:{tid}"), ("↩️ پنل", "ad:home")]]))
        return True

    if kind == "ad_mass_tax_amt":
        raw = (text or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        try:
            amt = float(raw.replace(",", "").replace("_", ""))
        except Exception:
            await reply(message, "مبلغ عددی بفرستید.")
            return True
        my_rank = (await adm.get_rank(pid) or "").lower()
        if my_rank == "admin" and amt > 1_000_000_000:
            await reply(message, "سقف مالیات ادمین ۱ میلیارد است.")
            return True
        if not await adm.check_perm(pid, "mass.tax"):
            await reply(message, "❌ مجوز ندارید.")
            return True
        try:
            if hasattr(game, "global_tax"):
                res = await game.global_tax(pid, amt)
                if isinstance(res, dict):
                    msg = (
                        res.get("notice")
                        or f"✅ مالیات همگانی: {res.get('taxed', 0)} کشور / جمع {int(res.get('collected') or 0):,}"
                    )
                else:
                    msg = str(res)
            elif hasattr(game, "admin_global_tax"):
                res = await game.admin_global_tax(pid, amt)
                msg = res.get("notice") if isinstance(res, dict) else str(res)
            else:
                msg = "متد مالیات همگانی در دسترس نیست."
        except Exception as e:
            msg = f"❌ {e}"
        await _clear_pending(game, pid)
        await reply(message, msg, ik([[("↩️", "ad:home")]]))
        return True



    
    if kind == "ad_ban_target":
        token = (text or "").strip()
        tid = None
        try:
            if hasattr(game, "resolve_player_id"):
                tid = await game.resolve_player_id(token)
            elif hasattr(game, "resolve_player_ref"):
                pl = await game.resolve_player_ref(token)
                tid = int(pl["player_id"]) if pl else None
        except Exception:
            tid = None
        if not tid:
            try:
                digits = token.lstrip("@").translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
                tid = int(digits)
            except Exception:
                await reply(message, "بازیکن یافت نشد. ایدی عددی یا @ بفرستید.")
                return True
        await _set_pending(game, pid, "ad_ban_code", target=int(tid))
        await reply(message, f"بازیکن `{tid}` — کد بن را وارد کنید:", ik([cancel_row()]))
        return True

    if kind == "ad_ban_code":
        tid = int(st.get("target") or 0)
        code = (text or "").strip().lstrip("#")
        code = code.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        if not code or not code.isdigit():
            await reply(message, "کد بن باید عدد باشد.")
            return True
        try:
            if await game.is_ban_code_taken(code):
                await reply(message, "کد بن تکراری است. کد دیگری بفرستید.")
                return True
        except Exception:
            pass
        await _set_pending(game, pid, "ad_ban_days", target=tid, ban_code=code)
        my_rank = (await adm.get_rank(pid) or "").lower()
        cap = adm.ban_day_cap(my_rank)
        cap_txt = "بدون سقف / دائم مجاز" if cap is None else f"حداکثر {cap} روز (دائم فقط برای رنک بالاتر)"
        await reply(message, f"مرحله ۲/۴ — مدت به روز (یا «دائم»):\n{cap_txt}", ik([cancel_row()]))
        return True

    if kind == "ad_ban_days":
        tid = int(st.get("target") or 0)
        ban_code = st.get("ban_code")
        raw = (text or "").strip()
        permanent = False
        days = None
        if raw in ("دائم", "permanent", "perm"):
            permanent = True
            days = None
        else:
            try:
                days = int(float(raw.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))))
                if days <= 0:
                    await reply(message, "تعداد روز باید مثبت باشد یا «دائم».")
                    return True
            except Exception:
                await reply(message, "تعداد روز عددی یا «دائم» بفرستید.")
                return True
        my_rank = (await adm.get_rank(pid) or "").lower()
        cap = adm.ban_day_cap(my_rank)
        if permanent and cap is not None:
            await reply(message, "رنک شما اجازه بن دائم ندارد.")
            return True
        if (not permanent) and days is not None and cap is not None and int(days) > int(cap):
            await reply(message, f"سقف بن رنک شما {cap} روز است.")
            return True
        await _set_pending(
            game, pid, "ad_ban_pkg",
            target=tid, ban_code=ban_code, days=days, permanent=permanent,
        )
        await reply(message, "مرحله ۳/۴ — پکیج آن‌بن؟ بله / خیر", ik([cancel_row()]))
        return True

    if kind == "ad_ban_pkg":
        tid = int(st.get("target") or 0)
        ban_code = st.get("ban_code")
        days = st.get("days")
        permanent = bool(st.get("permanent"))
        ans = (text or "").strip().lower()
        pkg = ans in ("بله", "اری", "آره", "اره", "yes", "y", "1", "true")
        if ans not in ("بله", "خیر", "اری", "آره", "اره", "نه", "no", "n", "yes", "y", "0", "1", "true", "false"):
            await reply(message, "لطفاً فقط «بله» یا «خیر» بفرستید.")
            return True
        await _set_pending(
            game, pid, "ad_ban_reason",
            target=tid, ban_code=ban_code, days=days, permanent=permanent, pkg=pkg,
        )
        await reply(message, "مرحله ۴/۴ — دلیل بن را کامل بنویسید:", ik([cancel_row()]))
        return True

    if kind == "ad_ban_reason":
        tid = int(st.get("target") or 0)
        ban_code = st.get("ban_code")
        days = st.get("days")
        permanent = bool(st.get("permanent"))
        pkg = bool(st.get("pkg"))
        reason = (text or "").strip()
        if len(reason) < 2:
            await reply(message, "دلیل خیلی کوتاه است.")
            return True
        try:
            msg = await game.ban(
                pid,
                int(tid),
                reason,
                ban_code=str(ban_code) if ban_code else None,
                days=None if permanent else (int(days) if days is not None else None),
                permanent=permanent,
                unban_package=pkg,
            )
            # notify player + admin receipt
            try:
                ban = await game.get_ban_info(int(tid))
            except Exception:
                ban = None
            if ban and hasattr(bot, "send_message"):
                try:
                    await bot.send_message(int(tid), game.format_ban_user_notice(ban, str(tid)))
                except Exception:
                    pass
            if ban:
                try:
                    msg = game.format_ban_admin_receipt(ban)
                except Exception:
                    pass
            await adm.log_action(pid, "ban", tid, reason[:120])
        except Exception as e:
            msg = f"❌ {e}"
        await _clear_pending(game, pid)
        await reply(message, str(msg)[:3500], ik([[("👤", f"ad:player:{tid}")]]))
        return True

    if kind == "ad_set_country":
        tid = int(st.get("target") or 0)
        code = (text or "").strip().upper()
        try:
            if code in ("-", "NONE", "NULL", "حذف"):
                await game.db.execute("UPDATE ng_players SET country_code=NULL WHERE player_id=$1", (tid,))
                await game.db.execute(
                    "UPDATE ng_countries SET owner_player_id=NULL WHERE owner_player_id=$1 AND COALESCE(entity_type,'')<>'staff_hidden'",
                    (tid,),
                )
                msg = f"✅ کشور بازیکن {tid} حذف شد."
            elif hasattr(game, "admin_assign_country"):
                msg = await game.admin_assign_country(pid, tid, code)
            else:
                msg = "متد تنظیم کشور در دسترس نیست."
            await adm.log_action(pid, "set_country", tid, code)
        except Exception as e:
            msg = f"❌ {e}"
        await _clear_pending(game, pid)
        await reply(message, str(msg)[:3500], ik([[("👤", f"ad:player:{tid}")]]))
        return True

    if kind == "ad_ban_search":
        code = (text or "").strip().lstrip("#")
        ban = None
        try:
            if hasattr(game, "find_ban_by_code"):
                ban = await game.find_ban_by_code(code)
            elif hasattr(game, "get_ban_by_code"):
                ban = await game.get_ban_by_code(code)
        except Exception:
            ban = None
        if not ban:
            try:
                row = await game.db.fetchrow(
                    "SELECT * FROM ng_players WHERE ban_code=$1 ORDER BY player_id DESC LIMIT 1",
                    (code,),
                )
                ban = dict(row) if row else None
            except Exception:
                ban = None
        await _clear_pending(game, pid)
        if not ban:
            await reply(message, "کد بن یافت نشد.")
            return True
        try:
            text_out = game.format_ban_admin_receipt(ban)
        except Exception:
            text_out = (
                f"کد بن: #{ban.get('ban_code') or code}\n"
                f"بازیکن: {ban.get('player_id')}\n"
                f"دلیل: {ban.get('ban_reason') or ban.get('reason')}\n"
                f"توسط: {ban.get('banned_by')}\n"
                f"روز: {ban.get('ban_days')}\n"
                f"پکیج: {ban.get('unban_package')}"
            )
        await reply(message, str(text_out)[:3500], ik([[("↩️", "ad:home")]]))
        return True



    if kind == "ad_mass_money_amt":
        raw = (text or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        try:
            amt = float(raw.replace(",", ""))
        except Exception:
            await reply(message, "مبلغ عددی بفرستید.")
            return True
        if not await adm.check_perm(pid, "mass.money"):
            await reply(message, "❌ مجوز ندارید.")
            return True
        try:
            rows = await game.db.fetch(
                "SELECT country_code, treasury FROM ng_countries WHERE owner_player_id IS NOT NULL AND COALESCE(is_destroyed,0)=0"
            )
            n = 0
            for r in rows or []:
                await game.db.execute(
                    "UPDATE ng_countries SET treasury=COALESCE(treasury,0)+$1 WHERE country_code=$2",
                    (amt, r["country_code"]),
                )
                n += 1
            await adm.log_action(pid, "mass_money", 0, str(amt))
            msg = f"✅ به {n} کشور هر کدام {int(amt):,} اضافه شد."
        except Exception as e:
            msg = f"❌ {e}"
        await _clear_pending(game, pid)
        await reply(message, msg, ik([[("↩️", "ad:home")]]))
        return True


    if kind == "ad_mass_hp_amt":
        raw = (text or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
        try:
            amt = float(raw.replace(",", ""))
        except Exception:
            await reply(message, "عدد معتبر بفرستید.")
            return True
        if amt <= 0:
            await reply(message, "مقدار باید مثبت باشد.")
            return True
        if not await adm.check_perm(pid, "mass.hp"):
            await reply(message, "❌ مجوز ندارید.")
            return True
        try:
            rows = await game.db.fetch(
                """
                SELECT country_code, hp, max_hp FROM ng_countries
                WHERE owner_player_id IS NOT NULL AND COALESCE(is_destroyed,0)=0
                """
            )
            n = 0
            for r in rows or []:
                cur = float(r.get("hp") or 0)
                mx = float(r.get("max_hp") or 1000)
                if mx <= 0:
                    mx = 1000
                new_hp = min(mx, cur + amt)
                await game.db.execute(
                    "UPDATE ng_countries SET hp=$1 WHERE country_code=$2",
                    (new_hp, r["country_code"]),
                )
                n += 1
            await adm.log_action(pid, "mass_hp", 0, f"+{amt} n={n}")
            msg = f"✅ به {n} کشور تا +{int(amt)} اچ‌پی (با سقف max_hp) اعمال شد."
        except Exception as e:
            msg = f"❌ {e}"
        await _clear_pending(game, pid)
        await reply(message, msg, ik([[("↩️", "ad:home")]]))
        return True

    # Known admin pending prefix but no handler — keep pending and guide user
    if str(kind).startswith("ad_"):
        log.warning("unhandled admin pending kind=%s pid=%s", kind, pid)
        await reply(
            message,
            f"این مرحله (`{kind}`) هنوز کامل نیست یا کد اشتباه است.\nاز /aduty دوباره اقدام کنید. برای لغو: /cancel",
        )
        return True
    return False
