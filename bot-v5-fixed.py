import asyncio
import csv
import html
import logging
import sqlite3
from typing import Optional, Tuple
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

# ================= НАСТРОЙКИ =================
BOT_TOKEN = "9028289326:AAHI0m5DtfRVFYZHdSDwd8Z0dVrxEQ1q-uc"
ADMIN_IDS = [8510435237, 7265243771]  # Впишите сюда ваш цифровой Telegram ID (узнать у @userinfobot)

INFO_TEXT = (
    "✨ <b>LE BAL «ABONDANCE FLORALE»</b> ✨\n"
    "<i>«Бал во французской: 95 лет истории и традиций»</i>\n\n"
    "<b>Что вас ждёт (без спойлеров!):</b>\n"
    "🏛 <b>95-летие гимназии «Французская»:</b> путешествие сквозь страницы нашей истории, "
    "объединяющее поколения учеников, педагогов и выпускников.\n"
    "💃 <b>Танцевальная программа:</b> от торжественных классических выходов и вальса до энергичных общих танцев.\n"
    "📖 <b>Литературная часть:</b> погружение в эпоху утончённых литературных салонов начала XIX века — время, "
    "когда за историческими событиями всегда стояли живые чувства, мечты и личные истории людей. "
    "Вас ждёт художественное чтение лирической поэзии, которое свяжет музыку и танец в единую историю о красоте человеческой души.\n\n"
    "📅 <b>Дата и время:</b> уточняются (планируется на февраль 2027, следите за анонсами в боте!)\n\n"
    "👗 <b>Дресс-код:</b>\n"
    "• <b>Для дам:</b> элегантные вечерние или бальные платья.\n"
    "• <b>Для кавалеров:</b> классический стиль — белая рубашка, чёрные брюки и туфли (приветствуются пиджак, бабочка или галстук).\n\n"
    "🎨 <b>Цветовая гамма вечера:</b>\n"
    "Нежные пастельные оттенки: <b>кремовый, пыльная роза, нежно-голубой, персиковый и шампань</b>.\n\n"
    "❓ По всем вопросам обращайтесь к организаторам: @khenessy @myaunikitos"
)
# =============================================

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)

# --- БАЗА ДАННЫХ (SQLite) ---
conn = sqlite3.connect("ball_v5.db")
cursor = conn.cursor()
cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        role TEXT,
        full_name TEXT,
        grade TEXT,
        pair_status TEXT,
        partner_id INTEGER
    )
""")
conn.commit()


def esc(text: Optional[str]) -> str:
    return html.escape(str(text)) if text is not None else ""


async def send_long_html(message: Message, lines: list[str]):
    chunk = ""
    for line in lines:
        if len(chunk) + len(line) + 1 > 4000:
            await message.answer(chunk, parse_mode="HTML")
            chunk = line
        else:
            chunk = f"{chunk}\n{line}" if chunk else line
    if chunk:
        await message.answer(chunk, parse_mode="HTML")


def clean_duplicates():
    cursor.execute("""
        DELETE FROM users
        WHERE rowid NOT IN (
            SELECT MAX(rowid) FROM users GROUP BY user_id
        )
    """)
    conn.commit()


clean_duplicates()


def get_user(user_id: int):
    cursor.execute(
        "SELECT user_id, username, role, full_name, grade, pair_status, partner_id FROM users WHERE user_id = ?",
        (user_id,),
    )
    return cursor.fetchone()


def save_user(
    user_id: int,
    username: str,
    role: str,
    full_name: str,
    grade: str,
    pair_status: str,
    partner_id: Optional[int] = None,
):
    cursor.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
    cursor.execute(
        """
        INSERT INTO users (user_id, username, role, full_name, grade, pair_status, partner_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, username, role, full_name, grade, pair_status, partner_id),
    )
    conn.commit()


def link_partners(user1_id: int, user2_id: int):
    cursor.execute(
        "UPDATE users SET pair_status = 'Есть пара', partner_id = ? WHERE user_id = ?",
        (user2_id, user1_id),
    )
    cursor.execute(
        "UPDATE users SET pair_status = 'Есть пара', partner_id = ? WHERE user_id = ?",
        (user1_id, user2_id),
    )
    conn.commit()


def unlink_partner(user_id: int) -> Optional[int]:
    user = get_user(user_id)
    if not user:
        return None
    partner_id = user[6]
    cursor.execute("UPDATE users SET partner_id = NULL WHERE user_id = ?", (user_id,))
    if partner_id:
        cursor.execute("UPDATE users SET partner_id = NULL WHERE user_id = ?", (partner_id,))
    conn.commit()
    return partner_id


def delete_user_record(user_id: int) -> Tuple[Optional[tuple], Optional[tuple]]:
    user = get_user(user_id)
    if not user:
        return None, None
    partner_id = unlink_partner(user_id)
    partner = get_user(partner_id) if partner_id else None
    cursor.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
    conn.commit()
    return user, partner


async def notify_admins(text: str):
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text, parse_mode="HTML")
        except Exception as e:
            logging.warning(f"Не удалось отправить уведомление админу {admin_id}: {e}")


# --- СОСТОЯНИЯ (FSM) ---
class RegState(StatesGroup):
    role = State()
    full_name = State()
    grade = State()
    pair_status = State()
    manual_contact = State()
    choose_partner = State()


class LinkState(StatesGroup):
    choose_partner = State()


class AdminState(StatesGroup):
    broadcast_audience = State()
    broadcast_content = State()
    broadcast_confirm = State()


