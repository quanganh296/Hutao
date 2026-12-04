"""Image validation, hashing, metadata extraction, thumbnails, and Windows clipboard utilities."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import io
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import requests
from PIL import Image, ImageGrab, ImageOps

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".avif"}

FORMAT_TO_EXT = {
    "JPEG": ".jpg",
    "JPG": ".jpg",
    "PNG": ".png",
    "WEBP": ".webp",
    "GIF": ".gif",
    "BMP": ".bmp",
    "AVIF": ".avif",
}

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/132.0.0.0 Safari/537.36"
)


def is_image_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def find_duplicate_by_hash(folder: Path, digest: str) -> Optional[Path]:
    if not folder.exists():
        return None
    for item in folder.iterdir():
        if is_image_file(item):
            try:
                if sha256_file(item) == digest:
                    return item
            except OSError:
                continue
    return None


def inspect_image_bytes(data: bytes) -> Optional[dict]:
    """Validate image bytes and extract format, width, height, dominant color."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt = (img.format or "PNG").upper()
            img_oriented = ImageOps.exif_transpose(img)
            w, h = img_oriented.size
            if w < 8 or h < 8:
                return None
            dom = extract_dominant_color(img_oriented)
            return {
                "format": fmt,
                "ext": FORMAT_TO_EXT.get(fmt, ".png"),
                "width": w,
                "height": h,
                "dominant_color": dom,
            }
    except Exception:
        return None


def inspect_image_file(path: Path) -> dict:
    """Extract dimensions, size, sha256, and dominant color from an existing image file."""
    size = path.stat().st_size
    digest = sha256_file(path)
    width = 0
    height = 0
    dominant = "#22141a"
    try:
        with Image.open(path) as img:
            img_oriented = ImageOps.exif_transpose(img)
            width, height = img_oriented.size
            dominant = extract_dominant_color(img_oriented)
    except Exception:
        pass
    return {
        "width": width,
        "height": height,
        "size": size,
        "sha256": digest,
        "dominant_color": dominant,
    }


def extract_dominant_color(img: Image.Image) -> str:
    """Compute a smooth muted dominant hex color for card placeholders."""
    try:
        sample = img.convert("RGB").resize((24, 24), Image.Resampling.BILINEAR)
        pixels = list(sample.getdata())
        r = sum(p[0] for p in pixels) // len(pixels)
        g = sum(p[1] for p in pixels) // len(pixels)
        b = sum(p[2] for p in pixels) // len(pixels)
        # Darken slightly so placeholders fit the dark Hu Tao theme seamlessly
        r = int(r * 0.45)
        g = int(g * 0.45)
        b = int(b * 0.45)
        return f"#{r:02x}{g:02x}{b:02x}"
    except Exception:
        return "#22141a"


def generate_thumbnail(src_path: Path, thumb_path: Path, max_width: int = 520) -> bool:
    """Generate a fast lightweight WebP thumbnail preserving aspect ratio."""
    try:
        thumb_path.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(src_path) as img:
            if getattr(img, "is_animated", False):
                img.seek(0)
            frame = ImageOps.exif_transpose(img)
            if frame.mode not in ("RGB", "RGBA"):
                frame = frame.convert("RGBA" if "A" in frame.getbands() else "RGB")
            w, h = frame.size
            if w > max_width:
                new_h = max(1, int(h * (max_width / w)))
                frame = frame.resize((max_width, new_h), Image.Resampling.LANCZOS)
            frame.save(thumb_path, format="WEBP", quality=82, method=4)
        return True
    except Exception:
        return False


def build_save_filename(ext: str, digest: str) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    short = digest[:6]
    clean_ext = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
    if clean_ext not in IMAGE_EXTENSIONS:
        clean_ext = ".png"
    return f"hutao_{ts}_{short}{clean_ext}"


