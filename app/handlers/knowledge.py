"""📚 База знаний: категории → курсы → материалы (ТЗ, 3.1).

Материалы фильтруются по концепции сотрудника. Открытие материала
записывается в журнал: из него строится статистика «самые открываемые».
"""

from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path

from aiogram import F, Router, html
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    FSInputFile,
    InputMediaPhoto,
    Message,
)

from app.drive import direct_download_url, download_drive_file
from app.groups import allows, group_of
from app.handlers.common import Registered
from app.keyboards import BTN_KNOWLEDGE, inline
from app.models import Employee
from app.scope import choose, effective_concept, label, picker
from app.slides import render_pdf_async
from app.storage.repository import Repository

log = logging.getLogger(__name__)

# id материала → file_id в Telegram: повторная отправка мгновенная, без скачивания
_sent_files: dict[str, str] = {}  # исходный файл-документ
_sent_slides: dict[str, list[str]] = {}  # слайды-картинки презентации
_sent_videos: dict[str, str] = {}  # видео материалов
VIDEO_DIR = Path(os.getenv("VIDEO_DIR", "data/videos"))  # сюда кладут ролики для «local:имя.mp4»
LOCAL_PREFIX = "local:"
ALBUM_SIZE = 10  # больше 10 фото в одном альбоме Telegram не принимает

router = Router(name="knowledge")
router.message.filter(Registered())
router.callback_query.filter(Registered())

KIND_ICON = {"ссылка": "🔗", "файл": "📎", "статья": "📄", "видео": "🎬"}


async def _categories_view(repo: Repository, employee: Employee) -> tuple[str, object]:
    concept = await effective_concept(repo, employee)
    materials = await repo.list_materials(concept, group=group_of(employee))
    used = {m.category_id for m in materials}
    cats = [c for c in await repo.list_categories() if c.id in used]
    head = html.quote(await label(repo, employee))
    rows = [[(c.name, f"kb:cat:{c.id}")] for c in cats]
    # Карточки продуктов живут внутри базы знаний
    if await repo.list_product_categories(concept):
        rows.append([("🍽 Карточки продуктов", "pr:cats")])
    if not rows:
        return f"📚 {head}В базе знаний пока нет материалов.", None
    if await picker(repo, employee, "kb"):
        rows.append([("🔀 Другая концепция", "kb:pick")])
    return f"📚 <b>База знаний</b>\n{head}Выберите раздел:", inline(rows)


@router.message(F.text == BTN_KNOWLEDGE)
async def knowledge(message: Message, repo: Repository, employee: Employee) -> None:
    pick = await picker(repo, employee, "kb")
    if pick:  # ТУ, менеджер по обучению и HR сначала выбирают концепцию
        await message.answer("📚 <b>База знаний</b>\n" + pick[0], reply_markup=pick[1])
        return
    text, markup = await _categories_view(repo, employee)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "kb:pick")
async def pick_again(call: CallbackQuery, repo: Repository, employee: Employee) -> None:
    pick = await picker(repo, employee, "kb")
    if pick:
        await call.message.edit_text("📚 <b>База знаний</b>\n" + pick[0], reply_markup=pick[1])
    await call.answer()


@router.callback_query(F.data.startswith("sc:kb:"))
async def concept_chosen(call: CallbackQuery, repo: Repository, employee: Employee) -> None:
    if await choose(repo, employee, call.data.removeprefix("sc:kb:")) is None:
        await call.answer("Список концепций изменился. Откройте раздел заново.", show_alert=True)
        return
    text, markup = await _categories_view(repo, employee)
    await call.message.edit_text(text, reply_markup=markup)
    await call.answer()


@router.callback_query(F.data == "kb:cats")
async def back_to_categories(call: CallbackQuery, repo: Repository, employee: Employee) -> None:
    text, markup = await _categories_view(repo, employee)
    await call.message.edit_text(text, reply_markup=markup)
    await call.answer()


def subtopic_key(category_id: str, title: str) -> str:
    # Категория входит в ключ: одинаковые курсы разных разделов не смешиваются.
    return hashlib.sha256(f"{category_id}\0{title}".encode()).hexdigest()[:20]