# --- КЛАВИАТУРЫ ---
def get_main_menu(user_id: int) -> ReplyKeyboardMarkup:
    user = get_user(user_id)
    if user:
        buttons = [[KeyboardButton(text="👤 Моя анкета"), KeyboardButton(text="Информация")]]
        if user[5] == "Ищу пару":
            buttons.append([KeyboardButton(text="💃🕺 Найти пару"), KeyboardButton(text="✅ Я нашёл(ла) пару")])
        elif user[5] == "Есть пара" and not user[6]:
            buttons.append([KeyboardButton(text="🔗 Привязать партнёра")])
    else:
        buttons = [[KeyboardButton(text="Регистрация на бал"), KeyboardButton(text="Информация")]]

    if user_id in ADMIN_IDS:
        buttons.append([KeyboardButton(text="⚙️ Админ-панель")])

    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)


role_kb = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="Кавалер"), KeyboardButton(text="Дама")]],
    resize_keyboard=True,
)

grade_kb = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="8"), KeyboardButton(text="9")],
        [KeyboardButton(text="10"), KeyboardButton(text="11")],
    ],
    resize_keyboard=True,
)

pair_kb = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="Есть пара"), KeyboardButton(text="Ищу пару")]],
    resize_keyboard=True,
)

admin_kb = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="💑 Сформированные пары"), KeyboardButton(text="⏳ Ждут партнёра")],
        [KeyboardButton(text="🔍 Ищут пару"), KeyboardButton(text="📋 Все участники")],
        [KeyboardButton(text="🔗 Связать пару"), KeyboardButton(text="💔 Разорвать пару")],
        [KeyboardButton(text="🗑 Удалить участника"), KeyboardButton(text="📢 Рассылка")],
        [KeyboardButton(text="📥 Скачать таблицу (.csv)"), KeyboardButton(text="⬅️ В главное меню")],
    ],
    resize_keyboard=True,
)


def build_candidates_kb(role_needed: str, status_filter: str) -> Tuple[InlineKeyboardMarkup, list]:
    cursor.execute(
        """
        SELECT user_id, full_name, grade FROM users
        WHERE role = ? AND pair_status = ? AND partner_id IS NULL
        """,
        (role_needed, status_filter),
    )
    candidates = cursor.fetchall()
    inline_rows = []
    for uid, name, grade in candidates:
        inline_rows.append(
            [InlineKeyboardButton(text=f"{name} ({grade} кл.)", callback_data=f"pick_partner:{uid}")]
        )
    inline_rows.append(
        [InlineKeyboardButton(text="Здесь нет моего партнёра", callback_data="pick_partner:none")]
    )
    return InlineKeyboardMarkup(inline_keyboard=inline_rows), candidates


def unlink_inline_kb(partner_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="❌ Это ошибка (отвязаться)", callback_data=f"unlink_self:{partner_id}")]
        ]
    )


def format_profile_card(user: tuple) -> str:
    uid, contact, role, name, grade, status, partner_id = user
    icon = "🎩" if role == "Кавалер" else "👗"
    if partner_id:
        partner = get_user(partner_id)
        if partner:
            pair_info = f"В паре с <b>{esc(partner[3])}</b> ({esc(partner[4])} кл., {esc(partner[1])})"
        else:
            pair_info = "Есть пара"
    elif status == "Есть пара":
        pair_info = "Есть пара (партнёр ещё не привязан)"
    else:
        pair_info = "Ищу пару"

    return (
        f"👤 <b>Ваша анкета участника</b>\n\n"
        f"• Статус: {icon} {esc(role)}\n"
        f"• Имя: <b>{esc(name)}</b>\n"
        f"• Класс: {esc(grade)}\n"
        f"• Пара: {pair_info}\n"
        f"• Контакт: {esc(contact)}"
    )


# --- ОБРАБОТЧИКИ ПОЛЬЗОВАТЕЛЕЙ ---
@router.message(CommandStart())
@router.message(F.text == "⬅️ В главное меню")
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Добро пожаловать на юбилейный бал гимназии № 16 «Французская»! Выберите нужный раздел:",
        reply_markup=get_main_menu(message.from_user.id),
    )


@router.message(F.text == "Информация")
async def cmd_info(message: Message):
    await message.answer(INFO_TEXT, parse_mode="HTML")


@router.message(F.text == "👤 Моя анкета")
async def cmd_my_profile(message: Message, state: FSMContext):
    await state.clear()
    user = get_user(message.from_user.id)
    if not user:
        await message.answer(
            "Ваша анкета не найдена. Нажмите «Регистрация на бал».",
            reply_markup=get_main_menu(message.from_user.id),
        )
        return

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Сбросить и заполнить заново", callback_data="reset_profile_ask")]
        ]
    )
    await message.answer(format_profile_card(user), reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "reset_profile_ask")
async def cb_reset_profile_ask(callback: CallbackQuery):
    user = get_user(callback.from_user.id)
    if not user:
        await callback.answer("Анкета уже удалена.", show_alert=True)
        return

    warn = ""
    if user[6]:
        partner = get_user(user[6])
        if partner:
            warn = f"\n⚠️ Вы сейчас в паре с <b>{esc(partner[3])}</b> — при сбросе пара будет разорвана."

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Да, заполнить заново", callback_data="reset_profile_confirm"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="reset_profile_cancel"),
            ]
        ]
    )
    await callback.message.edit_text(
        f"Вы уверены, что хотите удалить текущую анкету и пройти регистрацию заново?{warn}",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "reset_profile_cancel")
async def cb_reset_profile_cancel(callback: CallbackQuery):
    user = get_user(callback.from_user.id)
    if not user:
        await callback.message.delete()
        await callback.answer()
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Сбросить и заполнить заново", callback_data="reset_profile_ask")]
        ]
    )
    await callback.message.edit_text(format_profile_card(user), reply_markup=kb, parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "reset_profile_confirm")
