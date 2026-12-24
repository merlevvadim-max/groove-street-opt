"""
GROOVE STREET OPT — бот с заказами И админ-консолью каталога.

ЧТО УМЕЕТ:
1. Принимает заказы из мини-приложения (автоматически, с тегом клиента).
2. Принимает заявки "Запросить поставку".
3. АДМИН-КОНСОЛЬ: менять цены, скрывать и добавлять товары,
   включать/выключать акции, публиковать изменения на сайте.

Как публикуются изменения: бот правит файл data.json и (если указан
GitHub-токен) сразу отправляет его в ваш репозиторий. Мини-приложение
при каждом открытии подхватывает data.json со своего сайта — пересобирать
index.html не нужно. Без токена: файл data.json сохраняется рядом с
ботом, загрузите его на GitHub Pages вручную (то же место, где index.html).

УСТАНОВКА:
    pip install aiogram
НАСТРОЙКА — впишите свои значения в блок НАСТРОЙКИ ниже:
    BOT_TOKEN      — токен из @BotFather
    ADMIN_IDS      — ваш(и) числовой(ые) ID в Telegram (@userinfobot -> /start)
    APP_URL        — адрес index.html на GitHub Pages
    GITHUB_TOKEN   — токен GitHub с правом на репозиторий (для автопубликации)
    GITHUB_REPO    — "имя_на_гитхабе/имя_репозитория"
    GITHUB_PATH    — куда класть data.json внутри репозитория (обычно "data.json")
Запуск:
    python bot.py
Компьютер/VPS должен оставаться включённым, пока бот принимает заказы.

КОМАНДЫ АДМИНИСТРАТОРА (полная справка: /admin):
    /find    <запрос>          найти товары по коду, названию, бренду
    /price   <код> <значение>  изменить цену (см. примеры в /admin)
    /hide    <код>             убрать товар с витрины
    /show    <код>             вернуть товар
    /promo   <код>             включить/выключить акцию
    /add                       добавить новый товар (пошагово)
    /cancel                    отменить пошаговое добавление
    /changes                   журнал последних изменений
    /reset                     отменить ВСЕ изменения (вернуть базу)
    /export                    прислать текущий data.json файлом
    /publish                   опубликовать изменения на сайте
"""
import asyncio
import base64
import json
import logging
import os
import re
import urllib.request
import urllib.error
from datetime import datetime

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup,
    KeyboardButton, Message, ReplyKeyboardMarkup, WebAppInfo,
)

# ================= НАСТРОЙКИ: впишите свои значения =================
BOT_TOKEN = "ВСТАВЬТЕ_ТОКЕН_ИЗ_BOTFATHER"
ADMIN_IDS = []              # список ваших ID: [123456789] или [123456789, 987654321]
APP_URL = "https://ВАШ_АДРЕС/index.html"

GITHUB_TOKEN = ""           # можно оставить пустым — тогда публикация вручную
GITHUB_REPO = ""            # "имя_пользователя/имя_репозитория"
GITHUB_PATH = "data.json"   # путь к data.json внутри репозитория
GITHUB_BRANCH = "main"
AUTO_PUBLISH = True         # публиковать на сайте сразу после каждого изменения
# =====================================================================

HERE = os.path.dirname(os.path.abspath(__file__))
OVERRIDES_FILE = os.path.join(HERE, "data.json")
INDEX_FILE = os.path.join(HERE, "index.html")
RUB_PER_BYN = 30.0
MARKUP = 1.25

logging.basicConfig(level=logging.INFO)
dp = Dispatcher()

# ---------- каталог из index.html (для имён и поиска) ----------
DB = {"cats": [], "items": []}
def load_catalog():
    global DB
    try:
        with open(INDEX_FILE, encoding="utf-8") as f:
            src = f.read()
        m = re.search(r"const DB = (\{.*?\});\s*\nconst RUB_PER_BYN", src)
        DB = json.loads(m.group(1))
        logging.info("Каталог загружен: %d позиций", len(DB["items"]))
    except Exception as e:
        logging.warning("index.html не найден рядом с bot.py: %s", e)

