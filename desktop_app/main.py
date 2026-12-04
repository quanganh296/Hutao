"""Main entry point for HutaoDot — White Dot Image Grabber & Auto-Sync Desktop App."""

from __future__ import annotations

import ctypes
import os
import sys
import webbrowser
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from config import (
    AppConfig,
    load_config,
    save_config,
    set_windows_startup,
)
from grabber import (
    GrabResult,
    grab_from_clipboard,
    grab_image_at_point,
    save_snipped_region,
)
from sync_engine import GallerySyncEngine
from ui_widgets import (
    FloatingWhiteDot,
    HuTaoToast,
    MENU_QSS,
    RegionSnipOverlay,
    SettingsDialog,
    build_tray_icon,
)

ERROR_ALREADY_EXISTS = 183


class _GrabWorker(QThread):
    finished_result = Signal(object)  # GrabResult

    def __init__(self, mode: str, save_dir: Path, payload=None) -> None:
        super().__init__()
        self._mode = mode
        self._save_dir = save_dir
        self._payload = payload

    def run(self) -> None:
        if self._mode == "point":
            cx, cy = self._payload
            res = grab_image_at_point(cx, cy, self._save_dir)
        elif self._mode == "clipboard":
            res = grab_from_clipboard(self._save_dir)
        elif self._mode == "snip":
            res = save_snipped_region(self._payload, self._save_dir)
        else:
            res = GrabResult("error", "Chế độ chụp không hợp lệ.")
        self.finished_result.emit(res)


class _SyncBridge(QObject):
    """Thread-safe signal bridge from SyncEngine background threads into Qt GUI thread."""

    status_changed = Signal(str, str)