async def cb_reset_profile_confirm(callback: CallbackQuery, state: FSMContext):
    user, partner = delete_user_record(callback.from_user.id)
    if user and partner:
        try:
            await bot.send_message(
                partner[0],
                f"ℹ️ Участник <b>{esc(user[3])}</b> ({esc(user[4])} кл.) сбросил(а) свою анкету. "
                f"Ваша привязка к паре снята — вы можете выбрать партнёра заново в меню.",
                reply_markup=get_main_menu(partner[0]),
                parse_mode="HTML",
            )
        except Exception:
            pass
    if user:
        await notify_admins(f"🔄 Участник <b>{esc(user[3])}</b> ({esc(user[4])} кл.) сбросил анкету для перезаписи.")

    await callback.message.delete()
    await state.set_state(RegState.role)
    await callback.message.answer(
        "Старая анкета удалена. Начинаем регистрацию заново!\n\nКто вы?",
        reply_markup=role_kb,
    )
    await callback.answer()


# --- ВЕТКА РЕГИСТРАЦИИ ---
@router.message(F.text == "Регистрация на бал")
async def start_reg(message: Message, state: FSMContext):
    existing = get_user(message.from_user.id)
    if existing:
        await message.answer(
            "⛔ Вы уже зарегистрированы на бал! Повторная регистрация запрещена.\n"
            "Посмотреть свои данные или перезаписать анкету можно в разделе <b>«👤 Моя анкета»</b>.",
            reply_markup=get_main_menu(message.from_user.id),
            parse_mode="HTML",
        )
        return

    await state.set_state(RegState.role)
    await message.answer("Кто вы?", reply_markup=role_kb)


@router.message(RegState.role, F.text.in_(["Кавалер", "Дама"]))
async def process_role(message: Message, state: FSMContext):
    await state.update_data(role=message.text)
    await state.set_state(RegState.full_name)
    await message.answer(
        "Введите ваши <b>Фамилию и Имя</b>:",
        reply_markup=ReplyKeyboardRemove(),
        parse_mode="HTML",
    )


@router.message(RegState.role)
async def process_role_invalid(message: Message):
    await message.answer("Пожалуйста, выберите вариант с помощью кнопок ниже: Кавалер или Дама.")


@router.message(RegState.full_name)
async def process_name(message: Message, state: FSMContext):
    await state.update_data(full_name=message.text.strip())
    await state.set_state(RegState.grade)
    await message.answer("Выберите ваш класс:", reply_markup=grade_kb)


@router.message(RegState.grade, F.text.in_(["8", "9", "10", "11"]))
async def process_grade(message: Message, state: FSMContext):
    await state.update_data(grade=message.text)
    await state.set_state(RegState.pair_status)
    await message.answer("У вас уже есть пара на бал?", reply_markup=pair_kb)


@router.message(RegState.grade)
async def process_grade_invalid(message: Message):
    await message.answer("Пожалуйста, выберите класс кнопкой: 8, 9, 10 или 11.")


@router.message(RegState.pair_status, F.text.in_(["Есть пара", "Ищу пару"]))
async def process_pair(message: Message, state: FSMContext):
    await state.update_data(pair_status=message.text)
    username = message.from_user.username
    if username:
        await after_contact_ready(message, state, f"@{username}")
    else:
        await state.set_state(RegState.manual_contact)
        await message.answer(
            "У вашего аккаунта не задан @username в настройках Telegram.\n"
            "Напишите, пожалуйста, ваш <b>@username</b> или <b>номер телефона / ссылку ВК</b>, чтобы с вами могли связаться:",
            reply_markup=ReplyKeyboardRemove(),
            parse_mode="HTML",
        )


@router.message(RegState.pair_status)
async def process_pair_invalid(message: Message):
    await message.answer("Выберите вариант кнопкой: Есть пара или Ищу пару.")


@router.message(RegState.manual_contact)
async def process_manual_contact(message: Message, state: FSMContext):
    await after_contact_ready(message, state, message.text.strip())


async def after_contact_ready(message: Message, state: FSMContext, contact: str):
    if get_user(message.from_user.id):
        await state.clear()
        await message.answer(
            "Ваша анкета уже сохранена в базе!",
            reply_markup=get_main_menu(message.from_user.id),
        )
        return

    data = await state.get_data()
    if data["pair_status"] == "Ищу пару":
        save_user(
            message.from_user.id,
            contact,
            data["role"],
            data["full_name"],
            data["grade"],
            "Ищу пару",
            None,
        )
        await finish_registration(message, state, data, contact, partner_user=None)
    else:
        await state.update_data(contact=contact)
        needed_role = "Дама" if data["role"] == "Кавалер" else "Кавалер"
        kb, candidates = build_candidates_kb(needed_role, "Есть пара")
        await state.set_state(RegState.choose_partner)

        if candidates:
            prompt = (
                f"Выберите вашего партнёра из списка зарегистрированных ({needed_role.lower()} с парой).\n"
                f"Если партнёр ещё не прошёл регистрацию, нажмите <b>«Здесь нет моего партнёра»</b>:"
            )
        else:
            prompt = (
                "Пока никто из свободных партнёров со статусом «Есть пара» не зарегистрировался.\n"
                "Нажмите <b>«Здесь нет моего партнёра»</b>, а когда ваш партнёр пройдёт регистрацию, он сможет выбрать вас в списке:"
            )
        await message.answer(prompt, reply_markup=kb, parse_mode="HTML")


