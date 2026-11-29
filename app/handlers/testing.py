"""Очный устный опрос администратором и история по ресторанам."""
import asyncio
import json
import secrets
from collections import Counter

from aiogram import F, Router, html
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from app import rich_cards
from app.handlers.common import HasAccess, Registered
from app.keyboards import BTN_TESTING
from app.roles import Section
from app.testing import QUESTIONS, SCALE, result

router = Router(name="testing")
router.message.filter(Registered(), HasAccess(Section.TESTING))
router.callback_query.filter(Registered(), HasAccess(Section.TESTING))
_locks = {}
PAGE = 12


class Form(StatesGroup):
    choosing = State()
    department = State()
    questions = State()
    comment = State()
    decision = State()
    review = State()
    history = State()


def esc(value):
    return html.quote(str(value))


async def screen(event, title, body, rows):
    message = getattr(event, "message", event)
    await rich_cards.show_training(message, rich_cards.screen(title, body, rows), None,
                                   edit=hasattr(event, "message"))


def button(data, title, action):
    return (title, f"tx:{data['nonce']}:{action}")


def back_home():
    return [("⬅️ Тестирование", "tx:home")]


async def restaurants(repo, employee, history=False):
    concept = await repo.concept_of(employee)
    return [r for r in await repo.list_restaurants(active_only=not history)
            if r.id != "office" and r.name.casefold() != "офис" and
            (concept is None or r.concept_id == concept)]


async def home(event, state):
    await state.clear()
    await screen(event, "Тестирование", "<p>Очная проверка знаний сотрудников кухни по пищевой безопасности.</p>"
                 "<p>9 устных вопросов · 0–2 балла за каждый<br>Проходной порог 85% · минимум 16 из 18 баллов</p>"
                 "<p>В боте сохраняются оценки и заключение проверяющего. Устные ответы не записываются.</p>",
                 [[("▶️ Начать тестирование", "tx:new")],
                  [("🗂 История тестирований", "tx:history")],
                  [("📊 Статистика", "tx:stats")]])


@router.message(F.text == BTN_TESTING)
async def open_testing(message, state: FSMContext):
    await home(message, state)


async def choose_concept(call, state, repo, employee, history):
    locations = await restaurants(repo, employee, history)
    concepts = [c for c in await repo.list_concepts(active_only=not history)
                if any(r.concept_id == c.id for r in locations)]
    data = {"nonce": secrets.token_hex(8), "mode": "history" if history else "new",
            "concepts": [c.id for c in concepts], "scores": [None] * len(QUESTIONS)}
    await state.set_data(data)
    await state.set_state(Form.choosing)
    await screen(call, "История тестирований" if history else "Новое тестирование",
                 "<p>Выберите концепцию:</p>" if concepts else "<p>Нет доступных ресторанов.</p>",
                 [[button(data, c.name, f"c:{i}")] for i, c in enumerate(concepts)] + [back_home()])


async def pick_restaurant(call, state, repo, employee, data, concept):
    locations = [r for r in await restaurants(repo, employee, data['mode'] == 'history')
                 if r.concept_id == concept]
    await state.update_data(concept=concept, locations=[r.id for r in locations])
    await screen(call, "Выбор ресторана", "<p>Выберите ресторан:</p>",
                 [[button(data, r.name, f"r:{i}")] for i, r in enumerate(locations)] + [back_home()])


async def people(call, state, repo, data, page=0):
    employees = sorted([e for e in await repo.list_employees()
                        if e.active and e.restaurant_id == data['restaurant']], key=lambda e:e.full_name)
    await state.update_data(people=[e.id for e in employees])
    rows = [[button(data, e.full_name, f"e:{i}")]
            for i, e in enumerate(employees) if page*PAGE <= i < (page+1)*PAGE]
    nav = []
    if page:
        nav.append(button(data, "⬅️ Назад", f"p:{page-1}"))
    if (page+1)*PAGE < len(employees):
        nav.append(button(data, "Далее ➡️", f"p:{page+1}"))
    if nav: rows.append(nav)
    await screen(call, "Кого тестируем", "<p>Выберите сотрудника:</p>" if employees else
                 "<p>В ресторане нет активных сотрудников. Сначала добавьте сотрудника в портал.</p>",
                 rows + [back_home()])


