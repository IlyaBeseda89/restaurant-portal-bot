"""💬 Голос команды, бывшая «Обратная связь» (ТЗ, сценарий 5.2).

Анонимность: при анонимной отправке telegram_id и ФИО не сохраняются нигде,
ни в таблице, ни в журнале активности, ни в карточке для служебного чата.

Ресторан подставляется из профиля всегда, в том числе для анонимных
обращений, чтобы у каждого отзыва была точка. Видят его только получатели
служебного чата (ТУ и собственник) и таблица. Если у сотрудника нет
ресторана (офис, HR), он выбирает его кнопками, пропустить шаг нельзя.
"""

from __future__ import annotations

import logging
import re

from aiogram import Bot, F, Router, html
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from app.config import Config
from app.handlers.common import Registered
from app.keyboards import BTN_FEEDBACK, cancel_kb, inline, main_menu
from app.models import Employee, Feedback
from app.roles import Role
from app.storage.repository import Repository
from app import rich_cards

log = logging.getLogger(__name__)

router = Router(name="feedback")
router.message.filter(Registered())
router.callback_query.filter(Registered())

# Отдельный роутер для кнопок статуса в служебном чате (там пишут ТУ и собственник)
chat_router = Router(name="feedback_chat")

CATEGORIES = {"wish": "пожелание", "idea": "идея", "crit": "Обратная Связь"}
STATUSES = {"n": "новое", "w": "в работе", "c": "закрыто"}


class Response(StatesGroup):
    text = State()
    confirm = State()


async def response_target(repo, employee, fb_id):
    from app import schema as S
    from app.news_access import scope
    if not employee or not employee.active:
        return None
    chef = "бренд-шеф" in employee.position.lower().replace("бренд шеф", "бренд-шеф")
    if employee.role not in {Role.HR, Role.TU, Role.DIRECTOR} and not chef:
        return None
    row = next((r for r in await repo.backend.read_all(S.FEEDBACK) if r.get("id") == fb_id), None)
    if not row:
        return None
    _, restaurants = await scope(repo, employee)
    if employee.role is not Role.HR and row.get("ресторан_id") not in (restaurants or set()):
        return None
    if row.get("категория") in {"идея", "пожелание"} and employee.role is not Role.TU:
        return None
    return row


class Fb(StatesGroup):
    category = State()
    text = State()
    mode = State()
    contact = State()
    restaurant = State()


def hashtag(value: str) -> str:
    tag = re.sub(r"\W+", "_", value, flags=re.UNICODE).strip("_")
    return f"#{tag}" if tag else ""


@router.message(F.text == BTN_FEEDBACK)
async def start(message: Message, state: FSMContext, employee: Employee) -> None:
    await state.clear()
    await state.set_state(Fb.category)
    rows = [[("🙏 Пожелание", "fb:cat:wish"), ("💡 Идея", "fb:cat:idea")],
            [("🗣 Обратная Связь", "fb:cat:crit")]]
    if employee.role in {Role.HR, Role.TU}:
        rows.append([("📥 Текущие обращения", "fbin:open:0")])
    if rich_cards.enabled():
        await rich_cards.show_training(message, rich_cards.screen("💬 Голос команды", "<p>Что вы хотите отправить?</p>", rows), None)
    else:
        await message.answer("💬 <b>Голос команды</b>\nЧто вы хотите отправить?", reply_markup=inline(rows))


@router.callback_query(Fb.category, F.data.startswith("fb:cat:"))
async def choose_category(call: CallbackQuery, state: FSMContext) -> None:
    category = CATEGORIES.get(call.data.removeprefix("fb:cat:"))
    if category is None:
        await call.answer()
        return
    await state.update_data(category=category)
    await state.set_state(Fb.text)
    await call.message.edit_text(f"💬 Категория: <b>{category}</b>")
    await call.message.answer(
        "Напишите сообщение одним текстом. Можно приложить фото или файл с подписью.",
        reply_markup=cancel_kb(),
    )
    await call.answer()


async def inbox_rows(repo, employee):
    """Проверка области доступа и для списка, и для прямого открытия карточки."""
    from app import schema as S
    from app.news_access import scope
    if not employee or not employee.active or employee.role not in {Role.HR, Role.TU}:
        return []
    rows = await repo.backend.read_all(S.FEEDBACK)
    if employee.role is Role.HR:
        return rows
    _, restaurants = await scope(repo, employee)
    return [r for r in rows if r.get("ресторан_id") in (restaurants or set())]


