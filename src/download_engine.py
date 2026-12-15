import ctypes
import shutil
import time
from pathlib import Path
from threading import Event

from yt_dlp.utils import DownloadError

from ytdlp_process import YtdlpProcess

TEMP_DIR_NAME = ".temp-yt-downloader"


class DownloadPaused(Exception):
    pass


class DownloadCancelled(Exception):
    pass


class MoveFailed(Exception):
    """The finished download could not be moved out of the work folder."""


def _hide_folder(path: Path):
    """Hide a folder on Windows."""
    if not hasattr(ctypes, "windll"):
        return

    attributes = ctypes.windll.kernel32.GetFileAttributesW(str(path))

    if attributes != -1:
        ctypes.windll.kernel32.SetFileAttributesW(str(path), attributes | 0x02)


def _remove_dir(path: Path, attempts: int = 5, delay: float = 0.2):
    """rmtree with retries: on Windows, files can stay locked for a moment
    after the yt-dlp/ffmpeg processes are killed."""
    for _ in range(attempts):
        shutil.rmtree(path, ignore_errors=True)

        if not path.exists():
            return

        time.sleep(delay)


def _remove_if_empty(path: Path):
    try:
        if path.exists() and not any(path.iterdir()):
            path.rmdir()
    except OSError:
        pass


def _move_file(source: Path, destination: Path, attempts: int = 10, delay: float = 0.5):
    """Move a file with retries: on Windows, antivirus or the search indexer
    can hold a freshly written file for a few seconds, which makes the move
    fail with a PermissionError even though the download itself is fine."""
    for attempt in range(attempts):
        try:
            source.replace(destination)
            return
        except OSError:
            if attempt == attempts - 1:
                raise

            time.sleep(delay)


def _format_options(download_format: str, download_quality: str) -> dict:
    """Translate the app's format/quality choices into yt-dlp options.

    download_format:  "Video" or "Audio"
    download_quality: "Best", "1080p", "720p", "480p", "360p" for video;
                      "Best", "96 kbps", "64 kbps" for audio

    Video "Best" means the highest resolution available, capped at 2160p.

    Video  -> .mp4 (H.264 + AAC where YouTube has it) with English subtitles.
    Audio  -> .m4a (AAC).
    """
    kind = download_format.strip().lower()
    quality = download_quality.strip().lower()

    if kind == "video":
        # "Best" is capped at 4K so an 8K upload doesn't produce a huge file
        height = 2160 if quality == "best" else int(quality.rstrip("p"))

        return {
            "format": f"bv*[height<={height}]+ba/b[height<={height}]",
            # Resolution first, then H.264 video and AAC audio, which play on
            # practically every phone and TV. YouTube only has H.264 up to
            # 1080p, so 1440p/2160p fall back to VP9/AV1 (still inside an MP4).
            "format_sort": ["res", "vcodec:h264", "acodec:aac"],
            "merge_output_format": "mp4",
            # Uploader-provided English subtitles only (no auto-generated
            # captions), embedded as a soft track inside the MP4.
            "writesubtitles": True,
            "subtitleslangs": ["en.*"],
            "postprocessors": [
                {"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"},
                {"key": "FFmpegEmbedSubtitle", "already_have_subtitle": False},
            ],
        }

    if kind == "audio":
        # YouTube has no MP3 streams, so the best audio stream is converted.
        # Quality "0" is ffmpeg's highest-quality VBR setting for MP3.
        return {
            "format": "bestaudio/best",
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "0",
                }
            ],
        }

    raise ValueError(f"Unknown download format: {download_format!r}")


