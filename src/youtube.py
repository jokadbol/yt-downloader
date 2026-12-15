import re
from urllib.parse import urlparse, parse_qs, urlsplit, urlunsplit
import yt_dlp
from logs import YTDLPLogger
from ytmusicapi import YTMusic
from concurrent.futures import ThreadPoolExecutor

yt = YTMusic()


def validate_url(url: str) -> str:
    """
    Validates and classifies a YouTube/YouTube Music URL into:
    - 'video' (pure single video)
    - 'playlist' (pure playlist page)
    - 'artist' (artist or channel page)
    - 'video_and_playlist' (contains both a video and a playlist/mix context)
    - 'invalid' (bad URL or search query)
    """

    youtube_regex = (
        r"^(https?://)?(www\.)?" r"(youtube\.com|youtu\.be|music\.youtube\.com)/.+$"
    )

    parsed_url = urlparse(url)

    if not (parsed_url.scheme and parsed_url.netloc and re.match(youtube_regex, url)):
        return "invalid"

    path = parsed_url.path
    query_params = parse_qs(parsed_url.query)

    if "/channel/" in path or "/c/" in path or "@" in path:
        return "artist"

    has_video = ("/watch" in path and "v" in query_params) or (
        "youtu.be" in parsed_url.netloc and len(path.strip("/")) > 0
    )
    has_list = "list" in query_params or "/playlist" in path

    if has_video and has_list:
        return "video_and_playlist"

    if has_list:
        return "playlist"

    if has_video:
        return "video"

    return "invalid"


def identify_music_artist(url, events):
    """
    Determine whether a YouTube channel belongs to a musical artist.

    Supports:
        - youtube.com/channel/CHANNEL_ID
        - youtube.com/@HANDLE
        - music.youtube.com/channel/CHANNEL_ID
        - music.youtube.com/@HANDLE

    Returns:
        "artist"  - Channel is recognized as a musical artist.
        "channel" - Channel is not recognized as a musical artist.
    """

    events.log("Starting music artist identification")

    url = normalize_channel_url(url)

    try:

        # Extract the channel ID directly if present in the URL
        parsed_url = urlparse(url)
        path = parsed_url.path

        match = re.search(r"/channel/([^/?]+)", path)

        if match:
            channel_id = match.group(1)

            events.log(f"Channel ID extracted from URL: {channel_id}")

        else:

            # Resolve the channel handle using yt-dlp
            handle_match = re.search(r"/(@[^/?]+)", path)

            if not handle_match:
                events.log(
                    "Could not identify a channel ID or username in URL", level="error"
                )
                return "channel"

            handle = handle_match.group(1)

            events.log(f"Resolving channel information for: {handle}")

            options = {
                "quiet": False,
                "no_warnings": False,
                "noplaylist": True,
                "skip_download": True,
                "extract_flat": True,
                "playlist_items": "0",
                "socket_timeout": 30,
                "extractor_retries": 2,
                "logger": YTDLPLogger(events),
            }

            # Extract channel-level information without video entries
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)

            if not info:
                raise ValueError("Could not retrieve channel information.")

            # Get the actual YouTube channel ID
            channel_id = info.get("channel_id") or info.get("id")

            if not channel_id:
                raise ValueError("Could not identify the channel ID.")

            events.log(f"Channel ID resolved: {channel_id}", level="success")

        # Check whether the resolved channel exists as a music artist
        events.log("Checking YouTube Music artist information")

        try:
            artist = yt.get_artist(channel_id)
            events.log(f"{artist}")

        except Exception as ex:
            events.log(
                f"Artist lookup failed, treating as channel: {ex}",
                level="warning",
            )

            return {
                "channel_id": channel_id,
                "res": "channel",
            }

        if artist and artist.get("channelId"):

            events.log(
                f"Musical artist identified: {artist['name'] or ""}", level="success"
            )

            return {
                "channel_id": channel_id,
                "res": "artist",
            }

        events.log("Channel is not recognized as a musical artist", level="warning")

        return {
            "channel_id": channel_id,
            "res": "channel",
        }

    except Exception as ex:

        events.log(f"Music artist identification failed: {ex}", level="error")

        raise