@router.callback_query(F.data.startswith("fbin:"))
async def feedback_inbox(call: CallbackQuery, state: FSMContext, repo: Repository, employee: Employee):
    if employee.role not in {Role.HR, Role.TU}:
        await call.answer("Раздел недоступен.", show_alert=True)
        return
    parts = call.data.split(":")
    if len(parts) != 3 or parts[1] not in {"open", "closed"} or not parts[2].isdigit():
        await call.answer()
        return
    await state.clear()
    mode = parts[1]
    closed = {"закрыто", "закрыта", "завершена", "завершено"}
    rows = [r for r in await inbox_rows(repo, employee)
            if (r.get("статус", "").strip().lower() in closed) == (mode == "closed")]
    rows.sort(key=lambda r: int(r["id"]) if r.get("id", "").isdigit() else 0, reverse=True)
    page = min(int(parts[2]), max(0, (len(rows) - 1) // 8))
    buttons = [[(f"№{r['id']} · {r.get('статус', 'новое')} · {r.get('категория', '')} · {r.get('ресторан') or r.get('ресторан_id', '')}",
                  f"fbview:{r['id']}:{mode}:{page}")] for r in rows[page * 8:page * 8 + 8]]
    nav = []
    if page:
        nav.append(("⬅️ Назад", f"fbin:{mode}:{page - 1}"))
    if (page + 1) * 8 < len(rows):
        nav.append(("Далее ➡️", f"fbin:{mode}:{page + 1}"))
    if nav:
        buttons.append(nav)
    buttons.append([("📥 Текущие", "fbin:open:0"), ("✅ Завершённые", "fbin:closed:0")])
    buttons.append([("⬅️ Голос команды", "fbinmenu")])
    await call.message.answer(f"{'📥 Текущие обращения' if mode == 'open' else '✅ Завершённые обращения'}: {len(rows)}\n"
                              + (f"Страница {page + 1}. Выберите обращение." if rows else "Обращений нет."), reply_markup=inline(buttons))
    await call.answer()


@router.callback_query(F.data == "fbinmenu")
async def inbox_menu(call: CallbackQuery, state: FSMContext, employee: Employee):
    await call.answer()
    await start(call.message, state, employee)


@router.callback_query(F.data.startswith("fbview:"))
async def inbox_card(call: CallbackQuery, repo: Repository, employee: Employee):
    parts = call.data.split(":")
    if len(parts) != 4 or parts[2] not in {"open", "closed"} or not parts[3].isdigit():
        await call.answer()
        return
    row = next((r for r in await inbox_rows(repo, employee) if r.get("id") == parts[1]), None)
    if row is None:
        await call.answer("Обращение недоступно.", show_alert=True)
        return
    fb = Feedback(row.get("категория", ""), row.get("ресторан_id", ""),
                  row.get("анонимно", "").lower() == "да", row.get("контакт", ""), row.get("текст", ""), id=row["id"])
    status = row.get("статус", "новое")
    text = card_text(fb, row.get("ресторан", ""), html.quote(status), row.get("город_адрес", ""))
    text += "\nДата: " + html.quote(row.get("дата", "—"))
    if row.get("вложение") == "да":
        text += "\n📎 Вложение — в первоначальном уведомлении об обращении."
    buttons = []
    if status not in {"закрыто", "закрыта", "завершена", "завершено"} and await response_target(repo, employee, row["id"]):
        buttons = [[(b.text, b.callback_data) for b in line] for line in status_kb(row["id"]).inline_keyboard]
    buttons.append([("⬅️ К обращениям", f"fbin:{parts[2]}:{parts[3]}")])
    await call.message.answer(text, reply_markup=inline(buttons))
    await call.answer()


@router.message(Fb.text, F.text | F.photo | F.document)
async def got_text(message: Message, state: FSMContext) -> None:
    text = (message.text or message.caption or "").strip()
    has_media = bool(message.photo or message.document)
    if not text and not has_media:
        await message.answer("Пустое сообщение. Напишите, пожалуйста, текст.")
        return
    if len(text) > 3500:
        await message.answer("Слишком длинно для одного обращения: сократите, пожалуйста, до 3500 символов.")
        return
    await state.update_data(
        text=text,
        media_chat_id=message.chat.id if has_media else None,
        media_message_id=message.message_id if has_media else None,
    )
    await state.set_state(Fb.mode)
    await message.answer(
        "Как отправить?\n\n"
        "🕶 <b>Анонимно</b>: мы не сохраним, кто вы, и ответить вам через бота будет невозможно.\n"
        "📇 <b>С контактом</b>: с вами смогут связаться.",
        reply_markup=inline([[("🕶 Анонимно", "fb:mode:anon"), ("📇 Оставить контакт", "fb:mode:contact")]]),
    )


@router.callback_query(Fb.mode, F.data.startswith("fb:mode:"))
async def choose_mode(
    call: CallbackQuery, state: FSMContext, repo: Repository, employee: Employee,
    bot: Bot, config: Config, is_newbie: bool,
) -> None:
    await call.message.edit_reply_markup(reply_markup=None)
    if call.data == "fb:mode:anon":
        await state.update_data(anonymous=True, contact="")
        await call.answer()
        await resolve_restaurant(call.message, state, repo, employee, bot, config, is_newbie)
        return
    else:
        await state.update_data(anonymous=False)
        await state.set_state(Fb.contact)
        options = []
        if call.from_user.username:
            options.append((f"@{call.from_user.username}", "fb:contact:username"))
        if employee.phone:
            options.append((employee.phone, "fb:contact:phone"))
        await call.message.answer(
            "Как с вами связаться? Напишите телефон или @username"
            + (", или выберите кнопкой:" if options else "."),
            reply_markup=inline([options]) if options else None,
        )
    await call.answer()


@router.callback_query(Fb.contact, F.data.startswith("fb:contact:"))
async def contact_button(
    call: CallbackQuery, state: FSMContext, repo: Repository, employee: Employee,
    bot: Bot, config: Config, is_newbie: bool,
) -> None:
    if call.data == "fb:contact:username" and call.from_user.username:
        contact = f"@{call.from_user.username}"
    else:
        contact = employee.phone
    await call.message.edit_reply_markup(reply_markup=None)
    await call.answer()
    await after_contact(call.message, state, repo, employee, bot, config, is_newbie, contact)


@router.message(Fb.contact, F.text)
async def contact_text(
    message: Message, state: FSMContext, repo: Repository, employee: Employee,
    bot: Bot, config: Config, is_newbie: bool,
) -> None:
    contact = message.text.strip()[:100]
    await after_contact(message, state, repo, employee, bot, config, is_newbie, contact)


async def after_contact(
    message: Message, state: FSMContext, repo: Repository, employee: Employee,
    bot: Bot, config: Config, is_newbie: bool, contact: str,
) -> None:
    contact = f"{employee.full_name}, {contact}"
    await state.update_data(contact=contact)
    await resolve_restaurant(message, state, repo, employee, bot, config, is_newbie)


async def resolve_restaurant(
    message: Message, state: FSMContext, repo: Repository, employee: Employee,
    bot: Bot, config: Config, is_newbie: bool,
) -> None:
    """Ресторан из профиля; если его нет — обязательный выбор кнопками."""
    if employee.restaurant_id:
        await state.update_data(restaurant_id=employee.restaurant_id)
        await finish(message, state, repo, employee, bot, config, is_newbie)
        return
    await state.set_state(Fb.restaurant)
    restaurants = await repo.list_restaurants()
    rows = [[(r.name, f"fb:rest:{r.id}")] for r in restaurants]
    await message.answer("К какому ресторану относится обращение?", reply_markup=inline(rows))


@router.callback_query(Fb.restaurant, F.data.startswith("fb:rest:"))
async def choose_restaurant(
    call: CallbackQuery, state: FSMContext, repo: Repository, employee: Employee,
    bot: Bot, config: Config, is_newbie: bool,
) -> None:
    rid = call.data.removeprefix("fb:rest:")
    if await repo.get_restaurant(rid) is None:
        await call.answer("Выберите ресторан из списка.", show_alert=True)
        return
    await state.update_data(restaurant_id=rid)
    await call.message.edit_reply_markup(reply_markup=None)
    await call.answer()
    await finish(call.message, state, repo, employee, bot, config, is_newbie)


async def finish(
    message: Message, state: FSMContext, repo: Repository, employee: Employee,
    bot: Bot, config: Config, is_newbie: bool,
) -> None:
    data = await state.get_data()
    await state.clear()
    fb = Feedback(
        category=data["category"],
        restaurant_id=data.get("restaurant_id", ""),
        anonymous=data["anonymous"],
        contact=data.get("contact", ""),
        text=data.get("text", ""),
        has_attachment=bool(data.get("media_message_id")),
    )
    fb_id = await repo.add_feedback(fb)
    if not fb.anonymous:
        repo.log(employee.id, "обратная связь", fb_id)

    await send_card(bot, config, repo, fb, data.get("media_chat_id"), data.get("media_message_id"))
    await message.answer(
        f"✅ Спасибо! Обращение <b>№{fb_id}</b> принято.",
        reply_markup=main_menu(employee, is_newbie),
    )


def card_text(fb: Feedback, restaurant_name: str, status: str, place: str = "") -> str:
    tags = " ".join(t for t in (hashtag(fb.category), hashtag(restaurant_name)) if t)
    author = "🕶 анонимно" if fb.anonymous else f"📇 {html.quote(fb.contact)}"
    body = html.quote(fb.text) if fb.text else "<i>(без текста, см. вложение)</i>"
    where = f"📍 {html.quote(restaurant_name)}" + (f", {html.quote(place)}" if place else "")
    return (
        f"💬 <b>Обращение №{fb.id}</b>\n{tags}\n"
        + (f"{where}\n" if restaurant_name else "")
        + f"\n{body}\n\n"
        f"Автор: {author}\nСтатус: <b>{status}</b>"
    )


def status_kb(fb_id: str):
    return inline([[("Новая", f"fbst:{fb_id}:n"), ("В работе", f"fbst:{fb_id}:w")],
                   [("✍️ Ответить на обращение", f"fbst:{fb_id}:c")],
                   [("✅ Завершить обращение", f"fbst:{fb_id}:finish")],
                   [("📥 Текущие обращения", "fbin:open:0")]])


async def send_card(
    bot: Bot, config: Config, repo: Repository, fb: Feedback,
    media_chat_id: int | None, media_message_id: int | None,
) -> None:
    """Обращение уходит личными сообщениями директору, ТУ концепции и HR, а также в служебный чат."""
    restaurant = await repo.get_restaurant(fb.restaurant_id) if fb.restaurant_id else None
    text = card_text(
        fb, restaurant.name if restaurant else "", "новое",
        ", ".join(x for x in (restaurant.city, restaurant.address) if x) if restaurant else "",
    )
    targets: list[int] = [e.telegram_id for e in await repo.feedback_recipients(fb.restaurant_id)]
    if config.feedback_chat_id is not None and config.feedback_chat_id not in targets:
        targets.append(config.feedback_chat_id)
    if not targets:
        log.warning("Некому отправить обращение №%s, оно сохранено только в таблице", fb.id)
        return
    for chat_id in targets:
        try:
            card = await bot.send_message(chat_id, text, reply_markup=status_kb(fb.id))
            if media_chat_id and media_message_id:
                # copy_message не показывает, от кого вложение
                await bot.copy_message(
                    chat_id, media_chat_id, media_message_id, reply_to_message_id=card.message_id,
                )
        except Exception:
            log.exception("Не удалось отправить обращение №%s в чат %s", fb.id, chat_id)


@chat_router.callback_query(F.data.startswith("fbst:"))
async def set_status(call: CallbackQuery, repo: Repository, config: Config, state: FSMContext) -> None:
    in_chat = config.feedback_chat_id is not None and call.message.chat.id == config.feedback_chat_id
    # личная копия: статус меняют только те, кому обращение приходит
    me = await repo.get_employee_by_telegram(call.from_user.id)
    if me is None or not me.active:
        await call.answer("Статус меняется только в служебном чате.", show_alert=True)
        return
    _, fb_id, code = call.data.split(":", 2)
    row = await response_target(repo, me, fb_id)
    if row is None:
        await call.answer("Обращение вне вашей зоны ответственности. Идеи и пожелания обрабатывает ТУ.", show_alert=True)
        return
    if row.get("статус") in {"завершена", "завершено", "закрыто", "закрыта"}:
        await call.answer("Обращение уже завершено.", show_alert=True)
        return
    if code == "finish":
        await call.message.answer(f"Завершить обращение №{html.quote(fb_id)}? Оно перейдёт в завершённые.", reply_markup=inline([
            [("✅ Подтвердить завершение", f"fbst:{fb_id}:finish_yes")],
            [("⬅️ К обращению", f"fbview:{fb_id}:open:0")],
        ]))
        await call.answer()
        return
    if code == "finish_yes":
        await repo.set_feedback_status(fb_id, "завершена")
        await state.clear()
        await call.message.edit_text(f"✅ Обращение №{html.quote(fb_id)} завершено.", reply_markup=inline([
            [("✅ Завершённые обращения", "fbin:closed:0")], [("📥 Текущие обращения", "fbin:open:0")]]))
        await call.answer("Обращение завершено")
        return
    if code == "c":
        if call.message.chat.type != "private":
            await call.answer("Ответьте через личную копию обращения в боте.", show_alert=True)
            return
        await state.clear()
        await state.update_data(response_id=fb_id)
        await state.set_state(Response.text)
        await call.message.answer("Напишите публичный ответ для новостей ресторана. Не включайте личные данные автора обращения.", reply_markup=cancel_kb())
        await call.answer()
        return
    status = STATUSES.get(code)
    if status is None:
        await call.answer()
        return
    await repo.set_feedback_status(fb_id, status)
    old = call.message.html_text or ""
    new = re.sub(r"Статус: <b>.*?</b>", f"Статус: <b>{status}</b>", old)
    if new != old:
        await call.message.edit_text(new, reply_markup=status_kb(fb_id))
    await call.answer(f"Статус: {status}")


@router.message(Response.text, F.text)
async def response_text(message: Message, state: FSMContext, repo: Repository, employee: Employee):
    data = await state.get_data()
    row = await response_target(repo, employee, data.get("response_id"))
    if not row:
        await state.clear()
        return
    text = message.text.strip()
    if not 1 <= len(text) <= 3000:
        await message.answer("Ответ должен содержать от 1 до 3000 символов.")
        return
    await state.update_data(response=text)
    await state.set_state(Response.confirm)
    await message.answer(f"Будет опубликовано в новостях ресторана {html.quote(row.get('ресторан', ''))}:\n\n{html.quote(text)}",
                         reply_markup=inline([[("Опубликовать ответ", "fbr:publish")], [("Отмена", "fbr:cancel")]]))


@router.callback_query(Response.confirm, F.data == "fbr:cancel")
async def response_cancel(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("Ответ не опубликован.")
    await call.answer()


@router.callback_query(Response.confirm, F.data == "fbr:publish")
async def response_publish(call: CallbackQuery, state: FSMContext, repo: Repository, employee: Employee):
    from app.models import NewsPost
    data = await state.get_data()
    row = await response_target(repo, employee, data.get("response_id"))
    if not row or row.get("статус") in {"завершена", "завершено", "закрыто", "закрыта"}:
        await call.answer("Обращение недоступно или завершено.", show_alert=True)
        return
    restaurant = await repo.get_restaurant(row.get("ресторан_id", ""))
    if not restaurant:
        await call.answer("Ресторан обращения не найден.", show_alert=True)
        return
    title = f"Ответ на обращение №{row['id']} — Голос команды"
    existing = next((p for p in await repo.list_news() if p.title == title and p.restaurant_id == restaurant.id), None)
    if existing is None:
        await repo.add_news(NewsPost("", "", employee.id, employee.full_name, title, data["response"],
                                    restaurant.concept_id, restaurant_id=restaurant.id))
    else:
        await call.answer("Ответ уже опубликован. Изменить его можно в разделе Новости.", show_alert=True)
        await state.clear()
        return
    await repo.set_feedback_status(row["id"], "в работе")
    await state.clear()
    await call.message.edit_text("Ответ опубликован в новостях ресторана. Статус: в работе. Завершите обращение, когда вопрос решён.", reply_markup=inline([
        [("✅ Завершить обращение", f"fbst:{row['id']}:finish")],
        [("📥 Текущие обращения", "fbin:open:0")]]))
    await call.answer()
