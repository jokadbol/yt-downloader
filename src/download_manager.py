import time
from datetime import datetime, timezone, timedelta
import queue
import itertools
from download import Download
from pathlib import Path
import os
import json
import tempfile
import copy
import uuid
from utils import get_available_folder, sanitize_filename
from download_engine import DownloadEngine

APP_DATA_DIR = Path(os.environ["LOCALAPPDATA"]) / "yt-downloader"
DOWNLOADS_FILE = APP_DATA_DIR / "downloads"
DOWNLOADS_BACKUP = APP_DATA_DIR / "downloads.bak"


class DownloadManager:
    VERSION = 1

    LIVE_STATUSES = {"initializing", "downloading", "processing"}
    STOPPED_STATUSES = {"paused", "cancelled", "failed", "downloaded"}

    # Request priorities (lower number is processed first)
    ADD_PRIORITY = 0
    NORMAL_PRIORITY = 1
    UPDATE_PRIORITY = 2

    # For removing downloads
    FLAT_LISTS = {
        "playlist": ("songs",),
        "artist": ("singles", "videos"),
        "channel": ("shorts", "videos"),
    }
    CONTAINER_LISTS = {"artist": "albums", "channel": "playlists"}

    def __init__(self, run_thread, on_update=None, max_workers: int = 1):
        self.downloads: list[Download] = []
        self.on_update = on_update

        # Create the application storage directory
        APP_DATA_DIR.mkdir(parents=True, exist_ok=True)

        # Engines management
        self.ffmpeg_dir = Path(__file__).resolve().parent / "bin"
        self.max_workers = max_workers
        self.engines = {}
        self.engine_retries = {}

        self.requests = queue.PriorityQueue()
        self._seq = itertools.count()  # tie-breaker: keeps FIFO order per priority
        self.running = False
        self.running_engines = False
        self.run_thread = run_thread

        self.settled = set()
        self.preempted = set()
        self._load()  # Load downloads from local database

    def _submit(self, action, args, priority=NORMAL_PRIORITY):
        return self.requests.put((priority, next(self._seq), action, args))

    def _process_requests(self):
        while self.running:
            try:
                _, _, action, args = self.requests.get(timeout=0.5)
            except queue.Empty:
                continue

            preempt = False

            try:
                temp_downloads = copy.deepcopy(self.downloads)

                if action == "add_download":
                    download: Download = args

                    download.data = self._assign_queue(
                        download.download_path,
                        download.data,
                        self._get_latest_queue(),
                    )

                    while any(d.id == download.id for d in temp_downloads):
                        download.id = uuid.uuid4().hex

                    temp_downloads.append(download)

                elif action == "remove_download":
                    _queues = args if isinstance(args, list) else [args]
                    target_download = None

                    for download in temp_downloads:
                        if any(
                            item["queue"] in _queues
                            for item in self._iter_queue_values(download.data)
                        ):
                            target_download = download
                            break

                    if target_download:
                        data = target_download.data

                        for _queue in _queues:
                            engine = self.engines.get(_queue)
                            if engine:
                                engine.cancel()

                        if data.get("type") == "video":
                            temp_downloads = [
                                d for d in temp_downloads if d.id != target_download.id
                            ]
                        else:
                            should_remove = False

                            for _queue in _queues:
                                if self._remove_leaf(data, _queue):
                                    should_remove = True

                            if should_remove:
                                temp_downloads = [
                                    d
                                    for d in temp_downloads
                                    if d.id != target_download.id
                                ]

                elif action == "pause_download":
                    _queues = args if isinstance(args, list) else [args]

                    for _queue in _queues:
                        for download in temp_downloads:
                            for item in self._iter_queue_values(download.data):
                                if _queue == item["queue"]:
                                    item["status"] = "paused"

                elif action == "resume_download" or action == "retry_download":
                    _queues = args if isinstance(args, list) else [args]

                    for _queue in _queues:
                        for download in temp_downloads:
                            for item in self._iter_queue_values(download.data):
                                if _queue == item["queue"]:
                                    item["status"] = "pending"
                                    item.pop("error", None)

                elif action == "update_download":
                    download_id, changes = args

                    download = next(
                        (d for d in temp_downloads if d.id == download_id),
                        None,
                    )

                    if download:
                        path = changes.pop("path", None)
                        target = download.data
                        for key in path or ():
                            target = target[key]

                        new_status = changes.get("status")

                        if (
                            new_status in self.LIVE_STATUSES
                            and target.get("status") in self.STOPPED_STATUSES
                        ):
                            print(
                                f"DROPPED {new_status!r}, current={target.get('status')!r}"
                            )
                        else:
                            target.update(changes)

                elif action == "download_now":
                    _queues = args if isinstance(args, list) else [args]

                    for _queue in _queues:
                        if _queue not in self.engines:
                            top = max(
                                (
                                    i.get("priority", 0)
                                    for d in temp_downloads
                                    for i in self._iter_queue_values(d.data)
                                ),
                                default=0,
                            )

                            for download in temp_downloads:
                                for item in self._iter_queue_values(download.data):
                                    if (
                                        item["queue"] == _queue
                                        and item.get("status") != "downloaded"
                                    ):
                                        item["priority"] = top + 1
                                        item["status"] = "pending"
                                        item.pop("error", None)

                                        self.settled.discard(_queue)
                                        preempt = True

                self._save_data(temp_downloads)
                self.downloads = sorted(
                    temp_downloads,
                    key=lambda download: download.created_at,
                    reverse=True,
                )

                if preempt:
                    self._preempt_lowest()

            finally:
                self.notify()
                self.requests.task_done()
                self.start_engines()

    def start(self):
        if not self.running:
            self.running = True
            self.run_thread(self._process_requests)

    def start_engines(self):
        if not self.running_engines:
            self.running_engines = True
            self.run_thread(self._run_engines)

    def add_download(self, download: Download):
        return self._submit("add_download", download, self.ADD_PRIORITY)

    def update_download(self, download_id, **changes):
        return self._submit(
            "update_download", (download_id, changes), self.UPDATE_PRIORITY
        )

    def remove_download(self, queue):
        return self._submit("remove_download", queue)

    def pause_download(self, queue):
        queues = queue if isinstance(queue, list) else [queue]
        pending = []

        for item in queues:
            self.settled.add(item)

            engine = self.engines.get(item)
            if engine:
                engine.is_stopping = True
                engine.pause()
            else:
                pending.append(item)

        if pending:
            return self._submit("pause_download", pending)

    def resume_download(self, queue):
        queues = queue if isinstance(queue, list) else [queue]
        for item in queues:
            self.settled.discard(item)

        return self._submit("resume_download", queue)

    def retry_download(self, queue):
        queues = queue if isinstance(queue, list) else [queue]
        for item in queues:
            self.settled.discard(item)

        return self._submit("retry_download", queue)

    def download_now(self, queue):
        return self._submit("download_now", queue)

    def _remove_leaf(self, data, _queue) -> bool:
        """Remove the item with this queue and prune anything left empty.
        Returns True if the download has no items left."""
        kind = data.get("type")
        flat_keys = self.FLAT_LISTS.get(kind, ())
        container_key = self.CONTAINER_LISTS.get(kind)

        # Flat lists: songs / singles / videos / shorts
        for key in flat_keys:
            items = data.get(key)
            if items is None:
                continue
            items[:] = [i for i in items if i.get("queue") != _queue]
            if not items:
                del data[key]  # drop just this field

        # Containers: albums / playlists, each holding a "songs" list
        if container_key and container_key in data:
            for container in data[container_key]:
                container["songs"] = [
                    s for s in container.get("songs", []) if s.get("queue") != _queue
                ]

            # Drop empty albums/playlists, then the field itself if none remain
            data[container_key] = [c for c in data[container_key] if c["songs"]]
            if not data[container_key]:
                del data[container_key]

        remaining_keys = (*flat_keys, container_key) if container_key else flat_keys
        return not any(data.get(k) for k in remaining_keys)

    def _serialize(self, downloads: list[Download]):
        return {
            "version": self.VERSION,
            "downloads": [download.to_dict() for download in downloads],
        }

    def _load(self):
        download_file = None

        if DOWNLOADS_FILE.exists():
            download_file = DOWNLOADS_FILE

        else:
            if DOWNLOADS_BACKUP.exists():
                download_file = DOWNLOADS_BACKUP

        if not download_file:
            return

        try:
            loaded_downloads = self._read_file(download_file)

        except Exception:
            print("Downloads database corrupted")
            return

        self.downloads = sorted(
            loaded_downloads, key=lambda download: download.created_at, reverse=True
        )
        self.notify()

        self.start_engines()

    def _save_data(self, downloads):
        """
        Save a new version of the download collection.

        First validate the new data, then back up the previous
        database, and finally atomically replace the primary file.
        """

        data = self._serialize(downloads)

        # Check that all values can actually be serialized to JSON
        serialized = json.dumps(
            data,
            indent=2,
            ensure_ascii=False,
        )

        # Check that the serialized result can be read back
        json.loads(serialized)

        # Preserve the previous valid database
        self._create_backup()

        # Write the new database atomically
        self.write_json_atomic(DOWNLOADS_FILE, data)

    def _read_file(self, path: Path):
        """
        Read and validate a downloads file.

        Invalid structures, versions, or records raise
        exceptions instead of silently returning empty data.
        """

        data = json.loads(path.read_text(encoding="utf-8"))

        if not isinstance(data, dict):
            raise ValueError("Invalid database structure")

        if data.get("version") != self.VERSION:
            raise ValueError("Unsupported database version")

        items = data.get("downloads")

        if not isinstance(items, list):
            raise ValueError("Invalid downloads collection")

        downloads = []

        for item in items:

            if not isinstance(item, dict):
                raise ValueError("Invalid download record")

            downloads.append(Download.from_dict(item))

        return downloads

    def _create_backup(self):
        """
        Preserve the current valid database before replacing it.

        The backup is also written atomically so an interrupted
        backup operation cannot leave a partially copied backup.
        """

        if not DOWNLOADS_FILE.exists():
            return

        # Verify that the current primary file is valid
        self._read_file(DOWNLOADS_FILE)

        # Read its original bytes
        contents = DOWNLOADS_FILE.read_bytes()

        # Write a temporary backup and replace the old backup
        temp_path = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=APP_DATA_DIR,
                prefix="downloads.bak.",
                suffix=".tmp",
                delete=False,
            ) as file:

                temp_path = Path(file.name)

                file.write(contents)
                file.flush()
                os.fsync(file.fileno())

            os.replace(temp_path, DOWNLOADS_BACKUP)

        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def notify(self):
        if self.on_update:
            self.on_update()

    def _iter_queue_values(self, data):
        if isinstance(data, dict):
            if "queue" in data:
                yield data

            for value in data.values():
                yield from self._iter_queue_values(value)

        elif isinstance(data, list):
            for item in data:
                yield from self._iter_queue_values(item)

    def _get_latest_queue(self):
        latest = None

        for download in self.downloads:
            for item in self._iter_queue_values(download.data):
                queue = item["queue"]

                if latest is None or queue > latest:
                    latest = queue

        return latest

    def _assign_queue(self, output_dir: str, data, latest=None):
        reserved = set()
        data = self._remove_unselected(data)

        if latest is None:
            latest = datetime.now(timezone.utc)
        elif isinstance(latest, str):
            latest = datetime.fromisoformat(latest) + timedelta(microseconds=1)

        if data.get("type") == "video":
            data["queue"] = latest.isoformat()
            data["status"] = "pending"
            data["output_dir"] = output_dir

        elif data.get("type") == "playlist":
            playlist_dir = get_available_folder(
                Path(output_dir) / sanitize_filename(data.get("title")),
                reserved,
            )

            for song in data.get("songs", []):
                latest += timedelta(microseconds=1)
                song["queue"] = latest.isoformat()
                song["status"] = "pending"
                song["output_dir"] = str(playlist_dir)

        elif data.get("type") == "artist":
            artist_dir = get_available_folder(
                Path(output_dir) / sanitize_filename(data.get("name")),
                reserved,
            )

            for album in data.get("albums", []):
                album_dir = get_available_folder(
                    artist_dir / "Albums" / sanitize_filename(album.get("title")),
                    reserved,
                )

                for song in album.get("songs", []):
                    latest += timedelta(microseconds=1)
                    song["queue"] = latest.isoformat()
                    song["status"] = "pending"
                    song["output_dir"] = str(album_dir)

            for song in data.get("singles", []):
                latest += timedelta(microseconds=1)
                song["queue"] = latest.isoformat()
                song["status"] = "pending"
                song["output_dir"] = str(artist_dir / "Singles")

            for video in data.get("videos", []):
                latest += timedelta(microseconds=1)
                video["queue"] = latest.isoformat()
                video["status"] = "pending"
                video["output_dir"] = str(artist_dir / "Music Videos")

        elif data.get("type") == "channel":
            channel_dir = get_available_folder(
                Path(output_dir) / sanitize_filename(data.get("name")),
                reserved,
            )

            for playlist in data.get("playlists", []):
                playlist_dir = get_available_folder(
                    channel_dir
                    / "Playlists"
                    / sanitize_filename(playlist.get("title")),
                    reserved,
                )

                for song in playlist.get("songs", []):
                    latest += timedelta(microseconds=1)
                    song["queue"] = latest.isoformat()
                    song["status"] = "pending"
                    song["output_dir"] = str(playlist_dir)

            for song in data.get("shorts", []):
                latest += timedelta(microseconds=1)
                song["queue"] = latest.isoformat()
                song["status"] = "pending"
                song["output_dir"] = str(channel_dir / "Shorts")

            for video in data.get("videos", []):
                latest += timedelta(microseconds=1)
                video["queue"] = latest.isoformat()
                video["status"] = "pending"
                video["output_dir"] = str(channel_dir / "Videos")

        return data

    def _remove_unselected(self, data):
        if isinstance(data, dict):
            if data.get("selected") is False:
                return None

            for key, value in list(data.items()):
                if isinstance(value, list):
                    data[key] = [
                        item
                        for item in (self._remove_unselected(item) for item in value)
                        if item is not None
                    ]

                elif isinstance(value, dict):
                    data[key] = self._remove_unselected(value)

            return data

        elif isinstance(data, list):
            return [
                item
                for item in (DownloadManager._remove_unselected(item) for item in data)
                if item is not None
            ]

        return data

    def write_json_atomic(self, path: Path, data):
        """
        Write JSON safely using a unique temporary file.

        The original file is only replaced after the new
        JSON has been completely written and flushed.
        """

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        temp_path = None

        try:
            # Create a unique temporary file in the same directory.
            # This prevents different writers from sharing one temp file.
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f"{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as file:

                temp_path = Path(file.name)

                # Serialize and write the data
                json.dump(
                    data,
                    file,
                    indent=2,
                    ensure_ascii=False,
                )

                # Flush Python's buffer into the operating system
                file.flush()

                # Request that the file contents are flushed to storage
                os.fsync(file.fileno())

            # Replace the destination only after writing succeeds
            os.replace(temp_path, path)

        finally:
            # Remove the temporary file if anything went wrong.
            # After a successful replacement, it no longer exists.
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def _fill_engines(self):
        while len(self.engines) < self.max_workers:
            item = self._get_next_queue_item(exclude_ids=set(self.engines))

            if item is None:
                break

            id = item["id"]
            url = f"https://www.youtube.com/watch?v={id}"
            output_dir = Path(item["output_dir"])
            queue_value = item["queue"]
            safe_queue_value = queue_value.replace(":", "-")
            engine = DownloadEngine(
                ffmpeg_dir=self.ffmpeg_dir, run_thread=self.run_thread
            )

            engine.data = {
                "download_id": item["download_id"],
                "path": item["path"],
                "priority": item.get("priority", 0),
                "_progress_files": {},
            }

            progress_hook = self._make_progress_hook(engine)

            self.update_download(
                download_id=item["download_id"],
                path=item["path"],
                status="initializing",
            )

            self.engines[item["queue"]] = engine

            engine.start(
                url=url,
                video_id=safe_queue_value,
                output_dir=output_dir,
                download_format=item["format"],
                download_quality=item["quality"],
                progress_hook=progress_hook,
            )

    def _get_next_queue_item(self, exclude_ids=None):
        earliest = None
        earliest_key = None

        exclude_ids = exclude_ids or set()

        def iterate(data, path=()):
            if isinstance(data, dict):
                if "queue" in data:
                    yield data, path

                for key, value in data.items():
                    yield from iterate(value, path + (key,))

            elif isinstance(data, list):
                for i, value in enumerate(data):
                    yield from iterate(value, path + (i,))

        for download in self.downloads:
            for item, path in iterate(download.data):
                if (
                    item.get("selected")
                    and item.get("queue") not in exclude_ids
                    and item.get("status") in ("downloading", "pending", "initializing")
                    and item.get("queue") not in self.settled
                ):
                    key = (-item.get("priority", 0), item["queue"])
                    if earliest is None or key < earliest_key:
                        earliest_key = key
                        earliest = {
                            **item,
                            "download_id": download.id,
                            "path": path,
                            "format": download.format,
                            "quality": download.quality,
                        }

        return earliest

    def _make_progress_hook(self, engine: DownloadEngine):
        engine.data["_progress_files"] = {}

        def hook(data):
            if engine.is_stopping:
                return

            filename = data.get("filename", "unknown")
            files = engine.data["_progress_files"]

            if data["status"] in ("downloading", "finished"):
                file_data = files.setdefault(
                    filename,
                    {
                        "downloaded_bytes": 0,
                        "total_bytes": None,
                    },
                )

                if data.get("downloaded_bytes") is not None:
                    file_data["downloaded_bytes"] = data["downloaded_bytes"]

                if data.get("total_bytes") is not None:
                    file_data["total_bytes"] = data["total_bytes"]

                downloaded = sum(f["downloaded_bytes"] or 0 for f in files.values())

                total = (
                    sum(f["total_bytes"] for f in files.values())
                    if all(f["total_bytes"] is not None for f in files.values())
                    else None
                )

                engine.data.update(
                    {
                        "downloaded_bytes": downloaded,
                        "total_size": total,
                        "percentage": (downloaded / total * 100 if total else None),
                        "speed": data.get("speed"),
                        "eta": data.get("eta"),
                    }
                )

                if data["status"] == "finished":
                    self.update_download(
                        download_id=engine.data["download_id"],
                        path=engine.data["path"],
                        status="processing",
                        downloaded_bytes=downloaded,
                        total_bytes=total,
                        error=None,
                    )

                else:
                    self.update_download(
                        download_id=engine.data["download_id"],
                        path=engine.data["path"],
                        status="downloading",
                        downloaded_bytes=downloaded,
                        total_bytes=total,
                        error=None,
                    )

        return hook

    def _check_engines(self):
        for queue, engine in list(self.engines.items()):
            engine: DownloadEngine = engine

            status = engine.get_status()

            if status in ("idle", "downloading", "cancelling"):
                continue

            if status == "failed":
                retries = self.engine_retries.get(queue, 0)

                if retries < 3:
                    self.engine_retries[queue] = retries + 1

                    self.update_download(
                        download_id=engine.data["download_id"],
                        path=engine.data["path"],
                        status="pending",
                        error=None,
                    )

                    del self.engines[queue]
                    continue

                self.engine_retries.pop(queue, None)

            if queue in self.preempted:
                self.preempted.discard(queue)

                if status == "paused" and queue not in self.settled:
                    status = "pending"
                else:
                    # The user paused it at the same time, or it finished/failed anyway
                    self.settled.add(queue)

            else:
                self.settled.add(queue)

            self.update_download(
                download_id=engine.data["download_id"],
                path=engine.data["path"],
                status=status,  # "downloaded" | "paused" | "cancelled" | "failed"
                error=engine.error,  # only set when status is "failed"
            )

            del self.engines[queue]

    def _run_engines(self):
        while self.running_engines:
            self._check_engines()
            self._fill_engines()

            if not self.engines and self._get_next_queue_item() is None:
                self.running_engines = False
                break

            time.sleep(1)

    def _preempt_lowest(self):
        if len(self.engines) < self.max_workers:
            return  # free slot, the scheduler picks it up

        candidates = [(q, e) for q, e in self.engines.items() if not e.is_stopping]
        if not candidates:
            return

        lowest = min(e.data.get("priority", 0) for _, e in candidates)
        queue, engine = max(
            (c for c in candidates if c[1].data.get("priority", 0) == lowest),
            key=lambda c: c[0],
        )

        self.preempted.add(queue)
        engine.is_stopping = True
        engine.pause()

    def stop(self):
        self.running = False
        self.running_engines = False
        print("stopped")
