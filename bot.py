"""
MonsterStore15 — Telegram Shop Bot
Purple design, Stars + Rubles payments only.
"""

import asyncio
import logging
import os
from typing import Optional, Dict, Any

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    LabeledPrice, ReplyKeyboardMarkup, KeyboardButton,
    ReplyKeyboardRemove,
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, PreCheckoutQueryHandler,
    filters, ContextTypes,
)
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.request import HTTPXRequest

import database as db

# ── Config ─────────────────────────────────────────────────────────────────
BOT_TOKEN    = os.getenv("BOT_TOKEN", "")
ADMIN_ID     = int(os.getenv("ADMIN_ID", "0"))
SHOP_HANDLE  = "monsterban15"
REVIEWS_LINK = "https://t.me/MonsterStoreNovostnik"
RULES_LINK   = "https://telegra.ph/Politika-konfidencialnosti-bota-MonsterStore15-06-08"
REFERRAL_PCT = 15
STARS_TO_RUB = 2.0   # rate for balance top-up: 1 ⭐ → 2 ₽

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ── In-memory state machine ────────────────────────────────────────────────
# user_id → {"state": str, "data": dict}
user_states: Dict[int, Dict] = {}

def get_state(uid: int) -> Dict:
    return user_states.get(uid, {"state": "main", "data": {}})

def set_state(uid: int, state: str, data: Dict = None):
    user_states[uid] = {"state": state, "data": data or {}}

def clear_state(uid: int):
    user_states.pop(uid, None)

# ── Helpers ────────────────────────────────────────────────────────────────

def fmt_price(rub: float) -> str:
    return f"{rub:,.2f}".replace(",", " ").rstrip("0").rstrip(".")

def user_mention(u: Any) -> str:
    name = u.first_name or u.username or "Пользователь"
    if u.username:
        return f"@{u.username}"
    return name

async def safe_edit(msg, text: str, kb=None, parse_mode=ParseMode.HTML):
    try:
        await msg.edit_text(text, reply_markup=kb, parse_mode=parse_mode)
    except BadRequest:
        pass

async def notify_admin(app, text: str, user_id: int = None, reply_markup=None) -> Optional[int]:
    try:
        msg = await app.bot.send_message(
            ADMIN_ID, text, parse_mode=ParseMode.HTML, reply_markup=reply_markup
        )
        return msg.message_id
    except Exception as e:
        logger.error(f"Admin notify failed: {e}")
        return None

# ── Purple-themed message builders ─────────────────────────────────────────

HEADER = "🟣 <b>MonsterStore15</b>"
DIVIDER = "━━━━━━━━━━━━━━━━━━━━━━━━━━"
PROFILE_BANNER = "profile_banner.jpg"

def main_menu_text(user) -> str:
    from aiohttp import ClientSession
    return (
        f"{HEADER}\n\n"
        f"👋 Добро пожаловать, <b>{user.first_name or 'Покупатель'}</b>!\n\n"
        f"🟣 Ваш персональный магазин MonsterStore15\n"
        f"✨ Быстро, надёжно, выгодно!"
    )

def main_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            ["🛍 Каталог", "👤 Профиль"],
            ["💎 Рефералы", "🎟 Промокод"],
            ["💬 Поддержка", "📜 Правила"],
            ["🌟 Отзывы"],
        ],
        resize_keyboard=True,
    )

def back_inline(cb: str = "main") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Назад", callback_data=cb)]])

# ── /start ─────────────────────────────────────────────────────────────────

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    db.upsert_user(u.id, u.username, u.first_name)

    # Referral handling
    args = ctx.args
    if args and args[0].startswith("ref"):
        try:
            referrer = int(args[0][3:])
            if referrer != u.id:
                db.set_referrer(u.id, referrer)
        except ValueError:
            pass

    user = db.get_user(u.id)
    if not user["agreed_to_policy"]:
        await show_policy(update)
        return

    await show_main(update, ctx)


async def show_policy(update: Update):
    text = (
        f"{HEADER}\n\n"
        f"📋 Перед тем как начать, ознакомьтесь с политикой\n"
        f"конфиденциальности нашего магазина.\n\n"
        f"💜 Нажмите кнопку ниже, чтобы прочитать документ,\n"
        f"затем подтвердите согласие."
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📜 Политика конфиденциальности", url=RULES_LINK)],
        [InlineKeyboardButton("✅ Принимаю и продолжить", callback_data="agree_policy")],
    ])
    await update.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