@router.callback_query(RegState.choose_partner, F.data.startswith("pick_partner:"))
async def reg_pick_partner(callback: CallbackQuery, state: FSMContext):
    choice = callback.data.split(":")[1]
    data = await state.get_data()
    contact = data["contact"]
    user_id = callback.from_user.id

    if get_user(user_id):
        await state.clear()
        await callback.answer("Вы уже зарегистрированы!", show_alert=True)
        return

    if choice == "none":
        save_user(user_id, contact, data["role"], data["full_name"], data["grade"], "Есть пара", None)
        await callback.message.delete()
        await finish_registration(callback.message, state, data, contact, partner_user=None, user_id_override=user_id)
        await callback.answer()
        return

    partner_id = int(choice)
    partner = get_user(partner_id)
    if not partner or partner[6] is not None:
        await callback.answer("Этот участник уже занят. Выберите другого или нажмите «Здесь нет моего партнёра».", show_alert=True)
        return

    save_user(user_id, contact, data["role"], data["full_name"], data["grade"], "Есть пара", partner_id)
    link_partners(user_id, partner_id)

    await callback.message.delete()
    await finish_registration(callback.message, state, data, contact, partner_user=partner, user_id_override=user_id)

    icon = "🎩" if data["role"] == "Кавалер" else "👗"
    try:
        await bot.send_message(
            partner_id,
            f"💑 <b>У вас сформирована пара на бал!</b>\n\n"
            f"{icon} <b>{esc(data['full_name'])}</b> ({esc(data['grade'])} кл., {esc(contact)}) указал(а) вас как свою пару.",
            reply_markup=unlink_inline_kb(user_id),
            parse_mode="HTML",
        )
    except Exception as e:
        logging.warning(f"Не удалось уведомить партнёра {partner_id}: {e}")

    await callback.answer("Пара успешно создана!")


async def finish_registration(
    message: Message,
    state: FSMContext,
    data: dict,
    contact: str,
    partner_user: Optional[tuple],
    user_id_override: Optional[int] = None,
):
    uid = user_id_override or message.from_user.id
    await state.clear()

    if partner_user:
        pair_line = f"В паре с <b>{esc(partner_user[3])}</b> ({esc(partner_user[4])} кл.)"
        extra_msg = "\n\n💑 Ваша полноценная пара создана и отображается в списках бала!"
    elif data["pair_status"] == "Есть пара":
        pair_line = "Есть пара (ожидаем регистрацию партнёра)"
        extra_msg = (
            "\n\n⏳ Напомните вашему партнёру зарегистрироваться в боте и выбрать вас из списка "
            "(либо позже нажмите <b>«🔗 Привязать партнёра»</b> в меню)."
        )
    else:
        pair_line = "Ищу пару"
        target = "свободных кавалеров" if data["role"] == "Дама" else "свободных дам"
        extra_msg = (
            f"\n\n💡 В меню появилась кнопка <b>«💃🕺 Найти пару»</b> (список {target}) "
            f"и кнопка <b>«✅ Я нашёл(ла) пару»</b>."
        )

    await message.answer(
        f"✅ <b>Регистрация завершена!</b>\n\n"
        f"• Статус: {esc(data['role'])}\n"
        f"• Имя: {esc(data['full_name'])}\n"
        f"• Класс: {esc(data['grade'])}\n"
        f"• Пара: {pair_line}\n"
        f"• Контакт: {esc(contact)}"
        f"{extra_msg}",
        reply_markup=get_main_menu(uid),
        parse_mode="HTML",
    )

    icon = "🎩" if data["role"] == "Кавалер" else "👗"
    admin_text = (
        f"🆕 <b>Новая регистрация на бал!</b>\n\n"
        f"{icon} <b>{esc(data['full_name'])}</b> ({esc(data['role'])}, {esc(data['grade'])} кл.)\n"
        f"• Пара: {pair_line}\n"
        f"• Контакт: {esc(contact)}\n"
        f"• ID: <code>{uid}</code>"
    )
    await notify_admins(admin_text)


# --- ПОИСК ПАРЫ И САМОСТОЯТЕЛЬНАЯ ПРИВЯЗКА ---
@router.message(F.text == "💃🕺 Найти пару")
async def find_pair(message: Message):
    user = get_user(message.from_user.id)
    if not user:
        await message.answer("Сначала пройдите регистрацию на бал.")
        return

    my_role = user[2]
    needed_role = "Кавалер" if my_role == "Дама" else "Дама"
    title = "Свободные кавалеры" if needed_role == "Кавалер" else "Свободные дамы"

    cursor.execute(
        "SELECT full_name, grade, username FROM users WHERE role = ? AND pair_status = 'Ищу пару'",
        (needed_role,),
    )
    candidates = cursor.fetchall()

    if not candidates:
        await message.answer(f"Пока нет анкет в категории «{title}». Загляните немного позже!")
        return

    lines = [f"✨ <b>{title} (ищут пару):</b>\n"]
    for idx, (name, grade, contact) in enumerate(candidates, 1):
        lines.append(f"{idx}. <b>{esc(name)}</b> ({esc(grade)} кл.) — {esc(contact)}")

    lines.append("\nНажмите на @username, чтобы написать и договориться о паре.")
    await send_long_html(message, lines)