async def question(event, state, data, index):
    await state.set_state(Form.questions)
    await state.update_data(index=index)
    title, text = QUESTIONS[index]
    current = data['scores'][index]
    body = (f"<p>{esc(data['employee_name'])}<br>{esc(data['restaurant_name'])} · {esc(data['department'])}</p>"
            f"<p>Вопрос {index+1} из 9</p><h3>{esc(title)}</h3><p>{esc(text)}</p>"
            f"<p>{esc(SCALE)}</p>")
    rows = [[button(data, f"{'✅ ' if current == score else ''}{score} " + {0:'баллов',1:'балл',2:'балла'}[score],
                    f"score:{index}:{score}") for score in (0,1,2)]]
    nav = []
    if index: nav.append(button(data, "⬅️ Предыдущий вопрос", f"q:{index-1}"))
    if index < 8 and data['scores'][index] is not None:
        nav.append(button(data, "Следующий вопрос ➡️", f"q:{index+1}"))
    if nav: rows.append(nav)
    if all(s is not None for s in data['scores']):
        rows.append([button(data, "К результату", "finish")])
    await screen(event, "Опросный лист кухни", body, rows + [back_home()])


def summary(data):
    total, percent, passed = result(data['scores'])
    weak = ', '.join(str(i+1) for i,s in enumerate(data['scores']) if s < 2) or 'нет'
    return (f"<p><b>{esc(data['employee_name'])}</b><br>{esc(data['restaurant_name'])}<br>"
            f"{esc(data['department'])}</p><p><b>{total} из 18 · {percent}%</b><br>"
            f"Порог 85% {'достигнут' if passed else 'не достигнут'}</p>"
            f"<p>Темы для повторения: {weak}</p>")


async def ask_comment(event, state, data):
    result(data['scores'])
    await state.set_state(Form.comment)
    await screen(event, "Результат опроса", summary(data) +
                 "<p>Отправьте одним сообщением комментарий: зоны роста, что повторить, заключение, "
                 "действия, ответственный и срок повторной проверки при необходимости. До 1500 символов.</p>",
                 [[button(data, "Без комментария", "skip")],
                  [button(data, "✏️ Изменить оценки", "q:0")],
                  [button(data, "📊 Статистика ресторана", "stats")], back_home()])


async def decision(event, state, data):
    await state.set_state(Form.decision)
    await screen(event, "Заключение проверяющего", summary(data) +
                 f"<p>Комментарий: {esc(data.get('comment') or 'не указан')}</p>"
                 "<p>Выберите решение. При расхождении с проходным порогом укажите причину в комментарии.</p>",
                 [[button(data, "✅ Опрос пройден", "decision:pass")],
                  [button(data, "Повторное обучение и проверка", "decision:fail")],
                  [button(data, "✏️ Комментарий", "comment")], back_home()])


async def review(event, state, data):
    await state.set_state(Form.review)
    details = "".join(f"<p>{i+1}. {esc(q[0])} — <b>{s}/2</b></p>"
                      for i,(q,s) in enumerate(zip(QUESTIONS,data['scores'])))
    await screen(event, "Проверка перед сохранением", summary(data) + details +
                 f"<p><b>{esc(data['decision'])}</b></p><p>{esc(data.get('comment') or 'Без комментария')}</p>",
                 [[button(data, "💾 Сохранить опрос", "save")],
                  [button(data, "✏️ Изменить оценки", "q:0")],
                  [button(data, "✏️ Изменить комментарий", "comment")],
                  [button(data, "Изменить заключение", "decide")], back_home()])


