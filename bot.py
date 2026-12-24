"""
GROOVE STREET OPT — бот, который принимает заказы из мини-приложения.

Как это работает:
1. Пользователь нажимает /start в боте.
2. Бот показывает кнопку "Открыть каталог" (клавиатурная кнопка).
3. В каталоге пользователь собирает корзину и жмёт "Отправить заказ боту".
4. Заказ ПРИХОДИТ В ЧАТ С БОТОМ АВТОМАТИЧЕСКИ — с тегом и ID заказчика.
5. Скрипт подтверждает заказ клиенту и пересылает полный текст вам (админу).

Важно: автоматическая отправка работает ТОЛЬКО для приложений,
открытых с клавиатурной кнопки. Поэтому /start с кнопкой — основной путь.

Установка (на компьютере или дешёвом VPS):
    pip install aiogram
Запуск:
    python bot.py
Компьютер должен оставаться включённым, пока бот принимает заказы.
Для работы 24/7 подойдёт любой VPS от ~150 руб/мес или постоянный ПК.
"""
import asyncio
import json
import logging

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup, WebAppInfo

# ======== НАСТРОЙКИ: впишите свои значения ========
BOT_TOKEN = "ВСТАВЬТЕ_ТОКЕН_ИЗ_BOTFATHER"
ADMIN_CHAT_ID = 0          # ваш числовой ID (узнать: @userinfobot -> /start)
APP_URL = "https://ВАШ_АДРЕС/index.html"   # адрес страницы на GitHub Pages
# ==================================================

logging.basicConfig(level=logging.INFO)
dp = Dispatcher()


@dp.message(CommandStart())
async def start(message: Message, bot: Bot):
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🛒 Открыть каталог", web_app=WebAppInfo(url=APP_URL))]],
        resize_keyboard=True,
    )
    await message.answer(
        "Нажмите кнопку ниже — откроется каталог с ценами.\n"
        "Соберите корзину и отправьте заказ — он придёт мне автоматически.",
        reply_markup=kb,
    )


@dp.message(F.web_app_data)
async def receive_order(message: Message, bot: Bot):
    user = message.from_user
    client = f"@{user.username}" if user.username else f"{user.first_name or ''} (ID {user.id})"
    try:
        data = json.loads(message.web_app_data.data)
    except (ValueError, TypeError):
        await message.answer("Не удалось разобрать заказ, свяжитесь с менеджером.")
        return

    items = data.get("items") or []
    lines = ["🛒 Новый заказ GROOVE STREET OPT", f"👤 Клиент: {client}"]
    if data.get("name"):
        lines.append(f"🪪 Имя: {data['name']}")
    if data.get("phone"):
        lines.append(f"📞 Телефон: {data['phone']}")
    if data.get("comment"):
        lines.append(f"💬 Комментарий: {data['comment']}")
    lines.append("— — —")
    for it in items:
        lines.append(f"• {it.get('n', '')} (код {it.get('c', '')}) × {it.get('q', 0)} — {it.get('s', 0):.2f} BYN")
    lines.append("— — —")
    lines.append(f"💰 Итого: {data.get('total', 0):.2f} BYN")
    text = "\n".join(lines)

    await message.answer(f"✅ Заказ принят, {data.get('name') or 'коллега'}!\nМенеджер свяжется с вами.")
    if ADMIN_CHAT_ID:
        try:
            await bot.send_message(ADMIN_CHAT_ID, text)
        except Exception:
            logging.exception("Не удалось отправить заказ админу")
    else:
        # админ не указан — заказ виден в чате бота как web_app_data
        logging.info("Заказ:\n%s", text)


async def main():
    if "ВСТАВЬТЕ" in BOT_TOKEN:
        raise SystemExit("Впишите BOT_TOKEN в начале файла bot.py")
    bot = Bot(BOT_TOKEN)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
