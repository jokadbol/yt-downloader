import subprocess
from pathlib import Path
import winreg
import os


def open_folder(path: str):
    folder = Path(path)

    if folder.is_dir():
        subprocess.Popen(["explorer.exe", str(folder)])


def get_available_folder(path: Path, reserved: set):
    original = path
    counter = 0

    while path.exists() or path in reserved:
        counter += 1
        path = original.with_name(f"{original.name} ({counter})")

    reserved.add(path)
    return path


def get_download_path():
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
    ) as key:
        path, _ = winreg.QueryValueEx(
            key,
            "{374DE290-123F-4565-9164-39C4925E467B}",
        )

    return os.path.expandvars(path)


def format_duration(seconds):
    if seconds is None:
        return ""

    seconds = int(seconds)

    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)

    parts = []

    if hours:
        parts.append(f"{hours} hr{'s' if hours != 1 else ''}")

    if minutes:
        parts.append(f"{minutes} min{'s' if minutes != 1 else ''}")

    if seconds or not parts:
        parts.append(f"{seconds} sec{'s' if seconds != 1 else ''}")

    return " ".join(parts)


import re
import unicodedata

_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
    "CONIN$",
    "CONOUT$",
}

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_WHITESPACE = re.compile(r"\s+")


def sanitize_filename(name: str, max_length: int = 240) -> str:
    name = unicodedata.normalize("NFC", str(name or ""))

    # Replace invalid Windows characters.
    name = _INVALID_CHARS.sub("_", name)

    # Remove problematic whitespace and trailing characters.
    name = _WHITESPACE.sub(" ", name).strip()
    name = name.rstrip(". ")

    # Provide a fallback for empty names.
    if not name:
        name = "Untitled"

    # Prevent reserved Windows device names.
    if name.split(".")[0].upper() in _RESERVED_NAMES:
        name = f"_{name}"

    # Limit length using UTF-16 code units (Windows convention).
    encoded = name.encode("utf-16-le")
    if len(encoded) > max_length * 2:
        encoded = encoded[: max_length * 2]

        # Avoid cutting a surrogate pair.
        name = encoded.decode("utf-16-le", errors="ignore")

        name = name.rstrip(". ")

    # Check again after truncation.
    if not name:
        name = "Untitled"

    if name.split(".")[0].upper() in _RESERVED_NAMES:
        name = f"_{name}"

    return name