class DownloadEngine:

    def __init__(self, ffmpeg_dir: Path, run_thread):
        self.ffmpeg_dir = ffmpeg_dir
        self.run_thread = run_thread
        self.data = {}

        self.cancel_event = Event()
        self.pause_event = Event()

        self._used = False  # Set by start(); never reset, so no second run
        self.running = False  # True only while the download is in progress
        self.runner = None  # The YtdlpProcess of this download
        self.info = None  # yt-dlp info dict of a finished download
        self.error = None  # error message of a failed download
        self.warnings = []  # non-fatal problems of a finished download

        self._outcome = None  # "downloaded" | "paused" | "cancelled" | "failed"
        self.is_stopping = False

    def start(
        self,
        url: str,
        video_id: str,
        output_dir: Path,
        download_format: str,
        download_quality: str,
        progress_hook=None,
    ):
        """Start the download. An engine is single-use: once started it can
        never be started again, whatever the outcome (finished, paused,
        cancelled or failed). Create a new engine to resume or retry."""
        if self._used:
            raise RuntimeError("This engine has already been used; create a new one.")

        self._used = True
        self.running = True

        self.run_thread(
            self.download,
            url,
            video_id,
            output_dir,
            download_format,
            download_quality,
            progress_hook,
        )

    def download(
        self,
        url: str,
        download_id: str,
        output_dir: Path,
        download_format: str,
        download_quality: str,
        progress_hook=None,
    ):
        """Runs in the thread started by start(). It never raises: the result
        is recorded in get_status(), self.error and self.info."""
        options = {
            "ffmpeg_location": str(self.ffmpeg_dir),
            "retries": 20,
            "fragment_retries": 20,
            "continuedl": True,
            "quiet": True,
            "noprogress": True,
        }

        temp_dir = output_dir / TEMP_DIR_NAME
        work_dir = temp_dir / download_id

        try:
            work_dir.mkdir(parents=True, exist_ok=True)  # also creates temp_dir
            _hide_folder(temp_dir)

            options.update(_format_options(download_format, download_quality))
            options["outtmpl"] = str(work_dir / "%(title)s.%(ext)s")

            # yt-dlp and ffmpeg run in a child process; this blocks until it
            # finishes, is cancelled, is paused or fails.
            self.runner = YtdlpProcess(
                cancel_event=self.cancel_event,
                pause_event=self.pause_event,
                cancelled_exc=DownloadCancelled,
                paused_exc=DownloadPaused,
                failed_exc=DownloadError,
            )
            info = self.runner.run(url, options, progress_hook=progress_hook)

            # From here on the download itself is a success. Only a failure to
            # move the main file can turn it into a failure (see MoveFailed).
            self._move_completed_files(work_dir, output_dir)

            _remove_dir(work_dir)
            _remove_if_empty(temp_dir)

            self.info = info
            self._outcome = "downloaded"

        except DownloadPaused:
            # Keep the partial files so the download can be resumed.
            self._outcome = "paused"

        except DownloadCancelled:
            _remove_dir(work_dir)
            _remove_if_empty(temp_dir)
            self._outcome = "cancelled"

        except MoveFailed as e:
            # The download is complete but couldn't be moved. Keep the work
            # folder so a retry reuses the finished file instead of
            # downloading (and saving) the video a second time.
            self.error = str(e)
            self._outcome = "failed"

        except Exception as e:
            _remove_dir(work_dir)
            _remove_if_empty(temp_dir)
            self.error = str(e)
            self._outcome = "failed"

        finally:
            self.running = False

    def cancel(self):
        if not self.running:
            return False

        self.cancel_event.set()

        # Kill yt-dlp and ffmpeg right now. If the process doesn't exist yet,
        # run() sees cancel_event before it starts one.
        runner = self.runner
        if runner is not None:
            runner.cancel()

        return True

    def pause(self):
        if not self.running:
            return False

        self.pause_event.set()

        runner = self.runner
        if runner is not None:
            runner.pause()

        return True

    def discard(self, download_id: str, output_dir: Path):
        """Delete the partial files of a paused download that won't be resumed
        (cancel() only works while a download is running)."""
        if self.running:
            return

        temp_dir = output_dir / TEMP_DIR_NAME
        _remove_dir(temp_dir / download_id)
        _remove_if_empty(temp_dir)

    def get_status(self):
        if self.running:
            return "cancelling" if self.cancel_event.is_set() else "downloading"

        return self._outcome or "idle"

    def close(self):
        self.cancel()

    def _move_completed_files(
        self,
        work_dir: Path,
        output_dir: Path,
    ):
        """Move the finished files out of the work folder.

        The main file (the largest one) must be moved, otherwise MoveFailed is
        raised. Any other leftover (e.g. a subtitle file) that can't be moved is
        only recorded in self.warnings, so it can't fail a finished download.
        """
        # Take the list up front: the folder changes while files are moved.
        sources = sorted(
            (p for p in work_dir.rglob("*") if p.is_file()),
            key=lambda p: p.stat().st_size,
            reverse=True,
        )

        moved_files = []

        for index, source in enumerate(sources):
            # Preserve any subfolder structure
            relative_path = source.relative_to(work_dir)
            destination = output_dir / relative_path

            try:
                destination.parent.mkdir(parents=True, exist_ok=True)

                # Avoid overwriting an existing file
                counter = 1

                while destination.exists():
                    if (
                        destination.suffix.lower() == source.suffix.lower()
                        and destination.stat().st_size == source.stat().st_size
                    ):
                        destination.unlink()
                        break

                    destination = destination.with_name(
                        f"{source.stem} ({counter}){source.suffix}"
                    )
                    counter += 1

                # Move the file
                _move_file(source, destination)

            except OSError as e:
                if index == 0:
                    raise MoveFailed(
                        f"Could not move the finished download {source.name}: {e}"
                    ) from e

                self.warnings.append(f"Could not move {source.name}: {e}")
                continue

            moved_files.append(destination)

        return moved_files