async def history(call, state, repo, data, page=0):
    records = await repo.list_tests(data['restaurant'])
    await state.update_data(records=[r['id'] for r in records])
    rows = [[button(data, f"{r['дата']} · {r['сотрудник']} · {r['баллы']}/18", f"record:{i}")]
            for i,r in enumerate(records) if page*PAGE <= i < (page+1)*PAGE]
    nav = []
    if page: nav.append(button(data, "⬅️ Назад", f"h:{page-1}"))
    if (page+1)*PAGE < len(records): nav.append(button(data, "Далее ➡️", f"h:{page+1}"))
    if nav: rows.append(nav)
    await screen(call, "История · " + data['restaurant_name'],
                 f"<p>Сохранено опросов: {len(records)}</p>",
                 rows + [[button(data, "📊 Статистика ресторана", "stats")], back_home()])


def statistics_body(records):
    if not records:
        return "<p>Сохранённых тестирований пока нет.</p>"
    count = len(records)
    passed = sum(r.get('решение') == 'Опрос пройден' for r in records)
    totals = [int(r['баллы']) for r in records]
    people = len({r['сотрудник_id'] for r in records})
    weak = Counter()
    for record in records:
        for question, score in zip(json.loads(record['вопросы']), json.loads(record['оценки'])):
            if score < 2:
                weak[question[0]] += 1
    body = (f"<p>Проверок: <b>{count}</b><br>Сотрудников: <b>{people}</b></p>"
            f"<p>Опрос пройден: <b>{passed}</b> · {passed/count*100:.1f}%<br>"
            f"Повторное обучение и проверка: <b>{count-passed}</b></p>"
            f"<p>Средний результат: <b>{sum(totals)/count:.1f} из 18</b> · {sum(totals)/count/18*100:.1f}%<br>"
            f"Порог 85% достигнут в <b>{sum(t >= 16 for t in totals)}</b> проверках</p>")
    if weak:
        body += '<h3>Что чаще требует повторения</h3>'
        body += ''.join(f'<p>{esc(topic)} — проверок: {n}</p>' for topic,n in weak.most_common(3))
        body += '<p>Темы с оценкой 0 или 1 балл.</p>'
    else:
        body += '<p>Все ответы оценены в 2 балла.</p>'
    return body + '<p>За всё время · только сохранённые опросы, включая повторные. Доля успешных — по заключению проверяющего.</p>'


async def statistics(call, state, repo, employee, data=None):
    allowed = {r.id for r in await restaurants(repo, employee, True)}
    if data:
        if data['restaurant'] not in allowed:
            await call.message.answer('Нет доступа к ресторану.')
            return
        records = await repo.list_tests(data['restaurant'])
        title = 'Статистика · ' + data['restaurant_name']
        current = await state.get_state()
        action = 'h:0' if current == Form.history.state else 'finish'
        rows = [[button(data, '⬅️ К результатам', action)], back_home()]
    else:
        records = [r for r in await repo.list_tests() if r['ресторан_id'] in allowed]
        title = 'Статистика тестирований'
        rows = [[('🗂 Результаты по ресторанам', 'tx:history')], back_home()]
    await screen(call, title, statistics_body(records), rows)


@router.message(Form.department, F.text, ~F.text.startswith('/'))
async def department(message, state: FSMContext):
    text = message.text.strip()
    if not 2 <= len(text) <= 120:
        await message.answer("Укажите подразделение или цех от 2 до 120 символов.")
        return
    await state.update_data(department=text)
    await question(message, state, await state.get_data(), 0)


@router.message(Form.comment, F.text, ~F.text.startswith('/'))
async def comment(message, state: FSMContext):
    text = message.text.strip()
    if not text or len(text) > 1500:
        await message.answer("Комментарий должен содержать от 1 до 1500 символов.")
        return
    await state.update_data(comment=text)
    await decision(message, state, await state.get_data())


