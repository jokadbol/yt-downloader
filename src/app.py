import flet as ft
from config import bg_overlay_color
from add_download_dialog import add_dialog
from inputs import button
from view_download_dialog import view_dialog
from download_manager import DownloadManager
from components import database_titles, database_tables


@ft.component
def App():
    refresh, set_refresh = ft.use_state(0)
    page = ft.context.page

    download_manager = ft.use_memo(
        lambda: DownloadManager(
            run_thread=page.run_thread,
            on_update=lambda: set_refresh(lambda x: x + 1),
            max_workers=3,
        ),
        [],
    )

    def start_download_manager():
        download_manager.start()

        return download_manager.stop

    ft.use_effect(start_download_manager, [])

    show_add_dialog, set_show_add_dialog = ft.use_state(False)
    show_view_dialog, set_show_view_dialog = ft.use_state(None)

    return ft.SafeArea(
        content=ft.Column(
            controls=[
                add_dialog(
                    show=show_add_dialog,
                    set_show=set_show_add_dialog,
                    download_manager=download_manager,
                ),
                view_dialog(
                    show=show_view_dialog,
                    set_show=set_show_view_dialog,
                    download_manager=download_manager,
                ),
                button(
                    title="Add download", on_click=lambda e: set_show_add_dialog(True)
                ),
                database_titles,
                ft.Container(
                    content=(
                        ft.Text(
                            "No downloads yet",
                            style=ft.TextStyle(size=14, weight=ft.FontWeight.W_400),
                        )
                        if len(download_manager.downloads) == 0
                        else database_tables(
                            download_manager=download_manager,
                            set_show_view=set_show_view_dialog,
                        )
                    ),
                    expand=True,
                    width=float("inf"),
                    bgcolor=bg_overlay_color,
                    border_radius=10,
                    padding=ft.Padding(top=10, left=10),
                    alignment=ft.Alignment.CENTER,
                ),
            ],
            horizontal_alignment=ft.CrossAxisAlignment.END,
            width=float("inf"),
            spacing=0,
        ),
        expand=True,
    )
