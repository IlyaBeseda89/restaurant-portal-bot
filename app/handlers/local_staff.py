"""Ограниченное управление сотрудниками своего ресторана."""
from aiogram import F, Router, html
from aiogram.filters import Filter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from app.groups import group_of, MANAGEMENT
from app.handlers.common import Registered
from app.keyboards import BTN_ADMIN, inline, cancel_kb, main_menu
from app.roles import Role
from app.cli import invite_link


def allowed(employee):
    return employee.role is Role.DIRECTOR or (
        employee.role is Role.EMPLOYEE and group_of(employee) == MANAGEMENT
    )


class LocalAccess(Filter):
    async def __call__(self, event, employee=None):
        return employee is not None and allowed(employee)


router = Router(name="local_staff")
router.message.filter(Registered(), LocalAccess())
router.callback_query.filter(Registered(), LocalAccess())


class AddLocal(StatesGroup):
    name = State()


async def restaurant(repo, employee):
    item = await repo.get_restaurant(employee.restaurant_id)
    return item if item and item.active and item.id != "office" else None


@router.message(F.text == BTN_ADMIN)
async def menu(message, state: FSMContext):
    await state.clear()
    await message.answer("⚙️ Админка своего ресторана", reply_markup=inline([
        [("➕ Добавить сотрудника", "ls:add")],
        [("🔒 Отключить сотрудника", "ls:list")],
    ]))


@router.callback_query(F.data == "ls:add")
async def add(call, state: FSMContext, repo, employee):
    if not await restaurant(repo, employee):
        await call.answer("Рабочий ресторан не назначен.", show_alert=True)
        return
    await state.set_state(AddLocal.name)
    await call.message.answer("Введите фамилию, имя и отчество нового сотрудника.", reply_markup=cancel_kb())
    await call.answer()


@router.message(AddLocal.name, F.text)
async def save(message, state: FSMContext, repo, employee, bot, is_newbie):
    location = await restaurant(repo, employee)
    name = " ".join(message.text.split())
    if not location or not 2 <= len(name.split()) or len(name) > 120:
        await message.answer("Проверьте ФИО и назначение ресторана.")
        return
    new = await repo.add_employee(name, location.id, "", Role.EMPLOYEE, "сотрудники")
    await state.clear()
    link = invite_link((await bot.me()).username, new.role, new.invite_code)
    await message.answer(f"Добавлен: {html.quote(name)}. Отправьте сотруднику ссылку:\n{link}", reply_markup=main_menu(employee, is_newbie))


@router.callback_query(F.data == "ls:list")
async def people(call, repo, employee):
    location = await restaurant(repo, employee)
    people = [e for e in await repo.list_employees() if location and e.restaurant_id == location.id
              and e.role is Role.EMPLOYEE and e.id != employee.id and e.active]
    await call.message.answer("Выберите сотрудника для отключения:" if people else "Нет сотрудников для отключения.",
                              reply_markup=inline([[(e.full_name, f"ls:ask:{e.id}")] for e in people]))
    await call.answer()


@router.callback_query(F.data.startswith("ls:ask:"))
@router.callback_query(F.data.startswith("ls:off:"))
async def disable(call, repo, employee):
    target = await repo.get_employee(call.data.rsplit(":", 1)[1])
    location = await restaurant(repo, employee)
    if not location or not target or target.id == employee.id or target.role is not Role.EMPLOYEE or target.restaurant_id != location.id:
        await call.answer("Сотрудник недоступен.", show_alert=True)
        return
    if call.data.startswith("ls:ask:"):
        await call.message.answer(f"Отключить доступ для {html.quote(target.full_name)}?", reply_markup=inline([
            [("Да, отключить", f"ls:off:{target.id}")], [("Назад", "ls:list")],
        ]))
    else:
        await repo.update_employee(target.id, активен="нет")
        repo.log(employee.id, "админка: отключён", target.id)
        await call.message.edit_text("Доступ сотрудника отключён. История обучения сохранена.")
    await call.answer()
