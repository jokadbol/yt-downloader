import os
import sys
import multiprocessing

APP_TITLE = "yt-downloader"
MUTEX_NAME = "Local\\yt-downloader-single-instance"

# Module-level references keep the handles alive for the whole process lifetime
_JOB_HANDLE = None
_MUTEX_HANDLE = None


def _focus_existing_window():
    import win32con
    import win32gui

    hwnd = win32gui.FindWindow(None, APP_TITLE)
    if not hwnd:
        return  # first instance is still starting up, nothing to focus yet

    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    else:
        win32gui.ShowWindow(hwnd, win32con.SW_SHOW)

    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        # Windows sometimes refuses focus changes; flash the taskbar button instead
        win32gui.FlashWindow(hwnd, True)


def _acquire_single_instance():
    import win32api
    import win32event
    import winerror

    handle = win32event.CreateMutex(None, False, MUTEX_NAME)
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        win32api.CloseHandle(handle)
        return None
    return handle


def _create_kill_on_exit_job():
    """Put this process in a job that kills every descendant when it exits."""
    import win32api
    import win32job

    job = win32job.CreateJobObject(None, "")
    info = win32job.QueryInformationJobObject(
        job, win32job.JobObjectExtendedLimitInformation
    )
    info["BasicLimitInformation"][
        "LimitFlags"
    ] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(
        job, win32job.JobObjectExtendedLimitInformation, info
    )
    win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
    return job


def _run_app():
    import flet as ft
    from pathlib import Path
    from config import bg_color
    from app import App

    icon_path = Path(__file__).resolve().parent / "assets" / "icon.ico"

    def before_main(page: ft.Page):
        page.window.width = 960
        page.window.height = 540
        page.window.min_width = 960
        page.window.min_height = 540
        page.title = APP_TITLE

    async def main(page: ft.Page):
        page.window.icon = str(icon_path)
        page.bgcolor = bg_color
        page.render(App)

    ft.run(main, before_main=before_main)


if __name__ == "__main__":
    multiprocessing.freeze_support()

    if multiprocessing.parent_process() is None:
        _MUTEX_HANDLE = _acquire_single_instance()
        if _MUTEX_HANDLE is None:
            _focus_existing_window()
            sys.exit(0)

        try:
            _JOB_HANDLE = _create_kill_on_exit_job()
        except Exception:
            _JOB_HANDLE = None

        try:
            _run_app()
        finally:
            os._exit(0)
