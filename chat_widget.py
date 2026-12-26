# -*- coding: utf-8 -*-
"""
Плавающий семейный чат со скриншотами для «Дневника самообучающегося» (7 класс).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import QBuffer, QIODevice, QMimeData, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QImageReader, QKeyEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from database import StudyDatabase

try:
    from sound_fx import play_icq_message_sound
except Exception:
    def play_icq_message_sound() -> bool:
        return False

ALLOWED_CHAT_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif", ".bmp"}
CHAT_IMAGE_FILE_FILTER = "Изображения (*.png *.jpg *.jpeg *.jfif *.JFIF *.webp *.gif *.bmp)"


def _load_qimage_safe(image_path: str) -> QImage:
    """Надёжно загружает изображение (включая .jfif / .JFIF) с определением формата по содержимому."""
    if not image_path:
        return QImage()
    reader = QImageReader(image_path)
    reader.setAutoTransform(True)
    reader.setDecideFormatFromContent(True)
    img = reader.read()
    if not img.isNull():
        return img
    img = QImage(image_path)
    if not img.isNull():
        return img
    try:
        raw = Path(image_path).read_bytes()
        img = QImage.fromData(raw)
        if not img.isNull():
            return img
    except OSError:
        pass
    return QImage()


def _load_pixmap_safe(image_path: str) -> QPixmap:
    """Надёжно загружает QPixmap для любых поддерживаемых форматов (включая .jfif / .JFIF)."""
    img = _load_qimage_safe(image_path)
    if not img.isNull():
        return QPixmap.fromImage(img)
    return QPixmap(image_path)


def _qimage_to_png_bytes(image: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    data = bytes(buf.data())
    buf.close()
    return data


def _format_chat_time(raw: str) -> str:
    s = str(raw or "").strip()
    if len(s) >= 16:
        return f"{s[8:10]}.{s[5:7]} {s[11:16]}"
    return s


class ImageViewerDialog(QDialog):
    """Окно просмотра прикреплённой картинки/скриншота в полном размере."""

    def __init__(self, image_path: str, title: str = "Просмотр изображения", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)

        pix = _load_pixmap_safe(image_path)
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            max_w = int(avail.width() * 0.86)
            max_h = int(avail.height() * 0.82)
        else:
            max_w, max_h = 1100, 760

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(10)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)

        img_lbl = QLabel()
        img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if not pix.isNull():
            if pix.width() > max_w - 40 or pix.height() > max_h - 90:
                scaled = pix.scaled(
                    max_w - 40,
                    max_h - 90,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                img_lbl.setPixmap(scaled)
                self.resize(min(max_w, scaled.width() + 48), min(max_h, scaled.height() + 96))
            else:
                img_lbl.setPixmap(pix)
                self.resize(max(420, pix.width() + 48), max(300, pix.height() + 96))
        else:
            img_lbl.setText("Не удалось загрузить изображение.")
            self.resize(420, 220)

        scroll.setWidget(img_lbl)
        lay.addWidget(scroll, 1)

        btn_row = QHBoxLayout()
        info_lbl = QLabel(Path(image_path).name)
        info_lbl.setProperty("role", "muted")
        close_btn = QPushButton("Закрыть")
        close_btn.setProperty("btn", "secondary")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(info_lbl)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)


class ClickableImageLabel(QLabel):
    """Кликабельная миниатюра изображения в ленте чата."""

    clicked = Signal(str)

    def __init__(self, image_path: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._image_path = image_path
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Нажмите, чтобы открыть изображение в полном размере")

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._image_path:
            self.clicked.emit(self._image_path)
        super().mouseReleaseEvent(event)


class ChatInputEdit(QPlainTextEdit):
    """Поле ввода чата: Ctrl+V для скриншотов, Enter — отправка, Shift+Enter — новая строка."""

    image_pasted = Signal(QImage)
    send_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText("Сообщение... (Ctrl+V — вставить скриншот)")
        self.setFixedHeight(52)
        self.setTabChangesFocus(True)

    def canInsertFromMimeData(self, source: QMimeData) -> bool:
        if source.hasImage():
            return True
        if source.hasUrls():
            for url in source.urls():
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in ALLOWED_CHAT_IMAGE_EXTENSIONS:
                    return True
        return super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source: QMimeData) -> None:
        if source.hasImage():
            img = source.imageData()
            if isinstance(img, QImage) and not img.isNull():
                self.image_pasted.emit(img)
                return
            if isinstance(img, QPixmap) and not img.isNull():
                self.image_pasted.emit(img.toImage())
                return
        if source.hasUrls():
            for url in source.urls():
                if url.isLocalFile():
                    local_p = Path(url.toLocalFile())
                    if local_p.suffix.lower() in ALLOWED_CHAT_IMAGE_EXTENSIONS:
                        qimg = _load_qimage_safe(str(local_p))
                        if not qimg.isNull():
                            self.image_pasted.emit(qimg)
                            return
        super().insertFromMimeData(source)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_V and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            cb = QApplication.clipboard()
            if cb is not None:
                mime = cb.mimeData()
                if mime is not None and mime.hasImage():
                    img = cb.image()
                    if not img.isNull():
                        self.image_pasted.emit(img)
                        return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                self.send_requested.emit()
                return
        super().keyPressEvent(event)


class FloatingChatButton(QWidget):
    """
    Плавающая кнопка семейного чата с красным бейджем непрочитанных сообщений.
    Является дочерним виджетом MainWindow (не системный оверлей поверх других окон).
    """

    clicked = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setFixedSize(70, 70)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.fab_btn = QPushButton("💬", self)
        self.fab_btn.setGeometry(6, 10, 56, 56)
        self.fab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fab_btn.setToolTip("Семейный чат (нажмите, чтобы открыть)")
        self.fab_btn.setStyleSheet(
            """
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6229EE, stop:1 #9267FE);
                color: #FFFFFF;
                border: 2px solid #FFFFFF;
                border-radius: 28px;
                font-size: 24px;
                font-weight: 700;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #5520D6, stop:1 #8252F5);
            }
            QPushButton:pressed {
                background: #4C1D95;
            }
            """
        )
        self.fab_btn.clicked.connect(self.clicked.emit)

        self.badge_lbl = QLabel("", self)
        self.badge_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge_lbl.setStyleSheet(
            """
            QLabel {
                background-color: #EF4444;
                color: #FFFFFF;
                border: 2px solid #FFFFFF;
                border-radius: 12px;
                font-size: 11px;
                font-weight: 800;
                padding: 0px 4px;
            }
            """
        )
        self.badge_lbl.setFixedHeight(24)
        self.badge_lbl.setMinimumWidth(24)
        self.badge_lbl.hide()

        self._unread_count = 0

    def set_unread_count(self, count: int) -> None:
        self._unread_count = max(0, int(count or 0))
        if self._unread_count <= 0:
            self.badge_lbl.hide()
            self.fab_btn.setToolTip("Семейный чат")
            return
        text = "9+" if self._unread_count > 9 else str(self._unread_count)
        self.badge_lbl.setText(text)
        self.badge_lbl.adjustSize()
        w = max(24, self.badge_lbl.width() + 4)
        self.badge_lbl.setFixedSize(w, 24)
        self.badge_lbl.move(self.width() - w - 2, 2)
        self.badge_lbl.raise_()
        self.badge_lbl.show()
        self.fab_btn.setToolTip(f"Семейный чат — непрочитанных: {self._unread_count}")

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        margin_x = 18
        margin_y = 18
        x = max(8, parent.width() - self.width() - margin_x)
        y = max(68, parent.height() - self.height() - margin_y)
        self.move(x, y)
        self.raise_()
class FamilyChatPanel(QFrame):
    """
    Всплывающая панель семейного чата поверх текущего экрана внутри MainWindow.
    Не закрывает текущий урок и оформлена в светлом стиле styles.py.
    """

    def __init__(
        self,
        db: StudyDatabase,
        is_admin: bool = False,
        is_dev: bool = False,
        on_unread_changed: Optional[Callable[[int], None]] = None,
        on_new_remote_message: Optional[Callable[[dict[str, Any]], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self._is_admin = bool(is_admin or is_dev)
        self._is_dev = bool(is_dev)
        self._parent_identity = "dev" if self._is_dev else "dad"  # 'dad' | 'mom' | 'dev'
        self._on_unread_changed = on_unread_changed
        self._on_new_remote_message = on_new_remote_message

        self._messages: list[dict[str, Any]] = []
        self._last_rendered_signature: tuple[int, int, int] = (-1, -1, -1)
        self._last_seen_other_id: Optional[int] = None
        self._initialized_poll = False
        self.unread_count: int = 0

        self._pending_image_bytes: Optional[bytes] = None
        self._pending_image_name: str = "screenshot.png"
        self._pending_image_path: Optional[str] = None
        self._chat_sound_enabled: bool = self._load_chat_sound_setting()

        self.setObjectName("FamilyChatPanel")
        self.setStyleSheet(
            """
            QFrame#FamilyChatPanel {
                background-color: #FFFFFF;
                border: 1.5px solid #C4B5FD;
                border-radius: 18px;
            }
            """
        )
        self.setFixedSize(430, 560)
        self._build_ui()
        self.set_admin_mode(self._is_admin, is_dev=self._is_dev)
        self.hide()

    @property
    def current_reader_role(self) -> str:
        return "parents" if self._is_admin else "student"

    @property
    def current_sender_role(self) -> str:
        return self._parent_identity if self._is_admin else "student"

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QFrame()
        header.setStyleSheet(
            """
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6229EE, stop:1 #9267FE);
                border-top-left-radius: 16px;
                border-top-right-radius: 16px;
            }
            """
        )
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(16, 12, 12, 12)
        h_lay.setSpacing(8)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        title_lbl = QLabel("💬  Семейный чат")
        title_lbl.setStyleSheet("color: #FFFFFF; font-size: 14.5px; font-weight: 800; background: transparent;")
        self.sub_lbl = QLabel("Ученик и родители • общий чат")
        self.sub_lbl.setStyleSheet("color: #EDE9FE; font-size: 11px; font-weight: 600; background: transparent;")
        title_col.addWidget(title_lbl)
        title_col.addWidget(self.sub_lbl)
        h_lay.addLayout(title_col, 1)

        self.sound_btn = QPushButton("🔊")
        self.sound_btn.setFixedSize(30, 30)
        self.sound_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sound_btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.18); color: #FFFFFF; border: none; "
            "border-radius: 9px; font-size: 14px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,255,255,0.32); }"
        )
        self.sound_btn.clicked.connect(self._toggle_chat_sound)
        self._update_sound_button_ui()

        refresh_btn = QPushButton("↻")
        refresh_btn.setFixedSize(30, 30)
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.setToolTip("Обновить сообщения")
        refresh_btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.18); color: #FFFFFF; border: none; "
            "border-radius: 9px; font-size: 15px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,255,255,0.32); }"
        )
        refresh_btn.clicked.connect(lambda: self.refresh_messages(mark_read=True))

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(30, 30)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setToolTip("Свернуть чат")
        close_btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.18); color: #FFFFFF; border: none; "
            "border-radius: 9px; font-size: 13px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,255,255,0.32); }"
        )
        close_btn.clicked.connect(self.hide)

        h_lay.addWidget(self.sound_btn)
        h_lay.addWidget(refresh_btn)
        h_lay.addWidget(close_btn)
        root.addWidget(header)

        # ---- Панель выбора роли родителя (Папа / Мама) ----
        self.parent_bar = QFrame()
        self.parent_bar.setStyleSheet(
            "QFrame { background: #F5F3FF; border-bottom: 1px solid #E5E7F0; }"
        )
        pb_lay = QHBoxLayout(self.parent_bar)
        pb_lay.setContentsMargins(14, 7, 14, 7)
        pb_lay.setSpacing(8)

        pb_lbl = QLabel("Писать от имени:")
        pb_lbl.setStyleSheet("color: #4C1D95; font-size: 12px; font-weight: 700;")

        self.dad_btn = QPushButton("👨  Папа")
        self.dad_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dad_btn.clicked.connect(lambda: self._set_parent_identity("dad"))

        self.mom_btn = QPushButton("👩  Мама")
        self.mom_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mom_btn.clicked.connect(lambda: self._set_parent_identity("mom"))

        self.dev_btn = QPushButton("🛠  Разработчик")
        self.dev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dev_btn.clicked.connect(lambda: self._set_parent_identity("dev"))
        self.dev_btn.setVisible(self._is_dev)

        pb_lay.addWidget(pb_lbl)
        pb_lay.addWidget(self.dad_btn)
        pb_lay.addWidget(self.mom_btn)
        pb_lay.addWidget(self.dev_btn)
        pb_lay.addStretch()
        root.addWidget(self.parent_bar)

        # ---- Лента сообщений ----
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background: #F8FAFE; border: none; }")

        self.feed_container = QWidget()
        self.feed_container.setStyleSheet("background: #F8FAFE;")
        self.feed_layout = QVBoxLayout(self.feed_container)
        self.feed_layout.setContentsMargins(12, 12, 12, 12)
        self.feed_layout.setSpacing(10)
        self.feed_layout.addStretch()

        self.scroll.setWidget(self.feed_container)
        root.addWidget(self.scroll, 1)

        # ---- Панель предпросмотра вложения ----
        self.attach_bar = QFrame()
        self.attach_bar.setStyleSheet(
            "QFrame { background: #F5F3FF; border-top: 1px solid #DDD6FE; }"
        )
        at_lay = QHBoxLayout(self.attach_bar)
        at_lay.setContentsMargins(12, 7, 12, 7)
        at_lay.setSpacing(10)

        self.attach_thumb = QLabel()
        self.attach_thumb.setFixedSize(56, 42)
        self.attach_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.attach_thumb.setStyleSheet(
            "background: #FFFFFF; border: 1px solid #C4B5FD; border-radius: 6px;"
        )

        self.attach_info_lbl = QLabel("")
        self.attach_info_lbl.setStyleSheet("color: #4C1D95; font-size: 12px; font-weight: 600;")

        cancel_attach_btn = QPushButton("✕")
        cancel_attach_btn.setFixedSize(26, 26)
        cancel_attach_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_attach_btn.setToolTip("Убрать вложение")
        cancel_attach_btn.setStyleSheet(
            "QPushButton { background: #FEE2E2; color: #B91C1C; border: none; border-radius: 13px; font-weight: 800; }"
            "QPushButton:hover { background: #FECACA; }"
        )
        cancel_attach_btn.clicked.connect(self._clear_pending_attachment)

        at_lay.addWidget(self.attach_thumb)
        at_lay.addWidget(self.attach_info_lbl, 1)
        at_lay.addWidget(cancel_attach_btn)
        self.attach_bar.hide()
        root.addWidget(self.attach_bar)

        # ---- Панель ввода сообщения ----
        input_bar = QFrame()
        input_bar.setStyleSheet(
            """
            QFrame {
                background: #FFFFFF;
                border-top: 1px solid #E5E7F0;
                border-bottom-left-radius: 16px;
                border-bottom-right-radius: 16px;
            }
            """
        )
        in_lay = QHBoxLayout(input_bar)
        in_lay.setContentsMargins(10, 10, 10, 10)
        in_lay.setSpacing(8)

        self.clip_btn = QPushButton("📎")
        self.clip_btn.setFixedSize(38, 42)
        self.clip_btn.setProperty("btn", "secondary")
        self.clip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clip_btn.setToolTip("Прикрепить изображение файлом")
        self.clip_btn.clicked.connect(self._choose_image_file)

        self.input_edit = ChatInputEdit()
        self.input_edit.image_pasted.connect(self._on_image_pasted)
        self.input_edit.send_requested.connect(self._send_message)

        self.send_btn = QPushButton("➤")
        self.send_btn.setFixedSize(42, 42)
        self.send_btn.setProperty("btn", "primary")
        self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_btn.setToolTip("Отправить сообщение (Enter)")
        self.send_btn.clicked.connect(self._send_message)

        in_lay.addWidget(self.clip_btn)
        in_lay.addWidget(self.input_edit, 1)
        in_lay.addWidget(self.send_btn)
        root.addWidget(input_bar)

        self._update_parent_buttons_style()
    def set_admin_mode(self, is_admin: bool, is_dev: bool = False) -> None:
        new_dev = bool(is_dev)
        new_admin = bool(is_admin or new_dev)
        changed = (self._is_admin != new_admin) or (self._is_dev != new_dev)
        self._is_admin = new_admin
        self._is_dev = new_dev
        self.parent_bar.setVisible(self._is_admin)
        self.dev_btn.setVisible(self._is_dev)
        if self._is_dev and self._parent_identity not in ("dev", "dad", "mom"):
            self._parent_identity = "dev"
        elif not self._is_dev and self._parent_identity == "dev":
            self._parent_identity = "dad"
        self._update_parent_buttons_style()
        if self._is_dev:
            self.sub_lbl.setText("Режим разработчика • Папа / Мама / Разработчик")
        elif self._is_admin:
            self.sub_lbl.setText("Режим родителя • выберите Папа / Мама")
        else:
            self.sub_lbl.setText("Чат с родителями • Ctrl+V для скриншота")
        if changed:
            self._initialized_poll = False
            self._last_seen_other_id = None
            self._last_rendered_signature = (-1, -1, -1)
            self.unread_count = 0
            self._emit_unread_changed()
            if self.isVisible():
                self.refresh_messages(mark_read=True)

    def _set_parent_identity(self, identity: str) -> None:
        if identity == "mom":
            self._parent_identity = "mom"
        elif identity == "dev" and self._is_dev:
            self._parent_identity = "dev"
        else:
            self._parent_identity = "dad"
        self._update_parent_buttons_style()
        other_msgs = [m for m in self._messages if self._is_message_from_other_side(m)]
        self._last_seen_other_id = max((int(m.get("id") or 0) for m in other_msgs), default=0)
        if self._is_chat_actively_viewed():
            self.reset_unread_count()

    def _load_chat_sound_setting(self) -> bool:
        try:
            return self.db.get_setting("chat_sound_enabled", "1") == "1"
        except Exception:
            return True

    def _update_sound_button_ui(self) -> None:
        if not hasattr(self, "sound_btn") or self.sound_btn is None:
            return
        if self._chat_sound_enabled:
            self.sound_btn.setText("🔊")
            self.sound_btn.setToolTip("Звук чата включён (нажмите, чтобы отключить)")
        else:
            self.sound_btn.setText("🔇")
            self.sound_btn.setToolTip("Звук чата выключен (нажмите, чтобы включить)")

    def _toggle_chat_sound(self) -> None:
        self._chat_sound_enabled = not self._chat_sound_enabled
        self._update_sound_button_ui()
        try:
            self.db.set_setting("chat_sound_enabled", "1" if self._chat_sound_enabled else "0")
        except Exception:
            pass

    def _update_parent_buttons_style(self) -> None:
        active_css = (
            "QPushButton { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6229EE, stop:1 #9267FE); "
            "color: #FFFFFF; border: none; border-radius: 9px; padding: 4px 12px; font-size: 12px; font-weight: 700; }"
        )
        inactive_css = (
            "QPushButton { background: #FFFFFF; color: #334155; border: 1px solid #CBD5E1; "
            "border-radius: 9px; padding: 4px 12px; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { border-color: #9267FE; color: #6229EE; }"
        )
        self.dad_btn.setStyleSheet(active_css if self._parent_identity == "dad" else inactive_css)
        self.mom_btn.setStyleSheet(active_css if self._parent_identity == "mom" else inactive_css)
        self.dev_btn.setStyleSheet(active_css if self._parent_identity == "dev" else inactive_css)

    def toggle_panel(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.reposition()
            self.show()
            self.raise_()
            actively_viewed = self._is_chat_actively_viewed()
            if actively_viewed:
                self.reset_unread_count()
            self.refresh_messages(mark_read=actively_viewed)
            self.input_edit.setFocus()

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        max_w = min(430, max(320, parent.width() - 40))
        max_h = min(560, max(360, parent.height() - 160))
        self.setFixedSize(max_w, max_h)
        margin_x = 22
        bottom_offset = 96  # строго над плавающей кнопкой чата
        x = max(12, parent.width() - self.width() - margin_x)
        y = max(66, parent.height() - self.height() - bottom_offset)
        self.move(x, y)
        if self.isVisible():
            self.raise_()

    # ---- Вложения (Ctrl+V и выбор файла) ----

    def _on_image_pasted(self, qimage: QImage) -> None:
        png_bytes = _qimage_to_png_bytes(qimage)
        if not png_bytes:
            return
        self._pending_image_bytes = png_bytes
        self._pending_image_path = None
        self._pending_image_name = "screenshot.png"
        pix = QPixmap.fromImage(qimage)
        self._show_attachment_preview(pix, f"Скриншот ({qimage.width()}×{qimage.height()})")

    def _choose_image_file(self) -> None:
        filepath, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите изображение для отправки",
            "",
            CHAT_IMAGE_FILE_FILTER,
        )
        if not filepath:
            return
        ext = Path(filepath).suffix.lower()
        if ext not in ALLOWED_CHAT_IMAGE_EXTENSIONS:
            QMessageBox.warning(
                self,
                "Неподдерживаемый формат",
                f"Формат файла «{ext or '(без расширения)'}» не поддерживается.",
            )
            return
        pix = _load_pixmap_safe(filepath)
        if pix.isNull():
            QMessageBox.warning(self, "Неверный файл", "Не удалось открыть выбранное изображение.")
            return
        self._pending_image_path = filepath
        self._pending_image_bytes = None
        self._pending_image_name = Path(filepath).name
        self._show_attachment_preview(pix, Path(filepath).name)

    def _show_attachment_preview(self, pix: QPixmap, label_text: str) -> None:
        scaled = pix.scaled(
            52,
            38,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.attach_thumb.setPixmap(scaled)
        short_lbl = label_text if len(label_text) <= 34 else label_text[:31] + "..."
        self.attach_info_lbl.setText(short_lbl)
        self.attach_bar.show()

    def _clear_pending_attachment(self) -> None:
        self._pending_image_bytes = None
        self._pending_image_path = None
        self._pending_image_name = "screenshot.png"
        self.attach_thumb.clear()
        self.attach_info_lbl.setText("")
        self.attach_bar.hide()
    # ---- Загрузка, рендеринг, отправка и фоновый опрос ----

    def _is_message_from_other_side(self, msg: dict[str, Any]) -> bool:
        s_role = str(msg.get("sender_role") or "student")
        return s_role != self.current_sender_role

    def _is_notifications_enabled(self) -> bool:
        try:
            return self.db.get_setting("notifications_enabled", "1") == "1"
        except Exception:
            return True

    def _is_chat_sound_enabled(self) -> bool:
        return self._chat_sound_enabled and self._is_notifications_enabled()

    def _is_window_active(self) -> bool:
        win = self.window()
        if win is None:
            return True
        return bool(win.isVisible() and not win.isMinimized() and win.isActiveWindow())

    def _is_chat_actively_viewed(self) -> bool:
        return bool(self.isVisible() and self._is_window_active())

    def _emit_unread_changed(self) -> None:
        if self._on_unread_changed is not None:
            self._on_unread_changed(self.unread_count)

    def reset_unread_count(self) -> None:
        self.unread_count = 0
        self._emit_unread_changed()

    def on_window_activated(self) -> None:
        """Сбрасывает маркер непрочитанных, если окно активировано с уже открытым чатом."""
        if self._is_chat_actively_viewed():
            if self.unread_count > 0:
                self.reset_unread_count()
            try:
                self.db.mark_chat_read(role=self.current_reader_role)
            except Exception:
                pass

    def poll_messages(self, notify: bool = True) -> None:
        """
        Вызывается по фоновому таймеру MainWindow._on_tick().
        Обновляет бейдж непрочитанных, уведомляет о новом сообщении от другой стороны
        и обновляет ленту, если панель сейчас открыта.
        """
        try:
            data = self.db.get_chat_messages(
                role=self.current_reader_role,
                limit=100,
                cache_media=self.isVisible(),
            )
        except Exception:
            return

        msgs = list(data.get("messages") or [])
        server_unread = int(data.get("unread_count") or 0)
        other_msgs = [m for m in msgs if self._is_message_from_other_side(m)]
        latest_other = max(other_msgs, key=lambda m: int(m.get("id") or 0)) if other_msgs else None
        latest_other_id = int(latest_other["id"]) if latest_other else 0
        actively_viewed = self._is_chat_actively_viewed()

        if not self._initialized_poll:
            self._initialized_poll = True
            self._last_seen_other_id = latest_other_id
            self.unread_count = 0
        else:
            prev_seen_id = int(self._last_seen_other_id or 0)
            new_other_msgs = [m for m in other_msgs if int(m.get("id") or 0) > prev_seen_id]
            if new_other_msgs:
                self._last_seen_other_id = latest_other_id
                if actively_viewed:
                    self.unread_count = 0
                else:
                    self.unread_count += len(new_other_msgs)
                if notify:
                    if self._is_chat_sound_enabled():
                        play_icq_message_sound()
                    if not actively_viewed and self._on_new_remote_message is not None and latest_other is not None:
                        self._on_new_remote_message(latest_other)

        self._messages = msgs

        if self.isVisible():
            self._render_messages(msgs)
            if actively_viewed:
                self.unread_count = 0
                if server_unread > 0:
                    try:
                        self.db.mark_chat_read(role=self.current_reader_role)
                    except Exception:
                        pass

        self._emit_unread_changed()

    def refresh_messages(self, mark_read: bool = True) -> None:
        try:
            data = self.db.get_chat_messages(
                role=self.current_reader_role,
                limit=100,
                cache_media=True,
            )
        except Exception as exc:
            QMessageBox.warning(self, "Чат недоступен", f"Не удалось загрузить сообщения:\n{exc}")
            return

        msgs = list(data.get("messages") or [])
        server_unread = int(data.get("unread_count") or 0)
        other_msgs = [m for m in msgs if self._is_message_from_other_side(m)]
        latest_other = max(other_msgs, key=lambda m: int(m.get("id") or 0)) if other_msgs else None
        latest_other_id = int(latest_other["id"]) if latest_other else 0
        actively_viewed = self._is_chat_actively_viewed()

        if self._initialized_poll:
            prev_seen_id = int(self._last_seen_other_id or 0)
            new_other_msgs = [m for m in other_msgs if int(m.get("id") or 0) > prev_seen_id]
            if new_other_msgs:
                if self._is_chat_sound_enabled():
                    play_icq_message_sound()
                if not actively_viewed:
                    self.unread_count += len(new_other_msgs)
        else:
            self.unread_count = 0

        self._last_seen_other_id = latest_other_id
        self._initialized_poll = True
        self._messages = msgs
        self._render_messages(msgs, force=True)

        if actively_viewed:
            self.unread_count = 0
            if mark_read and server_unread > 0:
                try:
                    self.db.mark_chat_read(role=self.current_reader_role)
                except Exception:
                    pass

        self._emit_unread_changed()

    def _send_message(self) -> None:
        text = self.input_edit.toPlainText().strip()
        has_img = bool(self._pending_image_bytes or self._pending_image_path)
        if not text and not has_img:
            return

        self.send_btn.setEnabled(False)
        try:
            sender_role = self.current_sender_role
            sender_name = ""
            if sender_role == "dad":
                sender_name = "Папа"
            elif sender_role == "mom":
                sender_name = "Мама"
            elif sender_role == "dev":
                sender_name = "Разработчик"

            self.db.send_chat_message(
                sender_role=sender_role,
                text=text,
                image_path=self._pending_image_path,
                image_bytes=self._pending_image_bytes,
                image_name=self._pending_image_name,
                sender_name=sender_name,
            )
            self.input_edit.clear()
            self._clear_pending_attachment()
            self.refresh_messages(mark_read=True)
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка отправки", f"Не удалось отправить сообщение:\n{exc}")
        finally:
            self.send_btn.setEnabled(True)

    def _render_messages(self, messages: list[dict[str, Any]], force: bool = False) -> None:
        latest_id = int(messages[-1]["id"]) if messages else 0
        images_count = sum(1 for m in messages if str(m.get("image_filename") or "").strip())
        sig = (len(messages), latest_id, images_count)
        if not force and sig == self._last_rendered_signature:
            return
        self._last_rendered_signature = sig

        while self.feed_layout.count():
            item = self.feed_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not messages:
            empty = QLabel(
                "Сообщений пока нет.\nНапишите вопрос по уроку или вставьте скриншот через Ctrl+V!"
            )
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            empty.setStyleSheet("color: #64748B; font-size: 12.5px; padding: 36px 18px;")
            self.feed_layout.addWidget(empty)
            self.feed_layout.addStretch()
            return

        for msg in messages:
            self.feed_layout.addWidget(self._build_message_row(msg))
        self.feed_layout.addStretch()

        QTimer.singleShot(30, self._scroll_to_bottom)

    def _scroll_to_bottom(self) -> None:
        sb = self.scroll.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())

    def _build_message_row(self, msg: dict[str, Any]) -> QWidget:
        row_widget = QWidget()
        row_widget.setStyleSheet("background: transparent;")
        row_lay = QHBoxLayout(row_widget)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(0)

        s_role = str(msg.get("sender_role") or "student")
        is_own = (s_role in ("mom", "dad", "dev")) if self._is_admin else (s_role == "student")

        bubble = QFrame()
        bubble.setMaximumWidth(315)
        bubble.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        if is_own:
            bubble.setStyleSheet(
                "QFrame { background: #EFE8FF; border: 1px solid #D8B4FE; border-radius: 14px; }"
            )
        else:
            bubble.setStyleSheet(
                "QFrame { background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 14px; }"
            )

        b_lay = QVBoxLayout(bubble)
        b_lay.setContentsMargins(11, 8, 11, 8)
        b_lay.setSpacing(5)

        role_icon = {"student": "🎓", "mom": "👩", "dad": "👨", "dev": "🛠"}.get(s_role, "💬")
        role_color = {"student": "#6229EE", "mom": "#DB2777", "dad": "#0284C7", "dev": "#059669"}.get(s_role, "#475569")
        sender_name = str(msg.get("sender_name") or "").strip() or (
            "Мама" if s_role == "mom" else ("Папа" if s_role == "dad" else ("Разработчик" if s_role == "dev" else "Ученик"))
        )

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(8)
        author_lbl = QLabel(f"{role_icon} {sender_name}")
        author_lbl.setStyleSheet(f"color: {role_color}; font-size: 11.5px; font-weight: 800; background: transparent;")
        time_lbl = QLabel(_format_chat_time(str(msg.get("created_at") or "")))
        time_lbl.setStyleSheet("color: #94A3B8; font-size: 10.5px; font-weight: 600; background: transparent;")
        meta_row.addWidget(author_lbl)
        meta_row.addStretch()
        meta_row.addWidget(time_lbl)
        b_lay.addLayout(meta_row)

        img_filename = str(msg.get("image_filename") or "").strip()
        img_local = str(msg.get("image_local_path") or "").strip()
        if not img_local and img_filename:
            try:
                img_local = self.db.ensure_chat_media_cached(img_filename)
            except Exception:
                img_local = ""

        image_rendered = False
        if img_local and Path(img_local).is_file():
            pix = _load_pixmap_safe(img_local)
            if not pix.isNull():
                thumb = pix.scaled(
                    260,
                    190,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                img_lbl = ClickableImageLabel(img_local)
                img_lbl.setPixmap(thumb)
                img_lbl.setStyleSheet(
                    "border: 1px solid #CBD5E1; border-radius: 10px; background: #FFFFFF; padding: 2px;"
                )
                img_lbl.clicked.connect(self._open_full_image)
                b_lay.addWidget(img_lbl)
                image_rendered = True

        text_val = str(msg.get("text") or "").strip()
        if not image_rendered and (img_filename or not text_val):
            expired_lbl = QLabel("🖼 Изображение удалено из архива")
            expired_lbl.setWordWrap(True)
            expired_lbl.setStyleSheet(
                "color: #64748B; font-size: 11.5px; font-style: italic; "
                "background: rgba(148, 163, 184, 0.14); border: 1px dashed #CBD5E1; "
                "border-radius: 8px; padding: 6px 8px;"
            )
            b_lay.addWidget(expired_lbl)

        if text_val:
            txt_lbl = QLabel(text_val)
            txt_lbl.setWordWrap(True)
            txt_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            txt_lbl.setStyleSheet("color: #161926; font-size: 13px; background: transparent;")
            b_lay.addWidget(txt_lbl)

        if is_own:
            row_lay.addStretch(1)
            row_lay.addWidget(bubble)
        else:
            row_lay.addWidget(bubble)
            row_lay.addStretch(1)
        return row_widget

    def _open_full_image(self, image_path: str) -> None:
        dlg = ImageViewerDialog(image_path, parent=self.window())
        dlg.exec()


class FamilyChatOverlay:
    """Связывает FloatingChatButton и FamilyChatPanel внутри главного окна MainWindow."""

    def __init__(
        self,
        parent_window: QWidget,
        db: StudyDatabase,
        is_admin: bool = False,
        is_dev: bool = False,
        on_new_remote_message: Optional[Callable[[dict[str, Any]], None]] = None,
    ) -> None:
        self.button = FloatingChatButton(parent_window)
        self.panel = FamilyChatPanel(
            db=db,
            is_admin=is_admin,
            is_dev=is_dev,
            on_unread_changed=self.button.set_unread_count,
            on_new_remote_message=on_new_remote_message,
            parent=parent_window,
        )
        self.button.clicked.connect(self.panel.toggle_panel)
        self.reposition()
        self.button.show()

    def set_admin_mode(self, is_admin: bool, is_dev: bool = False) -> None:
        self.panel.set_admin_mode(is_admin, is_dev=is_dev)

    def poll_messages(self, notify: bool = True) -> None:
        self.panel.poll_messages(notify=notify)

    def open_chat(self) -> None:
        if not self.panel.isVisible():
            self.panel.toggle_panel()
        else:
            if self.panel._is_chat_actively_viewed():
                self.panel.reset_unread_count()
            self.panel.refresh_messages(mark_read=self.panel._is_chat_actively_viewed())

    def on_window_activated(self) -> None:
        self.panel.on_window_activated()

    def reposition(self) -> None:
        self.button.reposition()
        self.panel.reposition()