@router.callback_query(F.data.startswith("tx:"))
async def callback(call, state: FSMContext, repo, employee):
    # Сериализует нажатия одного проверяющего, включая повторное сохранение.
    lock = _locks.setdefault(employee.id, asyncio.Lock())
    async with lock:
        await route(call, state, repo, employee)


async def route(call, state, repo, employee):
    if call.data == 'tx:stats':
        await call.answer()
        await statistics(call, state, repo, employee)
        return
    if call.data == 'tx:home':
        await call.answer()
        await home(call, state)
        return
    if call.data in ('tx:new', 'tx:history'):
        await call.answer()
        await choose_concept(call, state, repo, employee, call.data == 'tx:history')
        return
    data = await state.get_data()
    parts = call.data.split(':')
    if len(parts) < 3 or parts[1] != data.get('nonce'):
        await call.answer("Эта форма устарела. Откройте «Тестирование» заново.", show_alert=True)
        return
    action, args = parts[2], parts[3:]
    await call.answer()
    try:
        current = await state.get_state()
        if action in ('c','r','p','e') and current != Form.choosing.state:
            raise ValueError('Выбор уже завершён. Начните новый опрос для другого сотрудника.')
        if action in ('h','record') and current != Form.history.state:
            raise ValueError('Откройте историю заново.')
        if action == 'c':
            concept = data['concepts'][int(args[0])]
            await pick_restaurant(call, state, repo, employee, data, concept)
        elif action == 'r':
            rid = data['locations'][int(args[0])]
            location = next((r for r in await restaurants(repo, employee, data['mode']=='history') if r.id==rid),None)
            if not location: raise ValueError('Ресторан больше недоступен.')
            await state.update_data(restaurant=rid, restaurant_name=location.name)
            data = await state.get_data()
            if data['mode']=='history':
                await state.set_state(Form.history)
                await history(call,state,repo,data)
            else: await people(call,state,repo,data)
        elif action == 'p':
            await people(call,state,repo,data,max(0,int(args[0])))
        elif action == 'e':
            target = await repo.get_employee(data['people'][int(args[0])])
            if not target or not target.active or target.restaurant_id != data['restaurant']:
                raise ValueError('Сотрудник больше недоступен.')
            await state.update_data(employee=target.id, employee_name=target.full_name, position=target.position)
            await state.set_state(Form.department)
            await screen(call,"Подразделение / цех",f"<p>{esc(target.full_name)}</p><p>Напишите, где работает сотрудник, например: горячий цех, кухня, заготовка.</p>",[back_home()])
        elif action == 'q':
            index=int(args[0])
            if not 0<=index<9 or any(s is None for s in data['scores'][:index]): raise ValueError('Сначала оцените предыдущие вопросы.')
            await question(call,state,data,index)
        elif action == 'score':
            index,score=map(int,args)
            if await state.get_state()!=Form.questions.state or index!=data.get('index') or score not in (0,1,2):
                raise ValueError('Оцените вопрос в текущей карточке.')
            scores=data['scores'][:];scores[index]=score
            await state.update_data(scores=scores)
            data=await state.get_data()
            if index<8: await question(call,state,data,index+1)
            else: await ask_comment(call,state,data)
        elif action in ('finish','comment'):
            await ask_comment(call,state,data)
        elif action == 'skip':
            if await state.get_state()!=Form.comment.state: raise ValueError('Откройте текущую форму.')
            await state.update_data(comment='')
            await decision(call,state,await state.get_data())
        elif action == 'decide':
            result(data['scores'])
            await decision(call,state,data)
        elif action == 'decision':
            if await state.get_state()!=Form.decision.state or args[0] not in ('pass','fail'): raise ValueError('Откройте заключение заново.')
            passed=result(data['scores'])[2]
            if (args[0]=='pass')!=passed and not data.get('comment'):
                await screen(call,"Нужен комментарий","<p>Решение расходится с проходным порогом. Укажите причину в комментарии.</p>",[[button(data,"Добавить комментарий","comment")]])
                return
            await state.update_data(decision='Опрос пройден' if args[0]=='pass' else 'Повторное обучение и проверка')
            await review(call,state,await state.get_data())
        elif action == 'save':
            if await state.get_state()!=Form.review.state: raise ValueError('Сначала проверьте итоговую карточку.')
            total,percent,passed=result(data['scores'])
            if (data['decision']=='Опрос пройден')!=passed and not data.get('comment'): raise ValueError('Укажите причину решения в комментарии.')
            if not any(r.id==data['restaurant'] for r in await restaurants(repo,employee)):
                raise ValueError('Нет доступа к этому ресторану.')
            target=await repo.get_employee(data['employee'])
            if not target or not target.active or target.restaurant_id!=data['restaurant']: raise ValueError('Сотрудник больше не относится к этому ресторану.')
            row={'id':data['nonce'],'дата':repo.now().strftime('%d.%m.%Y %H:%M'),
                 'концепция_id':data['concept'],'ресторан_id':data['restaurant'],'ресторан':data['restaurant_name'],
                 'сотрудник_id':data['employee'],'сотрудник':data['employee_name'],'должность':data['position'],
                 'подразделение':data['department'],'проверяющий_id':employee.id,'проверяющий':employee.full_name,
                 'версия':'kitchen-1','вопросы':json.dumps(QUESTIONS,ensure_ascii=False),
                 'оценки':json.dumps(data['scores']),'баллы':str(total),'процент':str(percent),'порог':'85',
                 'решение':data['decision'],'комментарий':data.get('comment','')}
            await repo.save_test(row)
            await state.clear()
            await screen(call,"Опрос сохранён",summary(data)+f"<p>{esc(data['decision'])}</p>",
                         [[("🗂 История тестирований","tx:history")],
                          [("📊 Статистика","tx:stats")],back_home()])
        elif action == 'stats':
            await statistics(call,state,repo,employee,data)
        elif action in ('h','record'):
            if not any(r.id==data['restaurant'] for r in await restaurants(repo,employee,True)):
                raise ValueError('Нет доступа к ресторану.')
            if action=='h': await history(call,state,repo,data,max(0,int(args[0])))
            else:
                record_id=data['records'][int(args[0])]
                record=next((r for r in await repo.list_tests(data['restaurant']) if r['id']==record_id),None)
                if not record: raise ValueError('Опрос не найден.')
                scores=json.loads(record['оценки']);questions=json.loads(record['вопросы'])
                body=(f"<p>{esc(record['дата'])}<br><b>{esc(record['сотрудник'])}</b><br>{esc(record['ресторан'])}"
                      f"<br>{esc(record['должность'])} · {esc(record['подразделение'])}</p>"
                      f"<p>Проверяющий: {esc(record['проверяющий'])}</p>")
                body+=''.join(f"<p>{i+1}. <b>{esc(q[0])}</b><br>{esc(q[1])}<br>Оценка: {s}/2</p>" for i,(q,s) in enumerate(zip(questions,scores)))
                body+=f"<hr><p><b>{esc(record['баллы'])}/18 · {esc(record['процент'])}%</b> · порог {esc(record['порог'])}%</p><p>{esc(record['решение'])}</p><p>{esc(record['комментарий'] or 'Без комментария')}</p>"
                await screen(call,"Сохранённый опрос",body,
                             [[button(data,"📊 Статистика ресторана","stats")],
                              [button(data,"⬅️ История ресторана","h:0")],back_home()])
        else: raise ValueError('Откройте текущую форму заново.')
    except (KeyError,IndexError,ValueError) as error:
        await call.message.answer(esc(str(error) if isinstance(error,ValueError) else 'Форма устарела. Откройте раздел заново.'))
