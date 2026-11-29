"""Кнопки бота. Главное меню собирается по роли сотрудника."""

from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from app.groups import can_request_training
from app.models import Employee
from app.roles import Section, can

# Тексты кнопок главного меню (ТЗ, раздел 3)
BTN_KNOWLEDGE = "📚 База знаний"
BTN_PRODUCTS = "🍽 Карточки продуктов"
BTN_TRAININGS = "🎓 Тренинги"
BTN_FEEDBACK = "💬 Голос команды"
BTN_HELP = "❓ Помощь и контакты"
BTN_START = "🌱 Мой старт"
BTN_NEWS = "📰 Новости"
BTN_THANKS = "🙏 Сказать спасибо"
BTN_REQUEST = "📋 Заявка на тренинг"
BTN_REQUESTS_INBOX = "🗂 Заявки"
BTN_SCHEDULE = "🗓 Расписание"
BTN_ADMIN = "⚙️ Админка"
BTN_STATS = "📊 Статистика"
BTN_CANCEL = "✖️ Отмена"
BTN_TESTING = "📝 Тестирование"

MENU_BUTTONS = {
    BTN_TESTING,
    BTN_THANKS,
    BTN_KNOWLEDGE, BTN_PRODUCTS, BTN_TRAININGS, BTN_FEEDBACK, BTN_HELP, BTN_START,
    BTN_REQUEST, BTN_REQUESTS_INBOX, BTN_SCHEDULE, BTN_ADMIN, BTN_STATS, BTN_NEWS,
}


def main_menu(employee: Employee, is_newbie: bool) -> ReplyKeyboardMarkup:
    role = employee.role
    rows: list[list[str]] = []
    if is_newbie or role.value == "hr":
        rows.append([BTN_START])
    rows.append([BTN_KNOWLEDGE, BTN_NEWS])
    rows.append([BTN_TRAININGS, BTN_FEEDBACK])
    rows.append([BTN_THANKS])

    extra: list[str] = []
    if can(role, Section.TESTING):
        extra.append(BTN_TESTING)
    if can_request_training(employee):
        extra.append(BTN_REQUEST)
    if can(role, Section.REQUESTS_PROCESS):
        extra.append(BTN_REQUESTS_INBOX)
    if can(role, Section.SCHEDULE_EDIT):
        extra.append(BTN_SCHEDULE)
    from app.groups import group_of, MANAGEMENT
    from app.roles import Role
    if can(role, Section.MANAGE_EMPLOYEES) or can(role, Section.MANAGE_CONTENT) or role is Role.DIRECTOR or (role is Role.EMPLOYEE and group_of(employee) == MANAGEMENT):
        extra.append(BTN_ADMIN)
    if can(role, Section.STATS):
        extra.append(BTN_STATS)
    for i in range(0, len(extra), 2):
        rows.append(extra[i:i + 2])

    rows.append([BTN_HELP])
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t) for t in row] for row in rows],
        resize_keyboard=True,
        is_persistent=True,
    )


def cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=BTN_CANCEL)]], resize_keyboard=True)


def share_phone_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📱 Отправить мой номер", request_contact=True)],
            [KeyboardButton(text=BTN_CANCEL)],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def inline(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    """inline([[('Текст', 'callback_data')], ...]). Если data начинается с http — это ссылка."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=text, url=data) if data.startswith(("http://", "https://"))
            else InlineKeyboardButton(text=text, callback_data=data)
            for text, data in row
        ]
        for row in rows
    ])
