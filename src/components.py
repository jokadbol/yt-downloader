import flet as ft
from config import (
    bg_color,
    fg_color,
    cover_photo_width,
    title_width,
    size_width,
    status_width,
    download_speed_width,
    remaining_time_width,
)
from download_manager import DownloadManager
from utils import open_folder

database_titles = ft.Container(
    padding=ft.Padding(
        left=10,
        right=10,
        top=20,
        bottom=5,
    ),
    content=ft.Row(
        controls=[
            ft.Container(width=cover_photo_width),
            ft.Container(
                expand=title_width,
                content=ft.Text(
                    "Title",
                    style=ft.TextStyle(size=14, weight=ft.FontWeight.W_500),
                ),
            ),
            ft.Container(
                expand=size_width,
                content=ft.Text(
                    "Size",
                    style=ft.TextStyle(size=14, weight=ft.FontWeight.W_500),
                ),
            ),
            ft.Container(
                expand=status_width,
                content=ft.Text(
                    "Status",
                    style=ft.TextStyle(size=14, weight=ft.FontWeight.W_500),
                ),
            ),
            ft.Container(
                expand=download_speed_width,
                content=ft.Text(
                    "Download speed",
                    style=ft.TextStyle(size=14, weight=ft.FontWeight.W_500),
                ),
            ),
            ft.Container(
                expand=remaining_time_width,
                content=ft.Text(
                    "Remaining time",
                    style=ft.TextStyle(size=14, weight=ft.FontWeight.W_500),
                ),
            ),
            ft.Container(width=24),
        ],
        alignment=ft.MainAxisAlignment.SPACE_EVENLY,
        expand=True,
        spacing=15,
    ),
)


def format_bytes(size):
    if size is None:
        return "--"

    units = ("B", "KB", "MB", "GB", "TB")
    size = float(size)

    for unit in units:
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}"
        size /= 1024


def format_speed(speed):
    if speed is None:
        return "--"

    units = ["B/s", "KB/s", "MB/s", "GB/s", "TB/s"]
    speed = float(speed)

    for unit in units:
        if speed < 1000 or unit == units[-1]:
            return f"{speed:.1f} {unit}"
        speed /= 1000

    return "--"


def format_eta(eta):
    if eta is None or eta < 0:
        return "--"

    eta = int(eta)

    days, remainder = divmod(eta, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)

    parts = []

    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if seconds or not parts:
        parts.append(f"{seconds}s")

    return " ".join(parts)