def get_best_thumbnail(thumbnails):
    """Prefer the highest-resolution square thumbnail; otherwise use the highest resolution."""

    if not thumbnails:
        return None

    # Find square thumbnails.
    squares = [
        item
        for item in thumbnails
        if item.get("width") and item.get("height") and item["width"] == item["height"]
    ]

    # Prefer the highest-resolution square, if available.
    candidates = squares if squares else thumbnails

    best = max(
        candidates,
        key=lambda item: (
            item.get("width") or 0,
            item.get("height") or 0,
        ),
    )

    return best.get("url")


def get_video_info(url, events):

    events.log("Starting video extraction")

    options = {
        "quiet": False,
        "no_warnings": False,
        "noplaylist": True,
        "skip_download": True,
        "socket_timeout": 30,
        "extractor_retries": 2,
        "check_formats": False,
        "logger": YTDLPLogger(events),
    }

    try:

        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)

        if not info:
            raise ValueError("Could not retrieve video information.")

        video_id = info.get("id")
        if not video_id:
            raise ValueError("Could not identify the requested video.")

        thumbnails = info.get("thumbnails") or []
        thumbnail_url = get_best_thumbnail(thumbnails)

        result = {
            "id": video_id,
            "title": info.get("title") or "Unknown",
            "duration": info.get("duration"),
            "thumbnail": thumbnail_url,
            "selected": True,
            "type": "video",
        }

        events.log("Video extraction completed", level="success")
        return result

    except Exception as ex:

        events.log(f"Video extraction failed: {ex}", level="error")

        raise


def normalize_playlist_url(url):
    parsed = urlparse(url)
    params = parse_qs(parsed.query)

    playlist_id = params.get("list", [None])[0]

    # YouTube Mix / Radio playlists must retain the watch URL.
    if playlist_id.startswith("RD"):
        return url

    # Regular playlists.
    return f"https://www.youtube.com/playlist?list={playlist_id}"


def get_playlist_info(url, events):
    events.log("Starting playlist extraction")

    options = {
        "quiet": False,
        "no_warnings": False,
        "noplaylist": False,
        "skip_download": True,
        "socket_timeout": 120,
        "extractor_retries": 2,
        "extract_flat": True,
        "ignoreerrors": True,
        "logger": YTDLPLogger(events),
    }

    playlist_url = normalize_playlist_url(url)

    try:

        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(playlist_url, download=False)

        if not info:
            raise ValueError("Could not retrieve playlist information.")

        entries = info.get("entries") or []
        songs = []
        seen_ids = set()

        events.log(f"Processing {len(entries)} playlist entries.")

        for index, entry in enumerate(entries):
            if not entry:
                continue

            video_id = entry.get("id")
            if not video_id or video_id in seen_ids:
                continue

            title = entry.get("title")
            if not title:
                continue

            thumbnails = entry.get("thumbnails") or []
            thumbnail_url = get_best_thumbnail(thumbnails)

            songs.append(
                {
                    "id": video_id,
                    "title": title,
                    "duration": entry.get("duration"),
                    "position": index + 1,
                    "thumbnail": thumbnail_url,
                    "selected": True,
                }
            )

            seen_ids.add(video_id)

        # Do not return an empty playlist.
        if not songs:
            raise ValueError("The playlist contains no accessible videos.")

        thumbnails = [
            item
            for item in (info.get("thumbnails") or [])
            if not item.get("url", "")
            .lower()
            .split("?")[0]
            .endswith("maxresdefault.jpg")
        ]
        thumbnail_url = get_best_thumbnail(thumbnails)

        preview = {
            "title": info.get("title") or "Untitled Playlist",
            "songs": songs,
            "count": len(songs),
            "type": "playlist",
            "thumbnail": thumbnail_url or songs[0]["thumbnail"],
        }

        events.log(
            f"Playlist extraction completed. " f"Found {len(songs)} accessible videos.",
            level="success",
        )

        return preview

    except Exception as ex:
        events.log(f"Playlist extraction failed: {ex}", level="error")
        raise