def rub2byn(rub):
    return round(rub / RUB_PER_BYN + MARKUP, 2)

def find_item(code):
    for it in DB["items"]:
        if str(it.get("c")) == str(code):
            return it
    return None

def item_label(it):
    return f"{it.get('n','?')} (код {it.get('c','—')})"

# ---------- файл изменений (data.json) ----------
EMPTY = lambda: {"prices": {}, "hidden": [], "promo": [], "unpromo": [], "items": [], "updated": None}
OVR = EMPTY()

def load_ovr():
    global OVR
    try:
        with open(OVERRIDES_FILE, encoding="utf-8") as f:
            d = json.load(f)
        OVR = {k: d.get(k, ([] if k != "prices" else {})) for k in EMPTY()}
        OVR["updated"] = d.get("updated")
    except Exception:
        OVR = EMPTY()

def save_ovr():
    OVR["updated"] = datetime.now().strftime("%d.%m.%Y %H:%M")
    with open(OVERRIDES_FILE, "w", encoding="utf-8") as f:
        json.dump(OVR, f, ensure_ascii=False, separators=(",", ":"))

def log_change(action):
    CHANGES.append(f"{datetime.now().strftime('%d.%m %H:%M')} — {action}")
    del CHANGES[:-50]

CHANGES = []

# ---------- публикация на GitHub Pages ----------
def github_publish():
    if not (GITHUB_TOKEN and GITHUB_REPO):
        return False, "GitHub-токен не указан — файл сохранён локально рядом с bot.py. Загрузите data.json на GitHub Pages вручную."
    body = json.dumps(OVR, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    enc = base64.b64encode(body).decode()
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{GITHUB_PATH}"
    req = urllib.request.Request(url)
    req.add_header("Authorization", f"Bearer {GITHUB_TOKEN}")
    req.add_header("Accept", "application/vnd.github+json")
    try:
        with urllib.request.urlopen(req) as r:
            sha = json.loads(r.read()).get("sha")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            return False, f"GitHub не отдал текущий файл (HTTP {e.code})."
        sha = None
    payload = {
        "message": "Обновление каталога через админ-консоль",
        "content": enc,
        "branch": GITHUB_BRANCH,
    }
    if sha:
        payload["sha"] = sha
    req2 = urllib.request.Request(url, data=json.dumps(payload).encode())
    req2.add_header("Authorization", f"Bearer {GITHUB_TOKEN}")
    req2.add_header("Accept", "application/vnd.github+json")
    try:
        urllib.request.urlopen(req2)
    except urllib.error.HTTPError as e:
        return False, f"GitHub не принял новый файл (HTTP {e.code}). Проверьте токен и имя репозитория."
    return True, "Изменения опубликованы на сайте — приложение подхватит их при следующем открытии."

async def apply_change(message, bot, action):
    """Сохраняет изменение и (по настройке) публикует его на сайте."""
    save_ovr()
    log_change(action)
    ok, pmsg = github_publish() if (GITHUB_TOKEN and GITHUB_REPO and AUTO_PUBLISH) else (False, "")
    if ok:
        await message.answer(f"✅ {action}\n🚀 Опубликовано на сайте.")
    elif GITHUB_TOKEN and GITHUB_REPO:
        await message.answer(f"⚠️ {action} сохранено, но публикация не удалась: {pmsg}")
    else:
        await message.answer(f"✅ {action}\n💾 Файл data.json обновлён локально. Загрузите его на GitHub Pages, чтобы изменения увидели клиенты (или впишите GITHUB_TOKEN в bot.py).")

def is_admin(m):
    return m.from_user and m.from_user.id in ADMIN_IDS

# ================= ЗАКАЗЫ =================
@dp.message(CommandStart())
async def start(message: Message, bot: Bot):
    kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🛒 Открыть каталог", web_app=WebAppInfo(url=APP_URL))]],
        resize_keyboard=True,
    )
    hello = "Нажмите кнопку ниже — откроется каталог. Соберите корзину и отправьте заказ."
    if is_admin(message):
        hello += "\n\n⚙️ Вы администратор: команды панели — /admin"
    await message.answer(hello, reply_markup=kb)

