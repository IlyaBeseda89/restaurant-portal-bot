"""Главное меню: помощь, ответ на непонятные сообщения и незарегистрированным."""

from __future__ import annotations

from pathlib import Path

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, FSInputFile

from app import keyboards as kb
from app.groups import MANAGEMENT, group_of, level
from app.handlers.common import Registered
from app.models import Employee
from app.storage.repository import Repository
from app.texts import DEFAULTS

router = Router(name="menu")
VIDEO_DIR = Path(__file__).resolve().parent.parent / "assets" / "guide"
_videos: dict[str, str] = {}


def _guide_rows(employee: Employee):
    rows = [[("▶️ Инструкция для сотрудников", "help:video:staff")]]
    if level(group_of(employee)) >= level(MANAGEMENT):
        rows.append([("▶️ Инструкция для руководителей", "help:video:leaders")])
    return rows


@router.message(Registered(), F.text == kb.BTN_HELP)
@router.message(Registered(), Command("help"))
async def help_(message: Message, repo: Repository, employee: Employee) -> None:
    await message.answer(await repo.get_text("помощь", DEFAULTS["помощь"]),
                         reply_markup=kb.inline(_guide_rows(employee)))


@router.callback_query(Registered(), F.data == "st:guide")
async def guide(call: CallbackQuery, employee: Employee) -> None:
    await call.answer()
    await call.message.answer("🎬 <b>Как пользоваться ботом</b>\nВыберите видеоинструкцию:",
                              reply_markup=kb.inline(_guide_rows(employee)))


@router.callback_query(Registered(), F.data.in_({"help:video:staff", "help:video:leaders"}))
async def guide_video(call: CallbackQuery, employee: Employee, repo: Repository) -> None:
    kind = call.data.rsplit(":", 1)[-1]
    if kind == "leaders" and level(group_of(employee)) < level(MANAGEMENT):
        await call.answer("Видео доступно руководителям и менеджменту.", show_alert=True)
        return
    path = VIDEO_DIR / f"{kind}.mp4"
    if not path.is_file():
        await call.answer("Видео пока недоступно.", show_alert=True)
        return
    await call.answer("Открываю видео…")
    title = "Инструкция для сотрудников" if kind == "staff" else "Инструкция для руководителей"
    sent = await call.message.answer_video(
        _videos.get(kind) or FSInputFile(path), caption=f"🎬 <b>{title}</b>",
        supports_streaming=True, width=1280, height=720,
        reply_markup=kb.inline([[("📖 Видеоинструкции", "st:guide")]]),
    )
    if sent.video:
        _videos[kind] = sent.video.file_id
    repo.log(employee.id, f"инструкция: видео {kind}")


@router.message(Registered(), Command("menu"))
async def menu(message: Message, state: FSMContext, employee: Employee, is_newbie: bool) -> None:
    await state.clear()
    await message.answer("Главное меню", reply_markup=kb.main_menu(employee, is_newbie))


@router.message(Command("id"))
async def chat_id(message: Message) -> None:
    """Подсказка при настройке: узнать id чата для FEEDBACK_CHAT_ID / HR_CHAT_ID."""
    await message.answer(f"id этого чата: <code>{message.chat.id}</code>")


@router.message(Registered())
async def unknown(message: Message, employee: Employee, is_newbie: bool) -> None:
    await message.answer(
        "Не понял команду. Пользуйтесь кнопками меню.",
        reply_markup=kb.main_menu(employee, is_newbie),
    )


@router.message(F.chat.type == "private")
async def not_registered(message: Message, repo: Repository) -> None:
    await message.answer(await repo.get_text("нет_доступа", DEFAULTS["нет_доступа"]))


@router.callback_query()
async def stale_callback(call: CallbackQuery) -> None:
    await call.answer("Кнопка устарела. Откройте раздел из меню заново.", show_alert=False)