def material_rows(materials):
    return [
        [(f"{KIND_ICON.get(m.kind.lower(), '🔗')} {m.title}{' 🌱' if m.for_newbies else ''}", f"kb:mat:{m.id}")]
        for m in materials
    ]


@router.callback_query(F.data.startswith("kb:topic:"))
async def subtopic(call: CallbackQuery, repo: Repository, employee: Employee) -> None:
    key = call.data.removeprefix("kb:topic:")
    concept = await effective_concept(repo, employee)
    visible = await repo.list_materials(concept, group=group_of(employee))
    materials = [m for m in visible if m.subtopic and subtopic_key(m.category_id, m.subtopic) == key]
    if not materials:
        await call.answer("Курс недоступен или изменился. Откройте раздел заново.", show_alert=True)
        return
    first = materials[0]
    cat = next((c for c in await repo.list_categories() if c.id == first.category_id), None)
    if cat is None:
        await call.answer("Раздел недоступен.", show_alert=True)
        return
    await _send_course(call, repo, employee, materials, cat.name)
    await call.answer()


@router.callback_query(F.data.startswith("kb:cat:"))
async def category(call: CallbackQuery, repo: Repository, employee: Employee) -> None:
    category_id = call.data.removeprefix("kb:cat:")
    concept = await effective_concept(repo, employee)
    materials = await repo.list_materials(concept, category_id, group=group_of(employee))
    cat = next((c for c in await repo.list_categories() if c.id == category_id), None)
    title = html.quote(cat.name) if cat else "Раздел"
    rows = []
    seen = set()
    # list_materials уже отсортирован по «порядок»: курс занимает место первого материала.
    for m in materials:
        if m.subtopic:
            if m.subtopic in seen:
                continue
            seen.add(m.subtopic)
            rows.append([(f"📁 {m.subtopic}", f"kb:topic:{subtopic_key(category_id, m.subtopic)}")])
        else:
            rows.extend(material_rows([m]))
    rows.append([("⬅️ Ко всем разделам", "kb:cats")])
    note = "\n🌱 — особенно полезно новичкам" if any(m.for_newbies for m in materials) else ""
    if seen:
        note = "\nВыберите курс:"
    text = f"📚 <b>{title}</b>{note}" if materials else f"📚 <b>{title}</b>\nЗдесь пока пусто."
    await call.message.edit_text(text, reply_markup=inline(rows))
    await call.answer()


@router.callback_query(F.data.startswith("kb:mat:"))
async def material(call: CallbackQuery, repo: Repository, employee: Employee) -> None:
    material_id = call.data.removeprefix("kb:mat:")
    m = await repo.get_material(material_id)
    concept = await effective_concept(repo, employee)
    if m is None or not m.visible_for_concept(concept) or not allows(m.group, group_of(employee)):
        await call.answer("Материал недоступен или скрыт.", show_alert=True)
        return
    repo.log(employee.id, "просмотр материала", m.id)
    icon = KIND_ICON.get(m.kind.lower(), "🔗")
    if m.kind.lower() == "видео" and (m.url.startswith(LOCAL_PREFIX) or direct_download_url(m.url)):
        try:
            await _send_video(call, m, icon)
            await call.answer()
            return
        except Exception:
            log.warning("Не удалось отправить видео материала %s", m.id, exc_info=True)
            if not m.url.startswith(("http://", "https://")):
                await call.message.answer("Не получилось отправить видео. Попробуйте позже.")
                await call.answer()
                return
    if m.kind.lower() == "файл" and direct_download_url(m.url):
        # Файл с Google Диска показываем прямо в чате: сотруднику не нужен вход в Google
        try:
            await _send_drive_material(call, m, icon)
            await call.answer()
            return
        except Exception:
            log.warning("Не удалось отправить файл материала %s, даю ссылку", m.id, exc_info=True)
    if m.url.startswith(("http://", "https://")):
        await call.message.answer(
            f"{icon} <b>{html.quote(m.title)}</b>",
            reply_markup=inline([[("Открыть", m.url)]]),
        )
    else:
        await call.message.answer(f"{icon} <b>{html.quote(m.title)}</b>\n\nСсылка пока не указана.")
    await call.answer()


PDF_BUTTON = "📄 Скачать PDF"