@router.message(F.text.in_(["✅ Я нашёл(ла) пару", "🔗 Привязать партнёра"]))
async def manual_link_start(message: Message, state: FSMContext):
    user = get_user(message.from_user.id)
    if not user:
        await message.answer("Сначала пройдите регистрацию на бал.")
        return
    if user[6]:
        await message.answer("У вас уже привязан партнёр!", reply_markup=get_main_menu(message.from_user.id))
        return

    needed_role = "Дама" if user[2] == "Кавалер" else "Кавалер"
    cursor.execute(
        """
        SELECT user_id, full_name, grade, pair_status FROM users
        WHERE role = ? AND partner_id IS NULL AND user_id != ?
        """,
        (needed_role, user[0]),
    )
    candidates = cursor.fetchall()

    inline_rows = []
    for uid, name, grade, status in candidates:
        tag = "ищет пару" if status == "Ищу пару" else "ждёт пару"
        inline_rows.append(
            [InlineKeyboardButton(text=f"{name} ({grade} кл. — {tag})", callback_data=f"link_now:{uid}")]
        )
    inline_rows.append(
        [InlineKeyboardButton(text="Партнёра ещё нет в списке (просто сменить статус)", callback_data="link_now:none")]
    )

    await state.set_state(LinkState.choose_partner)
    await message.answer(
        f"Выберите вашего партнёра ({needed_role.lower()}) из списка ниже:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=inline_rows),
    )


@router.callback_query(LinkState.choose_partner, F.data.startswith("link_now:"))
async def manual_link_confirm(callback: CallbackQuery, state: FSMContext):
    choice = callback.data.split(":")[1]
    user = get_user(callback.from_user.id)
    await state.clear()

    if not user:
        await callback.answer("Ошибка: анкета не найдена.", show_alert=True)
        return

    if choice == "none":
        cursor.execute("UPDATE users SET pair_status = 'Есть пара' WHERE user_id = ?", (user[0],))
        conn.commit()
        await callback.message.delete()
        await callback.message.answer(
            "✅ Ваш статус обновлён на <b>«Есть пара»</b> (анкета убрана из поиска свободных).\n"
            "Когда ваш партнёр зарегистрируется, он сможет привязать вас!",
            reply_markup=get_main_menu(user[0]),
            parse_mode="HTML",
        )
        await notify_admins(f"🔄 Участник <b>{esc(user[3])}</b> ({esc(user[4])} кл.) сменил статус на «Есть пара» (без привязки).")
        await callback.answer()
        return

    partner_id = int(choice)
    partner = get_user(partner_id)
    if not partner or partner[6] is not None:
        await callback.answer("Этот участник уже занят.", show_alert=True)
        return

    link_partners(user[0], partner_id)
    await callback.message.delete()
    await callback.message.answer(
        f"💑 Отлично! Вы и <b>{esc(partner[3])}</b> ({esc(partner[4])} кл.) теперь записаны как пара на бал!",
        reply_markup=get_main_menu(user[0]),
        parse_mode="HTML",
    )

    icon = "🎩" if user[2] == "Кавалер" else "👗"
    try:
        await bot.send_message(
            partner_id,
            f"💑 <b>У вас сформирована пара на бал!</b>\n\n"
            f"{icon} <b>{esc(user[3])}</b> ({esc(user[4])} кл., {esc(user[1])}) указал(а) вас как свою пару.",
            reply_markup=unlink_inline_kb(user[0]),
            parse_mode="HTML",
        )
        await bot.send_message(
            partner_id,
            "Меню обновлено:",
            reply_markup=get_main_menu(partner_id),
        )
    except Exception as e:
        logging.warning(f"Не удалось уведомить партнёра {partner_id}: {e}")

    await notify_admins(
        f"💑 <b>Сформирована новая пара!</b>\n"
        f"• {esc(user[3])} ({esc(user[4])} кл.) + {esc(partner[3])} ({esc(partner[4])} кл.)"
    )
    await callback.answer("Пара создана!")


