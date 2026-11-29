from dataclasses import replace
from app import news_access, schema as S
from app.models import NewsPost
from app.roles import Role
from tests.conftest import register


async def test_local_director_cannot_disable_outside_or_change_roles(h, repo):
    await register(h, 200, "director_DEMODIR1", "Кузнецов Илья Петрович")
    other = await repo.add_employee("Другой Сотрудник", "r2", "", Role.EMPLOYEE)
    await h.click(200, f"ls:off:{other.id}")
    assert (await repo.get_employee(other.id)).active
    await h.click(200, "ad:erv:1:hr")
    assert (await repo.get_employee("1")).role is Role.EMPLOYEE
    await h.click(200, "ls:off:1")
    assert not (await repo.get_employee("1")).active


async def test_news_restaurant_isolation_and_tu_assignment(repo):
    employee = await repo.get_employee("1")
    concept = await repo.concept_of(employee)
    post = NewsPost("1", "", "3", "", "Новость", "Текст", concept, restaurant_id="r2")
    assert not await news_access.visible(repo, employee, post)
    assert await news_access.visible(repo, employee, replace(post, restaurant_id=""))
    tu = await repo.get_employee("5")
    assert not await news_access.visible(repo, tu, post)
    await repo.backend.update(S.RESTAURANTS, "id", "r2", {"ТУ": tu.id})
    assert await news_access.visible(repo, tu, post)
    choices = await news_access.audiences(repo, tu)
    assert all(r == "r2" for _, r, _ in choices.values())
    assert not await news_access.editable(repo, tu, replace(post, restaurant_id=""))