def mp4_size(path: Path) -> tuple[int, int] | None:
    """Ширина и высота видео из заголовка mp4 (moov/trak/tkhd). None, если прочитать не вышло."""
    import struct

    def boxes(f, start: int, end: int):
        pos = start
        while pos + 8 <= end:
            f.seek(pos)
            head = f.read(8)
            if len(head) < 8:
                return
            size, kind = struct.unpack(">I4s", head)
            header = 8
            if size == 1:
                size = struct.unpack(">Q", f.read(8))[0]
                header = 16
            elif size == 0:
                size = end - pos
            if size < header:
                return
            yield kind, pos + header, pos + size
            pos += size

    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            total = f.tell()
            for kind, a, b in boxes(f, 0, total):
                if kind != b"moov":
                    continue
                for k2, a2, b2 in boxes(f, a, b):
                    if k2 != b"trak":
                        continue
                    for k3, a3, b3 in boxes(f, a2, b2):
                        if k3 != b"tkhd":
                            continue
                        f.seek(a3)
                        version = f.read(1)[0]
                        f.seek(a3 + (88 if version == 1 else 76))
                        w, h = struct.unpack(">II", f.read(8))
                        w, h = w >> 16, h >> 16
                        if w and h:
                            return w, h
    except Exception:
        log.debug("Не удалось прочитать размеры видео %s", path, exc_info=True)
    return None


def _local_video(url: str) -> Path | None:
    """«local:имя.mp4» → файл в папке видео; выход за пределы папки запрещён."""
    name = url.removeprefix(LOCAL_PREFIX).strip()
    path = (VIDEO_DIR / name).resolve()
    if not name or VIDEO_DIR.resolve() not in path.parents or not path.is_file():
        return None
    return path


async def _send_video(call: CallbackQuery, m, icon: str) -> None:
    """Видео играет прямо в чате. После первой отправки Telegram помнит файл, повторно он не грузится."""
    caption = f"{icon} <b>{html.quote(m.title)}</b>"
    cached = _sent_videos.get(m.id)
    if cached:
        await call.message.answer_video(cached, caption=caption, supports_streaming=True)
        return
    extra: dict[str, int] = {}
    if m.url.startswith(LOCAL_PREFIX):
        path = _local_video(m.url)
        if path is None:
            raise FileNotFoundError(m.url)
        source = FSInputFile(path)
        size = mp4_size(path)
        if size:
            extra = {"width": size[0], "height": size[1]}
    else:
        status = await call.message.answer("⏳ Готовлю видео…")
        try:
            data, name = await download_drive_file(m.url)
        finally:
            try:
                await status.delete()
            except Exception:
                log.debug("Не удалось удалить служебное сообщение", exc_info=True)
        source = BufferedInputFile(data, filename=name or f"{m.title}.mp4")
    sent = await call.message.answer_video(source, caption=caption, supports_streaming=True, **extra)
    if sent.video:
        _sent_videos[m.id] = sent.video.file_id


async def _send_slides(message: Message, caption: str, photos: list) -> list[str]:
    """Шлёт слайды альбомами по 10. photos: file_id или BufferedInputFile. Возвращает file_id отправленных."""
    total = len(photos)
    file_ids: list[str] = []
    for start in range(0, total, ALBUM_SIZE):
        chunk = photos[start:start + ALBUM_SIZE]
        cap = caption if total <= ALBUM_SIZE else f"{caption}\nСлайды {start + 1}–{start + len(chunk)} из {total}"
        if len(chunk) == 1:
            sent = [await message.answer_photo(chunk[0], caption=cap)]
        else:
            media = [InputMediaPhoto(media=p, caption=cap if i == 0 else None) for i, p in enumerate(chunk)]
            sent = await message.answer_media_group(media)
        file_ids += [msg.photo[-1].file_id for msg in sent if msg.photo]
    return file_ids