@dp.message(F.web_app_data)
async def receive_data(message: Message, bot: Bot):
    user = message.from_user
    client = f"@{user.username}" if user.username else f"{user.first_name or ''} (ID {user.id})"
    raw = (message.web_app_data.data or "").strip()
    if "ЗАПРОС ПОСТАВКИ" in raw:
        await message.answer("✅ Заявку получил! Менеджер ответит по наличию и срокам.")
        if ADMIN_IDS:
            try:
                await bot.send_message(ADMIN_IDS[0], f"{raw}\n\n(от {client}, ID {user.id})")
            except Exception:
                logging.exception("Не удалось переслать заявку админу")
        return
    text = raw if raw.startswith("🛒") else f"🛒 Заказ GROOVE STREET OPT\n👤 Клиент: {client}\n\n{raw}"
    await message.answer("✅ Заказ принят! Менеджер свяжется с вами.")
    if ADMIN_IDS:
        try:
            await bot.send_message(ADMIN_IDS[0], f"{text}\n\n(от {client}, ID {user.id})")
        except Exception:
            logging.exception("Не удалось отправить заказ админу")

# ================= АДМИН-КОНСОЛЬ =================
def fmt_prices(p3):
    r1, r2, r3 = p3
    return (f"{r1:g} RUB → {rub2byn(r1):.2f} BYN | {r2:g} RUB → {rub2byn(r2):.2f} BYN | {r3:g} RUB → {rub2byn(r3):.2f} BYN")

HELP = (
    "⚙️ АДМИН-ПАНЕЛЬ GROOVE STREET OPT\n\n"
    "🔎 Поиск и цены:\n"
    "/find waka — найти товары\n"
    "/price 2725 220 — одна цена на все уровни\n"
    "/price 2725 220 215 210 — по уровням (5к/10к/30к)\n"
    "/price 2725 +10 — прибавить ко всем уровням\n"
    "/price 2725 -5% — минус 5% ко всем уровням\n\n"
    "🎭 Витрина:\n"
    "/hide 2725 — убрать товар\n"
    "/show 2725 — вернуть\n"
    "/promo 2725 — вкл/выкл акцию\n\n"
    "➕ Каталог:\n"
    "/add — добавить товар (пошагово)\n"
    "/cancel — отменить добавление\n\n"
    "🗂 Управление:\n"
    "/changes — журнал изменений\n"
    "/export — прислать data.json файлом\n"
    "/publish — опубликовать на сайте\n"
    "/reset — отменить ВСЕ изменения\n\n"
    "💡 Цены вводятся в рублях (как в МойСклад). В каталоге клиент видит BYN: рубли ÷ 30 + 1,25. Формат ответа: «220 RUB → 8,58 BYN»."
)

pending = {}  # admin_id -> {"step":..., "data":{...}}

@dp.message(Command("admin"))
async def admin_panel(message: Message, bot: Bot):
    if not is_admin(message):
        await message.answer("Команды администратора доступны только вам (владельцу бота).")
        return
    n_price = len(OVR["prices"]); n_hidden = len(OVR["hidden"])
    n_promo = len(OVR["promo"]); n_new = len(OVR["items"])
    cat_ok = "да" if DB["items"] else "нет (положите index.html рядом с bot.py)"
    await message.answer(
        f"⚙️ АДМИН-ПАНЕЛЬ\n\n"
        f"Каталог: {cat_ok}; позиций в базе: {len(DB['items'])}\n"
        f"Изменено цен: {n_price} · скрыто: {n_hidden} · в акции: {n_promo} · добавлено: {n_new}\n"
        f"Последнее сохранение: {OVR.get('updated') or '—'}\n\n{HELP}"
    )

