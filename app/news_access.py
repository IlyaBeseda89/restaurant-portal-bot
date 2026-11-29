"""Единые границы аудитории для ленты, публикаций и рассылки."""
import re
from app.models import name_matches
from app.roles import Role


def assigned(raw, employee):
    return any(x.strip() == employee.id or name_matches(x.strip(), employee.full_name)
               for x in re.split(r"[,;\n]", raw) if x.strip())


async def scope(repo, employee):
    restaurants = await repo.list_restaurants(active_only=False)
    concepts = await repo.list_concepts(active_only=False)
    if employee.role in {Role.HR, Role.TRAINING_MANAGER}:
        return None, None
    if employee.role is Role.TU:
        cids = {c.id for c in concepts if assigned(c.tu, employee)}
        rids = {r.id for r in restaurants if assigned(r.tu, employee) or (not r.tu and r.concept_id in cids)}
        cids |= {r.concept_id for r in restaurants if r.id in rids}
        return cids, rids
    own = next((r for r in restaurants if r.id == employee.restaurant_id), None)
    return ({own.concept_id} if own else set()), ({own.id} if own else set())


async def visible(repo, employee, post):
    cids, rids = await scope(repo, employee)
    if cids is None:
        return True
    if post.restaurant_id:
        return post.restaurant_id in rids
    return not post.concept_id or post.concept_id in cids


async def audiences(repo, employee):
    cids, rids = await scope(repo, employee)
    result = {}
    if cids is None:
        result["all"] = ("", "", "Для всех")
    from app.scope import concept_key
    for c in await repo.list_concepts():
        if cids is None or (employee.role is Role.TU and assigned(c.tu, employee)) or (employee.role is Role.MODERATOR and c.moderator_id == employee.id):
            result[concept_key(c.id)] = (c.id, "", c.name)
    for r in await repo.list_restaurants():
        if r.id == "office":
            continue
        if rids is None or r.id in rids:
            result["r" + concept_key(r.id)] = (r.concept_id, r.id, r.name)
    return result


async def editable(repo, employee, post):
    if not await visible(repo, employee, post):
        return False
    return employee.role in {Role.HR, Role.TRAINING_MANAGER} or (
        (post.author_id == employee.id or employee.role is Role.TU)
        and any((c, r) == (post.concept_id, post.restaurant_id)
                for c, r, _ in (await audiences(repo, employee)).values())
    )
