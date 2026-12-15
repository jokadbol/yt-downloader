"""
ytdlp_process.py - run yt-dlp in its own process so it can be killed instantly.

WHY
---
Cancelling through a yt-dlp progress hook only takes effect the next time the
hook fires, and cancelling your download engine does not stop yt-dlp or the
ffmpeg it launched. Here yt-dlp runs in a separate child process. Cancel and
pause kill that process and every process under it (ffmpeg included), so they
take effect immediately.

REQUIREMENTS
------------
1. Your app's entry point must be guarded, because the child re-imports your
   main script (multiprocessing "spawn"):

       if __name__ == "__main__":
           multiprocessing.freeze_support()   # needed for flet pack / PyInstaller
           ft.run(main)

2. Keep the top level of your main script to imports and definitions only.
3. Call run() from a worker thread (or asyncio.to_thread), never directly on
   the UI thread. It blocks until the download ends.

QUICK START
-----------
    from ytdlp_process import YtdlpProcess

    runner = YtdlpProcess(
        cancel_event=self.cancel_event,      # optional, polled every 0.2 s
        pause_event=self.pause_event,        # optional, polled every 0.2 s
        cancelled_exc=DownloadError,         # optional, your own exception types
        paused_exc=DownloadPaused,
        failed_exc=DownloadError,
    )
    self.runner = runner                     # keep it so cancel/pause can reach it

    info = runner.run(url, options, progress_hook=hook)

    # from any thread (e.g. the cancel button handler):
    self.runner.cancel()                     # kills yt-dlp + ffmpeg now
    self.runner.pause()                      # same, but run() raises paused_exc

    # Setting cancel_event / pause_event also works; run() notices within 0.2 s.

PROGRESS HOOK
-------------
progress_hook(data) is called in the PARENT process, in the thread that called
run(), so it can touch your engine/app state directly. `data` is a dict with
exactly these keys:

    status            "downloading" or "finished" (other statuses are not sent)
    filename          path of the file being downloaded ("unknown" if missing)
    downloaded_bytes  int or None
    total_bytes       int or None
    speed             float (bytes/s) or None
    eta               int (seconds) or None

"downloading" events are throttled to at most one per 0.1 s inside the child.
"finished" events are never dropped. The hook is the only place you need to
translate; its logic does not change.

postprocessor_hook(data) is optional and receives {"status", "postprocessor"}.

OPTIONS
-------
Pass normal yt-dlp options, but:
  * do NOT put progress_hooks / postprocessor_hooks in them (functions cannot
    cross the process boundary; use the hook arguments of run() instead)
  * everything in `options` must be picklable (strings, numbers, lists, dicts)
  * pass paths as str, not Path-with-custom-types (str(path) is safest)

RETURN VALUE AND EXCEPTIONS
---------------------------
run() returns yt-dlp's info dict (made JSON-safe with sanitize_info) and raises:

    cancelled_exc("Download cancelled")  after cancel() / cancel_event
    paused_exc()                         after pause() / pause_event
    failed_exc(message)                  if yt-dlp raised, or the process died

Partial files are left on disk on pause (continuedl=True resumes them from the
.part files when you start a new YtdlpProcess for the same work dir). Cleanup
after cancel or failure is up to the caller, exactly as before.

NOTES
-----
* One instance per download. Do not reuse an instance after run() has ended.
* If you reuse a shared pause_event, clear it before starting the next run.
* Windows kills the tree with `taskkill /F /T`. On macOS/Linux the child makes
  itself a process-group leader and the group is killed with SIGKILL.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import queue
import subprocess
import sys
import threading
import time

_ctx = mp.get_context("spawn")  # required on Windows, safest with Flet everywhere

_POLL_INTERVAL = 0.2  # how often the parent checks cancel/pause and reads events
_PROGRESS_INTERVAL = 0.5  # min seconds between forwarded "downloading" events


class ProcessCancelled(Exception):
    """Default exception raised when the download is cancelled."""


class ProcessPaused(Exception):
    """Default exception raised when the download is paused."""


class ProcessFailed(Exception):
    """Default exception raised when yt-dlp fails or the process dies."""


# --------------------------------------------------------------------------
# Child process
# --------------------------------------------------------------------------


def _ytdlp_worker(url, options, events):
    """Entry point of the child process. Must stay a top-level function."""
    # Windowed/packaged apps can have no stdout/stderr; yt-dlp would crash.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")

    # Become a process-group leader so the parent can kill ffmpeg etc. too.
    if os.name != "nt":
        try:
            os.setsid()
        except OSError:
            pass

    import yt_dlp

    last_sent = 0.0

    def on_progress(d):
        nonlocal last_sent
        status = d.get("status")
        if status not in ("downloading", "finished"):
            return

        now = time.monotonic()
        if status == "downloading" and now - last_sent < _PROGRESS_INTERVAL:
            return
        last_sent = now

        events.put(
            (
                "progress",
                {
                    "status": status,
                    "filename": d.get("filename") or "unknown",
                    "downloaded_bytes": d.get("downloaded_bytes"),
                    "total_bytes": d.get("total_bytes"),
                    "speed": d.get("speed"),
                    "eta": d.get("eta"),
                },
            )
        )

    def on_postprocess(d):
        events.put(
            (
                "postprocess",
                {
                    "status": d.get("status"),
                    "postprocessor": d.get("postprocessor"),
                },
            )
        )

    options = dict(options)
    options["progress_hooks"] = [on_progress]
    options["postprocessor_hooks"] = [on_postprocess]

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
            info = ydl.sanitize_info(info)  # makes the dict picklable
        events.put(("done", info))
    except BaseException as e:  # noqa: BLE001 - report everything to the parent
        events.put(("error", f"{type(e).__name__}: {e}"))


# --------------------------------------------------------------------------
# Parent side
# --------------------------------------------------------------------------


def _kill_tree(proc) -> None:
    """Kill the process and all of its children (ffmpeg, etc.)."""
    pid = proc.pid
    if pid is None:
        return

    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        import signal

        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    # Safety net in case the tree kill missed the main process.
    try:
        proc.kill()
    except Exception:  # noqa: BLE001
        pass


class YtdlpProcess:
    """Runs one yt-dlp download in a child process. See the module docstring."""

    def __init__(
        self,
        cancel_event: threading.Event | None = None,
        pause_event: threading.Event | None = None,
        cancelled_exc: type[Exception] = ProcessCancelled,
        paused_exc: type[Exception] = ProcessPaused,
        failed_exc: type[Exception] = ProcessFailed,
    ):
        self._cancel_event = cancel_event
        self._pause_event = pause_event
        self._cancelled_exc = cancelled_exc
        self._paused_exc = paused_exc
        self._failed_exc = failed_exc

        self._proc = None
        self._cancel_flag = threading.Event()
        self._pause_flag = threading.Event()

    # -- control (safe to call from any thread) ----------------------------

    def cancel(self) -> None:
        """Kill yt-dlp and everything it started. run() raises cancelled_exc."""
        self._cancel_flag.set()
        self._kill()

    def pause(self) -> None:
        """Kill yt-dlp but keep partial files. run() raises paused_exc."""
        self._pause_flag.set()
        self._kill()

    def _kill(self) -> None:
        proc = self._proc
        if proc is not None and proc.is_alive():
            _kill_tree(proc)

    def _cancel_requested(self) -> bool:
        return self._cancel_flag.is_set() or (
            self._cancel_event is not None and self._cancel_event.is_set()
        )

    def _pause_requested(self) -> bool:
        return self._pause_flag.is_set() or (
            self._pause_event is not None and self._pause_event.is_set()
        )

    # -- run ---------------------------------------------------------------

    def run(self, url, options, progress_hook=None, postprocessor_hook=None):
        """Download `url` and block until finished, cancelled, paused or failed.

        Returns the (JSON-safe) yt-dlp info dict.
        """
        if self._proc is not None:
            raise RuntimeError("YtdlpProcess instances are single-use")

        if self._cancel_requested():
            raise self._cancelled_exc("Download cancelled")

        events = _ctx.Queue()
        proc = _ctx.Process(
            target=_ytdlp_worker,
            args=(url, options, events),
            daemon=True,  # dies with the app if Flet closes
        )
        self._proc = proc
        proc.start()

        info = None
        error = None

        def handle(kind, payload):
            nonlocal info, error
            if kind == "progress":
                if progress_hook is not None:
                    progress_hook(payload)
            elif kind == "postprocess":
                if postprocessor_hook is not None:
                    postprocessor_hook(payload)
            elif kind == "done":
                info = payload
            elif kind == "error":
                error = payload

        try:
            while proc.is_alive():
                try:
                    handle(*events.get(timeout=_POLL_INTERVAL))
                except queue.Empty:
                    pass

                if self._cancel_requested() or self._pause_requested():
                    _kill_tree(proc)
                    break

            proc.join(timeout=5)

            if self._cancel_requested():
                raise self._cancelled_exc("Download cancelled")
            if self._pause_requested():
                raise self._paused_exc()

            # Drain events written just before the process exited.
            while True:
                try:
                    handle(*events.get(timeout=0.2))
                except queue.Empty:
                    break
        finally:
            if proc.is_alive():
                _kill_tree(proc)
            try:
                events.close()
            except Exception:  # noqa: BLE001
                pass

        if error:
            raise self._failed_exc(error)
        if info is None:
            raise self._failed_exc("Download process exited unexpectedly")
        return info
