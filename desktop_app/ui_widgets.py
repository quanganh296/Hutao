"""PySide6 UI components for HutaoDot: FloatingWhiteDot, HuTaoToast, RegionSnipOverlay, SettingsDialog."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import math
from pathlib import Path
from typing import Optional

from PySide6.QtCore import (
    QPoint,
    QRect,
    QRectF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QIcon,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from config import AppConfig, get_windows_startup

user32 = ctypes.windll.user32

MENU_QSS = """
QMenu {
    background-color: #160e12;
    color: #faf5f0;
    border: 1px solid rgba(239, 68, 68, 0.45);
    border-radius: 12px;
    padding: 6px;
    font-family: 'Segoe UI', sans-serif;
    font-size: 13px;
}
QMenu::item {
    padding: 8px 16px;
    border-radius: 7px;
    margin: 2px 2px;
}
QMenu::item:selected {
    background-color: rgba(220, 38, 38, 0.35);
    color: #ffffff;
}
QMenu::item:disabled {
    color: #8b767c;
}
QMenu::separator {
    height: 1px;
    background: rgba(255, 224, 214, 0.10);
    margin: 5px 8px;
}
QMenu::indicator {
    width: 14px;
    height: 14px;
    margin-left: 4px;
}
"""

DIALOG_QSS = """
QDialog {
    background-color: #140d11;
    color: #faf5f0;
    font-family: 'Segoe UI', sans-serif;
    font-size: 13px;
}
QLabel {
    color: #e5d8dc;
}
QLineEdit {
    background-color: #0b080b;
    color: #faf5f0;
    border: 1px solid rgba(255, 224, 214, 0.14);
    border-radius: 8px;
    padding: 7px 10px;
}
QLineEdit:focus {
    border-color: #ef4444;
}
QCheckBox {
    color: #faf5f0;
    spacing: 8px;
}
QPushButton {
    background-color: rgba(255, 255, 255, 0.08);
    color: #faf5f0;
    border: 1px solid rgba(255, 224, 214, 0.15);
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: rgba(239, 68, 68, 0.28);
    border-color: rgba(239, 68, 68, 0.55);
}
QPushButton#primaryBtn {
    background-color: #dc2626;
    border-color: #ef4444;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#primaryBtn:hover {
    background-color: #ef4444;
}
"""


def get_window_physical_center(widget: QWidget) -> tuple[int, int]:
    """Return the exact physical screen pixel center of a Qt widget via Win32 GetWindowRect."""
    rect = wt.RECT()
    hwnd = int(widget.winId())
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return (int(rect.left) + int(rect.right)) // 2, (int(rect.top) + int(rect.bottom)) // 2
    # Fallback to cursor position
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def build_tray_icon() -> QIcon:
    """Create a crisp Hu Tao plum blossom + white dot QIcon programmatically."""
    size = 64
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)

    # Dark rounded badge
    p.setBrush(QColor("#1a0c10"))
    p.setPen(QPen(QColor("#ef4444"), 3))
    p.drawRoundedRect(3, 3, size - 6, size - 6, 16, 16)

    # 5 crimson petals
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#dc2626"))
    cx, cy = size / 2, size / 2
    for i in range(5):
        angle = math.radians(i * 72 - 90)
        px = cx + math.cos(angle) * 12
        py = cy + math.sin(angle) * 12
        p.drawEllipse(QRectF(px - 8.5, py - 8.5, 17, 17))

    # Crisp white center dot
    p.setBrush(QColor("#ffffff"))
    p.setPen(QPen(QColor("#fbbf24"), 2.2))
    p.drawEllipse(QRectF(cx - 8, cy - 8, 16, 16))
    p.end()
    return QIcon(pix)


class FloatingWhiteDot(QWidget):
    """Always-on-top draggable glowing white dot overlay."""

    grab_requested = Signal(int, int)  # physical (cx, cy)
    snip_requested = Signal()
    clipboard_requested = Signal()
    open_web_requested = Signal()
    open_folder_requested = Signal()
    sync_now_requested = Signal()
    toggle_instant_requested = Signal(bool)
    settings_requested = Signal()
    quit_requested = Signal()
    position_changed = Signal(int, int)

    def __init__(self, config: AppConfig) -> None:
        super().__init__(
            None,
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool,
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)

        self.config = config
        self._dragging = False
        self._drag_offset = QPoint()
        self._hovered = False
        self._visual_state = "idle"  # idle | busy | success | error
        self._sync_status_text = "Sẵn sàng đồng bộ"
        self._pulse_phase = 0.0

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)
        self._anim_timer.timeout.connect(self._tick_anim)

        self._reset_timer = QTimer(self)
        self._reset_timer.setSingleShot(True)
        self._reset_timer.timeout.connect(lambda: self.set_visual_state("idle"))

        self.apply_config(config)
        self._restore_initial_position()

    def apply_config(self, config: AppConfig) -> None:
        self.config = config
        pad = 16
        canvas_size = max(36, int(config.dot_size) + pad * 2)
        self.setFixedSize(canvas_size, canvas_size)
        self.setWindowOpacity(max(0.45, min(1.0, float(config.dot_opacity))))
        mode_hint = (
            "Chuột phải: Tải ảnh ngay (Shift+Chuột phải: Menu)"
            if config.instant_right_click
            else "Chuột phải: Mở menu tải ảnh • Chuột giữa: Tải ngay"
        )
        self.setToolTip(f"HutaoDot — Kéo đặt lên ảnh bất kỳ\n{mode_hint}")
        self.update()

    def _restore_initial_position(self) -> None:
        primary = QGuiApplication.primaryScreen()
        geo = primary.availableGeometry() if primary else QRect(0, 0, 1920, 1080)
        x, y = self.config.dot_x, self.config.dot_y
        # Ensure saved position is visible on at least one active screen
        valid = False
        if x >= 0 or y >= 0:
            pt = QPoint(x + self.width() // 2, y + self.height() // 2)
            for s in QGuiApplication.screens():
                if s.geometry().contains(pt):
                    valid = True
                    break
        if not valid:
            x = geo.right() - self.width() - 60
            y = geo.top() + int(geo.height() * 0.25)
        self.move(x, y)

    def set_sync_status_text(self, text: str) -> None:
        self._sync_status_text = text

    def set_visual_state(self, state: str, auto_reset_ms: int = 0) -> None:
        self._visual_state = state
        self._reset_timer.stop()
        if state == "busy":
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            self._anim_timer.stop()
        if auto_reset_ms > 0:
            self._reset_timer.start(auto_reset_ms)
        self.update()

    def _tick_anim(self) -> None:
        self._pulse_phase = (self._pulse_phase + 0.18) % (math.pi * 2)
        self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
        elif event.button() == Qt.MiddleButton:
            cx, cy = get_window_physical_center(self)
            self.grab_requested.emit(cx, cy)
            event.accept()
        elif event.button() == Qt.RightButton:
            cx, cy = get_window_physical_center(self)
            shift_held = bool(event.modifiers() & Qt.ShiftModifier)
            if self.config.instant_right_click and not shift_held:
                self.grab_requested.emit(cx, cy)
            else:
                self._open_context_menu(cx, cy, event.globalPosition().toPoint())
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging and (event.buttons() & Qt.LeftButton):
            target = event.globalPosition().toPoint() - self._drag_offset
            self.move(target)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.OpenHandCursor)
            pos = self.pos()
            self.position_changed.emit(pos.x(), pos.y())
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _open_context_menu(self, phys_cx: int, phys_cy: int, global_pt: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(MENU_QSS)

        act_grab = menu.addAction("📥  Tải ảnh này về HutaoImages")
        bold_font = QFont(act_grab.font())
        bold_font.setBold(True)
        act_grab.setFont(bold_font)
        act_grab.triggered.connect(lambda: self.grab_requested.emit(phys_cx, phys_cy))

        act_snip = menu.addAction("✂️  Chụp vùng ảnh (Kéo khung)")
        act_snip.triggered.connect(self.snip_requested.emit)

        act_clip = menu.addAction("📋  Lưu ảnh từ Clipboard")
        act_clip.triggered.connect(self.clipboard_requested.emit)

        menu.addSeparator()

        act_instant = menu.addAction("⚡  Tải ngay khi bấm chuột phải")
        act_instant.setCheckable(True)
        act_instant.setChecked(self.config.instant_right_click)
        act_instant.triggered.connect(lambda checked: self.toggle_instant_requested.emit(checked))

        menu.addSeparator()

        act_status = menu.addAction(f"☁️  {self._sync_status_text}")
        act_status.setEnabled(False)

        act_sync = menu.addAction("🔄  Đồng bộ lên Web ngay")
        act_sync.triggered.connect(self.sync_now_requested.emit)

        act_web = menu.addAction("🌐  Mở Web Hu Tao Gallery")
        act_web.triggered.connect(self.open_web_requested.emit)

        act_folder = menu.addAction("📁  Mở thư mục HutaoImages")
        act_folder.triggered.connect(self.open_folder_requested.emit)

        menu.addSeparator()

        act_settings = menu.addAction("⚙️  Cài đặt")
        act_settings.triggered.connect(self.settings_requested.emit)

        act_quit = menu.addAction("❌  Thoát HutaoDot")
        act_quit.triggered.connect(self.quit_requested.emit)

        menu.exec(global_pt + QPoint(14, 6))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        radius = float(self.config.dot_size) / 2.0

        # Outer aura glow depending on state
        if self._visual_state == "busy":
            pulse = 0.55 + 0.45 * math.sin(self._pulse_phase)
            aura_color = QColor(239, 68, 68, int(115 + 75 * pulse))
            ring_color = QColor("#fbbf24")
        elif self._visual_state == "success":
            aura_color = QColor(34, 197, 94, 155)
            ring_color = QColor("#22c55e")
        elif self._visual_state == "error":
            aura_color = QColor(239, 68, 68, 170)
            ring_color = QColor("#ef4444")
        elif self._hovered or self._dragging:
            aura_color = QColor(239, 68, 68, 120)
            ring_color = QColor("#ef4444")
        else:
            aura_color = QColor(15, 10, 14, 95)
            ring_color = QColor(20, 12, 16, 185)

        aura_r = radius + 11.0
        grad = QRadialGradient(cx, cy, aura_r)
        grad.setColorAt(0.45, aura_color)
        grad.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(grad))
        p.drawEllipse(QRectF(cx - aura_r, cy - aura_r, aura_r * 2, aura_r * 2))

        # Busy rotating arc indicator
        if self._visual_state == "busy":
            arc_r = radius + 4.5
            pen = QPen(QColor("#fbbf24"), 2.4, Qt.SolidLine, Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            start_deg = int(math.degrees(self._pulse_phase) * 2) % 360
            p.drawArc(
                QRectF(cx - arc_r, cy - arc_r, arc_r * 2, arc_r * 2),
                start_deg * 16,
                140 * 16,
            )

        # Crisp White Dot body with subtle contrast border so visible on white & dark pages
        dot_grad = QRadialGradient(cx - radius * 0.25, cy - radius * 0.25, radius * 1.4)
        dot_grad.setColorAt(0.0, QColor("#ffffff"))
        dot_grad.setColorAt(0.85, QColor("#f8f5f6"))
        dot_grad.setColorAt(1.0, QColor("#e5dde0"))

        border_width = 2.0 if (self._hovered or self._visual_state != "idle") else 1.6
        p.setPen(QPen(ring_color, border_width))
        p.setBrush(QBrush(dot_grad))
        p.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))

        # Tiny subtle crimson crosshair pip in center on hover for precision targeting
        if self._hovered and self._visual_state == "idle":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(220, 38, 38, 170))
            p.drawEllipse(QRectF(cx - 2.2, cy - 2.2, 4.4, 4.4))

        p.end()


class HuTaoToast(QWidget):
    """Sleek floating bottom-right notification with optional image thumbnail preview."""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

        self._accent = QColor("#ef4444")
        self._title = ""
        self._subtitle = ""
        self._thumb: Optional[QPixmap] = None

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

        self.setFixedSize(360, 86)

    def show_message(
        self,
        title: str,
        subtitle: str = "",
        image_path: Optional[Path] = None,
        accent: str = "#ef4444",
        duration_ms: int = 4200,
    ) -> None:
        self._title = title
        self._subtitle = subtitle
        self._accent = QColor(accent)
        self._thumb = None

        if image_path and image_path.exists():
            pm = QPixmap(str(image_path))
            if not pm.isNull():
                self._thumb = pm.scaled(
                    58, 58, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
                )

        screen = QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        self.move(geo.right() - self.width() - 20, geo.bottom() - self.height() - 20)
        self.update()
        self.show()
        self.raise_()
        self._hide_timer.start(duration_ms)

    def mousePressEvent(self, _event) -> None:
        self.hide()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        rect = QRectF(4, 4, self.width() - 8, self.height() - 8)
        path = QPainterPath()
        path.addRoundedRect(rect, 14, 14)

        p.fillPath(path, QColor(20, 12, 16, 242))
        p.setPen(QPen(QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 170), 1.4))
        p.drawPath(path)

        # Left accent bar
        bar = QPainterPath()
        bar.addRoundedRect(QRectF(4, 14, 4, self.height() - 28), 2, 2)
        p.fillPath(bar, self._accent)

        text_x = 18
        if self._thumb is not None:
            thumb_rect = QRectF(16, 14, 58, 58)
            clip = QPainterPath()
            clip.addRoundedRect(thumb_rect, 9, 9)
            p.save()
            p.setClipPath(clip)
            # Center crop scaled pixmap
            sx = max(0, (self._thumb.width() - 58) // 2)
            sy = max(0, (self._thumb.height() - 58) // 2)
            p.drawPixmap(16, 14, self._thumb, sx, sy, 58, 58)
            p.restore()
            text_x = 86

        text_w = self.width() - text_x - 16

        title_font = QFont("Segoe UI", 10)
        title_font.setBold(True)
        p.setFont(title_font)
        p.setPen(QColor("#faf5f0"))
        p.drawText(
            QRect(text_x, 16, text_w, 26),
            Qt.AlignLeft | Qt.AlignVCenter,
            self._title,
        )

        sub_font = QFont("Segoe UI", 9)
        p.setFont(sub_font)
        p.setPen(QColor("#c7b6ba"))
        p.drawText(
            QRect(text_x, 42, text_w, 30),
            Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap,
            self._subtitle,
        )
        p.end()


class RegionSnipOverlay(QWidget):
    """Translucent multi-monitor drag-to-capture overlay fallback."""

    region_selected = Signal(int, int, int, int)  # physical (l, t, r, b)
    cancelled = Signal()

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool,
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setCursor(Qt.CrossCursor)

        self._selecting = False
        self._start_local = QPoint()
        self._end_local = QPoint()
        self._start_phys: tuple[int, int] = (0, 0)
        self._end_phys: tuple[int, int] = (0, 0)

    def start_snip(self) -> None:
        # Cover virtual desktop across all monitors
        union = QRect()
        for screen in QGuiApplication.screens():
            union = union.united(screen.geometry())
        self.setGeometry(union)
        self._selecting = False
        self._start_local = QPoint()
        self._end_local = QPoint()
        self.show()
        self.raise_()
        self.activateWindow()

    def _cursor_phys(self) -> tuple[int, int]:
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        return int(pt.x), int(pt.y)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.hide()
            self.cancelled.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.RightButton:
            self.hide()
            self.cancelled.emit()
            return
        if event.button() == Qt.LeftButton:
            self._selecting = True
            self._start_local = event.position().toPoint()
            self._end_local = self._start_local
            self._start_phys = self._cursor_phys()
            self._end_phys = self._start_phys
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._selecting:
            self._end_local = event.position().toPoint()
            self._end_phys = self._cursor_phys()
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self._selecting:
            self._selecting = False
            self._end_phys = self._cursor_phys()
            self.hide()
            l = min(self._start_phys[0], self._end_phys[0])
            t = min(self._start_phys[1], self._end_phys[1])
            r = max(self._start_phys[0], self._end_phys[0])
            b = max(self._start_phys[1], self._end_phys[1])
            if (r - l) >= 12 and (b - t) >= 12:
                QTimer.singleShot(80, lambda: self.region_selected.emit(l, t, r, b))
            else:
                self.cancelled.emit()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        # Dark translucent veil
        p.fillRect(self.rect(), QColor(11, 8, 11, 130))

        # Instruction pill centered at top of primary screen
        primary = QGuiApplication.primaryScreen()
        pgeo = primary.geometry() if primary else self.rect()
        local_center_x = pgeo.center().x() - self.geometry().left()
        banner = QRect(local_center_x - 270, 26, 540, 38)
        bp = QPainterPath()
        bp.addRoundedRect(QRectF(banner), 19, 19)
        p.fillPath(bp, QColor(20, 12, 16, 235))
        p.setPen(QPen(QColor("#ef4444"), 1.3))
        p.drawPath(bp)
        p.setPen(QColor("#faf5f0"))
        font = QFont("Segoe UI", 10)
        font.setBold(True)
        p.setFont(font)
        p.drawText(
            banner,
            Qt.AlignCenter,
            "✂️  Kéo chuột chọn vùng ảnh Hu Tao cần lưu  •  ESC / Chuột phải để hủy",
        )

        if self._selecting:
            sel = QRect(self._start_local, self._end_local).normalized()
            if sel.width() > 2 and sel.height() > 2:
                # Punch clear hole in dark overlay
                p.setCompositionMode(QPainter.CompositionMode_Clear)
                p.fillRect(sel, Qt.transparent)
                p.setCompositionMode(QPainter.CompositionMode_SourceOver)

                p.setPen(QPen(QColor("#ef4444"), 2.2))
                p.drawRect(sel)

                pw = abs(self._end_phys[0] - self._start_phys[0])
                ph = abs(self._end_phys[1] - self._start_phys[1])
                dim_rect = QRect(sel.left(), max(8, sel.top() - 28), 112, 24)
                p.fillRect(dim_rect, QColor(220, 38, 38, 225))
                p.setPen(QColor("#ffffff"))
                p.setFont(QFont("Consolas", 9, QFont.Bold))
                p.drawText(dim_rect, Qt.AlignCenter, f"{pw} × {ph}")

        p.end()


class SettingsDialog(QDialog):
    """Hu Tao themed configuration dialog."""

    def __init__(self, config: AppConfig, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Cài đặt HutaoDot")
        self.setWindowIcon(build_tray_icon())
        self.setMinimumWidth(470)
        self.setStyleSheet(DIALOG_QSS)
        self._config = config

        layout = QVBoxLayout(self)
        layout.setSpacing(14)

        form = QFormLayout()
        form.setSpacing(10)

        # Images folder row
        folder_row = QHBoxLayout()
        self.ed_folder = QLineEdit(config.images_dir)
        btn_browse = QPushButton("Chọn...")
        btn_browse.clicked.connect(self._browse_folder)
        folder_row.addWidget(self.ed_folder)
        folder_row.addWidget(btn_browse)
        form.addRow("Thư mục HutaoImages:", folder_row)

        self.ed_repo = QLineEdit(config.github_repo)
        form.addRow("GitHub Repo:", self.ed_repo)

        self.ed_branch = QLineEdit(config.gallery_branch)
        form.addRow("Nhánh dữ liệu ảnh:", self.ed_branch)

        self.ed_web = QLineEdit(config.web_url)
        form.addRow("Đường dẫn Web:", self.ed_web)

        self.ed_token = QLineEdit(config.github_token)
        self.ed_token.setEchoMode(QLineEdit.Password)
        self.ed_token.setPlaceholderText("Để trống sẽ tự đồng bộ nền qua Git đã đăng nhập")
        form.addRow("GitHub Token (tuỳ chọn):", self.ed_token)

        # Dot size slider
        size_row = QHBoxLayout()
        self.sl_size = QSlider(Qt.Horizontal)
        self.sl_size.setRange(16, 38)
        self.sl_size.setValue(int(config.dot_size))
        self.lbl_size = QLabel(f"{config.dot_size} px")
        self.sl_size.valueChanged.connect(lambda v: self.lbl_size.setText(f"{v} px"))
        size_row.addWidget(self.sl_size)
        size_row.addWidget(self.lbl_size)
        form.addRow("Kích thước dấu chấm:", size_row)

        layout.addLayout(form)

        self.chk_instant = QCheckBox("⚡ Tải ngay lập tức khi bấm chuột phải vào dấu chấm (Shift+Chuột phải mở menu)")
        self.chk_instant.setChecked(config.instant_right_click)
        layout.addWidget(self.chk_instant)

        self.chk_auto_sync = QCheckBox("☁️ Tự động đẩy ảnh mới từ HutaoImages lên Web (không cần push thủ công)")
        self.chk_auto_sync.setChecked(config.auto_sync)
        layout.addWidget(self.chk_auto_sync)

        self.chk_sync_del = QCheckBox("🗑️ Đồng bộ xóa ảnh trên Web khi xóa file trong HutaoImages")
        self.chk_sync_del.setChecked(config.sync_deletions)
        layout.addWidget(self.chk_sync_del)

        self.chk_startup = QCheckBox("🚀 Tự khởi động HutaoDot cùng Windows")
        self.chk_startup.setChecked(get_windows_startup())
        layout.addWidget(self.chk_startup)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton("Hủy")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Lưu cài đặt")
        btn_save.setObjectName("primaryBtn")
        btn_save.clicked.connect(self.accept)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_save)
        layout.addLayout(btns)

    def _browse_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Chọn thư mục lưu ảnh Hu Tao", self.ed_folder.text())
        if chosen:
            self.ed_folder.setText(chosen)

    def build_updated_config(self) -> AppConfig:
        repo = self.ed_repo.text().strip() or "quanganh296/Hutao"
        return AppConfig(
            images_dir=self.ed_folder.text().strip() or self._config.images_dir,
            github_repo=repo,
            remote_url=f"https://github.com/{repo}.git",
            gallery_branch=self.ed_branch.text().strip() or "gallery-data",
            web_url=self.ed_web.text().strip() or self._config.web_url,
            github_token=self.ed_token.text().strip(),
            auto_sync=self.chk_auto_sync.isChecked(),
            sync_deletions=self.chk_sync_del.isChecked(),
            instant_right_click=self.chk_instant.isChecked(),
            dot_size=self.sl_size.value(),
            dot_opacity=self._config.dot_opacity,
            dot_x=self._config.dot_x,
            dot_y=self._config.dot_y,
            start_with_windows=self.chk_startup.isChecked(),
        )
