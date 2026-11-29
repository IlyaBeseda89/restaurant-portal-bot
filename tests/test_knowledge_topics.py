from app import schema as S
from app.handlers.knowledge import subtopic_key
from tests.conftest import register


def last_edit(h):
    return [c for c in h.session.calls if type(c).__name__ == "EditMessageText"][-1]


def data(edit):
    return [b.callback_data for row in edit.reply_markup.inline_keyboard for b in row]


async def add_video(repo, **extra):
    row = {"id": "video", "категория_id": "safety", "название": "Видео по безопасности", "тип": "видео", "url": "https://example.com/video", "концепция_id": "все", "активен": "да", "порядок": "2", "название курса": "Пищевая безопасность"}
    row.update(extra)
    await repo.backend.append(S.MATERIALS, row)


async def test_topic_groups_materials_and_back_navigation(h, repo):
    await register(h, 100, "employee_DEMOEMP1", "Петрова Анна Сергеевна")
    await repo.update_material("7", **{"название курса": "Пищевая безопасность"})
    await add_video(repo)
    await h.click(100, "kb:cat:safety")
    topic = "kb:topic:" + subtopic_key("safety", "Пищевая безопасность")
    assert data(last_edit(h)) == [topic, "kb:cats"]
    await h.click(100, topic)
    course_buttons = [b.callback_data for row in h.last_markup(100).inline_keyboard for b in row]
    assert course_buttons == ["kb:pdf:7", "kb:mat:video", "kb:cat:safety", "kb:course_done:" + subtopic_key("safety", "Пищевая безопасность")]
    await h.click(100, "kb:mat:video")
    assert 'Видео по безопасности' in h.last_text(100)
    await h.click(100, "kb:cat:safety")
    assert topic in data(last_edit(h))


async def test_untagged_materials_remain_visible(h, repo):
    await register(h, 100, "employee_DEMOEMP1", "Петрова Анна Сергеевна")
    await add_video(repo)
    await h.click(100, "kb:cat:safety")
    assert 'kb:mat:7' in data(last_edit(h))
    assert any(x.startswith('kb:topic:') for x in data(last_edit(h)))


async def test_hidden_restricted_and_renamed_topics(h, repo):
    await register(h, 100, "employee_DEMOEMP1", "Петрова Анна Сергеевна")
    await add_video(repo, для_групп="руководители")
    topic = 'kb:topic:' + subtopic_key('safety', 'Пищевая безопасность')
    for changes in ({}, {"для_групп": "", "концепция_id": "bistro"}, {"концепция_id": "все", "активен": "нет"}, {"активен": "да", "название курса": "Другое"}):
        if changes:
            await repo.update_material('video', **changes)
        before = len([c for c in h.session.calls if type(c).__name__ == 'EditMessageText'])
        await h.click(100, topic)
        assert len([c for c in h.session.calls if type(c).__name__ == 'EditMessageText']) == before
        assert 'недоступен' in [c for c in h.session.calls if type(c).__name__ == 'AnswerCallbackQuery'][-1].text


def test_callback_short_and_category_scoped():
    a = subtopic_key('safety', 'Длинная тема ' * 100)
    assert len(('kb:topic:' + a).encode()) <= 64
    assert a != subtopic_key('service', 'Длинная тема ' * 100)