# --- ЗАЩИТА ОТ СЛУЧАЙНОГО ВЫБОРА (ОТВЯЗКА ПАРТНЁРОМ) ---
@router.callback_query(F.data.startswith("unlink_self:"))
async def cb_unlink_self(callback: CallbackQuery):
    initiator_id = int(callback.data.split(":")[1])
    victim = get_user(callback.from_user.id)
    if not victim or victim[6] != initiator_id:
        await callback.answer("Эта привязка уже неактивна.", show_alert=True)
        await callback.message.edit_reply_markup(reply_markup=None)
        return

    initiator = get_user(initiator_id)
    unlink_partner(victim[0])

    await callback.message.edit_text(
        "❌ Привязка отменена. Вы снова свободны в списках бала.",
        reply_markup=None,
    )
    await callback.message.answer("Меню обновлено:", reply_markup=get_main_menu(victim[0]))

    if initiator:
        try:
            await bot.send_message(
                initiator_id,
                f"⚠️ Участник <b>{esc(victim[3])}</b> ({esc(victim[4])} кл.) отменил(а) привязку пары.\n"
                f"Вы снова можете выбрать партнёра в меню.",
                reply_markup=get_main_menu(initiator_id),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await notify_admins(
            f"⚠️ <b>Пара разорвана участником:</b> {esc(victim[3])} отменил(а) привязку с {esc(initiator[3])}."
        )
    await callback.answer("Вы отвязались от пары.")


# --- АДМИН-ПАНЕЛЬ ---
def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


@router.message(F.text == "⚙️ Админ-панель")
async def admin_panel(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    cursor.execute("SELECT COUNT(*) FROM users")
    total = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM users WHERE partner_id IS NOT NULL")
    paired_users = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM users WHERE pair_status = 'Ищу пару'")
    searching = cursor.fetchone()[0]
    await message.answer(
        f"⚙️ <b>Панель администратора</b>\n\n"
        f"• Всего участников: <b>{total}</b>\n"
        f"• Полноценных пар: <b>{paired_users // 2}</b> ({paired_users} чел.)\n"
        f"• Ищут пару: <b>{searching}</b>",
        reply_markup=admin_kb,
        parse_mode="HTML",
    )


@router.message(F.text == "💑 Сформированные пары")
async def admin_formed_pairs(message: Message):
    if not is_admin(message.from_user.id):
        return
    cursor.execute("SELECT user_id, username, role, full_name, grade, partner_id FROM users WHERE partner_id IS NOT NULL")
    rows = cursor.fetchall()
    seen = set()
    pairs = []
    users_map = {r[0]: r for r in rows}

    for r in rows:
        uid, contact, role, name, grade, pid = r
        if uid in seen or pid not in users_map:
            continue
        p = users_map[pid]
        seen.add(uid)
        seen.add(pid)
        if role == "Кавалер":
            pairs.append((r, p))
        else:
            pairs.append((p, r))

    if not pairs:
        await message.answer("Полноценных сформированных пар пока нет.")
        return

    lines = [f"💑 <b>Сформированные пары ({len(pairs)}):</b>\n"]
    for idx, (cav, dame) in enumerate(pairs, 1):
        lines.append(
            f"{idx}. 🎩 <b>{esc(cav[3])}</b> ({esc(cav[4])} кл., {esc(cav[1])}) + "
            f"👗 <b>{esc(dame[3])}</b> ({esc(dame[4])} кл., {esc(dame[1])})"
        )
    await send_long_html(message, lines)


@router.message(F.text == "⏳ Ждут партнёра")
async def admin_waiting_partner(message: Message):
    if not is_admin(message.from_user.id):
        return
    cursor.execute("SELECT * FROM users WHERE pair_status = 'Есть пара' AND partner_id IS NULL")
    rows = cursor.fetchall()
    if not rows:
        await message.answer("Все участники со статусом «Есть пара» уже привязаны к партнёрам.")
        return
    lines = [f"⏳ <b>Указали «Есть пара», но партнёр не привязан ({len(rows)}):</b>\n"]
    for uid, contact, role, name, grade, _, _ in rows:
        icon = "🎩" if role == "Кавалер" else "👗"
        lines.append(f"• {icon} <b>{esc(name)}</b> ({esc(grade)} кл.) — {esc(contact)}")
    await send_long_html(message, lines)


@router.message(F.text == "🔍 Ищут пару")
async def admin_searching_users(message: Message):
    if not is_admin(message.from_user.id):
        return
    cursor.execute("SELECT * FROM users WHERE pair_status = 'Ищу пару'")
    rows = cursor.fetchall()
    if not rows:
        await message.answer("Список ищущих пару пуст.")
        return
    lines = [f"🔍 <b>Ищут пару ({len(rows)}):</b>\n"]
    for uid, contact, role, name, grade, _, _ in rows:
        icon = "🎩" if role == "Кавалер" else "👗"
        lines.append(f"• {icon} <b>{esc(name)}</b> ({esc(grade)} кл.) — {esc(contact)}")
    await send_long_html(message, lines)


@router.message(F.text == "📋 Все участники")
async def admin_all_users(message: Message):
    if not is_admin(message.from_user.id):
        return
    cursor.execute("SELECT * FROM users")
    rows = cursor.fetchall()
    if not rows:
        await message.answer("Список участников пока пуст.")
        return
    users_map = {r[0]: r for r in rows}
    lines = [f"📋 <b>Все участники ({len(rows)}):</b>\n"]
    for uid, contact, role, name, grade, status, pid in rows:
        icon = "🎩" if role == "Кавалер" else "👗"
        if pid and pid in users_map:
            st_text = f"в паре с {esc(users_map[pid][3])}"
        else:
            st_text = esc(status)
        lines.append(f"• {icon} <b>{esc(name)}</b> ({esc(grade)} кл.) — {st_text} | {esc(contact)}")
    await send_long_html(message, lines)


# --- АДМИН: СВЯЗАТЬ ПАРУ КНОПКАМИ ---
@router.message(F.text == "🔗 Связать пару")
async def admin_link_start(message: Message):
    if not is_admin(message.from_user.id):
        return
    cursor.execute("SELECT user_id, role, full_name, grade FROM users WHERE partner_id IS NULL")
    free_users = cursor.fetchall()
    if len(free_users) < 2:
        await message.answer("Недостаточно свободных участников без пары (нужно минимум двое).")
        return

    inline_rows = []
    for uid, role, name, grade in free_users:
        icon = "🎩" if role == "Кавалер" else "👗"
        inline_rows.append(
            [InlineKeyboardButton(text=f"{icon} {name} ({grade} кл.)", callback_data=f"adm_link1:{uid}")]
        )
    inline_rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="adm_cancel")])
    await message.answer(
        "Выберите <b>первого</b> участника для создания пары:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=inline_rows),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("adm_link1:"))
async def admin_link_step2(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return
    first_id = int(callback.data.split(":")[1])
    first = get_user(first_id)
    if not first or first[6] is not None:
        await callback.answer("Участник недоступен.", show_alert=True)
        return

    cursor.execute(
        "SELECT user_id, role, full_name, grade FROM users WHERE partner_id IS NULL AND user_id != ?",
        (first_id,),
    )
    others = cursor.fetchall()
    if not others:
        await callback.message.edit_text("Нет доступных кандидатов для второго партнёра.")
        await callback.answer()
        return

    inline_rows = []
    for uid, role, name, grade in others:
        icon = "🎩" if role == "Кавалер" else "👗"
        inline_rows.append(
            [InlineKeyboardButton(text=f"{icon} {name} ({grade} кл.)", callback_data=f"adm_link2:{first_id}:{uid}")]
        )
    inline_rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="adm_cancel")])
    await callback.message.edit_text(
        f"Первый участник: <b>{esc(first[3])}</b> ({esc(first[4])} кл.).\nТеперь выберите <b>второго</b> участника:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=inline_rows),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adm_link2:"))