@dp.message(Command("find"))
async def cmd_find(message: Message, bot: Bot):
    if not is_admin(message): return await access_denied(message)
    q = (message.text or "").split(" ", 1)
    if len(q) < 2 or not q[1].strip():
        await message.answer("Укажите запрос: /find waka или /find 2725")
        return
    s = q[1].strip().lower()
    res = [it for it in DB["items"] if s in str(it.get("c","")).lower()
           or s in str(it.get("n","")).lower() or s in str(it.get("b","")).lower()][:10]
    if not res:
        await message.answer(f"По запросу «{s}» ничего не найдено.")
        return
    lines = []
    for it in res:
        state = []
        if str(it.get("c")) in [str(x) for x in OVR["hidden"]]: state.append("🚫 скрыт")
        if str(it.get("c")) in [str(x) for x in OVR["promo"]]: state.append("🔥 акция")
        lines.append(f"• {item_label(it)}\n  {fmt_prices(it.get('p',[0,0,0]))}" + (" · " + " ".join(state) if state else ""))
    await message.answer("\n".join(lines))

def parse_price_args(args):
    """'220' | '220 215 210' | '+10' | '-5%' -> список операций"""
    parts = args.strip().split()
    try:
        if len(parts) == 1 and re.fullmatch(r"\d+(\.\d+)?", parts[0]):
            return ("set_all", float(parts[0]))
        if len(parts) == 3 and all(re.fullmatch(r"\d+(\.\d+)?", p) for p in parts):
            return ("set_each", [float(p) for p in parts])
        if len(parts) == 1 and re.fullmatch(r"[+-]\d+(\.\d+)?", parts[0]):
            return ("shift", float(parts[0]))
        if len(parts) == 1 and re.fullmatch(r"[+-]\d+(\.\d+)?%", parts[0]):
            return ("pct", float(parts[0].rstrip("%")))
    except ValueError:
        pass
    return None

@dp.message(Command("price"))
async def cmd_price(message: Message, bot: Bot):
    if not is_admin(message): return await access_denied(message)
    parts = (message.text or "").split()
    if len(parts) < 3:
        await message.answer("Формат: /price <код> <значение>\nПримеры: /price 2725 220 · /price 2725 220 215 210 · /price 2725 +10 · /price 2725 -5%")
        return
    code, val = parts[1], " ".join(parts[2:])
    it = find_item(code)
    op = parse_price_args(val)
    if op is None:
        await message.answer("Не понял значение цены. Примеры:\n/price 2725 220\n/price 2725 220 215 210\n/price 2725 +10\n/price 2725 -5%")
        return
    kind, v = op
    old = list(it["p"]) if it else [0.0, 0.0, 0.0]
    if kind == "set_all":
        new = [v, v, v]
    elif kind == "set_each":
        new = v
    elif kind == "shift":
        new = [round(x + v, 2) for x in old]
    else:
        new = [round(x * (1 + v / 100), 2) for x in old]
    OVR["prices"][str(code)] = new
    label = item_label(it) if it else f"код {code} (нет в базе — проверьте код через /find)"
    await apply_change(message, bot, f"💰 Цена: {label}\n   {fmt_prices(new)}")

@dp.message(Command("hide"))
async def cmd_hide(message: Message, bot: Bot):
    if not is_admin(message): return await access_denied(message)
    code = (message.text or "").split()[1:2]
    if not code: return await message.answer("Формат: /hide <код>")
    code = code[0]
    it = find_item(code)
    cs = str(code)
    if cs not in [str(x) for x in OVR["hidden"]]:
        OVR["hidden"].append(cs)
    label = item_label(it) if it else f"код {cs}"
    await apply_change(message, bot, f"🚫 Скрыт: {label}")

