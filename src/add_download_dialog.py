import asyncio
import flet as ft
from config import fg_color, bg_overlay_color, bg_color
from inputs import button, dropdown, download_location
from youtube import (
    validate_url,
    get_video_info,
    get_playlist_info,
    get_channel_info,
    identify_music_artist,
    get_music_artist_info,
)
from background import run_extraction
from utils import get_download_path, format_duration
from download import Download
from download_manager import DownloadManager

W400 = ft.FontWeight.W_400
W500 = ft.FontWeight.W_500
W600 = ft.FontWeight.W_600

VIDEO_QUALITIES = ["Best", "1080p", "720p", "480p", "360p"]

# Steps that are "inside" the preview: the top button is a back arrow there
NESTED_STEPS = {
    "playlist_videos",
    "artist_albums",
    "artist_singles",
    "artist_videos",
    "channel_playlists",
    "channel_shorts",
    "channel_videos",
    "album_videos",
    "channel_playlist_videos",
}
SECTION_TITLES = {
    "artist_albums": "Albums",
    "artist_singles": "Singles",
    "artist_videos": "Videos",
    "channel_playlists": "Playlists",
    "channel_shorts": "Shorts",
    "channel_videos": "Videos",
}
# (data key, step, label name, is a list of containers holding "songs")
ARTIST_SECTIONS = (
    ("albums", "artist_albums", "albums", True),
    ("singles", "artist_singles", "singles", False),
    ("videos", "artist_videos", "videos", False),
)
CHANNEL_SECTIONS = (
    ("playlists", "channel_playlists", "playlists", True),
    ("shorts", "channel_shorts", "shorts", False),
    ("videos", "channel_videos", "videos", False),
)
FETCHERS = {
    "video": (get_video_info, 60),
    "playlist": (get_playlist_info, 300),
}
SELECT_CONFIG = {
    "v_p": (
        "The url contains a video and a playlist, which do you want to download?",
        ("Video", "video"),
        ("Playlist", "playlist"),
    ),
    "select_music": (
        "This url belongs to a musical artist. Do you intend to download their "
        "organized musical catalogue or just the youtube catalogue?",
        ("Music catalogue", True),
        ("Youtube catalogue", False),
    ),
}


def fresh_events():
    return {
        "logs": [],
        "stages": None,
        "current_stage": None,
        "stage_status": "running",
    }


def text(value, size=14, weight=W400, color=None):
    return ft.Text(value, style=ft.TextStyle(size=size, weight=weight, color=color))


def count_selected(items):
    return sum(1 for item in items if item.get("selected"))


def update_path(node, path, fn):
    """Immutable update: copies only the nodes along `path`, shares the rest.
    Replaces the deepcopy of the whole result on every checkbox click."""
    if not path:
        return fn(node)

    head, rest = path[0], path[1:]

    if isinstance(node, list):
        new = list(node)
        new[head] = update_path(node[head], rest, fn)
        return new

    return {**node, head: update_path(node[head], rest, fn)}


def has_selected(data):
    if isinstance(data, dict):
        if data.get("selected") is True:
            return True

        return any(has_selected(value) for value in data.values())

    if isinstance(data, (list, tuple)):
        return any(has_selected(item) for item in data)

    return False


