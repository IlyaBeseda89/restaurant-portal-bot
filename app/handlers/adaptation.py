"""Тестовый просмотр адаптации официанта Сыроварни."""
import json
from pathlib import Path

from aiogram import F, Router, html
from aiogram.types import CallbackQuery

from app import rich_cards
from app.handlers.common import Registered
from app.models import Employee
from app.roles import Role
from app.storage.repository import Repository

router = Router(name="adaptation")
router.callback_query.filter(Registered())
PLAN = json.loads((Path(__file__).resolve().parent.parent / "assets" / "adaptation" /
                   "waiter_syrovarnya.json").read_text())
TITLES = ["Знакомство с рестораном", "Подготовка зала", "Шаги сервиса",
          "Приём заказа", "Презентация блюд и работа с заказом",
          "Отработка обслуживания", "Промежуточная аттестация", "Итоговая проверка"]
INTROS = [
    "Сегодня твой первый день! Ты познакомишься с историей компании, концепцией ресторана и командой. Тебе проведут экскурсию и помогут освоиться на новом месте.",
    "Сегодня ты узнаешь, как ресторан готовится к встрече гостей, и начнёшь помогать наставнику в зале.",
    "Сегодня ты разберёшь шаги сервиса и узнаешь, как поддерживать рабочие станции в течение смены.",
    "Сегодня ты потренируешься встречать гостей и принимать заказ, а затем узнаешь, как закрывать ресторан.",
    "Сегодня ты научишься представлять блюда и напитки гостям и познакомишься с работой в r_keeper.",
    "Сегодня ты закрепишь шаги обслуживания и уделишь больше внимания тому, что пока вызывает вопросы.",
    "Сегодня ты узнаешь о дополнительных сервисах ресторана и пройдёшь промежуточную аттестацию.",
    "Сегодня ты покажешь, чему научился: пройдёшь проверку сервиса и меню и обсудишь с руководителем дальнейшие шаги.",
]


HOSTESS_PLAN = json.loads((Path(__file__).resolve().parent.parent / "assets" / "adaptation" /
                          "hostess_syrovarnya.json").read_text())
HOSTESS_TITLES = ["Знакомство с рестораном", "Рассадка и бронирование",
                  "Лавка и продукты ресторана", "Телефонный этикет и очередь",
                  "Лояльность и сервис", "Промежуточная оценка", "Итоговая аттестация"]
HOSTESS_INTROS = [
    "Сегодня твой первый день! Ты познакомишься с историей компании, рестораном и командой, узнаешь о задачах хостес и попробуешь встречать гостей вместе с наставником.",
    "Сегодня ты узнаешь, как бронировать столы, встречать гостей, провожать их в зал и предлагать меню.",
    "Сегодня ты познакомишься с лавкой, доставкой и собственным производством сыров и десертов. Продолжишь помогать наставнику с рассадкой и бронированием.",
    "Сегодня ты узнаешь, как общаться с гостями по телефону и организовывать очередь в часы высокой загрузки.",
    "Сегодня ты разберёшь программы лояльности и продолжишь отрабатывать встречу и сопровождение гостей.",
    "Сегодня ты закрепишь навыки в работе с гостями и получишь промежуточную оценку наставника перед аттестацией.",
    "Сегодня ты покажешь, чему научился: пройдёшь проверку знаний и практики в спокойные часы и в часы высокой загрузки.",
]
PLANS = {"waiter": ("Официант", PLAN, TITLES, INTROS),
         "hostess": ("Хостес", HOSTESS_PLAN, HOSTESS_TITLES, HOSTESS_INTROS)}


def position_key(employee: Employee) -> str | None:
    position = employee.position.casefold()
    if "хостес" in position or "hostess" in position:
        return "hostess"
    if "официант" in position:
        return "waiter"
    return None