@dp.message(Command("show"))
async def cmd_show(message: Message, bot: Bot):
    if not is_admin(message): return await access_denied(message)
    code = (message.text or "").split()[1:2]
    if not code: return await message.answer("Формат: /show <код>")
    cs = str(code[0])
    it = find_item(cs)
    OVR["hidden"] = [x for x in OVR["hidden"] if str(x) != cs]
    label = item_label(it) if it else f"код {cs}"
    await apply_change(message, bot, f"👁 Возвращён на витрину: {label}")

@dp.message(Command("promo"))
async def cmd_promo(message: Message, bot: Bot):
    if not is_admin(message): return await access_denied(message)
    code = (message.text or "").split()[1:2]
    if not code: return await message.answer("Формат: /promo <код> — включить/выключить акцию")
    cs = str(code[0])
    it = find_item(cs)
    label = item_label(it) if it else f"код {cs}"
    if cs in [str(x) for x in OVR["promo"]]:
        OVR["promo"] = [x for x in OVR["promo"] if str(x) != cs]
        if cs not in [str(x) for x in OVR["unpromo"]]:
            OVR["unpromo"].append(cs)
        await apply_change(message, bot, f"➖ Акция снята: {label}")
    else:
        OVR["promo"].append(cs)
        OVR["unpromo"] = [x for x in OVR["unpromo"] if str(x) != cs]
        await apply_change(message, bot, f"🔥 Акция включена: {label}")

@dp.message(Command("changes"))
async def cmd_changes(message: Message, bot: Bot):
    if not is_admin(message): return await access_denied(message)
    if not CHANGES:
        return await message.answer("Журнал пуст — изменений ещё не было.")
    await message.answer("🗂 Последние изменения:\n" + "\n".join(CHANGES[-15:]))

@dp.message(Command("reset"))
async def cmd_reset(message: Message, bot: Bot):
    if not is_admin(message): return await access_denied(message)
    global OVR
    OVR = EMPTY()
    save_ovr()
    await message.answer("♻️ Все изменения отменены — на сайте снова исходная база из index.html.")
    if GITHUB_TOKEN and GITHUB_REPO:
        ok, msg = github_publish()
        await message.answer("🚀 " + msg if ok else "⚠️ " + msg)

@dp.message(Command("export"))
async def cmd_export(message: Message, bot: Bot):
    if not is_admin(message): return await access_denied(message)
    save_ovr()
    await message.answer_document(FSInputFile(OVERRIDES_FILE), caption="Текущий data.json. Загрузите его на GitHub Pages рядом с index.html.")

@dp.message(Command("publish"))
async def cmd_publish(message: Message, bot: Bot):
    if not is_admin(message): return await access_denied(message)
    save_ovr()
    ok, msg = github_publish()
    await message.answer(("🚀 " if ok else "⚠️ ") + msg)

@dp.message(Command("cancel"))
async def cmd_cancel(message: Message, bot: Bot):
    if not is_admin(message): return await access_denied(message)
    pending.pop(message.from_user.id, None)
    await message.answer("Добавление товара отменено.")

async def access_denied(message):
    await message.answer("Доступ только для администратора.")

# ---------- /add: пошаговое добавление ----------
CATS_KEYBOARD = lambda: InlineKeyboardMarkup(inline_keyboard=[[
    InlineKeyboardButton(text=c, callback_data=f"cat:{i}") for i, c in enumerate(DB["cats"])
]])

@dp.message(Command("add"))
async def cmd_add(message: Message, bot: Bot):
    if not is_admin(message): return await access_denied(message)
    if not DB["cats"]:
        return await message.answer("Положите index.html рядом с bot.py — из него я беру категории.")
    pending[message.from_user.id] = {"step": "name", "data": {}}
    await message.answer("➕ Новый товар.\nШаг 1/5 — пришлите название:", reply_markup=None)