@ft.component
def add_dialog(show: bool, set_show, download_manager: DownloadManager):
    step, set_step = ft.use_state("add")
    url, set_url = ft.use_state("")
    error, set_error = ft.use_state(None)
    url_type, set_url_type = ft.use_state(None)
    fetch_res, set_fetch_res = ft.use_state(None)
    events, set_events = ft.use_state(fresh_events())
    is_music, set_is_music = ft.use_state(None)
    artist_id, set_artist_id = ft.use_state(None)
    playlist_path, set_playlist_path = ft.use_state([])

    # Scroll bookkeeping lives in a mutable holder instead of state: writing it on
    # every scroll event no longer re-renders the whole dialog, and the ref is
    # stable across renders. Only the first dict passed to use_state is kept.
    holder, _ = ft.use_state(
        {"offset": 0.0, "initial": 0.0, "ref": ft.Ref[ft.ListView]()}
    )

    download_format, set_download_format = ft.use_state("Video")
    download_quality, set_download_quality = ft.use_state("Best")
    download_path, set_download_path = ft.use_state(get_download_path())
    is_adding_download, set_is_adding_download = ft.use_state(False)

    # ------------------------------------------------------------------ helpers
    def reset_to_add(message=None):
        set_error(message)
        set_step("add")
        set_url_type(None)
        set_fetch_res(None)
        set_is_music(None)

    async def scroll_list(offset):
        lst = holder["ref"].current
        if lst is None:
            return
        try:
            await lst.scroll_to(offset=offset)
        except Exception:
            pass  # list not mounted (yet); nothing to restore

    # ------------------------------------------------------------------ actions
    async def dismiss(e):
        if step in NESTED_STEPS and step not in (
            "album_videos",
            "channel_playlist_videos",
        ):
            set_step("preview")

        elif step in ("album_videos", "channel_playlist_videos"):
            back_key = "albums" if step == "album_videos" else "playlists"
            back_step = (
                "artist_albums" if step == "album_videos" else "channel_playlists"
            )
            set_playlist_path([back_key])
            set_step(back_step)
            await asyncio.sleep(0.05)
            await scroll_list(holder["initial"])

        else:
            set_show(False)
            set_step("add")
            set_url("")
            set_error(None)
            set_url_type(None)
            set_fetch_res(None)
            set_events(fresh_events())
            set_is_music(None)

    async def add_download(e):
        if is_adding_download:
            return

        download = Download(
            format=download_format,
            quality=download_quality,
            download_path=download_path,
            data=fetch_res,
        )

        set_is_adding_download(True)

        try:
            download_manager.add_download(download)
            await dismiss(e)

        except Exception as ex:
            print("Failed to add download", ex)
            reset_to_add("Failed to add download")

        finally:
            set_is_adding_download(False)

    def handle_event(event):
        event_type = event["type"]
        data = event.get("data", {})

        def update(previous):
            updated = previous.copy()

            if event_type == "log":
                updated["logs"] = (previous["logs"] + [data])[-500:]

            elif event_type in ("stages", "stage"):
                updated["stages"] = data["stages"]
                updated["current_stage"] = data["current"]
                if event_type == "stage":
                    updated["stage_status"] = data["status"]

            return updated

        set_events(update)

    async def fetch_preview(func, arg, timeout):
        set_events(fresh_events())

        try:
            info = await run_extraction(func, arg, handle_event, timeout)
            set_fetch_res(info)
            set_step("preview")

        except asyncio.TimeoutError:
            reset_to_add("The request timed out. Please try again.")

        except Exception as ex:
            print(f"Extraction failed: {ex}")
            reset_to_add(f"Could not retrieve information: {ex}")

    async def is_channel_music():
        set_events(fresh_events())

        try:
            info = await run_extraction(
                identify_music_artist, url.strip(), handle_event, 120
            )

            if info["res"] == "artist":
                set_step("select_music")
                set_artist_id(info["channel_id"])
            else:
                set_is_music(False)
                set_step("fetch_info")
                asyncio.create_task(fetch_preview(get_channel_info, url.strip(), 900))

        except asyncio.TimeoutError:
            reset_to_add("The request timed out. Please try again.")

        except Exception as ex:
            reset_to_add(f"Could not retrieve information: {ex}")

    def get_url_type(e):
        video_url = url.strip()
        result = validate_url(video_url)
        set_error(None)

        if result == "invalid":
            set_error("The URL is invalid")
            return

        if result == "video_and_playlist":
            set_step("v_p")
            return

        set_url_type(result)
        set_step("fetch_info")

        if result in FETCHERS:
            func, timeout = FETCHERS[result]
            asyncio.create_task(fetch_preview(func, video_url, timeout))
        elif result == "artist":
            asyncio.create_task(is_channel_music())

    def on_select(value):
        if step == "v_p":
            set_url_type(value)
            set_step("fetch_info")
            func, timeout = FETCHERS[value]
            asyncio.create_task(fetch_preview(func, url.strip(), timeout))

        elif step == "select_music":
            set_is_music(value)
            set_step("fetch_info")

            if value:
                asyncio.create_task(
                    fetch_preview(get_music_artist_info, artist_id, 12000)
                )
            else:
                asyncio.create_task(fetch_preview(get_channel_info, url.strip(), 900))

    def on_scroll(e):
        holder["offset"] = e.pixels  # no re-render

    def on_album_click(index, key):
        holder["initial"] = holder["offset"]
        set_playlist_path([key, index, "songs"])
        set_step("album_videos" if key == "albums" else "channel_playlist_videos")
        asyncio.create_task(scroll_list(0.0))

    # ---------------------------------------------------------------------- UI
    def events_heading():
        if url_type == "video":
            return "Extracting video information"
        if url_type == "playlist":
            return "Extracting playist information"
        if is_music is None:
            return "Analyzing URL"
        if is_music is False:
            return "Extracting Channel information"
        return "Extracting Music Catalogue information"

    def stage_row(stage):
        status = stage["status"]
        completed = status == "completed"

        if status == "running":
            icon = ft.CupertinoActivityIndicator(color=ft.Colors.GREEN, radius=6)
        else:
            icon = ft.RadioGroup(
                value="selected" if completed else None,
                content=ft.Radio(
                    value="selected",
                    disabled=True,
                    fill_color=fg_color if completed else ft.Colors.WHITE,
                    height=12,
                    width=12,
                ),
            )

        return ft.Row(
            [
                ft.Container(
                    content=icon,
                    width=24,
                    height=24,
                    alignment=ft.Alignment.CENTER,
                    padding=0,
                    margin=0,
                ),
                ft.Text(
                    stage["label"],
                    size=12,
                    color=(
                        fg_color
                        if completed
                        else ft.Colors.GREEN if status == "running" else ft.Colors.WHITE
                    ),
                ),
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def log_row(log):
        return ft.Row(
            [
                ft.Text(
                    log["source"],
                    color=fg_color if log["source"] == "yt-dlp" else ft.Colors.GREEN,
                    size=12,
                ),
                ft.Container(
                    content=ft.Text(log["message"], size=12, selectable=True),
                    expand=True,
                ),
            ],
            vertical_alignment=ft.CrossAxisAlignment.START,
        )

    def events_ui():
        return ft.Column(
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.CENTER,
                    controls=[
                        text(events_heading()),
                        ft.CupertinoActivityIndicator(color=fg_color, radius=10),
                    ],
                ),
                (
                    ft.ListView(
                        controls=[stage_row(s) for s in events["stages"]],
                        spacing=0,
                        padding=0,
                        expand=True,
                    )
                    if events.get("stages")
                    else ft.Container()
                ),
                ft.Container(
                    content=ft.ListView(
                        controls=[log_row(log) for log in events["logs"]],
                        auto_scroll=True,
                        spacing=0,
                        padding=0,
                    ),
                    bgcolor=bg_color,
                    border=ft.Border.all(width=1, color=fg_color),
                    border_radius=10,
                    padding=ft.Padding(top=0, left=5, right=5, bottom=0),
                    width=960,
                    height=100,
                ),
            ]
        )

    def select_ui():
        message, (left_title, left_value), (right_title, right_value) = SELECT_CONFIG[
            step
        ]

        return ft.Column(
            controls=[
                ft.Container(content=text(message), alignment=ft.Alignment.CENTER),
                ft.Container(height=20),
                ft.Row(
                    alignment=ft.MainAxisAlignment.CENTER,
                    controls=[
                        button(
                            title=left_title, on_click=lambda e: on_select(left_value)
                        ),
                        ft.Container(width=20),
                        button(
                            title=right_title, on_click=lambda e: on_select(right_value)
                        ),
                    ],
                ),
            ]
        )

    def section_row(label, key, target_step, has_items):
        return ft.Row(
            controls=[
                text(label, color=fg_color),
                (
                    button(
                        title="View more",
                        on_click=lambda e: (
                            set_playlist_path([key]),
                            set_step(target_step),
                        ),
                    )
                    if has_items
                    else ft.Container()
                ),
            ],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        )

    def collection_preview():
        res = fetch_res or {}
        sections = ARTIST_SECTIONS if is_music else CHANNEL_SECTIONS

        total = 0
        total_selected = 0
        rows = []

        for key, target_step, name, is_container in sections:
            items = res.get(key, [])

            if is_container:
                videos = sum(len(c.get("songs", [])) for c in items)
                selected_videos = sum(count_selected(c.get("songs", [])) for c in items)
                label = (
                    f"Selected {name} ({count_selected(items)}) "
                    f"- videos ({selected_videos})"
                )
                total += videos
                total_selected += selected_videos
            else:
                selected = count_selected(items)
                label = f"Selected {name} ({selected})"
                total += len(items)
                total_selected += selected

            if rows:
                rows.append(ft.Container(height=5))
            rows.append(section_row(label, key, target_step, len(items) > 0))

        return [
            text(
                f"{'Artist' if is_music else 'Channel'} - {res.get('name', '')}",
                size=16,
            ),
            text(f"{total} videos", size=12, color=fg_color),
            ft.Container(height=10),
            *rows,
            ft.Container(height=10),
            text(
                f"Total selected videos ({total_selected})", weight=W500, color=fg_color
            ),
        ]

    def preview_ui():
        res = fetch_res or {}

        if url_type == "video":
            controls = [
                ft.Row(
                    controls=[
                        ft.Image(
                            src=res.get("thumbnail") or "",
                            width=100,
                            height=56,
                            fit=ft.BoxFit.CONTAIN,
                            visible=bool(res.get("thumbnail")),
                        ),
                        ft.Container(width=5),
                        ft.Column(
                            controls=[
                                text(res.get("title", ""), weight=W600),
                                text(
                                    format_duration(res.get("duration")) if res else "",
                                    size=12,
                                ),
                            ],
                            expand=True,
                            expand_loose=True,
                            spacing=2,
                        ),
                    ]
                )
            ]

        elif url_type == "playlist":
            controls = [
                text(f"Playlist - {res.get('title', '')}", size=16),
                text(f"{res.get('count', '')} videos", size=12, color=fg_color),
                ft.Container(height=10),
                ft.Row(
                    controls=[
                        text(
                            f"Selected videos ({count_selected(res.get('songs', []))})",
                            color=fg_color,
                        ),
                        button(
                            title="View more",
                            on_click=lambda e: (
                                set_playlist_path(["songs"]),
                                set_step("playlist_videos"),
                            ),
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
            ]

        else:
            controls = collection_preview()

        return ft.Column(controls=controls, spacing=0)

    def preview_list():
        # Always remember the newest state, so handlers never work from a stale copy
        holder["fetch_res"] = fetch_res

        # Resolve the list at the current path
        items = fetch_res
        for key in playlist_path:
            items = items[key]

        is_container_list = playlist_path in (["albums"], ["playlists"])
        nested_in_container = (
            len(playlist_path) >= 3
            and playlist_path[0] in ("albums", "playlists")
            and playlist_path[2] == "songs"
        )

        def commit(updated):
            # Update the latest state immediately, before the next render happens
            holder["fetch_res"] = updated
            set_fetch_res(updated)

        def toggle_container(container, selected):
            return {
                **container,
                "selected": selected,
                "songs": [
                    {**song, "selected": selected}
                    for song in container.get("songs", [])
                ],
            }

        def set_selected(target_ids, selected):
            """Select or deselect the given ids, or every item when target_ids is None."""

            # Always start from the latest state, never from the render-time copy
            current = holder["fetch_res"]

            def matches(item):
                return target_ids is None or item["id"] in target_ids

            if is_container_list:
                # Selecting an album/playlist applies to every song in it
                updated = update_path(
                    current,
                    playlist_path,
                    lambda lst: [
                        toggle_container(c, selected) if matches(c) else c for c in lst
                    ],
                )

            else:
                updated = update_path(
                    current,
                    playlist_path,
                    lambda lst: [
                        {**s, "selected": selected} if matches(s) else s for s in lst
                    ],
                )

                if nested_in_container:
                    # Recalculate the parent album/playlist selection
                    updated = update_path(
                        updated,
                        playlist_path[:2],
                        lambda container: {
                            **container,
                            "selected": any(
                                s.get("selected", False) for s in container["songs"]
                            ),
                        },
                    )

            commit(updated)

        def on_selection_change(item_id, selected):
            set_selected({item_id}, selected)

        def on_select_all_change(selected):
            set_selected(None, selected)

        all_selected = bool(items) and all(i.get("selected", False) for i in items)

        def item_row(index, item):
            item_id = item["id"]

            if is_container_list:
                subtitle = f"Selected videos ({count_selected(item.get('songs', []))})"
            else:
                subtitle = format_duration(item.get("duration"))

            return ft.Container(
                content=ft.Row(
                    controls=[
                        ft.Container(
                            width=24,
                            content=ft.Checkbox(
                                value=item.get("selected", False),
                                fill_color={
                                    ft.ControlState.SELECTED: fg_color,
                                    ft.ControlState.DEFAULT: ft.Colors.TRANSPARENT,
                                },
                                on_change=lambda e, item_id=item_id: on_selection_change(
                                    item_id, e.control.value
                                ),
                            ),
                        ),
                        ft.Image(
                            src=item.get("thumbnail"),
                            width=100,
                            height=56,
                            fit=ft.BoxFit.CONTAIN,
                        ),
                        ft.Container(width=5),
                        ft.Column(
                            controls=[
                                text(item.get("title"), weight=W600),
                                text(subtitle, size=12, color=fg_color),
                            ],
                            expand=True,
                            spacing=0,
                        ),
                        (
                            button(
                                title="View more",
                                on_click=lambda e, index=index, key=playlist_path[
                                    0
                                ]: on_album_click(index, key),
                            )
                            if is_container_list
                            else ft.Container()
                        ),
                    ],
                ),
                padding=ft.Padding(right=15),
            )

        return ft.Column(
            spacing=5,
            expand=True,
            expand_loose=True,
            controls=[
                ft.Row(
                    controls=[
                        ft.Checkbox(
                            value=all_selected,
                            fill_color={
                                ft.ControlState.SELECTED: fg_color,
                                ft.ControlState.DEFAULT: ft.Colors.TRANSPARENT,
                            },
                            on_change=lambda e: on_select_all_change(e.control.value),
                        ),
                        text(
                            f"Selected ({count_selected(items)})",
                            size=12,
                            color=fg_color,
                        ),
                    ]
                ),
                ft.Container(
                    # ListView builds rows lazily, so long lists (100+ videos)
                    # no longer render every row up front like the old Column did
                    content=ft.ListView(
                        controls=[item_row(i, item) for i, item in enumerate(items)],
                        spacing=12,
                        padding=0,
                        expand=True,
                        ref=holder["ref"],
                        on_scroll=on_scroll,
                        scroll_interval=100,
                    ),
                    bgcolor=bg_color,
                    border=ft.Border.all(width=1, color=fg_color),
                    border_radius=10,
                    padding=ft.Padding(top=10, left=5, right=5),
                    width=960,
                    min_height=100,
                    expand=True,
                ),
            ],
        )

    def content():
        if step == "add":
            return [
                ft.Container(height=10),
                ft.TextField(
                    error=error,
                    label="Enter YouTube URL",
                    hint_text="Paste a video/playlist/artist URL",
                    value=url,
                    on_change=lambda e: set_url(e.control.value),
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
                        size=14, weight=W400, color=ft.Colors.WHITE
                    ),
                    label_style=ft.TextStyle(size=14, weight=W400, color=fg_color),
                    hint_style=ft.TextStyle(size=14, weight=W400),
                    autofocus=True,
                    error_style=ft.TextStyle(size=12, weight=W400),
                ),
                ft.Container(height=20),
                ft.Row(
                    controls=[
                        button(
                            title="Ok", on_click=get_url_type, disabled=not url.strip()
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.END,
                ),
            ]

        if step in ("v_p", "select_music"):
            return [select_ui()]

        if step == "fetch_info":
            return [events_ui()]

        if step in NESTED_STEPS:
            return [preview_list()]

        def handle_format_select(e):
            set_download_format(e.control.value)
            set_download_quality("Best")

        return [
            preview_ui(),
            ft.Container(height=30),
            ft.Row(
                controls=[
                    dropdown(
                        value=download_format,
                        label="Download format",
                        options=["Video", "Audio"],
                        on_select=handle_format_select,
                    ),
                    ft.Container(width=20),
                    (
                        dropdown(
                            value=download_quality,
                            label="Quality",
                            options=VIDEO_QUALITIES,
                            on_select=lambda e: set_download_quality(e.control.value),
                        )
                        if download_format == "Video"
                        else ft.Container()
                    ),
                ]
            ),
            ft.Container(height=20),
            download_location(
                download_path=download_path, set_download_path=set_download_path
            ),
            ft.Container(height=20),
            ft.Row(
                controls=[
                    button(
                        title="Download",
                        on_click=add_download,
                        disabled=not has_selected(fetch_res or {})
                        or is_adding_download,
                    ),
                ],
                alignment=ft.MainAxisAlignment.END,
            ),
        ]

    def dialog_title():
        res = fetch_res or {}

        if step == "add":
            return "Add download"
        if step == "preview":
            return "New download"
        if step == "playlist_videos":
            return res.get("title", "")
        if step in SECTION_TITLES:
            return f"{res.get('name', '')} - {SECTION_TITLES[step]}"
        if (
            step in ("album_videos", "channel_playlist_videos")
            and len(playlist_path) >= 2
        ):
            try:
                return f"{res[playlist_path[0]][playlist_path[1]]['title']} - Videos"
            except (KeyError, IndexError, TypeError):
                return ""
        return ""

    is_nested = step in NESTED_STEPS

    ft.use_dialog(
        ft.AlertDialog(
            modal=True,
            bgcolor=bg_overlay_color,
            inset_padding=ft.Padding(top=20, left=20, right=20, bottom=0),
            content_padding=ft.Padding.all(20),
            adaptive=True,
            shape=ft.RoundedRectangleBorder(
                radius=10, side=ft.BorderSide(width=2, color=fg_color)
            ),
            title=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                expand=True,
                controls=[
                    text(dialog_title(), size=16),
                    ft.IconButton(
                        icon=ft.Icon(
                            icon=(
                                ft.Icons.ARROW_BACK
                                if is_nested
                                else ft.CupertinoIcons.XMARK
                            ),
                            size=18,
                            color="white",
                        ),
                        padding=ft.Padding.all(0),
                        visual_density=ft.VisualDensity.COMPACT,
                        on_click=dismiss,
                    ),
                ],
            ),
            content=ft.Container(
                width=960,
                content=ft.Column(tight=True, spacing=0, controls=content()),
            ),
            on_dismiss=dismiss,
            actions_padding=ft.Padding.all(0),
        )
        if show
        else None
    )

    # Must return a control so Flet mounts the component and registers its hooks
    return ft.Container()