def day_body(day: int, plan=None) -> str:
    """Группирует исходные задания в разделы одной Rich Message карточки."""
    sections = []
    heading = "🤝 Знакомство и организация"
    items = []

    def flush():
        if items:
            sections.append(f"<h3>{heading}</h3><ul>" + "".join(
                "<li>" + html.quote(item).replace("\n", "<br>") + "</li>"
                for item in items) + "</ul>")

    for item in (PLAN if plan is None else plan)[day-1]:
        if item.startswith("Доступы и вводный инструктаж\n"):
            flush()
            items = []
            sections.append("<h3>🔑 Доступы и вводный инструктаж</h3><p>" +
                            html.quote(item.split("\n", 1)[1]) + "</p>")
            continue
        if item == "Добавить сотрудника в систему мобильного обучения LMS Ispring":
            continue  # Входит в блок доступов первого дня.
        name = item.strip().casefold()
        headings = {"теоретическая часть": "📖 Теория",
                    "практическая часть": "🍽 Практика",
                    "домашнее задание": "📚 Самостоятельное изучение"}
        if name in headings:
            flush()
            items = []
            heading = headings[name]
        elif item.startswith("Обратная связь стажеру"):
            flush()
            items = []
            sections.append("<h3>💬 Обратная связь</h3><p>В конце дня наставник поделится обратной связью. Расскажи, что у тебя получилось, что было сложно и какая помощь тебе нужна.</p>")
        else:
            items.append(item)
    flush()
    return "".join(sections)


async def eligible(repo: Repository, employee: Employee) -> bool:
    if employee.role is Role.HR:
        return True  # Временный просмотр шаблона без записи личного прогресса.
    if position_key(employee) is None:
        return False
    restaurant = await repo.get_restaurant(employee.restaurant_id)
    if not restaurant or not restaurant.active:
        return False
    return any(c.id == restaurant.concept_id and c.active and
               "сыроварня" in c.name.casefold() for c in await repo.list_concepts())


@router.callback_query(F.data.startswith("adapt:"))
async def show(call: CallbackQuery, employee: Employee, repo: Repository) -> None:
    if not await eligible(repo, employee):
        await call.answer("Для вашей должности и концепции план ещё не добавлен.", show_alert=True)
        return
    parts = call.data.split(":")
    preview = employee.role is Role.HR
    if preview and parts == ["adapt", "home"]:
        await call.answer()
        await rich_cards.show_training(call.message, rich_cards.screen(
            "Моя адаптация", "<p>Просмотр тестовых планов · Сыроварня</p><p>Выбери должность:</p>",
            [[(name, f"adapt:{key}:home")] for key, (name, _, _, _) in PLANS.items()] +
            [[("⬅️ Мой старт", "st:back")]]), None, edit=True)
        return
    key = parts[1] if len(parts) == 3 else ("waiter" if preview else position_key(employee))
    target = parts[-1]
    if key not in PLANS or (not preview and key != position_key(employee)):
        await call.answer("Этот план тебе недоступен.", show_alert=True)
        return
    name, plan, titles, intros = PLANS[key]
    if target != "home" and (not target.isdigit() or not 1 <= int(target) <= len(plan)):
        await call.answer("Откройте план заново.")
        return
    await call.answer()
    body = f"<p><b>{name} · Сыроварня</b><br>Программа стажировки · {len(plan)} дней</p>"
    if employee.role is Role.HR:
        body += "<p>Просмотр тестового шаблона для HR</p>"
    else:
        body += f"<p>{html.quote(employee.full_name)}</p>"
    body += "<p>🧪 Тестовый просмотр · без записи выполнения и оценок</p><hr>"
    if target == "home":
        title = "Моя адаптация"
        body += "<h3>Твой путь адаптации</h3><p>Здесь твоя программа стажировки: от знакомства с рестораном до итоговой проверки. Ты будешь изучать материалы, пробовать новое на практике и получать помощь наставника.</p><p>Выбери день, чтобы узнать, что тебя ждёт:</p>"
        rows = [[(f"День {i} · {title}", f"adapt:{key}:{i}")] for i, title in enumerate(titles, 1)]
    else:
        day = int(target)
        title = f"День {day} · {titles[day-1]}"
        body += f"<p><b>День {day} из {len(plan)}</b> · {'●' * day}{'○' * (len(plan)-day)}</p>"
        body += f"<p>{html.quote(intros[day-1])}</p>"
        body += day_body(day, plan)
        rows = []
        navigation = []
        if day > 1:
            navigation.append(("⬅️ Предыдущий день", f"adapt:{key}:{day-1}"))
        if day < len(plan):
            navigation.append(("Следующий день ➡️", f"adapt:{key}:{day+1}"))
        rows.append(navigation)
        rows.append([("⬅️ Весь план", f"adapt:{key}:home")])
    if preview:
        rows.append([("⬅️ Выбрать должность", "adapt:home")])
    rows.append([("⬅️ Мой старт", "st:back")])
    await rich_cards.show_training(call.message, rich_cards.screen(title, body, rows), None, edit=True)