def normalize_channel_url(url):
    """
    Normalize a YouTube channel URL by removing appended
    tabs and subpaths.

    Supports:
        /@username
        /@username/shorts
        /@username/videos
        /@username/featured
        /channel/UCxxxx/shorts
        /c/channelname/videos
        /user/username/streams

    Also removes query parameters and fragments.
    """

    parsed = urlsplit(url.strip())

    parts = [part for part in parsed.path.split("/") if part]

    if not parts:
        raise ValueError("Invalid YouTube channel URL.")

    # Keep the channel identifier and discard appended tabs.
    if parts[0] in ("channel", "c", "user"):
        parts = parts[:2]
    elif parts[0].startswith("@"):
        parts = parts[:1]
    else:
        raise ValueError("Unrecognized YouTube channel URL.")

    path = "/" + "/".join(parts)

    return urlunsplit(
        (parsed.scheme or "https", parsed.netloc or "www.youtube.com", path, "", "")
    ).rstrip("/")


def get_channel_info(url, events):
    url = normalize_channel_url(url)
    events.log(f"Normalized channel URL: {url}")

    stages = [
        {"id": "metadata", "label": "Channel information"},
        {"id": "playlists", "label": "Fetching playlists"},
        {"id": "shorts", "label": "Fetching Shorts"},
        {"id": "videos", "label": "Fetching remaining videos"},
        {"id": "complete", "label": "Finalizing results"},
    ]

    events.set_stages(stages, current="metadata")

    events.log("Starting channel extraction")

    options = {
        "quiet": False,
        "no_warnings": False,
        "skip_download": True,
        "extract_flat": True,
        "ignoreerrors": True,
        "extractor_retries": 2,
        "socket_timeout": 30,
        "logger": YTDLPLogger(events),
    }

    try:

        def extract(target_url):
            """Extract information without downloading videos."""

            with yt_dlp.YoutubeDL(options) as ydl:
                return ydl.extract_info(target_url, download=False)

        # --------------------------------------------------
        # STAGE 1: CHANNEL INFORMATION
        # --------------------------------------------------

        events.log("Fetching channel information")

        channel = extract(url + "/about")

        if not channel:
            raise ValueError("Could not retrieve channel information.")

        thumbnails = channel.get("thumbnails") or []
        thumbnail_url = get_best_thumbnail(thumbnails)

        channel_data = {
            "id": channel.get("id"),
            "name": channel.get("title") or "Unknown Channel",
            "description": channel.get("description"),
            "thumbnail": thumbnail_url,
            "url": url,
        }

        events.set_stage("metadata", "completed")

        base_url = url.rstrip("/")

        # --------------------------------------------------
        # STAGE 2: PLAYLISTS
        # --------------------------------------------------

        events.set_stage("playlists")

        events.log("Fetching channel playlists")

        playlist_info = extract(base_url + "/playlists")

        raw_playlist_entries = (
            playlist_info.get("entries") or [] if playlist_info else []
        )

        # No two playlists with the same id.
        playlist_entries = []
        seen_playlist_ids = set()

        for entry in raw_playlist_entries:
            entry_id = entry.get("id") if entry else None

            if not entry_id or entry_id in seen_playlist_ids:
                continue

            seen_playlist_ids.add(entry_id)
            playlist_entries.append(entry)

        playlists = []
        playlist_video_ids = set()

        events.log(f"Found {len(playlist_entries)} playlist entries")

        def process_playlist(index, playlist):
            if not playlist or not playlist.get("id"):
                return None

            playlist_id = playlist["id"]

            events.log(
                f"Processing playlist {index}/{len(playlist_entries)}: "
                f"{playlist.get('title') or playlist_id}"
            )

            playlist_url = (
                playlist.get("url")
                or f"https://www.youtube.com/playlist?list={playlist_id}"
            )

            try:
                result = get_playlist_info(url=playlist_url, events=events)
            except Exception as ex:
                events.log(
                    f"Skipping inaccessible playlist {playlist_id}: {ex}",
                    level="warning",
                )
                return None

            if not result:
                events.log(
                    f"Skipping inaccessible playlist: {playlist_id}",
                    level="warning",
                )
                return None

            result["id"] = playlist_id
            result["title"] = result.get("title") or playlist.get("title")

            thumbnail_url = get_best_thumbnail(playlist.get("thumbnails") or [])
            result["thumbnail"] = thumbnail_url or result.get("thumbnail")
            result["selected"] = True

            video_ids = {song["id"] for song in result["songs"]}

            events.log(f"Playlist processed: {len(result['songs'])} accessible videos")

            return result, video_ids

        with ThreadPoolExecutor(max_workers=3) as executor:

            results = executor.map(
                process_playlist,
                range(1, len(playlist_entries) + 1),
                playlist_entries,
            )

            for result in results:
                if not result:
                    continue

                playlist_data, video_ids = result

                playlists.append(playlist_data)
                playlist_video_ids.update(video_ids)

        events.set_stage("playlists", "completed")

        events.log(f"Processed {len(playlists)} playlists")

        # --------------------------------------------------
        # STAGE 3: SHORTS
        # --------------------------------------------------

        events.set_stage("shorts")

        events.log("Fetching channel Shorts")

        shorts_info = extract(base_url + "/shorts")

        shorts_entries = shorts_info.get("entries") or [] if shorts_info else []

        shorts = []
        seen_short_ids = set()

        for index, entry in enumerate(shorts_entries, 1):

            if not entry:
                continue

            video_id = entry.get("id")
            title = entry.get("title")

            if not video_id or not title:
                continue

            if video_id in playlist_video_ids or video_id in seen_short_ids:
                continue

            seen_short_ids.add(video_id)

            thumbnails = entry.get("thumbnails") or []

            thumbnail_url = get_best_thumbnail(thumbnails)

            shorts.append(
                {
                    "id": video_id,
                    "title": title,
                    "duration": entry.get("duration"),
                    "position": index,
                    "thumbnail": thumbnail_url,
                    "selected": True,
                }
            )

        short_ids = {video["id"] for video in shorts}

        events.log(f"Found {len(shorts)} accessible Shorts")

        events.set_stage("shorts", "completed")

        # --------------------------------------------------
        # STAGE 4: REMAINING VIDEOS
        # --------------------------------------------------

        events.set_stage("videos")

        events.log("Fetching channel videos")

        videos_info = extract(base_url + "/videos")

        video_entries = videos_info.get("entries") or [] if videos_info else []

        videos = []
        seen_video_ids = set()

        for index, entry in enumerate(video_entries, 1):

            if not entry:
                continue

            video_id = entry.get("id")
            title = entry.get("title")

            if not video_id or not title:
                continue

            # Remove videos already included in playlists or Shorts.
            if (
                video_id in playlist_video_ids
                or video_id in short_ids
                or video_id in seen_video_ids
            ):
                continue

            seen_video_ids.add(video_id)

            thumbnails = entry.get("thumbnails") or []

            thumbnail_url = get_best_thumbnail(thumbnails)

            videos.append(
                {
                    "id": video_id,
                    "title": title,
                    "duration": entry.get("duration"),
                    "position": index,
                    "thumbnail": thumbnail_url,
                    "selected": True,
                }
            )

        events.log(f"Found {len(videos)} remaining accessible videos")

        events.set_stage("videos", "completed")

        # --------------------------------------------------
        # STAGE 5: FINAL RESULTS
        # --------------------------------------------------

        events.set_stage("complete")

        result = {
            "id": channel_data.get("id"),
            "name": channel_data.get("name"),
            "playlists": playlists,
            "shorts": shorts,
            "videos": videos,
            "counts": {
                "playlists": len(playlists),
                "shorts": len(shorts),
                "videos": len(videos),
                "total": (
                    sum(p["count"] for p in playlists) + len(shorts) + len(videos)
                ),
            },
            "type": "channel",
            "thumbnail": channel_data.get("thumbnail") or videos[0]["thumbnail"],
        }

        events.set_stage("complete", "completed")

        events.log("Channel extraction completed successfully", level="success")

        return result

    except Exception as ex:

        events.log(f"Channel extraction failed: {ex}", level="error")

        raise