async def show_main(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    clear_state(u.id)
    text = (
        f"{HEADER}\n\n"
        f"👋 Привет, <b>{u.first_name or user_mention(u)}</b>! Рады видеть тебя 💜\n\n"
        f"🏪 Это твой персональный магазин — выбирай товары,\n"
        f"копи баланс и зови друзей за бонусами!\n\n"
        f"{DIVIDER}"
    )
    msg = update.message or (update.callback_query.message if update.callback_query else None)
    if msg:
        await msg.reply_text(text, reply_markup=main_kb(), parse_mode=ParseMode.HTML)


# ── Policy agree ───────────────────────────────────────────────────────────

async def cb_agree_policy(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    u = q.from_user
    db.set_agreed(u.id)
    await safe_edit(
        q.message,
        f"✅ <b>Добро пожаловать!</b>\n\n"
        f"💜 Вы успешно подтвердили согласие с политикой.\n"
        f"🛍 Теперь вам открыт весь каталог MonsterStore15!",
    )
    await show_main(update, ctx)


# ── Shop ───────────────────────────────────────────────────────────────────

async def show_categories(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    cats = db.get_categories()
    text = (
        f"{HEADER}\n\n"
        f"🛍 <b>Каталог товаров</b>\n\n"
        f"📦 Разделов: <b>{len(cats)}</b> — выберите нужный:"
    )
    buttons = []
    for c in cats:
        buttons.append([InlineKeyboardButton(c["name"], callback_data=f"cat:{c['id']}")])
    buttons.append([InlineKeyboardButton("🔙 Назад", callback_data="main")])
    kb = InlineKeyboardMarkup(buttons)

    q = update.callback_query
    if q:
        await q.answer()
        await safe_edit(q.message, text, kb)
    else:
        await update.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


async def cb_cat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    cat_id = int(q.data.split(":")[1])
    subcats = db.get_subcategories(cat_id)
    products_direct = db.get_products(category_id=cat_id)

    if subcats:
        text = f"{HEADER}\n\n🛒 <b>Выберите подкатегорию:</b>"
        buttons = []
        for s in subcats:
            buttons.append([InlineKeyboardButton(s["name"], callback_data=f"subcat:{cat_id}:{s['id']}")])
        buttons.append([InlineKeyboardButton("🔙 Назад", callback_data="shop")])
        kb = InlineKeyboardMarkup(buttons)
        await safe_edit(q.message, text, kb)
    elif products_direct:
        await show_products_list(q.message, cat_id, None, products_direct)
    else:
        await safe_edit(
            q.message,
            f"{HEADER}\n\n😴 В этой категории пока нет товаров.\n\nМы скоро пополним ассортимент!",
            back_inline("shop"),
        )


async def cb_subcat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    _, cat_id, sub_id = q.data.split(":")
    cat_id, sub_id = int(cat_id), int(sub_id)
    products = db.get_products(subcategory_id=sub_id)
    await show_products_list(q.message, cat_id, sub_id, products)


async def show_products_list(message, cat_id: int, sub_id: int, products):
    if not products:
        text = f"{HEADER}\n\n😴 В этом разделе пока нет товаров."
        back = f"cat:{cat_id}" if sub_id else "shop"
        await safe_edit(message, text, back_inline(back))
        return

    text = f"{HEADER}\n\n✨ <b>Выберите товар:</b>"
    back_cb = f"cat:{cat_id}" if sub_id else "shop"
    buttons = []
    for p in products:
        label = p["name"]
        if p["price_stars"] > 0:
            label += f"  ·  {p['price_stars']} ⭐️"
        if p["stock"] == 0:
            label += "  ❌"
        buttons.append([InlineKeyboardButton(label, callback_data=f"prod:{p['id']}")])
    buttons.append([InlineKeyboardButton("◀️ Назад", callback_data=back_cb)])
    await safe_edit(message, text, InlineKeyboardMarkup(buttons))


async def cb_product(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    prod_id = int(q.data.split(":")[1])
    prod = db.get_product(prod_id)
    if not prod:
        await q.answer("❌ Товар не найден", show_alert=True)
        return

    stock_txt = "♾️ Неограничено" if prod["stock"] == -1 else (
        f"✅ {prod['stock']} шт." if prod["stock"] > 0 else "❌ Нет в наличии"
    )

    text = (
        f"{HEADER}\n\n"
        f"🛍 <b>{prod['name']}</b>\n\n"
        f"📝 {prod['description'] or 'Описание отсутствует'}\n\n"
        f"{DIVIDER}\n"
        f"💰 Цена: <b>{prod['price_stars']} ⭐️</b>"
        + (f"  /  <b>{fmt_price(prod['price_rub'])} ₽</b>" if prod["price_rub"] else "") +
        f"\n📦 В наличии: {stock_txt}\n"
        f"{DIVIDER}\n\n"
        f"💳 <i>Выберите удобный способ оплаты:</i>"
    )

    if prod["stock"] == 0:
        await safe_edit(q.message, text, back_inline(
            f"subcat:{prod['category_id']}:{prod['subcategory_id']}"
            if prod["subcategory_id"] else f"cat:{prod['category_id']}"
        ))
        return

    buttons = []
    if prod["accept_stars"] and prod["price_stars"] > 0:
        buttons.append([InlineKeyboardButton(
            f"⭐️ Оплатить Stars — {prod['price_stars']} ⭐️",
            callback_data=f"pay_stars:{prod_id}"
        )])
    if prod["accept_rubles"]:
        buttons.append([InlineKeyboardButton(
            f"💳 Оплатить рублями",
            callback_data=f"pay_rub:{prod_id}"
        )])
    if prod["accept_balance"] and prod["price_rub"] > 0:
        buttons.append([InlineKeyboardButton(
            f"💰 С баланса — {fmt_price(prod['price_rub'])} ₽",
            callback_data=f"pay_balance:{prod_id}"
        )])

    back_cb = (
        f"subcat:{prod['category_id']}:{prod['subcategory_id']}"
        if prod["subcategory_id"] else f"cat:{prod['category_id']}"
    )
    buttons.append([InlineKeyboardButton("◀️ Назад", callback_data=back_cb)])
    await safe_edit(q.message, text, InlineKeyboardMarkup(buttons))


# ── Payment: Stars ─────────────────────────────────────────────────────────

async def cb_pay_stars(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    prod_id = int(q.data.split(":")[1])
    prod = db.get_product(prod_id)
    if not prod or prod["price_stars"] <= 0:
        await q.answer("⭐️ Оплата звёздами недоступна", show_alert=True)
        return

    await q.message.reply_invoice(
        title=prod["name"],
        description=prod["description"] or f"Покупка: {prod['name']}",
        payload=f"prod_{prod_id}",
        currency="XTR",
        prices=[LabeledPrice(prod["name"], prod["price_stars"])],
    )
    await safe_edit(
        q.message,
        f"{HEADER}\n\n⏳ <b>Ожидание оплаты</b>\n\n"
        f"💳 Способ: <b>Telegram Stars</b>\n"
        f"⭐️ К оплате: <b>{prod['price_stars']} звёзд</b>\n\n"
        f"👆 Счёт отправлен выше — оплатите его и заказ будет оформлен автоматически.",
    )


async def pre_checkout(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.pre_checkout_query.answer(ok=True)


async def successful_payment(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    payment = update.message.successful_payment
    payload = payment.invoice_payload

    if payload.startswith("prod_"):
        prod_id = int(payload[5:])
        prod = db.get_product(prod_id)
        if prod:
            stars = payment.total_amount
            purchase_id = db.add_purchase(
                u.id, prod_id, prod["name"],
                stars * STARS_TO_RUB, stars, "stars", "completed"
            )
            sold_out = db.decrement_stock(prod_id)

            referrer_id, bonus = db.pay_referral_bonus(u.id, stars * STARS_TO_RUB)
            if referrer_id:
                try:
                    await ctx.bot.send_message(
                        referrer_id,
                        f"💜 <b>Реферальный бонус!</b>\n\n"
                        f"Ваш реферал совершил покупку.\n"
                        f"💰 Начислено: <b>+{fmt_price(bonus)} ₽</b>",
                        parse_mode=ParseMode.HTML,
                    )
                except Exception:
                    pass

            clear_user_promo = db.clear_user_promo
            clear_user_promo(u.id)

            await update.message.reply_text(
                f"{HEADER}\n\n"
                f"🎉 <b>Оплата прошла успешно!</b>\n\n"
                f"🛍 Товар: <b>{prod['name']}</b>\n"
                f"⭐️ Оплачено: <b>{stars} звёзд</b>\n\n"
                f"📬 Заказ передан администратору.\n"
                f"⏳ Совсем скоро выполним — спасибо за покупку! 💜",
                parse_mode=ParseMode.HTML,
                reply_markup=main_kb(),
            )

            await ctx.bot.send_message(
                ADMIN_ID,
                f"🛒 <b>Новая покупка (Stars)!</b>\n\n"
                f"👤 Пользователь: {user_mention(u)} (ID: <code>{u.id}</code>)\n"
                f"🛍 Товар: <b>{prod['name']}</b>\n"
                f"⭐️ Оплачено: <b>{stars} звёзд</b>\n"
                f"🔢 Заказ №{purchase_id}",
                parse_mode=ParseMode.HTML,
            )
            if sold_out:
                await ctx.bot.send_message(
                    ADMIN_ID,
                    f"⚠️ <b>Товар закончился!</b>\n\n"
                    f"🛍 <b>{prod['name']}</b> (ID: <code>{prod_id}</code>)\n\n"
                    f"Товар скрыт из каталога. Восстановите склад:",
                    parse_mode=ParseMode.HTML,
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton("📦 Восстановить склад", callback_data=f"adm_restock:{prod_id}:{prod['name'][:30]}")
                    ]]),
                )
    elif payload.startswith("topup_"):
        stars = payment.total_amount
        rub_amount = stars * STARS_TO_RUB
        db.add_balance(u.id, rub_amount)
        await update.message.reply_text(
            f"{HEADER}\n\n"
            f"✅ <b>Баланс успешно пополнен!</b>\n\n"
            f"⭐️ Списано: <b>{stars} звёзд</b>\n"
            f"💰 Зачислено: <b>+{fmt_price(rub_amount)} ₽</b>\n\n"
            f"💜 Можете использовать баланс для покупок!",
            parse_mode=ParseMode.HTML,
            reply_markup=main_kb(),
        )
    elif payload.startswith("invoice_stars_"):
        stars = payment.total_amount
        admin_id = int(payload[len("invoice_stars_"):]) if payload[len("invoice_stars_"):].isdigit() else ADMIN_ID
        await update.message.reply_text(
            f"{HEADER}\n\n"
            f"✅ <b>Оплата прошла успешно!</b>\n\n"
            f"⭐️ Оплачено: <b>{stars} звёзд</b>\n\n"
            f"Спасибо за оплату!",
            parse_mode=ParseMode.HTML,
            reply_markup=main_kb(),
        )
        try:
            await ctx.bot.send_message(
                admin_id,
                f"⭐️ <b>Счёт оплачен!</b>\n\n"
                f"👤 Пользователь: {user_mention(u)} (ID: <code>{u.id}</code>)\n"
                f"⭐️ Оплачено: <b>{stars} звёзд</b>",
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            pass


# ── Payment: Rubles (contact seller) ──────────────────────────────────────

async def cb_pay_rub(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    prod_id = int(q.data.split(":")[1])
    prod = db.get_product(prod_id)

    text = (
        f"{HEADER}\n\n"
        f"💳 <b>Оплата рублями</b>\n\n"
        f"🛍 Товар: <b>{prod['name'] if prod else 'N/A'}</b>\n\n"
        f"{DIVIDER}\n"
        f"💬 Напишите продавцу <b>@{SHOP_HANDLE}</b>,\n"
        f"назовите товар — он поможет с оплатой.\n"
        f"{DIVIDER}"
    )
    back_cb = (
        f"prod:{prod_id}" if prod else "shop"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"💬 Написать @{SHOP_HANDLE}", url=f"https://t.me/{SHOP_HANDLE}")],
        [InlineKeyboardButton("◀️ Назад", callback_data=back_cb)],
    ])
    await safe_edit(q.message, text, kb)


# ── Payment: Balance ───────────────────────────────────────────────────────

async def cb_pay_balance(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    prod_id = int(q.data.split(":")[1])
    prod = db.get_product(prod_id)
    u = q.from_user
    balance = db.get_balance(u.id)

    if not prod or prod["price_rub"] <= 0:
        await q.answer("❌ Оплата с баланса недоступна", show_alert=True)
        return

    promo = db.get_active_promo(u.id)
    price = prod["price_rub"]
    discount_txt = ""
    if promo and price >= promo["min_amount"]:
        disc = price * promo["discount_percent"] / 100
        price = price - disc
        discount_txt = f"\n🏷 Промокод: скидка {promo['discount_percent']}% (-{fmt_price(disc)} ₽)"

    text = (
        f"{HEADER}\n\n"
        f"🛒 <b>Подтверждение покупки</b>\n\n"
        f"🛍 Товар: <b>{prod['name']}</b>\n"
        f"💰 К оплате: <b>{fmt_price(price)} ₽</b>{discount_txt}\n"
        f"👛 Ваш баланс: <b>{fmt_price(balance)} ₽</b>"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Подтвердить оплату", callback_data=f"confirm_balance:{prod_id}:{price}")],
        [InlineKeyboardButton("◀️ Назад", callback_data=f"prod:{prod_id}")],
    ])
    await safe_edit(q.message, text, kb)


async def cb_confirm_balance(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    _, prod_id, price = q.data.split(":")
    prod_id, price = int(prod_id), float(price)
    prod = db.get_product(prod_id)
    u = q.from_user

    if not prod:
        await q.answer("❌ Товар не найден", show_alert=True)
        return

    success = db.deduct_balance(u.id, price)
    if not success:
        await safe_edit(
            q.message,
            f"{HEADER}\n\n❌ <b>Недостаточно средств на балансе!</b>\n\n"
            f"💰 Пополните баланс в разделе 👤 Профиль → 💳 Пополнить",
        )
        return

    purchase_id = db.add_purchase(u.id, prod_id, prod["name"], price, 0, "balance", "completed")
    sold_out = db.decrement_stock(prod_id)
    db.clear_user_promo(u.id)

    referrer_id, bonus = db.pay_referral_bonus(u.id, price)
    if referrer_id:
        try:
            await ctx.bot.send_message(
                referrer_id,
                f"💜 <b>Реферальный бонус!</b>\n\n💰 Начислено: <b>+{fmt_price(bonus)} ₽</b>",
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            pass

    await safe_edit(
        q.message,
        f"{HEADER}\n\n🎉 <b>Заказ оформлен!</b>\n\n"
        f"🛍 Товар: <b>{prod['name']}</b>\n"
        f"💰 Списано: <b>{fmt_price(price)} ₽</b>\n\n"
        f"📬 Заказ передан администратору.\n"
        f"⏳ Совсем скоро выполним — спасибо за покупку! 💜",
    )
    await ctx.bot.send_message(
        ADMIN_ID,
        f"🛒 <b>Новая покупка (Баланс)!</b>\n\n"
        f"👤 Пользователь: {user_mention(u)} (ID: <code>{u.id}</code>)\n"
        f"🛍 Товар: <b>{prod['name']}</b>\n"
        f"💰 Списано: <b>{fmt_price(price)} ₽</b>\n"
        f"🔢 Заказ №{purchase_id}",
        parse_mode=ParseMode.HTML,
    )
    if sold_out:
        await ctx.bot.send_message(
            ADMIN_ID,
            f"⚠️ <b>Товар закончился!</b>\n\n"
            f"🛍 <b>{prod['name']}</b> (ID: <code>{prod_id}</code>)\n\n"
            f"Товар скрыт из каталога. Восстановите склад:",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("📦 Восстановить склад", callback_data=f"adm_restock:{prod_id}:{prod['name'][:30]}")
            ]]),
        )


# ── Profile ────────────────────────────────────────────────────────────────

async def show_profile(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    user = db.get_user(u.id)
    refs = db.get_referral_count(u.id)
    promo = db.get_active_promo(u.id)
    promo_txt = f"🏷 {promo['code']} ({promo['discount_percent']}% скидка)" if promo else "нет"

    caption = (
        f"🆔 ID: <code>{u.id}</code>\n"
        f"🛒 Покупок: <b>{user['purchases_count']}</b>\n"
        f"💰 Баланс: <b>{fmt_price(user['balance'])} ₽</b>\n"
        f"📤 Пополнений: <b>{user['deposits_count']}</b>\n"
        f"🤝 Рефералов: <b>{refs}</b>\n"
        f"🎟 Промокод: <b>{promo_txt}</b>"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("💳 Пополнить баланс", callback_data="topup")],
        [InlineKeyboardButton("🧾 История покупок", callback_data="history")],
        [InlineKeyboardButton("💎 Реферальная программа", callback_data="referral")],
        [InlineKeyboardButton("📜 Правила", url=RULES_LINK)],
        [InlineKeyboardButton("◀️ Главное меню", callback_data="main")],
    ])
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.message.reply_photo(
            photo=open(PROFILE_BANNER, "rb"),
            caption=caption,
            reply_markup=kb,
            parse_mode=ParseMode.HTML,
        )
    else:
        await update.message.reply_photo(
            photo=open(PROFILE_BANNER, "rb"),
            caption=caption,
            reply_markup=kb,
            parse_mode=ParseMode.HTML,
        )


async def cb_history(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    u = q.from_user
    history = db.get_purchase_history(u.id)

    if not history:
        text = f"{HEADER}\n\n🧾 <b>История покупок</b>\n\n😴 Покупок пока нет.\n\nСамое время заглянуть в каталог! 🛍"
    else:
        lines = [f"{HEADER}\n\n🧾 <b>История покупок</b> (последние 20)\n"]
        for p in history:
            status_em = "✅" if p["status"] == "completed" else "⏳"
            method_map = {"stars": "⭐️ Stars", "balance": "💰 Баланс", "rubles": "💳 Рубли"}
            method = method_map.get(p["payment_method"], p["payment_method"])
            lines.append(
                f"{status_em} <b>{p['product_name']}</b> | {method} | {p['created_at'][:10]}"
            )
        text = "\n".join(lines)

    await safe_edit(q.message, text, back_inline("profile"))


# ── Top-up ─────────────────────────────────────────────────────────────────

async def cb_topup(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    set_state(q.from_user.id, "topup_amount")
    await safe_edit(
        q.message,
        f"{HEADER}\n\n💳 <b>Пополнение баланса</b>\n\n"
        f"Введите сумму пополнения в рублях:\n\n"
        f"<i>Минимальная сумма: 10 ₽</i>",
        back_inline("profile"),
    )


async def cb_topup_stars(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = get_state(q.from_user.id).get("data", {})
    amount_rub = data.get("topup_amount", 0)
    stars_needed = max(1, int(amount_rub / STARS_TO_RUB))

    await q.message.reply_invoice(
        title="Пополнение баланса MonsterStore15",
        description=f"Пополнение на {fmt_price(amount_rub)} ₽",
        payload=f"topup_{q.from_user.id}",
        currency="XTR",
        prices=[LabeledPrice("Пополнение баланса", stars_needed)],
    )
    clear_state(q.from_user.id)


async def cb_topup_rubles(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = get_state(q.from_user.id).get("data", {})
    amount_rub = data.get("topup_amount", 0)
    await safe_edit(
        q.message,
        f"{HEADER}\n\n💳 <b>Пополнение рублями</b>\n\n"
        f"💰 Сумма: <b>{fmt_price(amount_rub)} ₽</b>\n\n"
        f"📩 Напишите <b>@{SHOP_HANDLE}</b> для пополнения баланса рублями.\n"
        f"Укажите свой ID: <code>{q.from_user.id}</code> и сумму.",
        InlineKeyboardMarkup([
            [InlineKeyboardButton(f"✉️ Написать @{SHOP_HANDLE}", url=f"https://t.me/{SHOP_HANDLE}")],
            [InlineKeyboardButton("🔙 Назад", callback_data="profile")],
        ]),
    )
    clear_state(q.from_user.id)


# ── Referral ───────────────────────────────────────────────────────────────

async def show_referral(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user if update.message else update.callback_query.from_user
    uid = u.id
    bot_username = (await ctx.bot.get_me()).username
    ref_link = f"https://t.me/{bot_username}?start=ref{uid}"
    refs = db.get_referral_count(uid)

    text = (
        f"{HEADER}\n\n"
        f"💎 <b>Реферальная программа</b>\n\n"
        f"🤝 Приглашайте друзей и получайте <b>{REFERRAL_PCT}%</b>\n"
        f"с каждой их покупки прямо на баланс!\n\n"
        f"{DIVIDER}\n"
        f"🔗 Ваша ссылка для приглашений:\n"
        f"<code>{ref_link}</code>\n\n"
        f"👥 Приглашено друзей: <b>{refs}</b>\n"
        f"{DIVIDER}"
    )
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Главное меню", callback_data="main")]])

    if update.callback_query:
        await update.callback_query.answer()
        await safe_edit(update.callback_query.message, text, kb)
    else:
        await update.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


# ── Promo codes ────────────────────────────────────────────────────────────

async def show_promo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user if update.message else update.callback_query.from_user
    set_state(u.id, "promo_input")
    promo = db.get_active_promo(u.id)
    promo_txt = f"✅ {promo['code']} — {promo['description'] or str(promo['discount_percent']) + '% скидка'}" if promo else "нет"

    text = (
        f"{HEADER}\n\n"
        f"🎟 <b>Промокод</b>\n\n"
        f"Активный промокод: <b>{promo_txt}</b>\n\n"
        f"✏️ Введите промокод для активации скидки:"
    )
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Главное меню", callback_data="main")]])

    if update.callback_query:
        await update.callback_query.answer()
        await safe_edit(update.callback_query.message, text, kb)
    else:
        await update.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


# ── Support ────────────────────────────────────────────────────────────────

async def show_support(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user if update.message else update.callback_query.from_user
    set_state(u.id, "support_input")

    text = (
        f"{HEADER}\n\n"
        f"💬 <b>Поддержка</b>\n\n"
        f"📝 Напишите ваш вопрос или опишите ситуацию —\n"
        f"мы ответим как можно скорее 💜\n\n"
        f"<i>Сообщение будет передано администратору.</i>"
    )
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Главное меню", callback_data="main")]])

    if update.callback_query:
        await update.callback_query.answer()
        await safe_edit(update.callback_query.message, text, kb)
    else:
        await update.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


# ── Admin panel ────────────────────────────────────────────────────────────

def is_admin_check(uid: int) -> bool:
    return db.is_admin(uid, ADMIN_ID)


async def cmd_admin(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    if not is_admin_check(u.id):
        await update.message.reply_text("❌ Нет доступа.")
        return
    await show_admin_panel(update, ctx)


async def show_admin_panel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    clear_state(update.effective_user.id)
    text = (
        f"🔐 <b>Панель администратора</b>\n\n"
        f"MonsterStore15 — управление магазином\n\n"
        f"Выберите раздел:"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🗂 Категории", callback_data="adm_cats"),
         InlineKeyboardButton("📂 Подкатегории", callback_data="adm_subcats")],
        [InlineKeyboardButton("📦 Товары", callback_data="adm_products"),
         InlineKeyboardButton("🎟 Промокоды", callback_data="adm_promos")],
        [InlineKeyboardButton("📢 Рассылка", callback_data="adm_broadcast"),
         InlineKeyboardButton("📊 Статистика", callback_data="adm_stats")],
        [InlineKeyboardButton("💰 Баланс пользователя", callback_data="adm_topup_user")],
        [InlineKeyboardButton("⭐️ Выставить счёт Stars", callback_data="adm_invoice_stars")],
        [InlineKeyboardButton("➕ Добавить админа", callback_data="adm_add_admin"),
         InlineKeyboardButton("➖ Снять админа", callback_data="adm_rem_admin")],
    ])
    msg = update.message or update.callback_query.message
    if update.callback_query:
        await update.callback_query.answer()
        await safe_edit(msg, text, kb)
    else:
        await msg.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


# Admin: statistics
async def cb_adm_stats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    stats = db.get_user_stats()
    text = (
        f"╔═══ 📊 <b>Статистика</b> ═══╗\n\n"
        f"👥 Пользователей: <b>{stats['total_users']}</b>\n"
        f"🛒 Покупок: <b>{stats['total_purchases']}</b>\n"
        f"💰 Выручка (₽): <b>{fmt_price(stats['total_revenue'])} ₽</b>\n"
        f"⭐️ Выручка (Stars): <b>{stats['total_stars']}</b>"
    )
    await safe_edit(q.message, text, back_inline("admin_main"))


# Admin: Categories
async def cb_adm_cats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    cats = db.get_categories()
    text = f"╔═══ 🏷️ <b>Категории</b> ═══╗\n\n"
    if cats:
        for c in cats:
            text += f"• <b>{c['name']}</b> (ID: {c['id']})\n"
    else:
        text += "Категорий пока нет.\n"

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Добавить категорию", callback_data="adm_add_cat")],
        [InlineKeyboardButton("❌ Удалить категорию", callback_data="adm_del_cat")],
        [InlineKeyboardButton("🔙 Назад", callback_data="admin_main")],
    ])
    await safe_edit(q.message, text, kb)


async def cb_adm_add_cat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    set_state(q.from_user.id, "admin_add_cat")
    await safe_edit(
        q.message,
        f"╔═══ ➕ <b>Добавить категорию</b> ═══╗\n\n"
        f"Введите название новой категории:",
        back_inline("adm_cats"),
    )


async def cb_adm_del_cat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    cats = db.get_categories()
    if not cats:
        await q.answer("Категорий нет", show_alert=True)
        return
    buttons = [[InlineKeyboardButton(f"❌ {c['name']}", callback_data=f"del_cat:{c['id']}")] for c in cats]
    buttons.append([InlineKeyboardButton("🔙 Назад", callback_data="adm_cats")])
    await safe_edit(q.message, "Выберите категорию для удаления:", InlineKeyboardMarkup(buttons))


async def cb_del_cat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    cat_id = int(q.data.split(":")[1])
    db.delete_category(cat_id)
    await q.answer("✅ Категория удалена", show_alert=True)
    await cb_adm_cats(update, ctx)


# Admin: Subcategories
async def cb_adm_subcats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    cats = db.get_categories()
    if not cats:
        await q.answer("Сначала добавьте категории!", show_alert=True)
        return
    buttons = [[InlineKeyboardButton(c["name"], callback_data=f"adm_subcat_cat:{c['id']}")] for c in cats]
    buttons.append([InlineKeyboardButton("🔙 Назад", callback_data="admin_main")])
    await safe_edit(q.message, "╔═══ 📂 <b>Подкатегории</b> ═══╗\n\nВыберите категорию:", InlineKeyboardMarkup(buttons))


async def cb_adm_subcat_cat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    cat_id = int(q.data.split(":")[1])
    subcats = db.get_subcategories(cat_id)
    text = f"╔═══ 📂 <b>Подкатегории</b> ═══╗\n\n"
    if subcats:
        for s in subcats:
            text += f"• <b>{s['name']}</b> (ID: {s['id']})\n"
    else:
        text += "Подкатегорий пока нет.\n"

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Добавить подкатегорию", callback_data=f"adm_add_subcat:{cat_id}")],
        [InlineKeyboardButton("❌ Удалить подкатегорию", callback_data=f"adm_del_subcat:{cat_id}")],
        [InlineKeyboardButton("🔙 Назад", callback_data="adm_subcats")],
    ])
    await safe_edit(q.message, text, kb)


async def cb_adm_add_subcat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    cat_id = int(q.data.split(":")[1])
    set_state(q.from_user.id, "admin_add_subcat", {"cat_id": cat_id})
    await safe_edit(
        q.message,
        f"╔═══ ➕ <b>Добавить подкатегорию</b> ═══╗\n\nВведите название подкатегории:",
        back_inline(f"adm_subcat_cat:{cat_id}"),
    )


async def cb_adm_del_subcat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    cat_id = int(q.data.split(":")[1])
    subcats = db.get_subcategories(cat_id)
    if not subcats:
        await q.answer("Подкатегорий нет", show_alert=True)
        return
    buttons = [[InlineKeyboardButton(f"❌ {s['name']}", callback_data=f"del_subcat:{s['id']}")] for s in subcats]
    buttons.append([InlineKeyboardButton("🔙 Назад", callback_data=f"adm_subcat_cat:{cat_id}")])
    await safe_edit(q.message, "Выберите подкатегорию для удаления:", InlineKeyboardMarkup(buttons))


async def cb_del_subcat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    sub_id = int(q.data.split(":")[1])
    db.delete_subcategory(sub_id)
    await q.answer("✅ Подкатегория удалена", show_alert=True)


# Admin: Products
async def cb_adm_products(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    cats = db.get_categories()
    if not cats:
        await q.answer("Сначала добавьте категории!", show_alert=True)
        return
    buttons = [[InlineKeyboardButton(c["name"], callback_data=f"adm_prod_cat:{c['id']}")] for c in cats]
    buttons.append([InlineKeyboardButton("🔙 Назад", callback_data="admin_main")])
    await safe_edit(q.message, "╔═══ 🎁 <b>Товары</b> ═══╗\n\nВыберите категорию:", InlineKeyboardMarkup(buttons))


async def cb_adm_prod_cat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    cat_id = int(q.data.split(":")[1])
    subcats = db.get_subcategories(cat_id)
    prods_direct = db.get_products(category_id=cat_id)

    buttons = []
    if subcats:
        for s in subcats:
            buttons.append([InlineKeyboardButton(f"📂 {s['name']}", callback_data=f"adm_prod_subcat:{cat_id}:{s['id']}")])
    buttons.append([InlineKeyboardButton("➕ Добавить товар сюда", callback_data=f"adm_add_prod:{cat_id}:0")])
    buttons.append([InlineKeyboardButton("❌ Удалить товар", callback_data=f"adm_del_prod_list:{cat_id}")])
    buttons.append([InlineKeyboardButton("🔙 Назад", callback_data="adm_products")])

    text = f"╔═══ 🎁 <b>Товары</b> ═══╗\n\nКатегория выбрана. Выберите подкатегорию или добавьте товар напрямую."
    await safe_edit(q.message, text, InlineKeyboardMarkup(buttons))


async def cb_adm_prod_subcat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    _, cat_id, sub_id = q.data.split(":")
    cat_id, sub_id = int(cat_id), int(sub_id)
    prods = db.get_products(subcategory_id=sub_id)
    text = f"╔═══ 🎁 <b>Товары в подкатегории</b> ═══╗\n\n"
    if prods:
        for p in prods:
            text += f"• {p['name']} | ⭐️ {p['price_stars']} | 💰 {fmt_price(p['price_rub'])} ₽ | Склад: {p['stock'] if p['stock'] != -1 else '∞'}\n"
    else:
        text += "Товаров нет.\n"

    buttons = [
        [InlineKeyboardButton("➕ Добавить товар", callback_data=f"adm_add_prod:{cat_id}:{sub_id}")],
        [InlineKeyboardButton("❌ Удалить товар", callback_data=f"adm_del_prod_subcat:{sub_id}")],
        [InlineKeyboardButton("🔙 Назад", callback_data=f"adm_prod_cat:{cat_id}")],
    ]
    await safe_edit(q.message, text, InlineKeyboardMarkup(buttons))


async def cb_adm_add_prod(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    _, cat_id, sub_id = q.data.split(":")
    cat_id, sub_id = int(cat_id), int(sub_id) if sub_id != "0" else None
    set_state(q.from_user.id, "admin_prod_name", {"cat_id": cat_id, "sub_id": sub_id})
    await safe_edit(
        q.message,
        f"╔═══ ➕ <b>Новый товар</b> ═══╗\n\n"
        f"Шаг 1/5: Введите <b>название</b> товара:",
    )


async def cb_adm_del_prod_list(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    cat_id = int(q.data.split(":")[1])
    prods = db.get_products(category_id=cat_id)
    if not prods:
        await q.answer("Товаров нет", show_alert=True)
        return
    buttons = [[InlineKeyboardButton(f"❌ {p['name']}", callback_data=f"del_prod:{p['id']}")] for p in prods]
    buttons.append([InlineKeyboardButton("🔙 Назад", callback_data=f"adm_prod_cat:{cat_id}")])
    await safe_edit(q.message, "Выберите товар для удаления:", InlineKeyboardMarkup(buttons))


async def cb_adm_del_prod_subcat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    sub_id = int(q.data.split(":")[1])
    prods = db.get_products(subcategory_id=sub_id)
    if not prods:
        await q.answer("Товаров нет", show_alert=True)
        return
    buttons = [[InlineKeyboardButton(f"❌ {p['name']}", callback_data=f"del_prod:{p['id']}")] for p in prods]
    buttons.append([InlineKeyboardButton("🔙 Назад", callback_data="adm_products")])
    await safe_edit(q.message, "Выберите товар для удаления:", InlineKeyboardMarkup(buttons))


async def cb_del_prod(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    prod_id = int(q.data.split(":")[1])
    db.delete_product(prod_id)
    await q.answer("✅ Товар удалён", show_alert=True)


# Admin: Promo codes
async def cb_adm_promos(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    promos = db.get_all_promos()
    text = f"╔═══ 🏷 <b>Промокоды</b> ═══╗\n\n"
    if promos:
        for p in promos:
            status = "✅" if p["is_active"] else "❌"
            text += (
                f"{status} <b>{p['code']}</b> — {p['discount_percent']}% скидка"
                + (f" | +{p['bonus_balance']} ₽" if p["bonus_balance"] else "") +
                f" | Использований: {p['uses_count']}"
                + (f"/{p['max_uses']}" if p["max_uses"] != -1 else "") + "\n"
            )
    else:
        text += "Промокодов пока нет.\n"

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Добавить промокод", callback_data="adm_add_promo")],
        [InlineKeyboardButton("🔄 Вкл/Выкл промокод", callback_data="adm_toggle_promo")],
        [InlineKeyboardButton("🔙 Назад", callback_data="admin_main")],
    ])
    await safe_edit(q.message, text, kb)


async def cb_adm_add_promo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    set_state(q.from_user.id, "admin_promo_code")
    await safe_edit(
        q.message,
        f"╔═══ ➕ <b>Новый промокод</b> ═══╗\n\n"
        f"Шаг 1/4: Введите <b>код</b> промокода (латиницей, без пробелов):",
        back_inline("adm_promos"),
    )


async def cb_adm_toggle_promo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    promos = db.get_all_promos()
    if not promos:
        await q.answer("Промокодов нет", show_alert=True)
        return
    buttons = [
        [InlineKeyboardButton(
            f"{'✅' if p['is_active'] else '❌'} {p['code']}",
            callback_data=f"toggle_promo:{p['id']}"
        )]
        for p in promos
    ]
    buttons.append([InlineKeyboardButton("🔙 Назад", callback_data="adm_promos")])
    await safe_edit(q.message, "Выберите промокод для переключения:", InlineKeyboardMarkup(buttons))


async def cb_toggle_promo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    promo_id = int(q.data.split(":")[1])
    db.toggle_promo(promo_id)
    await q.answer("✅ Статус промокода изменён", show_alert=True)
    await cb_adm_promos(update, ctx)


# Admin: Add/remove admins
async def cb_adm_add_admin(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    set_state(q.from_user.id, "admin_add_admin")
    await safe_edit(
        q.message,
        f"╔═══ ➕ <b>Добавить администратора</b> ═══╗\n\n"
        f"Введите Telegram ID нового администратора:",
        back_inline("admin_main"),
    )


async def cb_adm_rem_admin(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    set_state(q.from_user.id, "admin_rem_admin")
    admins = db.get_all_admins()
    text = f"╔═══ ➖ <b>Снять администратора</b> ═══╗\n\n"
    if admins:
        text += "Текущие администраторы:\n" + "\n".join([f"• <code>{a}</code>" for a in admins])
    else:
        text += "Дополнительных администраторов нет.\n"
    text += "\n\nВведите Telegram ID администратора для удаления:"
    await safe_edit(q.message, text, back_inline("admin_main"))


# Admin: Broadcast
async def cb_adm_broadcast(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    set_state(q.from_user.id, "admin_broadcast")
    await safe_edit(
        q.message,
        f"╔═══ 📢 <b>Рассылка</b> ═══╗\n\n"
        f"Введите текст сообщения для рассылки всем пользователям:",
        back_inline("admin_main"),
    )


# Admin: Topup user balance
async def cb_adm_topup_user(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    set_state(q.from_user.id, "admin_topup_user")
    await safe_edit(
        q.message,
        f"╔═══ 💰 <b>Пополнение баланса</b> ═══╗\n\n"
        f"Введите в формате:\n<code>USER_ID СУММА</code>\n\n"
        f"Пример: <code>123456789 500</code>",
        back_inline("admin_main"),
    )


# Admin: Restore product stock
async def cb_adm_restock(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    parts = q.data.split(":", 2)
    prod_id = int(parts[1])
    prod_name = parts[2] if len(parts) > 2 else f"ID {prod_id}"
    set_state(q.from_user.id, "admin_restock_qty", {"prod_id": prod_id, "prod_name": prod_name})
    await q.message.reply_text(
        f"╔═══ 📦 <b>Восстановление склада</b> ═══╗\n\n"
        f"🛍 Товар: <b>{prod_name}</b>\n\n"
        f"Введите новое количество товара:",
        parse_mode=ParseMode.HTML,
    )


# Admin: Send Stars invoice to user
async def cb_adm_invoice_stars(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin_check(q.from_user.id):
        return
    set_state(q.from_user.id, "admin_invoice_stars")
    await safe_edit(
        q.message,
        f"╔═══ ⭐️ <b>Выставить счёт Stars</b> ═══╗\n\n"
        f"Введите в формате:\n<code>USER_ID КОЛИЧЕСТВО_ЗВЁЗД ОПИСАНИЕ</code>\n\n"
        f"Пример: <code>123456789 50 Оплата заказа</code>\n\n"
        f"Описание можно не указывать.",
        back_inline("admin_main"),
    )


# ── Main message router ────────────────────────────────────────────────────

async def on_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    u = update.effective_user
    text = update.message.text.strip()
    state = get_state(u.id)
    s = state["state"]
    data = state["data"]

    # Check if admin is replying to a support message (reply in admin chat)
    if (is_admin_check(u.id)
            and update.message.reply_to_message
            and update.message.chat_id == u.id):
        orig_msg_id = update.message.reply_to_message.message_id
        target_user = db.get_user_by_forwarded_msg(orig_msg_id)
        if target_user:
            try:
                await ctx.bot.send_message(
                    target_user,
                    f"╔═══ 💜 <b>MonsterStore15</b> ═══╗\n\n"
                    f"📢 <b>Ответ от техподдержки:</b>\n\n{text}",
                    parse_mode=ParseMode.HTML,
                )
                await update.message.reply_text("✅ Ответ отправлен пользователю.")
            except Exception as e:
                await update.message.reply_text(f"❌ Не удалось отправить: {e}")
            return

    # Main menu buttons
    if text == "🛍 Каталог":
        await show_categories(update, ctx)
        return
    elif text == "👤 Профиль":
        await show_profile(update, ctx)
        return
    elif text == "💎 Рефералы":
        await show_referral(update, ctx)
        return
    elif text == "🎟 Промокод":
        await show_promo(update, ctx)
        return
    elif text == "💬 Поддержка":
        await show_support(update, ctx)
        return
    elif text == "📜 Правила":
        await update.message.reply_text(
            f"{HEADER}\n\n📜 <b>Политика конфиденциальности</b>\n\nОткройте документ по ссылке:",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📜 Открыть документ", url=RULES_LINK)]]),
            parse_mode=ParseMode.HTML,
        )
        return
    elif text == "🌟 Отзывы":
        await update.message.reply_text(
            f"{HEADER}\n\n🌟 <b>Отзывы покупателей</b>\n\nЧитайте отзывы в нашем канале:",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🌟 Открыть канал отзывов", url=REVIEWS_LINK)]]),
            parse_mode=ParseMode.HTML,
        )
        return

    # State-based handling
    if s == "topup_amount":
        try:
            amount = float(text.replace(",", "."))
            if amount < 10:
                await update.message.reply_text("❌ Минимальная сумма пополнения: 10 ₽")
                return
            stars_needed = max(1, int(amount / STARS_TO_RUB))
            set_state(u.id, "topup_method", {"topup_amount": amount})
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton(
                    f"⭐️ Telegram Stars ({stars_needed} ⭐️)",
                    callback_data="topup_stars"
                )],
                [InlineKeyboardButton(
                    f"💳 Рубли (через @{SHOP_HANDLE})",
                    callback_data="topup_rubles"
                )],
                [InlineKeyboardButton("🔙 Назад", callback_data="profile")],
            ])
            await update.message.reply_text(
                f"{HEADER}\n\n"
                f"💳 <b>Пополнение: {fmt_price(amount)} ₽</b>\n\n"
                f"Выберите способ оплаты:",
                reply_markup=kb,
                parse_mode=ParseMode.HTML,
            )
        except ValueError:
            await update.message.reply_text("❌ Введите корректную сумму цифрами.")

    elif s == "promo_input":
        promo = db.get_promo_by_code(text.upper())
        if not promo:
            await update.message.reply_text(
                f"❌ Промокод <b>{text}</b> не найден или недействителен.",
                parse_mode=ParseMode.HTML,
            )
            return
        if promo.get("max_uses") != -1 and promo["uses_count"] >= promo["max_uses"]:
            await update.message.reply_text("❌ Промокод исчерпан.")
            return
        if db.has_used_promo(u.id, promo["id"]):
            await update.message.reply_text("❌ Вы уже использовали этот промокод.")
            return
        db.activate_promo(u.id, promo["id"])
        db.set_user_promo(u.id, promo["id"])
        bonus_txt = f"+{promo['bonus_balance']} ₽ на баланс" if promo["bonus_balance"] else ""
        if promo["bonus_balance"]:
            db.add_balance(u.id, promo["bonus_balance"])
        clear_state(u.id)
        await update.message.reply_text(
            f"{HEADER}\n\n✅ <b>Промокод активирован!</b>\n\n"
            f"🏷 Код: <b>{promo['code']}</b>\n"
            f"🎁 Скидка: <b>{promo['discount_percent']}%</b>"
            + (f"\n💰 Бонус: <b>{bonus_txt}</b>" if bonus_txt else "") +
            f"\n📝 {promo['description'] or ''}",
            parse_mode=ParseMode.HTML,
            reply_markup=main_kb(),
        )

    elif s == "support_input":
        # Forward to admin
        fwd = await ctx.bot.send_message(
            ADMIN_ID,
            f"╔═══ 🆘 <b>Сообщение от пользователя</b> ═══╗\n\n"
            f"👤 {user_mention(u)} (ID: <code>{u.id}</code>)\n\n"
            f"💬 {text}",
            parse_mode=ParseMode.HTML,
        )
        db.add_support_thread(u.id, fwd.message_id)
        clear_state(u.id)
        await update.message.reply_text(
            f"{HEADER}\n\n✅ <b>Сообщение отправлено!</b>\n\n"
            f"⏳ Администратор ответит вам в ближайшее время.",
            parse_mode=ParseMode.HTML,
            reply_markup=main_kb(),
        )

    # Admin states
    elif s == "admin_add_cat" and is_admin_check(u.id):
        db.add_category(text)
        clear_state(u.id)
        await update.message.reply_text(
            f"✅ Категория <b>{text}</b> добавлена!", parse_mode=ParseMode.HTML
        )

    elif s == "admin_add_subcat" and is_admin_check(u.id):
        cat_id = data.get("cat_id")
        db.add_subcategory(cat_id, text)
        clear_state(u.id)
        await update.message.reply_text(
            f"✅ Подкатегория <b>{text}</b> добавлена!", parse_mode=ParseMode.HTML
        )

    elif s == "admin_prod_name" and is_admin_check(u.id):
        set_state(u.id, "admin_prod_desc", {**data, "name": text})
        await update.message.reply_text(
            f"Шаг 2/5: Введите <b>описание</b> товара (или «-» пропустить):",
            parse_mode=ParseMode.HTML,
        )

    elif s == "admin_prod_desc" and is_admin_check(u.id):
        desc = "" if text == "-" else text
        set_state(u.id, "admin_prod_price_stars", {**data, "description": desc})
        await update.message.reply_text(
            f"Шаг 3/5: Введите <b>цену в Stars</b> (целое число, 0 = не принимать Stars):",
            parse_mode=ParseMode.HTML,
        )

    elif s == "admin_prod_price_stars" and is_admin_check(u.id):
        try:
            stars = max(0, int(text))
            set_state(u.id, "admin_prod_price_rub", {**data, "price_stars": stars})
            await update.message.reply_text(
                f"Шаг 4/5: Введите <b>цену в рублях</b> (0 = не принимать баланс/рубли):",
                parse_mode=ParseMode.HTML,
            )
        except ValueError:
            await update.message.reply_text("❌ Введите целое число.")

    elif s == "admin_prod_price_rub" and is_admin_check(u.id):
        try:
            rub = max(0.0, float(text.replace(",", ".")))
            set_state(u.id, "admin_prod_stock", {**data, "price_rub": rub})
            await update.message.reply_text(
                f"Шаг 5/5: Введите <b>количество в наличии</b> (-1 = неограничено):",
                parse_mode=ParseMode.HTML,
            )
        except ValueError:
            await update.message.reply_text("❌ Введите число.")

    elif s == "admin_prod_stock" and is_admin_check(u.id):
        try:
            stock = int(text)
            prod_id = db.add_product({
                "category_id": data["cat_id"],
                "subcategory_id": data.get("sub_id"),
                "name": data["name"],
                "description": data.get("description", ""),
                "price_stars": data.get("price_stars", 0),
                "price_rub": data.get("price_rub", 0),
                "stock": stock,
                "delivery_type": "manual",
                "accept_stars": 1 if data.get("price_stars", 0) > 0 else 0,
                "accept_rubles": 1,
                "accept_balance": 1 if data.get("price_rub", 0) > 0 else 0,
            })
            clear_state(u.id)
            await update.message.reply_text(
                f"✅ <b>Товар добавлен!</b>\n\n"
                f"🛍 {data['name']}\n"
                f"⭐️ Stars: {data.get('price_stars', 0)}\n"
                f"💰 Рублей: {fmt_price(data.get('price_rub', 0))}\n"
                f"📦 В наличии: {'∞' if stock == -1 else stock}\n"
                f"🔢 ID товара: {prod_id}",
                parse_mode=ParseMode.HTML,
            )
        except ValueError:
            await update.message.reply_text("❌ Введите целое число.")

    elif s == "admin_promo_code" and is_admin_check(u.id):
        code = text.upper().replace(" ", "")
        set_state(u.id, "admin_promo_discount", {"code": code})
        await update.message.reply_text(
            f"Шаг 2/4: Введите <b>скидку в процентах</b> (например: 20):",
            parse_mode=ParseMode.HTML,
        )

    elif s == "admin_promo_discount" and is_admin_check(u.id):
        try:
            disc = float(text)
            set_state(u.id, "admin_promo_bonus", {**data, "discount": disc})
            await update.message.reply_text(
                f"Шаг 3/4: Введите <b>бонус на баланс в рублях</b> (0 = без бонуса):",
                parse_mode=ParseMode.HTML,
            )
        except ValueError:
            await update.message.reply_text("❌ Введите число.")

    elif s == "admin_promo_bonus" and is_admin_check(u.id):
        try:
            bonus = float(text)
            set_state(u.id, "admin_promo_max_uses", {**data, "bonus": bonus})
            await update.message.reply_text(
                f"Шаг 4/4: Введите <b>максимальное число активаций</b> (-1 = неограничено):",
                parse_mode=ParseMode.HTML,
            )
        except ValueError:
            await update.message.reply_text("❌ Введите число.")

    elif s == "admin_promo_max_uses" and is_admin_check(u.id):
        try:
            max_uses = int(text)
            promo_id = db.add_promo(
                data["code"], data["discount"], data["bonus"],
                f"{data['discount']}% скидка", 0, max_uses
            )
            clear_state(u.id)
            await update.message.reply_text(
                f"✅ Промокод <b>{data['code']}</b> создан!\n"
                f"🎁 Скидка: {data['discount']}%\n"
                f"💰 Бонус: {data['bonus']} ₽\n"
                f"🔢 Активаций: {'∞' if max_uses == -1 else max_uses}",
                parse_mode=ParseMode.HTML,
            )
        except ValueError:
            await update.message.reply_text("❌ Введите целое число.")

    elif s == "admin_add_admin" and is_admin_check(u.id):
        try:
            new_admin = int(text)
            db.add_admin(new_admin)
            clear_state(u.id)
            await update.message.reply_text(f"✅ Администратор <code>{new_admin}</code> добавлен!", parse_mode=ParseMode.HTML)
        except ValueError:
            await update.message.reply_text("❌ Введите числовой Telegram ID.")

    elif s == "admin_rem_admin" and is_admin_check(u.id):
        try:
            rem_admin = int(text)
            db.remove_admin(rem_admin)
            clear_state(u.id)
            await update.message.reply_text(f"✅ Администратор <code>{rem_admin}</code> снят.", parse_mode=ParseMode.HTML)
        except ValueError:
            await update.message.reply_text("❌ Введите числовой Telegram ID.")

    elif s == "admin_broadcast" and is_admin_check(u.id):
        users = db.get_all_users()
        clear_state(u.id)
        sent, failed = 0, 0
        for usr in users:
            try:
                await ctx.bot.send_message(
                    usr["telegram_id"],
                    f"📢 <b>Сообщение от MonsterStore15</b>\n\n{text}",
                    parse_mode=ParseMode.HTML,
                )
                sent += 1
                await asyncio.sleep(0.05)
            except Exception:
                failed += 1
        await update.message.reply_text(
            f"✅ Рассылка завершена!\n📤 Отправлено: {sent}\n❌ Ошибок: {failed}"
        )

    elif s == "admin_restock_qty" and is_admin_check(u.id):
        try:
            qty = int(text)
            if qty <= 0:
                raise ValueError
            prod_id = data["prod_id"]
            prod_name = data.get("prod_name", f"ID {prod_id}")
            db.restore_stock(prod_id, qty)
            clear_state(u.id)
            await update.message.reply_text(
                f"✅ Склад товара <b>{prod_name}</b> восстановлен!\n"
                f"📦 Новый остаток: <b>{qty} шт.</b>\n\n"
                f"Товар снова виден в каталоге.",
                parse_mode=ParseMode.HTML,
            )
        except (ValueError, KeyError):
            await update.message.reply_text("❌ Введите целое число больше 0")

    elif s == "admin_topup_user" and is_admin_check(u.id):
        try:
            parts = text.split()
            target_id, amount = int(parts[0]), float(parts[1])
            db.add_balance(target_id, amount)
            clear_state(u.id)
            await update.message.reply_text(
                f"✅ Баланс пользователя <code>{target_id}</code> пополнен на <b>{fmt_price(amount)} ₽</b>",
                parse_mode=ParseMode.HTML,
            )
            try:
                await ctx.bot.send_message(
                    target_id,
                    f"{HEADER}\n\n💰 <b>Ваш баланс пополнен!</b>\n\n"
                    f"Начислено: <b>+{fmt_price(amount)} ₽</b>\n\n"
                    f"Проверьте ваш профиль 👤",
                    parse_mode=ParseMode.HTML,
                )
            except Exception:
                pass
        except (ValueError, IndexError):
            await update.message.reply_text("❌ Формат: USER_ID СУММА\nПример: 123456789 500")

    elif s == "admin_invoice_stars" and is_admin_check(u.id):
        try:
            parts = text.split(maxsplit=2)
            if len(parts) < 2:
                raise ValueError
            target_id = int(parts[0])
            stars_amount = int(parts[1])
            if stars_amount <= 0:
                raise ValueError
            description = parts[2] if len(parts) > 2 else "Счёт на оплату"
            clear_state(u.id)
            await ctx.bot.send_invoice(
                chat_id=target_id,
                title="⭐️ Счёт на оплату",
                description=description,
                payload=f"invoice_stars_{u.id}",
                currency="XTR",
                prices=[LabeledPrice(description, stars_amount)],
            )
            await update.message.reply_text(
                f"✅ Счёт на <b>{stars_amount} ⭐️</b> отправлен пользователю <code>{target_id}</code>",
                parse_mode=ParseMode.HTML,
            )
        except (ValueError, IndexError):
            await update.message.reply_text(
                "❌ Формат: USER_ID КОЛИЧЕСТВО_ЗВЁЗД ОПИСАНИЕ\n"
                "Пример: <code>123456789 50 Оплата заказа</code>",
                parse_mode=ParseMode.HTML,
            )
        except Exception as e:
            await update.message.reply_text(
                f"❌ Не удалось отправить счёт: {e}",
                parse_mode=ParseMode.HTML,
            )


# ── Callback router ────────────────────────────────────────────────────────

async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    d = q.data

    # Ensure user is registered
    u = q.from_user
    db.upsert_user(u.id, u.username, u.first_name)

    if d == "main":
        await q.answer()
        clear_state(u.id)
        await show_main(update, ctx)
    elif d == "agree_policy":
        await cb_agree_policy(update, ctx)
    elif d == "shop":
        await show_categories(update, ctx)
    elif d.startswith("cat:"):
        await cb_cat(update, ctx)
    elif d.startswith("subcat:"):
        await cb_subcat(update, ctx)
    elif d.startswith("prod:"):
        await cb_product(update, ctx)
    elif d.startswith("pay_stars:"):
        await cb_pay_stars(update, ctx)
    elif d.startswith("pay_rub:"):
        await cb_pay_rub(update, ctx)
    elif d.startswith("pay_balance:"):
        await cb_pay_balance(update, ctx)
    elif d.startswith("confirm_balance:"):
        await cb_confirm_balance(update, ctx)
    elif d == "profile":
        await show_profile(update, ctx)
    elif d == "topup":
        await cb_topup(update, ctx)
    elif d == "topup_stars":
        await cb_topup_stars(update, ctx)
    elif d == "topup_rubles":
        await cb_topup_rubles(update, ctx)
    elif d == "history":
        await cb_history(update, ctx)
    elif d == "referral":
        await show_referral(update, ctx)
    elif d == "admin_main":
        await show_admin_panel(update, ctx)
    elif d == "adm_stats":
        await cb_adm_stats(update, ctx)
    elif d == "adm_cats":
        await cb_adm_cats(update, ctx)
    elif d == "adm_add_cat":
        await cb_adm_add_cat(update, ctx)
    elif d == "adm_del_cat":
        await cb_adm_del_cat(update, ctx)
    elif d.startswith("del_cat:"):
        await cb_del_cat(update, ctx)
    elif d == "adm_subcats":
        await cb_adm_subcats(update, ctx)
    elif d.startswith("adm_subcat_cat:"):
        await cb_adm_subcat_cat(update, ctx)
    elif d.startswith("adm_add_subcat:"):
        await cb_adm_add_subcat(update, ctx)
    elif d.startswith("adm_del_subcat:"):
        await cb_adm_del_subcat(update, ctx)
    elif d.startswith("del_subcat:"):
        await cb_del_subcat(update, ctx)
    elif d == "adm_products":
        await cb_adm_products(update, ctx)
    elif d.startswith("adm_prod_cat:"):
        await cb_adm_prod_cat(update, ctx)
    elif d.startswith("adm_prod_subcat:"):
        await cb_adm_prod_subcat(update, ctx)
    elif d.startswith("adm_add_prod:"):
        await cb_adm_add_prod(update, ctx)
    elif d.startswith("adm_del_prod_list:"):
        await cb_adm_del_prod_list(update, ctx)
    elif d.startswith("adm_del_prod_subcat:"):
        await cb_adm_del_prod_subcat(update, ctx)
    elif d.startswith("del_prod:"):
        await cb_del_prod(update, ctx)
    elif d == "adm_promos":
        await cb_adm_promos(update, ctx)
    elif d == "adm_add_promo":
        await cb_adm_add_promo(update, ctx)
    elif d == "adm_toggle_promo":
        await cb_adm_toggle_promo(update, ctx)
    elif d.startswith("toggle_promo:"):
        await cb_toggle_promo(update, ctx)
    elif d == "adm_add_admin":
        await cb_adm_add_admin(update, ctx)
    elif d == "adm_rem_admin":
        await cb_adm_rem_admin(update, ctx)
    elif d == "adm_broadcast":
        await cb_adm_broadcast(update, ctx)
    elif d == "adm_topup_user":
        await cb_adm_topup_user(update, ctx)
    elif d == "adm_invoice_stars":
        await cb_adm_invoice_stars(update, ctx)
    elif d.startswith("adm_restock:"):
        await cb_adm_restock(update, ctx)
    else:
        await q.answer()


# ── Main ───────────────────────────────────────────────────────────────────

def main():
    db.init_db()
    logger.info("✅ Database initialized")

    request = HTTPXRequest(
        connection_pool_size=8,
        read_timeout=60,
        write_timeout=60,
        connect_timeout=60,
        pool_timeout=60,
    )
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .request(request)
        .build()
    )

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("admin", cmd_admin))
    app.add_handler(PreCheckoutQueryHandler(pre_checkout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))

    logger.info("🚀 MonsterStore15 bot starting...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
