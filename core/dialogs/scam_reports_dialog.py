from aiogram.fsm.state import State, StatesGroup
from aiogram_dialog import Dialog, DialogManager, Window
from aiogram_dialog.widgets.kbd import CurrentPage, ListGroup, NextPage, PrevPage, Row, StubScroll, Url
from aiogram_dialog.widgets.text import Const, Format

REPORTS_PER_PAGE = 10


class ScamReportsSG(StatesGroup):
    LIST = State()


async def reports_getter(dialog_manager: DialogManager, repo_users, event_from_user, **kwargs):
    from core.func import is_scam_admin

    if not await is_scam_admin(repo_users, event_from_user.id):
        return dict(title='Нет доступа к заявкам.', reports=[], pages=1, multiple=False)

    total = await repo_users.count_unchecked_scam_reports()
    pages = max(1, (total + REPORTS_PER_PAGE - 1) // REPORTS_PER_PAGE)
    scroll = dialog_manager.find('reports_scroll')
    page = await scroll.get_page()
    if page >= pages:
        page = pages - 1
        await scroll.set_page(page)
    rows = await repo_users.get_unchecked_scam_reports(REPORTS_PER_PAGE, page * REPORTS_PER_PAGE)
    items = []
    for rep in rows or []:
        username = rep['reporter_username']
        name = f'@{username}' if username else rep['reporter_name']
        name = ' '.join(name.split())[:22]
        count = rep['reports']
        suffix = f' ×{count}' if count > 1 else ''
        items.append(dict(id=str(rep['id']), url=rep['message_link'],
                          label=f"🔎 {rep['identifier']}{suffix} · {name}"))
    title = f'📋 Непроверенные заявки · {total}' if total else '📋 Нет непроверенных заявок'
    return dict(title=title, reports=items, pages=pages, multiple=pages > 1)


scam_reports_dialog = Dialog(
    Window(
        Format('<b>{title}</b>'),
        ListGroup(
            Url(Format('{item[label]}'), Format('{item[url]}'), id='report_link'),
            id='reports_list', item_id_getter=lambda item: item['id'], items='reports',
        ),
        StubScroll(id='reports_scroll', pages='pages'),
        Row(
            PrevPage('reports_scroll', text=Const('‹ Назад')),
            CurrentPage('reports_scroll', text=Format('{current_page1} / {pages}')),
            NextPage('reports_scroll', text=Const('Далее ›')),
            when='multiple',
        ),
        state=ScamReportsSG.LIST,
        getter=reports_getter,
    ),
)
