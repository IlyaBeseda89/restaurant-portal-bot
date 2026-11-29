from aiogram import Router

from app.handlers import (
    admin,
    testing,
    adaptation,
    thanks,
    local_staff,
    feedback,
    knowledge,
    menu,
    news,
    products,
    registration,
    schedule_add,
    start,
    stats,
    training_requests,
    trainings,
)


def build_router() -> Router:
    root = Router(name="root")
    # Порядок важен: общие «ловушки» (menu) подключаются последними
    root.include_routers(
        registration.router,
        testing.router,
        adaptation.router,
        thanks.router,
        feedback.chat_router,
        knowledge.router,
        products.router,
        trainings.router,
        schedule_add.router,
        training_requests.router,
        admin.router,
        local_staff.router,
        start.router,
        stats.router,
        feedback.router,
        news.router,
        menu.router,
    )
    return root