class HutaoDotApp(QObject):
    def __init__(self, qt_app: QApplication) -> None:
        super().__init__()
        self.qt_app = qt_app
        self.config: AppConfig = load_config()
        self._worker: Optional[_GrabWorker] = None
        self._is_grabbing = False

        self.sync_bridge = _SyncBridge()
        self.sync_bridge.status_changed.connect(self._on_sync_status)

        self.sync_engine = GallerySyncEngine(
            self.config,
            on_status=lambda s, m: self.sync_bridge.status_changed.emit(s, m),
        )

        self.dot = FloatingWhiteDot(self.config)
        self.toast = HuTaoToast()
        self.snip_overlay = RegionSnipOverlay()

        self._connect_signals()
        self._setup_tray()

        self.dot.show()
        self.sync_engine.start_watching()

        # Perform a quiet startup sync if folder already has images
        if self.config.auto_sync:
            QTimer.singleShot(1500, self.sync_engine.sync_now_async)

        self.toast.show_message(
            "🌸 HutaoDot đã sẵn sàng!",
            "Kéo dấu chấm trắng lên ảnh bất kỳ rồi bấm chuột phải để tải & tự lên Web.",
            accent="#ef4444",
            duration_ms=4000,
        )

    def _connect_signals(self) -> None:
        self.dot.grab_requested.connect(self._start_point_grab)
        self.dot.snip_requested.connect(self._start_snip_mode)
        self.dot.clipboard_requested.connect(self._start_clipboard_grab)
        self.dot.open_web_requested.connect(self._open_web)
        self.dot.open_folder_requested.connect(self._open_folder)
        self.dot.sync_now_requested.connect(self._trigger_manual_sync)
        self.dot.toggle_instant_requested.connect(self._toggle_instant_mode)
        self.dot.settings_requested.connect(self._open_settings)
        self.dot.quit_requested.connect(self._quit)
        self.dot.position_changed.connect(self._save_dot_position)

        self.snip_overlay.region_selected.connect(self._on_snip_selected)
        self.snip_overlay.cancelled.connect(self._on_snip_cancelled)

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(build_tray_icon(), self.qt_app)
        self.tray.setToolTip("HutaoDot — Lưu ảnh Hu Tao & Tự đồng bộ Web")

        menu = QMenu()
        menu.setStyleSheet(MENU_QSS)

        act_toggle = menu.addAction("⚪  Hiện / Ẩn dấu chấm trắng")
        act_toggle.triggered.connect(self._toggle_dot_visibility)

        act_snip = menu.addAction("✂️  Chụp vùng ảnh (Kéo khung)")
        act_snip.triggered.connect(self._start_snip_mode)

        act_clip = menu.addAction("📋  Lưu ảnh từ Clipboard")
        act_clip.triggered.connect(self._start_clipboard_grab)

        menu.addSeparator()

        act_sync = menu.addAction("🔄  Đồng bộ lên Web ngay")
        act_sync.triggered.connect(self._trigger_manual_sync)

        act_web = menu.addAction("🌐  Mở Web Hu Tao Gallery")
        act_web.triggered.connect(self._open_web)

        act_folder = menu.addAction("📁  Mở thư mục HutaoImages")
        act_folder.triggered.connect(self._open_folder)

        menu.addSeparator()

        act_settings = menu.addAction("⚙️  Cài đặt")
        act_settings.triggered.connect(self._open_settings)

        act_quit = menu.addAction("❌  Thoát HutaoDot")
        act_quit.triggered.connect(self._quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._toggle_dot_visibility()

    def _toggle_dot_visibility(self) -> None:
        if self.dot.isVisible():
            self.dot.hide()
        else:
            self.dot.show()
            self.dot.raise_()

    def _save_dot_position(self, x: int, y: int) -> None:
        self.config.dot_x = x
        self.config.dot_y = y
        save_config(self.config)

    def _toggle_instant_mode(self, enabled: bool) -> None:
        self.config.instant_right_click = enabled
        save_config(self.config)
        self.dot.apply_config(self.config)
        msg = (
            "Đã BẬT chế độ tải ngay khi chuột phải! (Giữ Shift + Chuột phải để mở menu)"
            if enabled
            else "Đã chuyển về chế độ mở menu khi chuột phải."
        )
        self.toast.show_message("⚡ Chế độ chuột phải", msg, accent="#fbbf24", duration_ms=3600)

    def _start_point_grab(self, cx: int, cy: int) -> None:
        if self._is_grabbing:
            return
        self._is_grabbing = True
        self.dot.hide()
        self.toast.hide()
        QApplication.processEvents()

        # Small delay so Windows DWM fully removes the dot window before hit-testing
        QTimer.singleShot(90, lambda: self._launch_worker("point", (cx, cy)))

    def _start_clipboard_grab(self) -> None:
        if self._is_grabbing:
            return
        self._is_grabbing = True
        self.dot.set_visual_state("busy")
        self._launch_worker("clipboard", None)

    def _start_snip_mode(self) -> None:
        if self._is_grabbing:
            return
        self._is_grabbing = True
        self.dot.hide()
        self.toast.hide()
        QApplication.processEvents()
        QTimer.singleShot(80, self.snip_overlay.start_snip)

    def _on_snip_selected(self, l: int, t: int, r: int, b: int) -> None:
        self._launch_worker("snip", (l, t, r, b))

    def _on_snip_cancelled(self) -> None:
        self._is_grabbing = False
        self.dot.show()
        self.dot.raise_()
        self.dot.set_visual_state("idle")

    def _launch_worker(self, mode: str, payload) -> None:
        save_dir = self.config.ensure_dirs()
        self._worker = _GrabWorker(mode, save_dir, payload)
        self._worker.finished_result.connect(self._on_grab_finished)
        self._worker.start()

    def _on_grab_finished(self, res: GrabResult) -> None:
        self._is_grabbing = False

        if res.status == "need_snip":
            # Smoothly fall back to Region Snip Overlay
            self._is_grabbing = True
            self.snip_overlay.start_snip()
            return

        self.dot.show()
        self.dot.raise_()

        if res.status == "saved" and res.path is not None:
            info = res.info or {}
            self.sync_engine.record_image_metadata(res.path.name, info)
            dims = f"{info.get('width', 0)}×{info.get('height', 0)}"
            size_kb = max(1, int((info.get("size", 0) or 0) / 1024))
            sub = (
                f"{res.path.name} ({dims} • {size_kb} KB)\nĐang tự động đẩy lên Web..."
                if self.config.auto_sync
                else f"{res.path.name} ({dims} • {size_kb} KB) — Đã lưu vào HutaoImages"
            )
            self.toast.show_message(
                "🔥 Đã tải ảnh Hu Tao!",
                sub,
                image_path=res.path,
                accent="#ef4444",
                duration_ms=4200,
            )
            if self.config.auto_sync:
                self.dot.set_visual_state("busy")
                self.sync_engine.schedule_sync(delay=0.6)
            else:
                self.dot.set_visual_state("success", auto_reset_ms=1600)

        elif res.status == "duplicate" and res.path is not None:
            self.dot.set_visual_state("idle")
            self.toast.show_message(
                "⚠️ Ảnh này đã có sẵn!",
                f"{res.path.name} đã tồn tại trong HutaoImages.",
                image_path=res.path,
                accent="#fbbf24",
                duration_ms=3500,
            )

        else:
            self.dot.set_visual_state("error", auto_reset_ms=1600)
            self.toast.show_message(
                "❌ Không thể tải ảnh",
                res.message,
                accent="#ef4444",
                duration_ms=3800,
            )

    def _on_sync_status(self, state: str, message: str) -> None:
        self.dot.set_sync_status_text(message)
        if state == "syncing":
            self.dot.set_visual_state("busy")
        elif state == "idle":
            self.dot.set_visual_state("idle")
        elif state == "ok":
            self.dot.set_visual_state("success", auto_reset_ms=1800)
            self.toast.show_message(
                "✨ Đồng bộ Web thành công!",
                message,
                accent="#22c55e",
                duration_ms=3200,
            )
        elif state == "error":
            self.dot.set_visual_state("error", auto_reset_ms=2200)
            self.toast.show_message(
                "⚠️ Lỗi đồng bộ lên Web",
                message,
                accent="#ef4444",
                duration_ms=5000,
            )

    def _trigger_manual_sync(self) -> None:
        self.sync_engine.sync_now_async(manual=True)

    def _open_web(self) -> None:
        webbrowser.open(self.config.web_url)

    def _open_folder(self) -> None:
        folder = self.config.ensure_dirs()
        os.startfile(str(folder))

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.config)
        if dlg.exec():
            new_cfg = dlg.build_updated_config()
            set_windows_startup(new_cfg.start_with_windows)
            self.config = new_cfg
            save_config(new_cfg)
            self.dot.apply_config(new_cfg)
            self.sync_engine.update_config(new_cfg)
            self.toast.show_message(
                "⚙️ Đã lưu cài đặt",
                "Các thay đổi đã được áp dụng ngay lập tức.",
                accent="#22c55e",
                duration_ms=2800,
            )

    def _quit(self) -> None:
        self.sync_engine.stop_watching()
        self.tray.hide()
        self.dot.close()
        self.qt_app.quit()


def acquire_single_instance_mutex():
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, True, "Global\\HutaoDotSingleInstanceMutex_v1")
    last_err = kernel32.GetLastError()
    if last_err == ERROR_ALREADY_EXISTS:
        return None
    return handle


def main() -> int:
    mutex = acquire_single_instance_mutex()
    if mutex is None:
        return 0

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("HutaoDot")

    controller = HutaoDotApp(app)
    _ = controller  # keep strong reference
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
