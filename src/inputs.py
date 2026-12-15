import flet as ft
from config import bg_color, fg_color, fg_hover_color


def button(title: str, on_click, disabled: bool = False):
    return ft.Button(
        content=title,
        color=bg_color,
        bgcolor={
            ft.ControlState.DEFAULT: fg_color,
            ft.ControlState.DISABLED: ft.Colors.GREY_800,
        },
        height=25,
        style=ft.ButtonStyle(
            padding=ft.Padding.all(4),
            shape=ft.RoundedRectangleBorder(radius=5),
            overlay_color=fg_hover_color,
            text_style=ft.TextStyle(
                size=14, color=bg_color, weight=ft.FontWeight.W_500
            ),
        ),
        on_click=on_click,
        disabled=disabled,
    )


def dropdown(value: str, label: str, options: list[str], on_select):
    return ft.Dropdown(
        value=value,
        options=[
            ft.DropdownOption(
                text=option,
                style=ft.ButtonStyle(
                    text_style=ft.TextStyle(
                        size=14,
                        weight=ft.FontWeight.W_400,
                        color=ft.Colors.WHITE,
                    ),
                ),
            )
            for option in options
        ],
        border={
            ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                side=ft.BorderSide(color=fg_color, width=1),
            ),
            ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                side=ft.BorderSide(color=fg_color, width=2),
            ),
        },
        label=label,
        text_style=ft.TextStyle(
            size=14,
            weight=ft.FontWeight.W_400,
            color=ft.Colors.WHITE,
        ),
        label_style=ft.TextStyle(
            size=14,
            weight=ft.FontWeight.W_400,
            color=fg_color,
        ),
        content_padding=ft.Padding.symmetric(horizontal=10, vertical=0),
        menu_style=ft.MenuStyle(
            bgcolor=bg_color,
            shape=ft.RoundedRectangleBorder(radius=5),
            side=ft.BorderSide(
                width=1,
                color=fg_color,
            ),
            elevation=0,
            visual_density=ft.VisualDensity.COMPACT,
        ),
        on_select=on_select,
    )


def download_location(download_path, set_download_path):
    folder_picker = ft.FilePicker()

    async def pick_folder(e):
        path = await folder_picker.get_directory_path(initial_directory=download_path)

        if path:
            set_download_path(path)

    return ft.TextField(
        label="Save to",
        value=download_path,
        expand=True,
        expand_loose=True,
        cursor_color=fg_color,
        content_padding=ft.Padding.symmetric(horizontal=10, vertical=0),
        border={
            ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                side=ft.BorderSide(color=fg_color, width=1),
            ),
            ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                side=ft.BorderSide(color=fg_color, width=2),
            ),
        },
        text_style=ft.TextStyle(
            size=14,
            weight=ft.FontWeight.W_400,
            color=ft.Colors.WHITE,
        ),
        label_style=ft.TextStyle(
            size=14,
            weight=ft.FontWeight.W_400,
            color=fg_color,
        ),
        read_only=True,
        suffix_icon=ft.Icon(icon=ft.Icons.FOLDER_OPEN_OUTLINED, color=fg_color),
        on_click=pick_folder,
    )
