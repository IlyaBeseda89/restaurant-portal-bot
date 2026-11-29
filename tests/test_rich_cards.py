from datetime import timedelta
from html import escape

import pytest
from aiogram.types import RichMessage
from app import schema as S
from app.handlers.products import rich_card
from app.keyboards import BTN_TRAININGS
from app.models import Product
from tests.conftest import register


@pytest.fixture(autouse=True)
def rich_enabled(monkeypatch, _classic_cards):
    monkeypatch.setenv("RICH_MESSAGES", "1")


def calls(h, kind):
    return [c for c in h.session.calls if type(c).__name__ == kind]


def test_card_escapes_values_and_keeps_long_text():
    p = Product("1", "trat", "Салаты", '<b>Название</b>', "", "соль & перец", "", "", "", "История " * 800)
    card = rich_card(p, [[('Изучено', 'pr:ok:1')]])
    assert '&lt;b&gt;Название&lt;/b&gt;' in card.html
    assert 'соль &amp; перец' in card.html
    assert 'уточните у шефа' in card.html
    assert escape(p.storytelling) in card.html
    assert '<details>' in card.html and 'data="pr:ok:1"' in card.html


async def test_product_rich_next_done_and_classic(h, repo):
    await register(h, 107, "employee_DEMONEW1", "Смирнов Олег Игоревич")
    await h.click(107, "pr:d:3")
    card = calls(h, "SendRichMessage")[-1].rich_message.html
    assert 'Паста карбонара' in card and 'pr:ok:3' in card
    await h.click(107, "pr:ok:3", rich_message=RichMessage(blocks=[]))
    edited = calls(h, "EditMessageText")[-1]
    assert edited.text is None and edited.parse_mode is None
    assert '✅ Изучено' in edited.rich_message.html and 'pr:ok:3' not in edited.rich_message.html
    await h.click(107, "pr:ok:3", rich_message=RichMessage(blocks=[]))
    assert len(await repo.backend.read_all(S.PROGRESS)) == 1
    await h.click(107, "pr:n:3", rich_message=RichMessage(blocks=[]))
    assert 'Лазанья' in calls(h, "EditMessageText")[-1].rich_message.html
    await h.click(107, "pr:plain:3", rich_message=RichMessage(blocks=[]))
    assert 'Паста карбонара' in h.last_text(107)
    before = len(calls(h, "SendRichMessage"))
    await h.click(107, "pr:d:7")
    assert len(calls(h, "SendRichMessage")) == before
    await h.click(107, "pr:cats", rich_message=RichMessage(blocks=[]))
    assert 'категорию' in calls(h, "EditMessageText")[-1].text


async def test_trainings_rich_enroll_cancel_and_calendar(h, repo):
    await register(h, 100, "employee_DEMOEMP1", "Петрова Анна Сергеевна")
    eid = await repo.add_event("1", repo.now_local() + timedelta(days=2), "очно", "Зал <1>", "Ведущий")
    await repo.update_event(eid, запись="да")
    await h.send(100, BTN_TRAININGS)
    card = calls(h, "SendRichMessage")[-1].rich_message.html
    assert 'Зал &lt;1&gt;' in card and f'tr:en:{eid}' in card
    await h.click(100, f"tr:en:{eid}", rich_message=RichMessage(blocks=[]))
    card = calls(h, "EditMessageText")[-1].rich_message.html
    assert f'tr:un:{eid}' in card and 'Вы записаны' in card
    await h.click(100, f"tr:ics:{eid}", rich_message=RichMessage(blocks=[]))
    assert calls(h, "SendDocument")
    await h.click(100, f"tr:un:{eid}", rich_message=RichMessage(blocks=[]))
    assert f'tr:en:{eid}' in calls(h, "EditMessageText")[-1].rich_message.html
    await h.click(100, "tr:months", rich_message=RichMessage(blocks=[]))
    assert calls(h, "EditMessageText")[-1].text
    await h.click(100, "tr:back")
    assert calls(h, "EditMessageText")[-1].rich_message
    await h.click(100, "tr:plain", rich_message=RichMessage(blocks=[]))
    assert calls(h, "EditMessageText")[-1].rich_message is None


async def test_rich_queue_and_promotion(h, repo):
    from tests.test_enroll import reg, open_event
    await reg(h)
    await open_event(h, cap=1)
    await h.click(100, "tr:en:1", rich_message=RichMessage(blocks=[]))
    await h.click(101, "tr:en:1", rich_message=RichMessage(blocks=[]))
    assert 'Вы в очереди' in calls(h, "EditMessageText")[-1].rich_message.html
    await h.click(100, "tr:un:1", rich_message=RichMessage(blocks=[]))
    second = await repo.get_employee_by_telegram(101)
    assert (await repo.get_enrollment("1", second.id)).status == 'записан'
