import asyncio,json,tempfile
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import AsyncMock
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.context import FSMContext
from app.storage.sqlite_backend import SqliteBackend
from app.storage.repository import Repository
from app import schema as S
from app.handlers import testing as t
from app.roles import Role,Section,can
from app.models import Employee
from app.testing import QUESTIONS,result
from app.keyboards import main_menu,BTN_TESTING
from xml.etree import ElementTree as E

class Message:
 def __init__(self): self.outputs=[]
 async def edit_text(self,**kwargs):
  rich=kwargs['rich_message']; self.outputs.append(rich.html)
  E.fromstring('<root>'+rich.html.replace('<hr>','<hr/>').replace('<br>','<br/>')+'</root>')
  assert len(rich.html.encode())<40000
 async def answer(self,text): self.outputs.append(text)

async def run():
 path=str(Path(tempfile.mkdtemp())/'test.sqlite')
 backend=SqliteBackend(path);await backend.ensure_tables()
 await backend.append(S.CONCEPTS,{'id':'c','название':'Сыроварня','активна':'да'})
 for rid in ('r','other'):
  await backend.append(S.RESTAURANTS,{'id':rid,'название':rid,'концепция_id':'c','активен':'да'})
 await backend.append(S.EMPLOYEES,{'id':'e','фио':'Тест Сотрудник','ресторан_id':'r','роль':'сотрудник','должность':'Повар','активен':'да'})
 repo=Repository(backend)
 admin=Employee('a',1,'Проверяющий','','office','АТО',Role.PORTAL_ADMIN,None,True,'',None)
 state=FSMContext(MemoryStorage(),StorageKey(bot_id=1,chat_id=1,user_id=1))
 message=Message()
 async def click(action):
  data=await state.get_data()
  full=action if action.startswith('tx:') else 'tx:'+data['nonce']+':'+action
  call=N(data=full,message=message,answer=AsyncMock())
  await t.callback(call,state,repo,admin)
  return call
 # Полный путь с устными ответами и комментарием.
 await click('tx:new');await click('c:0');await click('r:0');await click('e:0')
 await state.update_data(department='Горячий цех')
 await t.question(N(message=message),state,await state.get_data(),0)
 # Не допускаем перескок к вопросу 9.
 await click('q:8');assert (await state.get_data())['index']==0
 for i in range(9): await click(f'score:{i}:{2 if i<8 else 0}')
 assert await state.get_state()==t.Form.comment.state
 await state.update_data(comment='Повторить действия при угрозе безопасности. Ответственный: наставник. Срок: завтра.')
 await t.decision(N(message=message),state,await state.get_data())
 await click('decision:pass')
 assert await state.get_state()==t.Form.review.state
 saved_data=await state.get_data();save_action='tx:'+saved_data['nonce']+':save'
 await click(save_action)
 rows=await repo.list_tests('r');assert len(rows)==1
 row=rows[0];assert row['баллы']=='16' and row['процент']=='88.9'
 assert json.loads(row['оценки'])==[2]*8+[0]
 assert json.loads(row['вопросы'])==[list(q) for q in QUESTIONS]
 assert row['сотрудник']=='Тест Сотрудник'
 await click(save_action);assert len(await repo.list_tests('r'))==1
 # Идемпотентная запись и восстановление после создания нового Repository.
 await asyncio.gather(repo.save_test(row),repo.save_test(row))
 fresh=Repository(SqliteBackend(path));assert len(await fresh.list_tests('r'))==1
 assert not await fresh.list_tests('other')
 # История -> ресторан -> полный сохранённый опрос.
 await click('tx:history');await click('c:0');await click('r:0');await click('record:0')
 assert any('Повторить действия' in out for out in message.outputs)
 # Порог и некорректные оценки.
 assert result([2]*7+[1,0])==(15,83.3,False)
 assert result([2]*8+[0])==(16,88.9,True)
 for bad in ([2]*8,[2]*8+[3],[2]*8+[None],[True]*9):
  try: result(bad)
  except ValueError: pass
  else: raise AssertionError('Invalid scores accepted')
 for role in Role:
  assert can(role,Section.TESTING)==(role in {Role.HR,Role.PORTAL_ADMIN})
  person=Employee('x',1,'Тест','','r','Повар',role,None,True,'',None)
  visible=any(b.text==BTN_TESTING for row in main_menu(person,False).keyboard for b in row)
  assert visible==can(role,Section.TESTING)
 print('PASS: полный опрос, 9 оценок, порог 15/16, история, сохранность после перезапуска, отсутствие дублей, доступ по ролям, Rich Message')
 print('Database:',path)
def test_testing_flow():
 asyncio.run(run())