def video_entry(
    data,
    format: str,
    quality: str,
    download_manager: DownloadManager,
    download_path: str,
):
    downloaded_bytes = data.get("downloaded_bytes")
    total_bytes = data.get("total_bytes")
    queue = data.get("queue")
    status = data.get("status")
    error = data.get("error")
    engine = download_manager.engines.get(queue)

    is_loading = False

    def on_action_selected(action: str):
        nonlocal is_loading

        if is_loading:
            return

        is_loading = True

        try:
            if action == "open_folder":
                open_folder(download_path)
            elif action == "download_now":
                download_manager.download_now(queue=queue)
            elif action == "retry_download":
                download_manager.retry_download(queue=queue)
            elif action == "resume_download":
                download_manager.resume_download(queue=queue)
            elif action == "pause_download":
                download_manager.pause_download(queue=queue)
            elif action == "remove_download":
                download_manager.remove_download(queue=queue)

        except Exception as ex:
            print(f"Failed to {action}", ex)

        finally:
            is_loading = False

    return ft.Container(
        content=ft.Row(
            controls=[
                # Thumbnail
                ft.Container(
                    content=ft.Image(
                        src=data.get("thumbnail"),
                        width=56,
                        height=56,
                        fit=ft.BoxFit.COVER,
                    ),
                    width=cover_photo_width,
                    alignment=ft.Alignment.CENTER,
                ),
                # Title
                ft.Container(
                    content=ft.Column(
                        controls=[
                            ft.Text(
                                data.get("title"),
                                style=ft.TextStyle(
                                    size=14,
                                    weight=ft.FontWeight.W_400,
                                ),
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                tooltip=data.get("title"),
                            ),
                            ft.Text(
                                f"{format} - {quality}",
                                style=ft.TextStyle(
                                    size=11,
                                    weight=ft.FontWeight.W_400,
                                    color=fg_color,
                                ),
                            ),
                        ],
                        spacing=0,
                    ),
                    expand=title_width,
                ),
                # Size
                ft.Container(
                    content=ft.Column(
                        controls=[
                            ft.Text(
                                (
                                    format_bytes(downloaded_bytes)
                                    if status == "downloaded"
                                    else (
                                        f"{format_bytes(downloaded_bytes)} / {format_bytes(total_bytes)}"
                                        if downloaded_bytes is not None
                                        and total_bytes is not None
                                        else (
                                            format_bytes(downloaded_bytes)
                                            if downloaded_bytes is not None
                                            else "--"
                                        )
                                    )
                                ),
                                style=ft.TextStyle(
                                    size=12,
                                    weight=ft.FontWeight.W_400,
                                ),
                            )
                        ],
                        spacing=0,
                    ),
                    expand=size_width,
                ),
                # Status
                ft.Container(
                    content=ft.Column(
                        controls=[
                            ft.Text(
                                status,
                                style=ft.TextStyle(
                                    size=12,
                                    weight=ft.FontWeight.W_500,
                                    color=(
                                        fg_color
                                        if status == "downloaded"
                                        else (
                                            ft.Colors.RED
                                            if status == "failed"
                                            else (
                                                ft.Colors.YELLOW
                                                if status == "paused"
                                                else ft.Colors.WHITE
                                            )
                                        )
                                    ),
                                ),
                            ),
                            (
                                ft.Text(
                                    error,
                                    style=ft.TextStyle(
                                        size=11,
                                        weight=ft.FontWeight.W_400,
                                        color=ft.Colors.RED,
                                    ),
                                    max_lines=2,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                )
                                if status == "failed" and error
                                else ft.Container()
                            ),
                            (
                                ft.Row(
                                    controls=[
                                        ft.Container(
                                            content=ft.ProgressBar(
                                                value=downloaded_bytes / total_bytes,
                                                color=fg_color,
                                                bar_height=5,
                                            ),
                                            expand=True,
                                            alignment=ft.Alignment.BOTTOM_CENTER,
                                            height=8,
                                        ),
                                        ft.Text(
                                            f"{(downloaded_bytes / total_bytes) * 100:.0f}%",
                                            style=ft.TextStyle(
                                                size=12,
                                                weight=ft.FontWeight.W_400,
                                                color=fg_color,
                                            ),
                                        ),
                                    ],
                                    expand=True,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                )
                                if status != "downloaded" and total_bytes is not None
                                else ft.Container()
                            ),
                        ],
                        spacing=0,
                    ),
                    expand=status_width,
                    tooltip=error,
                ),
                # Speed
                ft.Container(
                    content=ft.Text(
                        format_speed(engine.data.get("speed") if engine else None),
                        style=ft.TextStyle(
                            size=14,
                            weight=ft.FontWeight.W_400,
                        ),
                    ),
                    expand=download_speed_width,
                ),
                # Eta
                ft.Container(
                    content=ft.Text(
                        format_eta(engine.data.get("eta") if engine else None),
                        style=ft.TextStyle(
                            size=14,
                            weight=ft.FontWeight.W_400,
                        ),
                    ),
                    expand=remaining_time_width,
                ),
                # Menu
                ft.PopupMenuButton(
                    items=[
                        ft.PopupMenuItem(
                            content="Show in folder",
                            icon=ft.Icon(
                                size=18,
                                icon=ft.Icons.FOLDER_OPEN,
                            ),
                            label_text_style=ft.TextStyle(
                                size=14,
                                weight=ft.FontWeight.W_400,
                            ),
                            on_click=lambda e: on_action_selected("open_folder"),
                        ),
                        (
                            ft.PopupMenuItem(
                                content="Download now",
                                icon=ft.Icon(
                                    size=18,
                                    icon=ft.Icons.DOWNLOAD_ROUNDED,
                                ),
                                label_text_style=ft.TextStyle(
                                    size=14,
                                    weight=ft.FontWeight.W_400,
                                ),
                                on_click=lambda e: on_action_selected("download_now"),
                            )
                            if status == "pending"
                            else ft.Container()
                        ),
                        (
                            ft.PopupMenuItem(
                                content="Retry",
                                icon=ft.Icon(
                                    size=18,
                                    icon=ft.Icons.REFRESH_ROUNDED,
                                ),
                                label_text_style=ft.TextStyle(
                                    size=14,
                                    weight=ft.FontWeight.W_400,
                                ),
                                on_click=lambda e: on_action_selected("retry_download"),
                            )
                            if status == "failed"
                            else ft.Container()
                        ),
                        (
                            ft.PopupMenuItem(
                                content=(
                                    "Pause download"
                                    if status != "paused"
                                    else "Resume download"
                                ),
                                icon=ft.Icon(
                                    size=18,
                                    icon=(
                                        ft.Icons.PAUSE_ROUNDED
                                        if status != "paused"
                                        else ft.Icons.PLAY_ARROW_ROUNDED
                                    ),
                                ),
                                label_text_style=ft.TextStyle(
                                    size=14,
                                    weight=ft.FontWeight.W_400,
                                ),
                                on_click=lambda e: on_action_selected(
                                    "resume_download"
                                    if status == "paused"
                                    else "pause_download"
                                ),
                            )
                            if status not in ["downloaded", "failed"]
                            else ft.Container()
                        ),
                        ft.PopupMenuItem(
                            content="Remove download",
                            icon=ft.Icon(
                                size=18,
                                icon=ft.Icons.DELETE_OUTLINED,
                            ),
                            label_text_style=ft.TextStyle(
                                size=14,
                                weight=ft.FontWeight.W_400,
                            ),
                            on_click=lambda e: on_action_selected("remove_download"),
                        ),
                    ],
                    icon_size=16,
                    width=24,
                    bgcolor=bg_color,
                    icon=ft.CupertinoIcons.ELLIPSIS_VERTICAL,
                    shape=ft.RoundedRectangleBorder(
                        radius=15,
                        side=ft.BorderSide(
                            color=fg_color,
                            width=1,
                        ),
                    ),
                ),
            ],
            expand=True,
            spacing=15,
        ),
        padding=ft.Padding(right=10),
    )