def get_music_artist_info(channel_id, events):

    stages = [
        {"id": "metadata", "label": "Artist information"},
        {"id": "albums", "label": "Fetching albums"},
        {"id": "singles", "label": "Fetching singles"},
        {"id": "videos", "label": "Fetching videos"},
        {"id": "complete", "label": "Finalizing results"},
    ]

    events.set_stages(stages, current="metadata")

    def fetch_and_extract_albums(artist_data):
        events.log("Fetching artist albums")
        albums = []
        albums_data = []

        if artist_data.get("albums").get("browseId") is None:
            events.log("Using artist album results directly")
            albums_data = artist_data.get("albums").get("results")

        else:
            events.log("Fetching albums using artist albums browse ID")
            albums_data = yt.get_artist_albums(
                channelId=artist_data.get("albums").get("browseId"),
                params=artist_data.get("albums").get("params"),
                limit=None,
                order="Recency",
            )

        # No two albums with the same id.
        unique_albums = []
        seen_album_ids = set()

        for album_data in albums_data or []:
            album_id = album_data.get("playlistId") or album_data.get("audioPlaylistId")

            if not album_id or album_id in seen_album_ids:
                continue

            seen_album_ids.add(album_id)
            unique_albums.append(album_data)

        albums_data = unique_albums

        if not albums_data:
            events.log("No albums found")
        else:
            events.log(f"Found {len(albums_data)} albums")

            events.log("Extracting album tracks")

            def extract_album(args):
                index, album_data = args

                events.log(
                    f"Processing album {index}/{len(albums_data)}: "
                    f"{album_data.get('title') or 'Unknown album'}"
                )

                album_url = f"https://www.youtube.com/playlist?list={album_data.get('playlistId') or album_data.get('audioPlaylistId')}"
                album = get_playlist_info(url=album_url, events=events)

                if not album:
                    raise ValueError(
                        f"Could not retrieve album information: {album_data.get('title')}"
                    )

                album["id"] = album_data.get("playlistId") or album_data.get(
                    "audioPlaylistId"
                )
                album["title"] = album_data.get("title")

                thumbnails = album_data.get("thumbnails") or []
                thumbnail_url = get_best_thumbnail(thumbnails)
                album["thumbnail"] = thumbnail_url
                album["selected"] = True

                events.log(
                    f"Album processed: {album_data.get('title') or 'Unknown album'}"
                )

                return album

            with ThreadPoolExecutor(max_workers=3) as executor:
                albums = list(
                    executor.map(
                        extract_album,
                        enumerate(albums_data, 1),
                    )
                )

            events.log(f"Album tracks extracted: {len(albums)} albums processed")

        return albums

    def fetch_and_extract_singles(artist_data):
        events.log("Fetching artist singles")
        singles = []
        singles_data = []

        if artist_data.get("singles").get("browseId") is None:
            events.log("Using artist singles results directly")
            singles_data = artist_data.get("singles").get("results")

        else:
            events.log("Fetching singles using artist singles browse ID")
            singles_data = yt.get_artist_albums(
                channelId=artist_data.get("singles").get("browseId"),
                params=artist_data.get("singles").get("params"),
                limit=None,
                order="Recency",
            )

        if not singles_data:
            events.log("No singles found")
        else:
            events.log(f"Found {len(singles_data)} singles")
            events.log("Extracting singles tracks")

            def extract_single(args):
                index, single_data = args

                events.log(
                    f"Processing single {index}/{len(singles_data)}: "
                    f"{single_data.get('title') or 'Unknown single'}"
                )

                video_id = next(
                    (
                        track.get("videoId")
                        for track in yt.get_album(
                            browseId=single_data.get("browseId")
                        ).get("tracks", [])
                        if track.get("videoId")
                    ),
                    None,
                )

                if not video_id:
                    raise ValueError(
                        f"Could not retrieve single id {single_data.get('title')}"
                    )

                single_url = f"https://www.youtube.com/watch?v={video_id}"

                try:
                    single = get_video_info(url=single_url, events=events)

                except Exception as ex:
                    events.log(
                        f"Skipping unavailable single "
                        f"{single_data.get('title') or video_id}: {ex}",
                        level="warning",
                    )
                    return None

                if not single:
                    events.log(
                        f"Could not retrieve single information: "
                        f"{single_data.get('title')}"
                    )
                    return None

                events.log(f"Single processed: {single_data.get('title') or video_id}")

                return single

            with ThreadPoolExecutor(max_workers=4) as executor:
                results = list(
                    executor.map(
                        extract_single,
                        enumerate(singles_data, 1),
                    )
                )

            # No two singles with the same id.
            singles = []
            seen_single_ids = set()

            for single in results:
                if single is None or single["id"] in seen_single_ids:
                    continue

                seen_single_ids.add(single["id"])
                singles.append(single)

            events.log(f"Single tracks extracted: {len(singles)} singles processed")

        return singles

    def fetch_and_extract_videos(artist_data):
        events.log("Fetching artist videos")
        videos = []

        playlist_id = None

        if (
            artist_data.get("videos").get("results")
            and len(artist_data.get("videos").get("results")) >= 0
        ):

            if artist_data.get("videos").get("browseId") is None:
                events.log("Using artist video results to obtain playlist ID")
                playlist_id = (
                    artist_data.get("videos").get("results")[0].get("playlistId")
                )

            else:
                events.log("Fetching artist videos playlist")
                playlist_data = yt.get_playlist(
                    playlistId=artist_data.get("videos").get("browseId"),
                    limit=None,
                    related=False,
                )
                playlist_id = playlist_data.get("id")

            if not playlist_id:

                events.log("No videos found")

            else:

                events.log(f"Extracting videos tracks from playlist: {playlist_id}")
                playlist_url = f"https://www.youtube.com/playlist?list={playlist_id}"

                playlist = get_playlist_info(url=playlist_url, events=events)

                if not playlist:
                    raise ValueError(f"Could not retrieve videos information")

                videos = playlist.get("songs")

                events.log(f"Videos tracks extracted: {len(videos)} videos processed")

        return videos

    events.set_stage("metadata")

    events.log("Starting music artist information extraction")
    events.log(f"Fetching artist information for channel: {channel_id}")

    try:

        artist_data = yt.get_artist(
            channelId=channel_id,
        )

        if not artist_data:
            raise ValueError("Could not retrieve artist information.")

        events.log("Artist data retrieved successfully")

        artist = {
            "id": channel_id,
            "name": artist_data.get("name") or "Unknown",
            "type": "artist",
        }

        events.log(f"Artist identified: {artist['name']}")

        events.set_stage("metadata", "completed")

        # --------------------------------------------------
        # STAGE 2: ALBUMS
        # --------------------------------------------------

        events.set_stage("albums")

        albums = fetch_and_extract_albums(artist_data)
        artist["albums"] = albums

        events.set_stage("albums", "completed")

        events.log(f"Artist albums completed: {len(albums)} albums")

        # --------------------------------------------------
        # STAGE 3: SINGLES
        # --------------------------------------------------

        events.set_stage("singles")

        singles = fetch_and_extract_singles(artist_data)
        artist["singles"] = singles

        events.set_stage("singles", "completed")

        events.log(f"Artist singles completed: {len(singles)} singles")

        # --------------------------------------------------
        # STAGE 4: VIDEOS
        # --------------------------------------------------

        events.set_stage("videos")

        videos = fetch_and_extract_videos(artist_data)
        artist["videos"] = videos

        events.set_stage("videos", "completed")

        events.log(f"Artist videos completed: {len(videos)} videos")

        # --------------------------------------------------
        # STAGE 5: FINAL RESULTS
        # --------------------------------------------------

        thumbnails = artist_data.get("thumbnails") or []
        thumbnail_url = get_best_thumbnail(thumbnails)
        artist["thumbnail"] = (
            thumbnail_url or videos[0]["thumbnail"] or singles[0]["thumbnail"]
        )

        events.set_stage("complete")

        events.log("Finalizing artist information")

        events.log(
            f"Music artist extraction results: "
            f"{len(albums)} albums, "
            f"{len(singles)} singles, "
            f"{len(videos)} videos"
        )

        events.set_stage("complete", "completed")

        events.log(
            "Music artist information extraction completed successfully",
            level="success",
        )

        return artist

    except Exception as ex:
        events.log(f"Music extraction failed: {ex}", level="error")
        raise