async def admin_link_finish(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return
    _, id1_str, id2_str = callback.data.split(":")
    id1, id2 = int(id1_str), int(id2_str)
    u1, u2 = get_user(id1), get_user(id2)
    if not u1 or not u2 or u1[6] is not None or u2[6] is not None:
        await callback.answer("Один из участников уже в паре.", show_alert=True)
        return

    link_partners(id1, id2)
    await callback.message.edit_text(
        f"✅ Пара создана администратором:\n<b>{esc(u1[3])}</b> ({esc(u1[4])} кл.) + <b>{esc(u2[3])}</b> ({esc(u2[4])} кл.)",
        parse_mode="HTML",
    )

    for person, partner in [(u1, u2), (u2, u1)]:
        try:
            await bot.send_message(
                person[0],
                f"💑 Администратор соединил вас в пару на бал с <b>{esc(partner[3])}</b> ({esc(partner[4])} кл., {esc(partner[1])})!",
                reply_markup=get_main_menu(person[0]),
                parse_mode="HTML",
            )
        except Exception:
            pass
    await callback.answer("Пара создана!")


# --- АДМИН: РАЗОРВАТЬ ПАРУ КНОПКАМИ ---
@router.message(F.text == "💔 Разорвать пару")
async def admin_unlink_list(message: Message):
    if not is_admin(message.from_user.id):
        return
    cursor.execute("SELECT user_id, role, full_name, grade, partner_id FROM users WHERE partner_id IS NOT NULL")
    rows = cursor.fetchall()
    users_map = {r[0]: r for r in rows}
    seen = set()
    inline_rows = []

    for uid, role, name, grade, pid in rows:
        if uid in seen or pid not in users_map:
            continue
        p = users_map[pid]
        seen.add(uid)
        seen.add(pid)
        label = f"💔 {name} ({grade} кл.) + {p[2]} ({p[3]} кл.)"
        inline_rows.append([InlineKeyboardButton(text=label, callback_data=f"adm_unlk_ask:{uid}")])

    if not inline_rows:
        await message.answer("Активных сформированных пар сейчас нет.")
        return

    inline_rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="adm_cancel")])
    await message.answer(
        "Нажмите на пару, которую нужно <b>разорвать</b>:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=inline_rows),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("adm_unlk_ask:"))
async def admin_unlink_ask(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return
    uid = int(callback.data.split(":")[1])
    u1 = get_user(uid)
    if not u1 or not u1[6]:
        await callback.answer("Пара уже разорвана.", show_alert=True)
        return
    u2 = get_user(u1[6])
    name2 = u2[3] if u2 else "партнёром"

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Да, разорвать", callback_data=f"adm_unlk_ok:{uid}"),
                InlineKeyboardButton(text="⬅️ Назад", callback_data="adm_cancel"),
            ]
        ]
    )
    await callback.message.edit_text(
        f"Точно разорвать пару <b>{esc(u1[3])}</b> + <b>{esc(name2)}</b>?",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adm_unlk_ok:"))
async def admin_unlink_execute(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return
    uid = int(callback.data.split(":")[1])
    u1 = get_user(uid)
    if not u1 or not u1[6]:
        await callback.answer("Пара уже неактивна.", show_alert=True)
        return
    pid = unlink_partner(uid)
    u2 = get_user(pid) if pid else None

    await callback.message.edit_text(
        f"💔 Пара <b>{esc(u1[3])}</b> + <b>{esc(u2[3] if u2 else '')}</b> разорвана.",
        parse_mode="HTML",
    )
    for person in [u1, u2]:
        if person:
            try:
                await bot.send_message(
                    person[0],
                    "ℹ️ Администратор разорвал вашу привязку к паре. Вы снова можете выбрать партнёра в меню.",
                    reply_markup=get_main_menu(person[0]),
                )
            except Exception:
                pass
    await callback.answer("Пара разорвана.")


# --- АДМИН: УДАЛИТЬ УЧАСТНИКА КНОПКАМИ ---
@router.message(F.text == "🗑 Удалить участника")
async def admin_delete_list(message: Message):
    if not is_admin(message.from_user.id):
        return
    cursor.execute("SELECT user_id, role, full_name, grade FROM users")
    rows = cursor.fetchall()
    if not rows:
        await message.answer("Список участников пуст.")
        return

    inline_rows = []
    for uid, role, name, grade in rows:
        icon = "🎩" if role == "Кавалер" else "👗"
        inline_rows.append(
            [InlineKeyboardButton(text=f"🗑 {icon} {name} ({grade} кл.)", callback_data=f"adm_del_ask:{uid}")]
        )
    inline_rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="adm_cancel")])
    await message.answer(
        "Выберите участника для <b>удаления</b> из базы:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=inline_rows),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("adm_del_ask:"))
async def admin_delete_ask(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return
    uid = int(callback.data.split(":")[1])
    user = get_user(uid)
    if not user:
        await callback.answer("Участник уже удалён.", show_alert=True)
        return

    extra = ""
    if user[6]:
        partner = get_user(user[6])
        if partner:
            extra = f"\n⚠️ Участник состоит в паре с <b>{esc(partner[3])}</b> — партнёр автоматически станет свободным."

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Да, удалить", callback_data=f"adm_del_ok:{uid}"),
                InlineKeyboardButton(text="⬅️ Назад", callback_data="adm_cancel"),
            ]
        ]
    )
    await callback.message.edit_text(
        f"Удалить анкету <b>{esc(user[3])}</b> ({esc(user[4])} кл.)?{extra}",
        reply_markup=kb,
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("adm_del_ok:"))
async def admin_delete_execute(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        return
    uid = int(callback.data.split(":")[1])
    user, partner = delete_user_record(uid)
    if not user:
        await callback.answer("Участник уже удалён.", show_alert=True)
        return

    await callback.message.edit_text(f"🗑 Участник <b>{esc(user[3])}</b> удалён из базы.", parse_mode="HTML")
    try:
        await bot.send_message(
            uid,
            "ℹ️ Ваша анкета участника бала была удалена администратором.",
            reply_markup=get_main_menu(uid),
        )
    except Exception:
        pass

    if partner:
        try:
            await bot.send_message(
                partner[0],
                f"ℹ️ Анкета вашего партнёра (<b>{esc(user[3])}</b>) была удалена. Вы снова свободны для выбора пары.",
                reply_markup=get_main_menu(partner[0]),
                parse_mode="HTML",
            )
        except Exception:
            pass
    await callback.answer("Удалено.")


@router.callback_query(F.data == "adm_cancel")
async def admin_inline_cancel(callback: CallbackQuery):
    await callback.message.edit_text("Действие отменено.")
    await callback.answer()


# --- АДМИН: ВЫБОРОЧНАЯ РАССЫЛКА ---
@router.message(F.text == "📢 Рассылка")
async def admin_broadcast_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👥 Всем участникам", callback_data="bc_aud:all")],
            [InlineKeyboardButton(text="🔍 Только ищущим пару", callback_data="bc_aud:searching")],
            [InlineKeyboardButton(text="💑 Только с парой", callback_data="bc_aud:paired")],
            [
                InlineKeyboardButton(text="🎩 Кавалерам", callback_data="bc_aud:cav"),
                InlineKeyboardButton(text="👗 Дамам", callback_data="bc_aud:dame"),
            ],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="adm_cancel")],
        ]
    )
    await state.set_state(AdminState.broadcast_audience)
    await message.answer("Выберите аудиторию для рассылки:", reply_markup=kb)


