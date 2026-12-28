from aiogram import Router

from app.filters.admin import AdminFilter
from app.handlers.admin import (
    categories,
    export,
    imports,
    panel,
    questions,
    subjects,
    tests,
    users,
)
from app.middlewares.state import ClearStateMiddleware

router = Router(name="admin")
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())
router.callback_query.middleware(ClearStateMiddleware("ad:"))
router.include_routers(
    panel.router,
    subjects.router,
    categories.router,
    tests.router,
    questions.router,
    imports.router,
    users.router,
    export.router,
)


__all__ = ["router"]
