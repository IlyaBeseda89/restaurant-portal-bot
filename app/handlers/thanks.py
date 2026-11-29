"""Благодарности сотрудников в новостях своей концепции."""
import asyncio
from aiogram import F, Router, html
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from app.handlers.common import Registered
from app.keyboards import BTN_THANKS, inline, cancel_kb, main_menu
from app.models import NewsPost
from app.news_access import scope
from app.scope import concept_key

router = Router(name="thanks")
router.message.filter(Registered())
router.callback_query.filter(Registered())
_publish_lock = asyncio.Lock()


class Thanks(StatesGroup):
    concept = State()
    recipient = State()
    reason = State()
    photo = State()
    confirm = State()


async def concepts(repo, employee):
    own = await repo.get_restaurant(employee.restaurant_id)
    if own and own.id != "office" and own.concept_id:
        ids = {own.concept_id}
    else:
        ids, _ = await scope(repo, employee)
        if own and own.id == "office":
            ids = None
    return [c for c in await repo.list_concepts() if ids is None or c.id in ids]


async def ask_recipient(message, state):
    await state.set_state(Thanks.recipient)
    await message.answer("Кому говорим спасибо? Напишите ФИО и ресторан одним сообщением.", reply_markup=cancel_kb())


@router.message(F.text == BTN_THANKS)
async def start(message, state: FSMContext, repo, employee):
    await state.clear()
    available = await concepts(repo, employee)
    if not available:
        await message.answer("Не удалось определить вашу концепцию. Обратитесь к HR для уточнения профиля.")
        return
    if len(available) == 1:
        await state.update_data(concept_id=available[0].id)
        await ask_recipient(message, state)
    else:
        await state.set_state(Thanks.concept)
        await message.answer("В новостях какой концепции опубликовать благодарность?", reply_markup=inline([
            [(c.name, "th:c:" + concept_key(c.id))] for c in available]))


@router.callback_query(Thanks.concept, F.data.startswith("th:c:"))
async def choose(call, state: FSMContext, repo, employee):
    selected = next((c for c in await concepts(repo, employee) if concept_key(c.id) == call.data.removeprefix("th:c:")), None)
    if selected is None:
        await call.answer("Концепция недоступна.", show_alert=True)
        return
    await state.update_data(concept_id=selected.id)
    await call.answer()
    await ask_recipient(call.message, state)


@router.message(Thanks.recipient, F.text)
async def recipient(message, state: FSMContext):
    value = message.text.strip()
    if not 5 <= len(value) <= 250:
        await message.answer("Укажите ФИО и ресторан, до 250 символов.")
        return
    await state.update_data(recipient=value)
    await state.set_state(Thanks.reason)
    await message.answer("За что говорим спасибо? Напишите текст благодарности.")


@router.message(Thanks.reason, F.text)
async def reason(message, state: FSMContext):
    value = message.text.strip()
    if not 1 <= len(value) <= 2800:
        await message.answer("Текст благодарности должен содержать от 1 до 2800 символов.")
        return
    await state.update_data(reason=value)
    await state.set_state(Thanks.photo)
    await message.answer("Можно приложить одно фото или продолжить без него.", reply_markup=inline([[("Без фото", "th:skip")]]))


def post_from(data, employee):
    return NewsPost("", "", employee.id, employee.full_name, "🙏 Сказать спасибо",
                    f"Кому говорим спасибо: {data['recipient']}\n\nЗа что говорим спасибо:\n{data['reason']}",
                    data["concept_id"], photo=data.get("photo", ""))


async def preview(message, state, repo, employee):
    from app.handlers.news import send_post, concept_names
    data = await state.get_data()
    await state.set_state(Thanks.confirm)
    await send_post(message.bot, message.chat.id, post_from(data, employee), await concept_names(repo))
    await message.answer("Благодарность будет видна в новостях выбранной концепции вместе с вашим именем. Опубликовать?", reply_markup=inline([
        [("✅ Опубликовать", "th:publish")], [("✖️ Отменить", "th:cancel")]]))


@router.message(Thanks.photo, F.photo)
async def photo(message, state: FSMContext, repo, employee):
    await state.update_data(photo=message.photo[-1].file_id)
    await preview(message, state, repo, employee)


@router.callback_query(Thanks.photo, F.data == "th:skip")
async def skip(call, state: FSMContext, repo, employee):
    await call.answer()
    await state.update_data(photo="")
    await preview(call.message, state, repo, employee)


@router.callback_query(Thanks.confirm, F.data == "th:cancel")
async def cancel(call, state: FSMContext, employee, is_newbie):
    await state.clear()
    await call.message.edit_text("Благодарность не опубликована.")
    await call.message.answer("Главное меню", reply_markup=main_menu(employee, is_newbie))
    await call.answer()


@router.callback_query(Thanks.confirm, F.data == "th:publish")
async def publish(call, state: FSMContext, repo, employee, is_newbie):
    async with _publish_lock:
        data = await state.get_data()
        if not data.get("reason") or data.get("concept_id") not in {c.id for c in await concepts(repo, employee)}:
            await call.answer("Публикация недоступна или уже отправлена.", show_alert=True)
            return
        await repo.add_news(post_from(data, employee))
        await state.clear()
    await call.message.edit_text("✅ Благодарность опубликована в новостях вашей концепции.")
    await call.message.answer("Спасибо, что поддерживаете коллег!", reply_markup=main_menu(employee, is_newbie))
    await call.answer()