async def _send_drive_material(call: CallbackQuery, m, icon: str, final_markup=None) -> None:
    caption = f"{icon} <b>{html.quote(m.title)}</b>"
    pdf_markup = inline([[(PDF_BUTTON, f"kb:pdf:{m.id}")]])
    cached = _sent_slides.get(m.id)
    if cached:
        await _send_slides(call.message, caption, cached)
        await call.message.answer("Это вся презентация.", reply_markup=final_markup or pdf_markup)
        return
    status = await call.message.answer("⏳ Готовлю слайды, это займёт несколько секунд…")
    try:
        data, name = await download_drive_file(m.url)
        if not data.startswith(b"%PDF"):
            filename = name or m.title
            await call.message.answer_document(BufferedInputFile(data, filename=filename), caption=caption)
            return
        try:
            pages = await render_pdf_async(data)
        except Exception:
            log.warning("Не удалось разбить PDF материала %s на слайды, шлю файлом", m.id, exc_info=True)
            await call.message.answer_document(BufferedInputFile(data, filename=name or f"{m.title}.pdf"), caption=caption)
            return
        photos = [BufferedInputFile(jpg, filename=f"slide-{i}.jpg") for i, jpg in enumerate(pages, 1)]
        ids = await _send_slides(call.message, caption, photos)
        if len(ids) == len(pages):
            _sent_slides[m.id] = ids
        await call.message.answer("Это вся презентация.", reply_markup=final_markup or pdf_markup)
    finally:
        try:
            await status.delete()
        except Exception:
            log.debug("Не удалось удалить служебное сообщение", exc_info=True)


async def _send_course(call: CallbackQuery, repo: Repository, employee: Employee, materials, category_name: str) -> None:
    """Показывает курс: слайды презентации и единое управление курсом."""
    course_name = materials[0].subtopic or materials[0].title
    presentation = next((m for m in materials if m.kind.lower() == "файл"), None)
    video = next((m for m in materials if m.kind.lower() == "видео"), None)
    rows = []
    if presentation:
        rows.append([(PDF_BUTTON, f"kb:pdf:{presentation.id}")])
    if video:
        rows.append([("▶️ Смотреть видео", f"kb:mat:{video.id}")])
    rows.append([("⬅️ К курсам", f"kb:cat:{materials[0].category_id}")])
    rows.append([("✅ Отметить курс как изученный", f"kb:course_done:{subtopic_key(materials[0].category_id, course_name)}")])
    markup = inline(rows)
    if presentation and direct_download_url(presentation.url):
        try:
            await _send_drive_material(call, presentation, "📎", final_markup=markup)
            return
        except Exception:
            log.warning("Не удалось отправить курс %s", course_name, exc_info=True)
    await call.message.answer(
        f"📚 <b>{html.quote(course_name)}</b>\nПрезентация пока недоступна для просмотра слайдами.",
        reply_markup=markup,
    )


@router.callback_query(F.data.startswith("kb:course_done:"))
async def course_done(call: CallbackQuery, repo: Repository, employee: Employee) -> None:
    key = call.data.removeprefix("kb:course_done:")
    concept = await effective_concept(repo, employee)
    materials = [m for m in await repo.list_materials(concept, group=group_of(employee))
                 if m.subtopic and subtopic_key(m.category_id, m.subtopic) == key]
    if not materials:
        await call.answer("Курс недоступен или изменился.", show_alert=True)
        return
    for m in materials:
        await repo.mark_done(employee.id, "материал", m.id)
    await call.answer("Курс отмечен как изученный ✅", show_alert=True)
    await call.message.answer(f"✅ Курс «{html.quote(materials[0].subtopic)}» отмечен как изученный.")


@router.callback_query(F.data.startswith("kb:pdf:"))
async def material_pdf(call: CallbackQuery, repo: Repository, employee: Employee) -> None:
    m = await repo.get_material(call.data.removeprefix("kb:pdf:"))
    concept = await effective_concept(repo, employee)
    if m is None or not m.visible_for_concept(concept) or not allows(m.group, group_of(employee)) \
            or not direct_download_url(m.url):
        await call.answer("Материал недоступен или скрыт.", show_alert=True)
        return
    caption = f"📎 <b>{html.quote(m.title)}</b>"
    cached = _sent_files.get(m.id)
    try:
        if cached:
            await call.message.answer_document(cached, caption=caption)
        else:
            data, name = await download_drive_file(m.url)
            sent = await call.message.answer_document(
                BufferedInputFile(data, filename=name or f"{m.title}.pdf"), caption=caption,
            )
            if sent.document:
                _sent_files[m.id] = sent.document.file_id
    except Exception:
        log.warning("Не удалось отправить PDF материала %s", m.id, exc_info=True)
        await call.message.answer("Не получилось отправить файл. Попробуйте позже.")
    await call.answer()