@dp.message(Command("help"))
async def help_cmd(message: Message, bot: Bot):
    if is_admin(message):
        return await admin_panel(message, bot)
    await message.answer("Нажмите «🛒 Открыть каталог» под этим сообщением — там весь ассортимент и корзина.")

@dp.message(lambda m: is_admin(m) and m.from_user.id in pending)
async def add_step(message: Message, bot: Bot):
    st = pending[message.from_user.id]
    text = (message.text or "").strip()
    if text.startswith("/"):
        pending.pop(message.from_user.id, None)
    if st["step"] == "name":
        st["data"]["n"] = text; st["step"] = "code"
        await message.answer("Шаг 2/5 — код товара (как в МойСклад, например 2725):")
    elif st["step"] == "code":
        if find_item(text):
            await message.answer("Такой код уже есть в базе. Введите другой код или /cancel.")
            return
        st["data"]["c"] = text; st["step"] = "cat"
        await message.answer("Шаг 3/5 — выберите категорию:", reply_markup=CATS_KEYBOARD())
    elif st["step"] == "brand":
        st["data"]["b"] = text; st["step"] = "prices"
        await message.answer("Шаг 5/5 — цены в рублях:\n«220» — одна цена на все уровни\n«220 215 210» — по уровням (5к/10к/30к)")
    elif st["step"] == "prices":
        op = parse_price_args(text)
        if op is None or op[0] not in ("set_all", "set_each"):
            await message.answer("Не понял цены. Пример: 220 или 220 215 210 (в рублях)")
            return
        st["data"]["p"] = op[1] if op[0] == "set_each" else [op[1]] * 3
        d = st["data"]
        st["step"] = "confirm"
        await message.answer(
            f"Проверьте:\n• {d['n']}\n• код {d['c']}\n• категория: {DB['cats'][d['k']]}\n"
            f"• бренд: {d['b'] or '—'}\n• {fmt_prices(d['p'])}\n\nПубликуем? Напишите ДА или НЕТ."
        )
    elif st["step"] == "confirm":
        if text.lower() in ("да", "yes", "+"):
            OVR["items"].append(st["data"])
            action = f"➕ Добавлен: {st['data']['n']} (код {st['data']['c']})"
            pending.pop(message.from_user.id, None)
            await apply_change(message, bot, action)
        elif text.lower() in ("нет", "no", "-"):
            pending.pop(message.from_user.id, None)
            await message.answer("Отменено.")
        else:
            await message.answer("Напишите ДА или НЕТ.")

@dp.callback_query(lambda c: c.data and c.data.startswith("cat:"))
async def cb_cat(cb: CallbackQuery, bot: Bot):
    if not cb.from_user or cb.from_user.id not in ADMIN_IDS: return
    st = pending.get(cb.from_user.id)
    if not st or st["step"] != "cat":
        await cb.answer(); return
    idx = int(cb.data.split(":")[1]) % max(1, len(DB["cats"]))
    st["data"]["k"] = idx; st["step"] = "brand"
    await cb.answer()
    await bot.send_message(cb.from_user.id, f"Категория: {DB['cats'][idx]}.\nШаг 4/5 — бренд (или «-» если без бренда):")

@dp.message(lambda m: is_admin(m) and (m.text or "").startswith("/"))
async def unknown_cmd(message: Message, bot: Bot):
    await message.answer("Не знаю такую команду. Справка: /admin")

async def main():
    if "ВСТАВЬТЕ" in BOT_TOKEN:
        raise SystemExit("Впишите BOT_TOKEN в начале файла bot.py")
    if not ADMIN_IDS:
        raise SystemExit("Впишите ADMIN_IDS — ваш числовой ID в Telegram (@userinfobot -> /start)")
    load_catalog()
    load_ovr()
    bot = Bot(BOT_TOKEN)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