def find_songs(item):
    if isinstance(item, dict):
        if "queue" in item:
            return [item]
        return [s for v in item.values() for s in find_songs(v)]
    if isinstance(item, list):
        return [s for v in item for s in find_songs(v)]
    return []


def collection_entry(
    id: str,
    data,
    songs: list,
    title: str,
    format: str,
    quality: str,
    download_manager: DownloadManager,
    download_path: str,
    set_show_view_dialog,
):
    downloaded_bytes = 0
    counts = {"downloaded": 0, "pending": 0, "failed": 0, "paused": 0, "downloading": 0}
    download_speed = 0

    for song in songs:
        downloaded_bytes += song.get("downloaded_bytes", 0)

        status = song.get("status")
        if status in ("downloading", "initializing"):
            counts["downloading"] += 1
        elif status in counts:
            counts[status] += 1

        engine = download_manager.engines.get(song.get("queue"))
        if engine:
            download_speed = max(download_speed, engine.data.get("speed") or 0)

    downloaded_songs = counts["downloaded"]
    pending_songs = counts["pending"]
    failed_songs = counts["failed"]
    paused_songs = counts["paused"]
    downloading_songs = counts["downloading"]

    is_loading = False

    def on_action_selected(action: str):
        nonlocal is_loading
        if is_loading:
            return
        is_loading = True
        try:
            if action == "open_folder":
                open_folder(download_path)
                return

            download_now_queue = []
            retry_download_queue = []
            resume_download_queue = []
            pause_download_queue = []
            remove_download_queue = []

            for song in reversed(songs):
                queue = song.get("queue")
                status = song.get("status")

                if action == "download_now" and status in ("pending", "paused"):
                    download_now_queue.append(queue)
                elif action == "retry_download" and status == "failed":
                    retry_download_queue.append(queue)
                elif action == "resume_download" and status == "paused":
                    resume_download_queue.append(queue)
                elif action == "pause_download" and status not in (
                    "downloaded",
                    "failed",
                    "paused",
                ):
                    pause_download_queue.append(queue)
                elif action == "remove_download":
                    remove_download_queue.append(queue)

            if len(download_now_queue) > 0:
                download_manager.download_now(queue=download_now_queue)
            if len(retry_download_queue) > 0:
                download_manager.retry_download(queue=retry_download_queue)
            if len(resume_download_queue) > 0:
                download_manager.resume_download(queue=resume_download_queue)
            if len(pause_download_queue) > 0:
                download_manager.pause_download(queue=pause_download_queue)
            if len(remove_download_queue) > 0:
                download_manager.remove_download(queue=remove_download_queue)

        except Exception as ex:
            print(f"Failed to {action}", ex)
        finally:
            is_loading = False

    def menu_item(label, icon, on_click):
        return ft.PopupMenuItem(
            content=label,
            icon=ft.Icon(size=18, icon=icon),
            label_text_style=ft.TextStyle(size=14, weight=ft.FontWeight.W_400),
            on_click=on_click,
        )

    def status_text(label, count, color=None):
        if count == 0:
            return ft.Container()
        return ft.Text(
            f"{label} ({count})",
            style=ft.TextStyle(size=11, weight=ft.FontWeight.W_500, color=color),
        )

    def plain_text(value, size=14):
        return ft.Text(value, style=ft.TextStyle(size=size, weight=ft.FontWeight.W_400))

    is_paused = paused_songs > 0
    can_toggle = pending_songs + downloading_songs + paused_songs > 0

    menu_items = [
        menu_item(
            "Show in folder",
            ft.Icons.FOLDER_OPEN,
            lambda e: on_action_selected("open_folder"),
        ),
    ]
    if pending_songs or paused_songs:
        menu_items.append(
            menu_item(
                "Download now",
                ft.Icons.DOWNLOAD_ROUNDED,
                lambda e: on_action_selected("download_now"),
            )
        )
    if failed_songs:
        menu_items.append(
            menu_item(
                "Retry failed",
                ft.Icons.REFRESH_ROUNDED,
                lambda e: on_action_selected("retry_download"),
            )
        )
    if can_toggle:
        menu_items.append(
            menu_item(
                "Resume download" if is_paused else "Pause download",
                ft.Icons.PLAY_ARROW_ROUNDED if is_paused else ft.Icons.PAUSE_ROUNDED,
                lambda e: on_action_selected(
                    "resume_download" if is_paused else "pause_download"
                ),
            )
        )
    menu_items += [
        menu_item(
            "Remove download",
            ft.Icons.DELETE_OUTLINED,
            lambda e: on_action_selected("remove_download"),
        ),
        menu_item("View more", ft.Icons.VISIBILITY, lambda e: set_show_view_dialog(id)),
    ]

    return ft.Container(
        content=ft.Row(
            controls=[
                # Thumbnail
                ft.Container(
                    content=ft.Image(
                        src=data.get("thumbnail"),
                        width=56,
                        height=56,
                        fit=ft.BoxFit.COVER,
                    ),
                    width=cover_photo_width,
                    alignment=ft.Alignment.CENTER,
                ),
                # Title
                ft.Container(
                    content=ft.Column(
                        controls=[
                            ft.Text(
                                title,
                                style=ft.TextStyle(size=14, weight=ft.FontWeight.W_400),
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                tooltip=title,
                            ),
                            ft.Text(
                                f"{format} - {quality}",
                                style=ft.TextStyle(
                                    size=11, weight=ft.FontWeight.W_400, color=fg_color
                                ),
                            ),
                        ],
                        spacing=0,
                    ),
                    expand=title_width,
                ),
                # Size
                ft.Container(
                    content=ft.Column(
                        controls=[
                            (
                                plain_text(format_bytes(downloaded_bytes), 12)
                                if downloaded_bytes != 0
                                else ft.Container()
                            ),
                            ft.Text(
                                f"{len(songs)} videos",
                                style=ft.TextStyle(
                                    size=11, weight=ft.FontWeight.W_400, color=fg_color
                                ),
                            ),
                        ],
                        spacing=0,
                    ),
                    expand=size_width,
                ),
                # Status
                ft.Container(
                    content=ft.Column(
                        controls=[
                            status_text("downloaded", downloaded_songs, fg_color),
                            status_text("downloading", downloading_songs),
                            status_text("pending", pending_songs),
                            status_text("paused", paused_songs, ft.Colors.YELLOW),
                            status_text("failed", failed_songs, ft.Colors.RED),
                        ],
                        spacing=0,
                    ),
                    expand=status_width,
                ),
                # Speed
                ft.Container(
                    content=plain_text(
                        format_speed(download_speed if download_speed != 0 else None)
                    ),
                    expand=download_speed_width,
                ),
                # Eta
                ft.Container(content=plain_text("--"), expand=remaining_time_width),
                # Menu
                ft.PopupMenuButton(
                    items=menu_items,
                    icon_size=16,
                    width=24,
                    bgcolor=bg_color,
                    icon=ft.CupertinoIcons.ELLIPSIS_VERTICAL,
                    shape=ft.RoundedRectangleBorder(
                        radius=15,
                        side=ft.BorderSide(color=fg_color, width=1),
                    ),
                ),
            ],
            expand=True,
            spacing=15,
        ),
        padding=ft.Padding(right=10),
    )


