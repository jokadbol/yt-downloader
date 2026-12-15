import flet as ft
from download_manager import DownloadManager
from config import bg_overlay_color, fg_color
from components import database_titles, video_entry, collection_entry, find_songs

COLLECTION_SECTIONS = {
    "artist": (
        ("albums", "Albums"),
        ("singles", "Singles"),
        ("videos", "Music Videos"),
    ),
    "channel": (
        ("playlists", "Playlists"),
        ("shorts", "Shorts"),
        ("videos", "Videos"),
    ),
}
CONTAINER_KEYS = {"albums", "playlists"}  # lists of {title, songs: [...]}
ROOT = (None, None)  # nav state: (section key, container index)


def count_songs(item):
    if isinstance(item, dict):
        if "queue" in item:
            return 1
        return sum(count_songs(v) for v in item.values())
    if isinstance(item, list):
        return sum(count_songs(v) for v in item)
    return 0


def resolve_nav(data, nav):
    """Drop a stale nav state (e.g. the section or album was removed)."""
    key, index = nav
    if key is None:
        return ROOT
    section = data.get(key)
    if not section:
        return ROOT
    if index is not None and (key not in CONTAINER_KEYS or index >= len(section)):
        return (key, None)
    return nav


@ft.component
def view_dialog(show, set_show, download_manager: DownloadManager):
    nav, set_nav = ft.use_state(ROOT)

    download = next((d for d in download_manager.downloads if d.id == show), None)
    data = download.data if download else None

    # ---- navigation -------------------------------------------------------
    key, index = resolve_nav(data, nav) if data else ROOT
    is_nested = key is not None

    async def go_back(e):
        if index is not None:
            set_nav((key, None))  # album/playlist songs -> section
        elif key is not None:
            set_nav(ROOT)  # section -> root
        else:
            set_nav(ROOT)
            set_show(None)  # root -> close

    async def dismiss(e):
        set_nav(ROOT)
        set_show(None)

    # ---- current view: title, subtitle, content -------------------------
    section_titles = dict(
        COLLECTION_SECTIONS.get(data.get("type") if data else None, ())
    )
    entry_args = (
        dict(
            format=download.format,
            quality=download.quality,
            download_manager=download_manager,
        )
        if download
        else {}
    )

    def song_rows(songs):
        rows = []
        for song in songs:
            rows.append(
                video_entry(
                    data=song,
                    download_path=song.get("output_dir") or download.download_path,
                    **entry_args,
                )
            )
            rows.append(ft.Divider(height=1, thickness=1))
        return rows

    def collection_row(entry_id, title, items, nav_target, thumbnail):
        return collection_entry(
            id=entry_id,
            data={**data, "title": title, "thumbnail": thumbnail},
            songs=find_songs(items),
            title=title,
            download_path=download.download_path,
            # *_ so it works whatever collection_entry passes (nothing, an id, an event)
            set_show_view_dialog=lambda *_, t=nav_target: set_nav(t),
            **entry_args,
        )

    heading = ""
    subtitle_source = data
    rows = []

    if data and data.get("type") == "playlist":
        heading = data.get("title") or data.get("name")
        rows = song_rows(data.get("songs", []))

    elif data and key is None:  # root: one entry per section
        heading = data.get("title") or data.get("name")
        for section_key, section_title in COLLECTION_SECTIONS.get(data.get("type"), ()):
            items = data.get(section_key)
            if not items:
                continue
            rows.append(
                collection_row(
                    section_key,
                    section_title,
                    items,
                    (section_key, None),
                    items[0].get("thumbnail"),
                )
            )
            rows.append(ft.Divider(height=1, thickness=1))

    elif data and index is None:  # a section
        heading = section_titles.get(key, key)
        subtitle_source = data[key]
        if key in CONTAINER_KEYS:  # albums / playlists -> one entry each
            for i, container in enumerate(data[key]):
                rows.append(
                    collection_row(
                        f"{key}-{i}",
                        container.get("title"),
                        [container],
                        (key, i),
                        container.get("thumbnail"),
                    )
                )
                rows.append(ft.Divider(height=1, thickness=1))
        else:  # singles / videos / shorts -> the videos themselves
            rows = song_rows(data[key])

    elif data:  # songs of one album / playlist
        container = data[key][index]
        heading = container.get("title")
        subtitle_source = container
        rows = song_rows(container.get("songs", []))

    songs_count = count_songs(subtitle_source)
    kind = data.get("type") if data else ""
    subtitle = (
        f"{kind} - {songs_count} videos"
        if index is None and key is None
        else f"{songs_count} videos"
    )

    # ---- dialog -------------------------------------------------------------
    title = ft.Row(
        controls=[
            (
                ft.Column(
                    controls=[
                        ft.Text(
                            heading,
                            style=ft.TextStyle(size=16, weight=ft.FontWeight.W_400),
                        ),
                        ft.Text(
                            subtitle,
                            style=ft.TextStyle(
                                size=12, weight=ft.FontWeight.W_500, color=fg_color
                            ),
                        ),
                    ],
                    spacing=0,
                )
                if data
                else ft.Container()
            ),
            ft.IconButton(
                icon=ft.Icon(
                    icon=ft.Icons.ARROW_BACK if is_nested else ft.CupertinoIcons.XMARK,
                    size=18,
                    color="white",
                ),
                padding=ft.Padding.all(0),
                visual_density=ft.VisualDensity.COMPACT,
                on_click=go_back,
            ),
        ],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        expand=True,
    )

    content = ft.Container(
        width=960,
        content=ft.Column(
            tight=True,
            spacing=0,
            controls=(
                [
                    ft.Container(content=database_titles, padding=ft.Padding(right=10)),
                    ft.Divider(height=1, thickness=1),
                    ft.Container(height=10),
                    ft.ListView(
                        controls=rows,
                        expand=True,
                        spacing=10,
                    ),
                ]
                if download
                else []
            ),
        ),
    )

    dialog = ft.AlertDialog(
        modal=True,
        bgcolor=bg_overlay_color,
        inset_padding=ft.Padding(top=20, left=20, right=20, bottom=0),
        content_padding=ft.Padding(top=20, left=20, right=10, bottom=20),
        adaptive=True,
        shape=ft.RoundedRectangleBorder(
            radius=10, side=ft.BorderSide(width=2, color=fg_color)
        ),
        on_dismiss=dismiss,
        actions_padding=ft.Padding.all(0),
        open=show,
        title=title,
        content=content,
    )

    ft.use_dialog(dialog if show else None)

    return ft.Container()
