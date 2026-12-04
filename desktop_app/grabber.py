"""4-Tier Windows Image Grabber at physical screen coordinates (cx, cy)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import io
import os
import re
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import ImageGrab

from image_utils import (
    download_image_from_url,
    get_clipboard_sequence,
    read_clipboard_image_bytes,
    read_clipboard_text,
    save_image_bytes,
)

user32 = ctypes.windll.user32

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010

KEYEVENTF_KEYUP = 0x0002
VK_ESCAPE = 0x1B
VK_CONTROL = 0x11
VK_C = 0x43
GA_ROOT = 2

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

# Normalized context menu item labels (EN, VI, JP, ZH)
COPY_IMAGE_URL_LABELS = [
    "copy image address",
    "copy image link",
    "copy image location",
    "copy image url",
    "copy media link",
    "copy media address",
    "copy photo link",
    "sao chép địa chỉ hình ảnh",
    "sao chép liên kết hình ảnh",
    "sao chép liên kết ảnh",
    "sao chép địa chỉ ảnh",
    "chép địa chỉ hình ảnh",
    "chép địa chỉ ảnh",
    "chép liên kết ảnh",
    "画像アドレスをコピー",
    "画像のリンクをコピー",
    "复制图片地址",
    "复制图片链接",
]

COPY_IMAGE_LABELS = [
    "copy image",
    "copy photo",
    "copy picture",
    "sao chép hình ảnh",
    "sao chép ảnh",
    "chép hình ảnh",
    "chép ảnh",
    "画像をコピー",
    "复制图片",
]

EXPLORER_CLASSES = {"CabinetWClass", "ExploreWClass", "Progman", "WorkerW"}


@dataclass
class GrabResult:
    status: str  # "saved" | "duplicate" | "need_snip" | "error"
    message: str
    path: Optional[Path] = None
    info: Optional[dict] = None
    method: str = ""


def _normalize_menu_label(raw: str) -> str:
    if not raw:
        return ""
    text = raw.split("\t", 1)[0]
    text = text.replace("&", "")
    text = re.sub(r"[…\.]+$", "", text)
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text


def _get_window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _get_window_pid(hwnd: int) -> int:
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _list_visible_top_hwnds() -> set[int]:
    result: set[int] = set()
    my_pid = os.getpid()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def enum_cb(hwnd: int, _lparam: int) -> bool:
        if user32.IsWindowVisible(hwnd) and _get_window_pid(hwnd) != my_pid:
            result.add(int(hwnd))
        return True

    user32.EnumWindows(enum_cb, 0)
    return result


def _get_root_hwnd_at(x: int, y: int) -> int:
    pt = wt.POINT(int(x), int(y))
    hwnd = user32.WindowFromPoint(pt)
    if not hwnd:
        return 0
    root = user32.GetAncestor(hwnd, GA_ROOT)
    return int(root or hwnd)


def _click_left(x: int, y: int) -> None:
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.02)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.025)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def _click_right(x: int, y: int) -> None:
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.025)
    user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
    time.sleep(0.03)
    user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)


def _press_escape() -> None:
    user32.keybd_event(VK_ESCAPE, 0, 0, 0)
    time.sleep(0.02)
    user32.keybd_event(VK_ESCAPE, 0, KEYEVENTF_KEYUP, 0)


def _press_ctrl_c() -> None:
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    time.sleep(0.015)
    user32.keybd_event(VK_C, 0, 0, 0)
    time.sleep(0.025)
    user32.keybd_event(VK_C, 0, KEYEVENTF_KEYUP, 0)
    time.sleep(0.015)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def _wait_clipboard_change(seq_before: int, timeout: float = 0.9) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if get_clipboard_sequence() != seq_before:
            time.sleep(0.06)
            return True
        time.sleep(0.035)
    return False


def _collect_menu_items_from_control(root_ctrl, max_depth: int = 5, max_nodes: int = 180) -> list[tuple[str, tuple[int, int, int, int]]]:
    """Fast BFS traversal of a UIA menu container returning (normalized_name, (l, t, r, b))."""
    items: list[tuple[str, tuple[int, int, int, int]]] = []
    if root_ctrl is None:
        return items

    queue = deque([(root_ctrl, 0)])
    visited = 0
    while queue and visited < max_nodes:
        ctrl, depth = queue.popleft()
        visited += 1
        try:
            ctype = ctrl.ControlTypeName
            name = ctrl.Name or ""
            if ctype in ("MenuItemControl", "ButtonControl", "ListItemControl") and name.strip():
                rect = ctrl.BoundingRectangle
                if rect and (rect.right - rect.left) >= 12 and (rect.bottom - rect.top) >= 10:
                    items.append(
                        (
                            _normalize_menu_label(name),
                            (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)),
                        )
                    )
            if depth < max_depth:
                for child in ctrl.GetChildren():
                    queue.append((child, depth + 1))
        except Exception:
            continue
    return items


def _find_best_menu_targets(
    items: list[tuple[str, tuple[int, int, int, int]]]
) -> tuple[Optional[tuple[int, int]], Optional[tuple[int, int]]]:
    """Return ((url_click_x, url_click_y), (img_click_x, img_click_y))."""
    url_target: Optional[tuple[int, int]] = None
    img_target: Optional[tuple[int, int]] = None

    for label, (l, t, r, b) in items:
        cx, cy = (l + r) // 2, (t + b) // 2
        if url_target is None:
            if label in COPY_IMAGE_URL_LABELS or any(p in label for p in COPY_IMAGE_URL_LABELS):
                url_target = (cx, cy)
                continue
        if img_target is None:
            if label in COPY_IMAGE_LABELS or any(
                label == p or label.startswith(p) for p in COPY_IMAGE_LABELS
            ):
                img_target = (cx, cy)

    return url_target, img_target


def _detect_opened_menu_items(auto, before_hwnds: set[int], timeout: float = 0.65) -> list[tuple[str, tuple[int, int, int, int]]]:
    """Wait briefly for a context menu popup (OS window or in-app ARIA menu) and list its items."""
    deadline = time.monotonic() + timeout
    best_items: list[tuple[str, tuple[int, int, int, int]]] = []

    while time.monotonic() < deadline:
        after_hwnds = _list_visible_top_hwnds()
        new_hwnds = list(after_hwnds - before_hwnds)

        # 1) Prefer newly appeared popup windows (Chrome_WidgetWin_2, #32768, MozillaDropShadowWindowClass, etc.)
        for hwnd in new_hwnds:
            try:
                ctrl = auto.ControlFromHandle(hwnd)
                found = _collect_menu_items_from_control(ctrl, max_depth=5)
                if found:
                    return found
            except Exception:
                continue

        # 2) Fallback: check focused UIA element's Menu ancestor (Discord / web custom context menus)
        try:
            focused = auto.GetFocusedControl()
            cur = focused
            for _ in range(5):
                if cur is None:
                    break
                if cur.ControlTypeName in ("MenuControl", "ListControl"):
                    found = _collect_menu_items_from_control(cur, max_depth=4)
                    if found:
                        return found
                    break
                cur = cur.GetParentControl()
        except Exception:
            pass

        time.sleep(0.045)

    return best_items


def _try_explorer_file_grab(cx: int, cy: int, save_dir: Path) -> Optional[GrabResult]:
    """Tier 1: If dot is over an image file in Windows Explorer / Desktop, copy original file."""
    seq_before = get_clipboard_sequence()
    _click_left(cx, cy)
    time.sleep(0.06)
    _press_ctrl_c()
    if not _wait_clipboard_change(seq_before, timeout=0.45):
        return None

    clip = read_clipboard_image_bytes()
    if not clip:
        return None
    raw, src_url = clip
    saved, info, is_dup = save_image_bytes(raw, save_dir, source_url=src_url)
    if saved and info:
        if is_dup:
            return GrabResult("duplicate", f"Ảnh đã có sẵn: {saved.name}", saved, info, "explorer")
        return GrabResult("saved", f"Đã lưu ảnh gốc: {saved.name}", saved, info, "explorer")
    return None


def _inspect_uia_image_bounds(auto, cx: int, cy: int) -> Optional[tuple[int, int, int, int]]:
    """Inspect element under (cx, cy) before clicking to capture clean ImageControl bounds if available."""
    try:
        ctrl = auto.ControlFromPoint(int(cx), int(cy))
        if ctrl is None:
            return None
        if ctrl.ControlTypeName != "ImageControl":
            return None
        rect = ctrl.BoundingRectangle
        if not rect:
            return None
        w = int(rect.right - rect.left)
        h = int(rect.bottom - rect.top)
        vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
        # Only trust clearly bounded image elements (avoid full-window containers)
        if 80 <= w <= int(vw * 0.9) and 80 <= h <= int(vh * 0.9):
            l = max(vx, int(rect.left))
            t = max(vy, int(rect.top))
            r = min(vx + vw, int(rect.right))
            b = min(vy + vh, int(rect.bottom))
            if (r - l) >= 80 and (b - t) >= 80:
                return (l, t, r, b)
    except Exception:
        pass
    return None


def grab_image_at_point(cx: int, cy: int, save_dir: Path) -> GrabResult:
    """
    Execute the 4-tier image grabber at physical screen coordinates (cx, cy).
    Caller must hide any overlay windows before invoking this function.
    """
    import uiautomation as auto

    root_hwnd = _get_root_hwnd_at(cx, cy)
    root_class = _get_window_class(root_hwnd) if root_hwnd else ""

    # Tier 1: File Explorer / Desktop direct file copy
    if root_class in EXPLORER_CLASSES:
        res = _try_explorer_file_grab(cx, cy, save_dir)
        if res is not None:
            return res

    with auto.UIAutomationInitializerInThread():
        auto.SetGlobalSearchTimeout(0.4)

        # Pre-check Tier 3 image bounds before opening any context menu
        uia_image_bbox = _inspect_uia_image_bounds(auto, cx, cy)

        # Tier 2: Universal Native Context Menu Extraction
        before_hwnds = _list_visible_top_hwnds()
        _click_right(cx, cy)
        menu_items = _detect_opened_menu_items(auto, before_hwnds, timeout=0.65)
        url_target, img_target = _find_best_menu_targets(menu_items)

        # Priority A: Copy Image Address -> HTTP download full original file
        if url_target is not None:
            seq_before = get_clipboard_sequence()
            _click_left(*url_target)
            if _wait_clipboard_change(seq_before, timeout=0.8):
                url_text = (read_clipboard_text() or "").strip()
                if url_text.startswith(("http://", "https://", "data:image/")):
                    dl = download_image_from_url(url_text)
                    if dl is not None:
                        raw, final_url = dl
                        saved, info, is_dup = save_image_bytes(raw, save_dir, source_url=final_url)
                        user32.SetCursorPos(int(cx), int(cy))
                        if saved and info:
                            if is_dup:
                                return GrabResult(
                                    "duplicate",
                                    f"Ảnh đã có trong HutaoImages: {saved.name}",
                                    saved,
                                    info,
                                    "url",
                                )
                            return GrabResult(
                                "saved",
                                f"Đã tải ảnh gốc: {saved.name}",
                                saved,
                                info,
                                "url",
                            )
            # If URL download failed (e.g. auth-walled / hotlink protected) and Copy Image exists,
            # re-open menu and fall back seamlessly to Priority B!
            if img_target is not None:
                time.sleep(0.1)
                before_hwnds2 = _list_visible_top_hwnds()
                _click_right(cx, cy)
                menu_items2 = _detect_opened_menu_items(auto, before_hwnds2, timeout=0.6)
                _, img_target = _find_best_menu_targets(menu_items2)

        # Priority B: Copy Image -> read lossless PNG / DIB from clipboard
        if img_target is not None:
            seq_before = get_clipboard_sequence()
            _click_left(*img_target)
            if _wait_clipboard_change(seq_before, timeout=1.3):
                clip = read_clipboard_image_bytes()
                if clip is not None:
                    raw, src_url = clip
                    saved, info, is_dup = save_image_bytes(raw, save_dir, source_url=src_url)
                    user32.SetCursorPos(int(cx), int(cy))
                    if saved and info:
                        if is_dup:
                            return GrabResult(
                                "duplicate",
                                f"Ảnh đã có trong HutaoImages: {saved.name}",
                                saved,
                                info,
                                "clipboard",
                            )
                        return GrabResult(
                            "saved",
                            f"Đã lưu ảnh từ trình duyệt: {saved.name}",
                            saved,
                            info,
                            "clipboard",
                        )

        # No image option found in context menu -> dismiss menu cleanly
        if menu_items or (_list_visible_top_hwnds() - before_hwnds):
            _press_escape()
            time.sleep(0.08)

        user32.SetCursorPos(int(cx), int(cy))

        # Tier 3: Clean UIA ImageControl screenshot bounds fallback
        if uia_image_bbox is not None:
            try:
                shot = ImageGrab.grab(bbox=uia_image_bbox, all_screens=True)
                buf = io.BytesIO()
                shot.save(buf, format="PNG")
                saved, info, is_dup = save_image_bytes(buf.getvalue(), save_dir)
                if saved and info:
                    if is_dup:
                        return GrabResult(
                            "duplicate",
                            f"Ảnh đã có sẵn: {saved.name}",
                            saved,
                            info,
                            "uia_bounds",
                        )
                    return GrabResult(
                        "saved",
                        f"Đã chụp khung ảnh: {saved.name}",
                        saved,
                        info,
                        "uia_bounds",
                    )
            except Exception:
                pass

    # Tier 4: Signal UI to launch sleek interactive Region Snip overlay
    return GrabResult(
        "need_snip",
        "Không tìm thấy link ảnh gốc trực tiếp — hãy kéo chọn vùng ảnh!",
        method="snip",
    )


def grab_from_clipboard(save_dir: Path) -> GrabResult:
    """Save image directly from current Windows clipboard (image data, file, or image URL)."""
    clip = read_clipboard_image_bytes()
    if clip is None:
        return GrabResult("error", "Clipboard hiện không có ảnh hoặc đường dẫn ảnh hợp lệ.")
    raw, src_url = clip
    saved, info, is_dup = save_image_bytes(raw, save_dir, source_url=src_url)
    if saved and info:
        if is_dup:
            return GrabResult("duplicate", f"Ảnh đã có sẵn: {saved.name}", saved, info, "clipboard")
        return GrabResult("saved", f"Đã lưu ảnh từ Clipboard: {saved.name}", saved, info, "clipboard")
    return GrabResult("error", "Không thể đọc dữ liệu ảnh từ Clipboard.")


def save_snipped_region(bbox: tuple[int, int, int, int], save_dir: Path) -> GrabResult:
    """Capture a user-selected screen region (physical coords) and save to HutaoImages."""
    l, t, r, b = bbox
    if (r - l) < 12 or (b - t) < 12:
        return GrabResult("error", "Vùng chọn quá nhỏ.")
    try:
        shot = ImageGrab.grab(bbox=(l, t, r, b), all_screens=True)
        buf = io.BytesIO()
        shot.save(buf, format="PNG")
        saved, info, is_dup = save_image_bytes(buf.getvalue(), save_dir)
        if saved and info:
            if is_dup:
                return GrabResult("duplicate", f"Ảnh đã có sẵn: {saved.name}", saved, info, "snip")
            return GrabResult("saved", f"Đã lưu vùng ảnh: {saved.name}", saved, info, "snip")
        return GrabResult("error", "Không thể lưu ảnh vừa chụp.")
    except Exception as exc:
        return GrabResult("error", f"Lỗi chụp vùng ảnh: {exc}")