@router.callback_query(AdminState.broadcast_audience, F.data.startswith("bc_aud:"))
async def admin_broadcast_audience(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        return
    aud = callback.data.split(":")[1]
    await state.update_data(audience=aud)
    await state.set_state(AdminState.broadcast_content)
    await callback.message.edit_text(
        "Отправьте сообщение для рассылки (текст, фото или картинку с подписью):"
    )
    await callback.answer()


@router.message(AdminState.broadcast_content)
async def admin_broadcast_preview(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.update_data(msg_id=message.message_id, chat_id=message.chat.id)
    await state.set_state(AdminState.broadcast_confirm)

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Отправить", callback_data="bc_send"),
                InlineKeyboardButton(text="❌ Отмена", callback_data="bc_cancel"),
            ]
        ]
    )
    await message.answer("👆 Так будет выглядеть сообщение. Запускаем рассылку?", reply_markup=kb)


@router.callback_query(AdminState.broadcast_confirm, F.data == "bc_cancel")
async def admin_broadcast_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("Рассылка отменена.")
    await callback.answer()


@router.callback_query(AdminState.broadcast_confirm, F.data == "bc_send")
async def admin_broadcast_send(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback.from_user.id):
        return
    data = await state.get_data()
    aud = data["audience"]
    msg_id = data["msg_id"]
    from_chat_id = data["chat_id"]
    await state.clear()

    if aud == "all":
        cursor.execute("SELECT user_id FROM users")
    elif aud == "searching":
        cursor.execute("SELECT user_id FROM users WHERE pair_status = 'Ищу пару'")
    elif aud == "paired":
        cursor.execute("SELECT user_id FROM users WHERE pair_status = 'Есть пара'")
    elif aud == "cav":
        cursor.execute("SELECT user_id FROM users WHERE role = 'Кавалер'")
    else:
        cursor.execute("SELECT user_id FROM users WHERE role = 'Дама'")

    recipients = [r[0] for r in cursor.fetchall()]
    await callback.message.edit_text(f"⏳ Начинаю рассылку ({len(recipients)} чел.)...")

    sent, failed = 0, 0
    for uid in recipients:
        try:
            await bot.copy_message(chat_id=uid, from_chat_id=from_chat_id, message_id=msg_id)
            sent += 1
            await asyncio.sleep(0.05)
        except Exception:
            failed += 1

    await callback.message.answer(
        f"✅ <b>Рассылка завершена!</b>\n• Доставлено: <b>{sent}</b>\n• Не доставлено: <b>{failed}</b>",
        reply_markup=admin_kb,
        parse_mode="HTML",
    )
    await callback.answer()


# --- АДМИН: ВЫГРУЗКА В CSV ---
@router.message(F.text == "📥 Скачать таблицу (.csv)")
async def admin_export_csv(message: Message):
    if not is_admin(message.from_user.id):
        return
    cursor.execute("SELECT user_id, role, full_name, grade, pair_status, username, partner_id FROM users")
    rows = cursor.fetchall()
    users_map = {r[0]: r for r in rows}

    with open("participants_v5.csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(["Telegram ID", "Роль", "Фамилия и Имя", "Класс", "Статус пары", "Партнёр", "Контакт"])
        for uid, role, name, grade, status, contact, pid in rows:
            if pid and pid in users_map:
                partner_str = f"{users_map[pid][2]} ({users_map[pid][3]} кл.)"
            else:
                partner_str = "—"
            writer.writerow([uid, role, name, grade, status, partner_str, contact])

    with open("participants_v5.csv", "rb") as f:
        doc = BufferedInputFile(f.read(), filename="participants_v5.csv")
        await message.answer_document(doc, caption="📊 Актуальный список участников бала")


async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())



if __name__ == "__main__":
    asyncio.run(main())