def playlist_entry(
    id, data, format, quality, download_manager, download_path, set_show_view_dialog
):
    return collection_entry(
        id,
        data,
        data.get("songs") or [],
        data.get("title"),
        format,
        quality,
        download_manager,
        download_path,
        set_show_view_dialog,
    )


def artist_entry(
    id, data, format, quality, download_manager, download_path, set_show_view_dialog
):
    return collection_entry(
        id,
        data,
        find_songs(data),
        data.get("name"),
        format,
        quality,
        download_manager,
        download_path,
        set_show_view_dialog,
    )


def database_tables(download_manager: DownloadManager, set_show_view):
    return ft.Column(
        controls=[
            ft.Column(
                controls=[
                    (
                        video_entry(
                            data=download.data,
                            format=download.format,
                            quality=download.quality,
                            download_manager=download_manager,
                            download_path=download.download_path,
                        )
                        if download.data.get("type") == "video"
                        else (
                            playlist_entry(
                                id=download.id,
                                data=download.data,
                                format=download.format,
                                quality=download.quality,
                                download_manager=download_manager,
                                download_path=download.download_path,
                                set_show_view_dialog=set_show_view,
                            )
                            if download.data.get("type") == "playlist"
                            else artist_entry(
                                id=download.id,
                                data=download.data,
                                format=download.format,
                                quality=download.quality,
                                download_manager=download_manager,
                                download_path=download.download_path,
                                set_show_view_dialog=set_show_view,
                            )
                        )
                    ),
                    ft.Divider(
                        height=1,
                        thickness=1,
                    ),
                ]
            )
            for download in download_manager.downloads
        ],
        expand=True,
        scroll=ft.ScrollMode.AUTO,
    )