def save_image_bytes(
    data: bytes,
    folder: Path,
    source_url: str = "",
    preferred_ext: Optional[str] = None,
) -> tuple[Optional[Path], Optional[dict], bool]:
    """
    Validate and save image bytes into folder with SHA-256 deduplication.
    Returns: (saved_path, info_dict, is_duplicate)
    """
    info = inspect_image_bytes(data)
    if not info:
        return None, None, False

    digest = sha256_bytes(data)
    existing = find_duplicate_by_hash(folder, digest)
    if existing is not None:
        info["sha256"] = digest
        info["size"] = existing.stat().st_size
        return existing, info, True

    ext = preferred_ext or info["ext"]
    # Avoid saving huge uncompressed BMPs — convert BMP to lossless PNG
    if ext == ".bmp":
        with Image.open(io.BytesIO(data)) as img:
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            data = buf.getvalue()
            ext = ".png"
            digest = sha256_bytes(data)

    folder.mkdir(parents=True, exist_ok=True)
    filename = build_save_filename(ext, digest)
    dest = folder / filename
    dest.write_bytes(data)

    info["sha256"] = digest
    info["size"] = len(data)
    info["source_url"] = source_url
    info["added_at"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    return dest, info, False


def upgrade_image_url_candidates(url: str) -> list[str]:
    """Return high-resolution candidate URLs first, then the original URL."""
    candidates: list[str] = []
    parsed = urlparse(url)
    host = parsed.netloc.lower()

    # Twitter / X (pbs.twimg.com) -> request original resolution
    if "pbs.twimg.com" in host and "/media/" in parsed.path:
        qs = parse_qs(parsed.query)
        if qs.get("name", [""])[0] != "orig":
            qs["name"] = ["orig"]
            upgraded = urlunparse(parsed._replace(query=urlencode(qs, doseq=True)))
            candidates.append(upgraded)

    # Fandom / Wikia -> strip /scale-to-width-down/...
    if "wikia.nocookie.net" in host and "/scale-to-width-down/" in parsed.path:
        clean_path = re.sub(r"/scale-to-width-down/\d+", "", parsed.path)
        candidates.append(urlunparse(parsed._replace(path=clean_path)))

    # Pinterest -> try /originals/ before lower sizes
    if "pinimg.com" in host:
        orig_path = re.sub(r"^/(236x|474x|564x|736x)/", "/originals/", parsed.path)
        if orig_path != parsed.path:
            candidates.append(urlunparse(parsed._replace(path=orig_path)))

    candidates.append(url)
    return list(dict.fromkeys(candidates))


def infer_referer(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if "pximg.net" in host:
        return "https://www.pixiv.net/"
    if "twimg.com" in host:
        return "https://x.com/"
    if "pinimg.com" in host:
        return "https://www.pinterest.com/"
    if "fbcdn.net" in host:
        return "https://www.facebook.com/"
    if "redd.it" in host:
        return "https://www.reddit.com/"
    return f"{parsed.scheme}://{parsed.netloc}/"


def decode_data_image_uri(uri: str) -> Optional[bytes]:
    match = re.match(r"^data:image/([a-zA-Z0-9.+-]+);base64,(.+)$", uri.strip(), re.DOTALL)
    if not match:
        return None
    try:
        return base64.b64decode(match.group(2))
    except Exception:
        return None


def download_image_from_url(url: str, timeout: float = 15.0) -> Optional[tuple[bytes, str]]:
    """Download image bytes from an HTTP(S) or data:image URI."""
    url = url.strip()
    if url.startswith("data:image/"):
        raw = decode_data_image_uri(url)
        if raw and inspect_image_bytes(raw):
            return raw, ""
        return None

    if not url.startswith(("http://", "https://")):
        return None

    for candidate in upgrade_image_url_candidates(url):
        headers = {
            "User-Agent": BROWSER_UA,
            "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
            "Referer": infer_referer(candidate),
        }
        try:
            resp = requests.get(candidate, headers=headers, timeout=timeout, stream=True)
            if resp.status_code != 200:
                continue
            # Cap at 50 MB for safety
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=65536):
                if not chunk:
                    continue
                total += len(chunk)
                if total > 50 * 1024 * 1024:
                    chunks = []
                    break
                chunks.append(chunk)
            if not chunks:
                continue
            raw = b"".join(chunks)
            if inspect_image_bytes(raw):
                return raw, candidate
        except Exception:
            continue
    return None


# --- Low-level Windows Clipboard Helpers ---

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

CF_UNICODETEXT = 13

kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
kernel32.GlobalUnlock.restype = ctypes.c_bool
kernel32.GlobalSize.argtypes = [ctypes.c_void_p]
kernel32.GlobalSize.restype = ctypes.c_size_t
user32.GetClipboardData.argtypes = [ctypes.c_uint]
user32.GetClipboardData.restype = ctypes.c_void_p
user32.RegisterClipboardFormatW.argtypes = [ctypes.c_wchar_p]
user32.RegisterClipboardFormatW.restype = ctypes.c_uint
user32.OpenClipboard.argtypes = [ctypes.c_void_p]
user32.OpenClipboard.restype = ctypes.c_bool
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = ctypes.c_bool
user32.IsClipboardFormatAvailable.argtypes = [ctypes.c_uint]
user32.IsClipboardFormatAvailable.restype = ctypes.c_bool
user32.GetClipboardSequenceNumber.argtypes = []
user32.GetClipboardSequenceNumber.restype = ctypes.c_uint


def get_clipboard_sequence() -> int:
    return int(user32.GetClipboardSequenceNumber())


def read_clipboard_text() -> Optional[str]:
    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    if not user32.OpenClipboard(None):
        return None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def read_clipboard_png_bytes() -> Optional[bytes]:
    """Read raw PNG clipboard format if available (preserves alpha transparency!)."""
    png_fmt = user32.RegisterClipboardFormatW("PNG")
    if not png_fmt or not user32.IsClipboardFormatAvailable(png_fmt):
        return None
    if not user32.OpenClipboard(None):
        return None
    try:
        handle = user32.GetClipboardData(png_fmt)
        if not handle:
            return None
        size = kernel32.GlobalSize(handle)
        ptr = kernel32.GlobalLock(handle)
        if not ptr or not size:
            return None
        try:
            return ctypes.string_at(ptr, size)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def read_clipboard_image_bytes() -> Optional[tuple[bytes, str]]:
    """
    Extract an image from Windows clipboard:
    1) Raw PNG clipboard format (lossless + alpha)
    2) Local image file path list (CF_HDROP via ImageGrab)
    3) Bitmap (CF_DIB via ImageGrab)
    4) Image URL / data:image text
    Returns: (image_bytes, source_url) or None
    """
    png_bytes = read_clipboard_png_bytes()
    if png_bytes and inspect_image_bytes(png_bytes):
        return png_bytes, ""

    try:
        clip = ImageGrab.grabclipboard()
    except Exception:
        clip = None

    if isinstance(clip, list):
        for p_str in clip:
            p = Path(p_str)
            if is_image_file(p):
                try:
                    raw = p.read_bytes()
                    if inspect_image_bytes(raw):
                        return raw, ""
                except OSError:
                    continue
    elif isinstance(clip, Image.Image):
        buf = io.BytesIO()
        clip.save(buf, format="PNG")
        return buf.getvalue(), ""

    txt = read_clipboard_text()
    if txt:
        txt = txt.strip()
        if txt.startswith(("http://", "https://", "data:image/")):
            dl = download_image_from_url(txt)
            if dl:
                return dl

    return None
