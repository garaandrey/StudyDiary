# -*- coding: utf-8 -*-
"""
Точка входа приложения «Дневник самообучающегося» (7 класс).
Полностью локальное Windows-приложение на PySide6 + SQLite.
Жёстко применяет светлую палитру Qt (защита от тёмной темы Windows),
управляет навигацией, всплывающими уведомлениями, окном «Задания для выполнения»
и обязательной оценкой тем.
"""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from chat_widget import FamilyChatOverlay
from database import DAILY_SLOTS, STUDY_END_DATE, STUDY_START_DATE, StudyDatabase
from dialogs import FirstRunDialog, LessonTasksDialog, PasswordDialog, RoleLoginDialog, TopicRatingDialog
from screens_admin import (
    AdminReviewDialog,
    DailySlotEditDialog,
    SettingsAdminScreen,
    TopicEditDialog,
)
from screens_gamification import AchievementsScreen, PersonalizationDialog, ShopScreen
from screens_main import (
    CompletedScreen,
    HomeScreen,
    ProgressScreen,
    ReviewScreen,
    ScheduleScreen,
    SubjectsScreen,
)
from styles import MAIN_STYLESHEET
from updater import UpdateCheckWorker, UpdateDialog
from version import APP_VERSION


def apply_forced_light_theme(app: QApplication) -> None:
    """
    Принудительно включает светлую тему Qt и светлую QPalette.
    Предотвращает почернение диалогов, полей ввода и кнопок при включённой
    тёмной системной теме Windows 10/11.
    """
    app.setStyle("Fusion")
    try:
        hints = app.styleHints()
        if hasattr(hints, "setColorScheme") and hasattr(Qt, "ColorScheme"):
            hints.setColorScheme(Qt.ColorScheme.Light)
    except Exception:
        pass

    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#F8FAFE"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#161926"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#F8FAFC"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#161926"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#161926"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#161926"))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.Link, QColor("#6229EE"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#6229EE"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    if hasattr(QPalette.ColorRole, "PlaceholderText"):
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#94A3B8"))

    # Для неактивных элементов тоже задаём читаемые светлые цвета
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor("#94A3B8"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#94A3B8"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor("#94A3B8"))

    app.setPalette(pal)
    app.setStyleSheet(MAIN_STYLESHEET)


def create_app_icon() -> QIcon:
    """Рисует аккуратную фиолетовую иконку приложения с цифрой «7»."""
    size = 64
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#6229EE"))
    grad.setColorAt(1.0, QColor("#9267FE"))
    painter.setBrush(grad)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(2, 2, size - 4, size - 4, 16, 16)

    painter.setPen(QColor("#FFFFFF"))
    font = QFont("Segoe UI", 30, QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "7")
    painter.end()
    return QIcon(pix)


class BackgroundRootWidget(QWidget):
    """
    Корневой холст главного окна:
    рисует стандартный пастельный градиент либо пользовательское фоновое изображение
    с настраиваемой светлой вуалью для всего приложения.
    """

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("RootCanvas")
        self._bg_pixmap: Optional[QPixmap] = None
        self._overlay_pct: int = 38

    def set_background(self, path: str, overlay_pct: int = 38) -> None:
        self._overlay_pct = max(0, min(85, int(overlay_pct)))
        if path and Path(path).exists():
            pix = QPixmap(path)
            self._bg_pixmap = pix if not pix.isNull() else None
        else:
            self._bg_pixmap = None
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = self.rect()

        if self._bg_pixmap is not None and not self._bg_pixmap.isNull():
            scaled = self._bg_pixmap.scaled(
                rect.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (scaled.width() - rect.width()) // 2
            y = (scaled.height() - rect.height()) // 2
            painter.drawPixmap(0, 0, scaled, x, y, rect.width(), rect.height())
            if self._overlay_pct > 0:
                alpha = int(round((self._overlay_pct / 100.0) * 255))
                painter.fillRect(rect, QColor(255, 255, 255, alpha))
        else:
            grad = QLinearGradient(0, 0, rect.width(), rect.height())
            grad.setColorAt(0.0, QColor("#FCE5E6"))
            grad.setColorAt(0.5, QColor("#EEF4FA"))
            grad.setColorAt(1.0, QColor("#DDEEF8"))
            painter.fillRect(rect, grad)
        painter.end()
        super().paintEvent(event)


class ToastNotification(QFrame):
    """Всплывающее уведомление в правом нижнем углу главного окна."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("ToastNotification")
        self.setStyleSheet(
            """
            QFrame#ToastNotification {
                background-color: #161926;
                border: 1px solid #6229EE;
                border-radius: 14px;
            }
            QLabel {
                color: #FFFFFF;
                background: transparent;
            }
            """
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(4)

        self.title_lbl = QLabel("")
        self.title_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #C4B5FD;")
        self.msg_lbl = QLabel("")
        self.msg_lbl.setWordWrap(True)
        self.msg_lbl.setStyleSheet("font-size: 12.5px; color: #F8FAFC;")

        lay.addWidget(self.title_lbl)
        lay.addWidget(self.msg_lbl)

        self.setFixedWidth(360)
        self.hide()

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, title: str, message: str, duration_ms: int = 4500) -> None:
        self.title_lbl.setText(title)
        self.msg_lbl.setText(message)
        self.adjustSize()
        self.reposition()
        self.raise_()
        self.show()
        self._timer.start(duration_ms)

    def reposition(self) -> None:
        parent = self.parentWidget()
        if not parent:
            return
        margin_x = 22
        bottom_offset = 96  # оставляем место под плавающую кнопку семейного чата
        x = max(margin_x, parent.width() - self.width() - margin_x)
        y = max(66, parent.height() - self.height() - bottom_offset)
        self.move(x, y)


class MainWindow(QMainWindow):
    """Главное окно приложения «Дневник самообучающегося» (7 класс)."""

    NAV_ITEMS = [
        ("subjects", "📚", "Предметы"),
        ("schedule", "📅", "Расписание"),
        ("review", "🔁", "Темы для повторения"),
        ("completed", "✅", "Пройденные темы"),
        ("progress", "📈", "Прогресс"),
    ]

    def __init__(self, db: StudyDatabase, app_icon: QIcon, initial_role: str = "student") -> None:
        super().__init__()
        self.db = db
        self.app_icon = app_icon
        self.user_role: str = initial_role if initial_role in ("admin", "dev") else "student"
        self.sidebar_collapsed = False
        self.current_page = "home"
        self._fired_notifications: set[str] = set()
        self._tray: Optional[QSystemTrayIcon] = None
        self._tray_last_kind: str = ""
        self._update_worker: Optional[UpdateCheckWorker] = None

        self.setWindowTitle("Дневник самообучающегося — 7 класс")
        self.setWindowIcon(app_icon)
        self.resize(1340, 840)
        self.setMinimumSize(1020, 680)

        self._setup_tray()
        self._build_ui()

        self.toast = ToastNotification(self)
        self.chat_overlay = FamilyChatOverlay(
            parent_window=self,
            db=self.db,
            is_admin=self.is_admin,
            is_dev=self.is_dev,
            on_new_remote_message=self._on_new_chat_message,
        )
        self.apply_role(self.user_role, notify=False)
        self.navigate_to("home")

        # Таймер обновления часов в верхней панели, локальных напоминаний и семейного чата
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._on_tick)
        self._clock_timer.start(15_000)
        self._on_tick()

        # Фоновая проверка автообновления .exe с сервера (не блокирует открытие окна)
        QTimer.singleShot(800, self._start_update_check)

    @property
    def is_dev(self) -> bool:
        return self.user_role == "dev"

    @property
    def is_admin(self) -> bool:
        return self.user_role in ("admin", "dev")

    def _setup_tray(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = QSystemTrayIcon(self.app_icon, self)
            self._tray.setToolTip("Дневник самообучающегося (7 класс)")
            self._tray.messageClicked.connect(self._on_tray_message_clicked)
            self._tray.show()

    def _build_ui(self) -> None:
        self.root_canvas = BackgroundRootWidget()
        self.setCentralWidget(self.root_canvas)

        outer = QVBoxLayout(self.root_canvas)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- Верхняя панель ----
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_bar.setFixedHeight(60)
        tb_lay = QHBoxLayout(top_bar)
        tb_lay.setContentsMargins(16, 0, 16, 0)
        tb_lay.setSpacing(8)

        brand_icon = QLabel("7")
        brand_icon.setFixedSize(34, 34)
        brand_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_icon.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6229EE, stop:1 #9267FE);"
            "color: #FFFFFF; font-size: 17px; font-weight: 800; border-radius: 10px;"
        )

        brand_title = QLabel("Дневник самообучающегося")
        brand_title.setStyleSheet("font-size: 15.5px; font-weight: 800; color: #161926;")

        self.home_btn = QPushButton("🏠  Главная")
        self.home_btn.setProperty("btn", "soft")
        self.home_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.home_btn.clicked.connect(lambda: self.navigate_to("home"))

        self.clock_lbl = QLabel("")
        self.clock_lbl.setStyleSheet(
            "background: #F1F5F9; color: #334155; font-weight: 700; font-size: 12px;"
            "padding: 6px 10px; border-radius: 10px;"
        )

        self.coins_btn = QPushButton("🪙 0")
        self.coins_btn.setProperty("coinpill", "true")
        self.coins_btn.setToolTip("Баланс монет — нажмите, чтобы открыть Магазин")
        self.coins_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.coins_btn.clicked.connect(lambda: self.navigate_to("shop"))

        # Слева от «Магазина» — «Достижения»
        self.achievements_btn = QPushButton("🏆  Достижения")
        self.achievements_btn.setProperty("topbtn", "true")
        self.achievements_btn.setProperty("active", "false")
        self.achievements_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.achievements_btn.clicked.connect(lambda: self.navigate_to("achievements"))

        # Слева от «Настроек» — «Магазин»
        self.shop_btn = QPushButton("🛍  Магазин")
        self.shop_btn.setProperty("topbtn", "true")
        self.shop_btn.setProperty("active", "false")
        self.shop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shop_btn.clicked.connect(lambda: self.navigate_to("shop"))

        # Рядом с «Настройками» — «Персонализация»
        self.personalize_btn = QPushButton("🎨  Персонализация")
        self.personalize_btn.setProperty("topbtn", "true")
        self.personalize_btn.setProperty("active", "false")
        self.personalize_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.personalize_btn.clicked.connect(self._open_personalization)

        self.settings_btn = QPushButton("⚙  Администрирование")
        self.settings_btn.setProperty("topbtn", "true")
        self.settings_btn.setProperty("active", "false")
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.clicked.connect(self._open_settings_admin)

        self.role_btn = QPushButton("🎓  Ученик")
        self.role_btn.setProperty("rolepill", "student")
        self.role_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.role_btn.clicked.connect(self._toggle_role_clicked)

        self.top_nav_buttons: dict[str, QPushButton] = {
            "achievements": self.achievements_btn,
            "shop": self.shop_btn,
            "settings": self.settings_btn,
        }

        tb_lay.addWidget(brand_icon)
        tb_lay.addWidget(brand_title)
        tb_lay.addSpacing(8)
        tb_lay.addWidget(self.home_btn)
        tb_lay.addStretch()
        tb_lay.addWidget(self.clock_lbl)
        tb_lay.addWidget(self.coins_btn)
        tb_lay.addWidget(self.achievements_btn)
        tb_lay.addWidget(self.shop_btn)
        tb_lay.addWidget(self.personalize_btn)
        tb_lay.addWidget(self.settings_btn)
        tb_lay.addWidget(self.role_btn)

        outer.addWidget(top_bar)

        # ---- Информационная полоса режима Администратора (видна только админу) ----
        self.admin_banner = QFrame()
        self.admin_banner.setObjectName("AdminBanner")
        ab_lay = QHBoxLayout(self.admin_banner)
        ab_lay.setContentsMargins(18, 7, 18, 7)
        ab_lay.setSpacing(10)
        self.admin_banner_lbl = QLabel(
            "🛡  Режим администратора — доступно добавление и редактирование заданий, "
            "комментариев, оценок админа, расписания и выдача купонов."
        )
        self.admin_banner_lbl.setStyleSheet("color: #E0E7FF; font-size: 12px; font-weight: 700;")
        ab_panel_btn = QPushButton("⚙ Панель управления")
        ab_panel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ab_panel_btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.16); color: #FFFFFF; "
            "border: 1px solid rgba(255,255,255,0.32); border-radius: 8px; "
            "padding: 4px 10px; font-size: 11.5px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255,255,255,0.26); }"
        )
        ab_panel_btn.clicked.connect(self._open_settings_admin)

        ab_exit_btn = QPushButton("🎓 В режим ученика")
        ab_exit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ab_exit_btn.setStyleSheet(
            "QPushButton { background: #FFFFFF; color: #312E81; border: none; "
            "border-radius: 8px; padding: 4px 11px; font-size: 11.5px; font-weight: 700; }"
            "QPushButton:hover { background: #EEF2FF; }"
        )
        ab_exit_btn.clicked.connect(lambda: self.apply_role("student", notify=True))

        ab_lay.addWidget(self.admin_banner_lbl, 1)
        ab_lay.addWidget(ab_panel_btn)
        ab_lay.addWidget(ab_exit_btn)
        self.admin_banner.hide()
        outer.addWidget(self.admin_banner)

        # ---- Тело: боковое меню + стек экранов ----
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(248)
        sb_lay = QVBoxLayout(self.sidebar)
        sb_lay.setContentsMargins(12, 16, 12, 16)
        sb_lay.setSpacing(6)

        self.collapse_btn = QPushButton("←  Свернуть")
        self.collapse_btn.setProperty("nav", "true")
        self.collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.collapse_btn.clicked.connect(self._toggle_sidebar)
        sb_lay.addWidget(self.collapse_btn)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #E5E7F0; margin: 4px 4px 8px 4px;")
        sb_lay.addWidget(sep)

        self.nav_buttons: dict[str, QPushButton] = {}
        for key, icon_txt, label in self.NAV_ITEMS:
            btn = QPushButton(f"{icon_txt}   {label}")
            btn.setProperty("nav", "true")
            btn.setProperty("active", "false")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(label)
            btn.clicked.connect(lambda _=False, k=key: self.navigate_to(k))
            sb_lay.addWidget(btn)
            self.nav_buttons[key] = btn

        self.dev_nav_btn = QPushButton("🛠   Разработчик")
        self.dev_nav_btn.setProperty("nav", "true")
        self.dev_nav_btn.setProperty("active", "false")
        self.dev_nav_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dev_nav_btn.setToolTip("Инструменты разработчика")
        self.dev_nav_btn.clicked.connect(self._open_dev_tools)
        self.dev_nav_btn.hide()
        sb_lay.addWidget(self.dev_nav_btn)

        sb_lay.addStretch()

        self.sidebar_footer = QLabel(
            f"7 класс • РФ • v{APP_VERSION}\n"
            f"{STUDY_START_DATE.strftime('%d.%m.%Y')} — {STUDY_END_DATE.strftime('%d.%m.%Y')}"
        )
        self.sidebar_footer.setStyleSheet(
            "color: #64748B; font-size: 11.5px; padding: 10px 12px; "
            "background: #F8FAFE; border: 1px solid #E5E7F0; border-radius: 12px;"
        )
        sb_lay.addWidget(self.sidebar_footer)

        body.addWidget(self.sidebar)

        # ---- Стек экранов ----
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.home_screen = HomeScreen(
            self.db,
            self.handle_rate_topic,
            self.handle_open_lesson,
            self.navigate_to,
            on_admin_edit_lesson=self.handle_admin_edit_lesson,
            on_admin_review_topic=self.handle_admin_review_topic,
        )
        self.subjects_screen = SubjectsScreen(
            self.db,
            self.handle_rate_topic,
            on_admin_review_topic=self.handle_admin_review_topic,
            on_admin_edit_topic=self.handle_admin_edit_topic,
        )
        self.schedule_screen = ScheduleScreen(
            self.db,
            self.handle_rate_topic,
            self.handle_open_lesson,
            on_open_schedule_editor=self.handle_open_schedule_editor,
        )
        self.review_screen = ReviewScreen(
            self.db,
            self.handle_rate_topic,
            on_admin_review_topic=self.handle_admin_review_topic,
        )
        self.completed_screen = CompletedScreen(
            self.db,
            self.handle_rate_topic,
            on_admin_review_topic=self.handle_admin_review_topic,
        )
        self.progress_screen = ProgressScreen(self.db)
        self.achievements_screen = AchievementsScreen(self.db, self.refresh_all_screens)
        self.shop_screen = ShopScreen(self.db, self.refresh_all_screens)
        self.settings_screen = SettingsAdminScreen(
            self.db,
            self.on_admin_data_changed,
            on_force_sync=self.force_full_sync,
        )

        self.screens: dict[str, QWidget] = {
            "home": self.home_screen,
            "subjects": self.subjects_screen,
            "schedule": self.schedule_screen,
            "review": self.review_screen,
            "completed": self.completed_screen,
            "progress": self.progress_screen,
            "achievements": self.achievements_screen,
            "shop": self.shop_screen,
            "settings": self.settings_screen,
        }
        for widget in self.screens.values():
            self.stack.addWidget(widget)

        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)
        self._apply_custom_background()
        self._update_coins_badge()

    def _toggle_sidebar(self) -> None:
        self.sidebar_collapsed = not self.sidebar_collapsed
        if self.sidebar_collapsed:
            self.sidebar.setFixedWidth(74)
            self.collapse_btn.setText("→")
            self.collapse_btn.setToolTip("Развернуть меню")
            for key, icon_txt, _ in self.NAV_ITEMS:
                self.nav_buttons[key].setText(icon_txt)
            self.dev_nav_btn.setText("🛠")
            self.sidebar_footer.hide()
        else:
            self.sidebar.setFixedWidth(248)
            self.collapse_btn.setText("←  Свернуть")
            self.collapse_btn.setToolTip("Свернуть меню")
            for key, icon_txt, label in self.NAV_ITEMS:
                self.nav_buttons[key].setText(f"{icon_txt}   {label}")
            self.dev_nav_btn.setText("🛠   Разработчик")
            self.sidebar_footer.show()

    def apply_role(self, role: str, notify: bool = False) -> None:
        """Переключает активный режим доступа (student / admin / dev) и обновляет весь интерфейс."""
        self.user_role = role if role in ("admin", "dev") else "student"
        admin_on = self.is_admin
        dev_on = self.is_dev

        if dev_on:
            self.setWindowTitle("Дневник самообучающегося — 7 класс [Разработчик]")
        elif admin_on:
            self.setWindowTitle("Дневник самообучающегося — 7 класс [Администратор]")
        else:
            self.setWindowTitle("Дневник самообучающегося — 7 класс [Ученик]")

        self.settings_btn.setVisible(admin_on)
        self.admin_banner.setVisible(admin_on)
        self.dev_nav_btn.setVisible(dev_on)
        if dev_on:
            self.admin_banner_lbl.setText(
                "🛠  Режим разработчика — полная свобода администратора + инструменты разработчика."
            )
            self.role_btn.setText("🛠  [Разработчик]")
            self.role_btn.setProperty("rolepill", "admin")
            self.role_btn.setToolTip("Вы в режиме Разработчика. Нажмите, чтобы перейти в режим Ученика.")
        elif admin_on:
            self.admin_banner_lbl.setText(
                "🛡  Режим администратора — доступно добавление и редактирование заданий, "
                "комментариев, оценок админа, расписания и выдача купонов."
            )
            self.role_btn.setText("🛡  Админ")
            self.role_btn.setProperty("rolepill", "admin")
            self.role_btn.setToolTip("Вы в режиме Администратора. Нажмите, чтобы перейти в режим Ученика.")
        else:
            self.role_btn.setText("🎓  Ученик")
            self.role_btn.setProperty("rolepill", "student")
            self.role_btn.setToolTip("Вы в режиме Ученика. Нажмите, чтобы войти как Администратор или Разработчик.")
        self.role_btn.style().unpolish(self.role_btn)
        self.role_btn.style().polish(self.role_btn)

        for widget in self.screens.values():
            if hasattr(widget, "set_admin_mode"):
                widget.set_admin_mode(admin_on)
            if hasattr(widget, "set_dev_mode"):
                widget.set_dev_mode(dev_on)

        if hasattr(self, "chat_overlay") and self.chat_overlay is not None:
            self.chat_overlay.set_admin_mode(admin_on, is_dev=dev_on)
            self.chat_overlay.poll_messages(notify=False)

        if not admin_on and self.current_page == "settings":
            self.navigate_to("home")
        else:
            self.refresh_all_screens()

        if notify and hasattr(self, "toast") and self.toast is not None:
            if dev_on:
                self.toast.show_message(
                    "🛠 Режим разработчика",
                    "Открыт полный доступ администратора и панель инструментов разработчика.",
                )
            elif admin_on:
                self.toast.show_message(
                    "🛡 Режим администратора",
                    "Доступно добавление и редактирование заданий, оценок, комментариев и настроек.",
                )
            else:
                self.toast.show_message(
                    "🎓 Режим ученика",
                    "Администрирование и приватные комментарии скрыты.",
                )

    def _toggle_role_clicked(self) -> None:
        if self.is_admin:
            self.apply_role("student", notify=True)
        else:
            dlg = PasswordDialog(self.db, self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self.apply_role(dlg.authenticated_role, notify=True)

    def navigate_to(self, page_key: str) -> None:
        if page_key not in self.screens:
            return
        # Жёсткая защита: ученик ни при каких условиях не может попасть в админку
        if page_key == "settings" and not self.is_admin:
            return
        self.current_page = page_key
        widget = self.screens[page_key]
        self.stack.setCurrentWidget(widget)

        for key, btn in self.nav_buttons.items():
            btn.setProperty("active", "true" if key == page_key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        for key, btn in self.top_nav_buttons.items():
            btn.setProperty("active", "true" if key == page_key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        self._update_coins_badge()
        if hasattr(widget, "refresh"):
            widget.refresh()

    def _open_personalization(self) -> None:
        dlg = PersonalizationDialog(
            self.db,
            on_background_changed=self._apply_custom_background,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.toast.show_message("Персонализация", "Фон приложения успешно обновлён.")

    def _apply_custom_background(self) -> None:
        bg = self.db.get_custom_background()
        self.root_canvas.set_background(str(bg.get("path") or ""), int(bg.get("overlay") or 38))

    def _update_coins_badge(self) -> None:
        bal = self.db.get_coin_balance()
        self.coins_btn.setText(f"🪙 {bal}")

    def _handle_reward_event(self, res: dict[str, Any]) -> None:
        """Показывает тост при получении монет и/или открытии достижений Ксено."""
        self._update_coins_badge()
        newly = res.get("newly_unlocked") or []
        coins_awarded = int(res.get("coins_awarded") or 0)
        if newly:
            titles = ", ".join(f"«{a['title']}» (+{a['reward_coins']} 🪙)" for a in newly)
            self.toast.show_message(
                "🧪 Новое достижение Ксено!",
                f"Элегантно! Открыто: {titles}",
                duration_ms=6500,
            )
        elif coins_awarded > 0:
            ri = res.get("reward_info") or {}
            rank = int(ri.get("daily_rank") or 1)
            self.toast.show_message(
                f"+{coins_awarded} 🪙 за задание!",
                f"Выполнено заданий сегодня: {rank}. Баланс: {int(res.get('balance') or 0)} 🪙",
                duration_ms=4200,
            )

    def _open_settings_admin(self) -> None:
        if not self.is_admin:
            dlg = PasswordDialog(self.db, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            self.apply_role(dlg.authenticated_role, notify=False)
        if self.current_page != "settings":
            self.navigate_to("settings")

    def _open_dev_tools(self) -> None:
        if not self.is_dev:
            return
        self.navigate_to("settings")
        if hasattr(self.settings_screen, "_dev_tab_index"):
            self.settings_screen.tabs.setCurrentIndex(self.settings_screen._dev_tab_index)

    def force_full_sync(self) -> None:
        """Принудительная полная синхронизация всех экранов, фона, баланса и чата с сервером."""
        try:
            self._apply_custom_background()
            self.refresh_all_screens()
            if hasattr(self, "chat_overlay") and self.chat_overlay is not None:
                self.chat_overlay.poll_messages(notify=False)
            self.toast.show_message(
                "🔄 Синхронизация выполнена",
                "Все данные, расписание, монеты и чат обновлены с сервера.",
            )
        except Exception as exc:
            self.toast.show_message("Ошибка синхронизации", str(exc), duration_ms=5000)

    def handle_open_schedule_editor(self) -> None:
        if not self.is_admin:
            return
        self.navigate_to("settings")
        self.settings_screen.tabs.setCurrentIndex(1)

    def handle_admin_edit_lesson(self, lesson_data: dict[str, Any]) -> bool:
        if not self.is_admin:
            return False
        raw_date = str(lesson_data.get("plan_date") or "").strip()
        slot_number = lesson_data.get("slot_number")
        if not raw_date or slot_number is None:
            return False
        try:
            plan_date = date.fromisoformat(raw_date[:10])
        except ValueError:
            return False

        existing = dict(lesson_data)
        plan_id = lesson_data.get("id")
        if plan_id is not None:
            from_db = self.db.get_daily_plan_by_id(int(plan_id), include_admin_comment=True)
            if from_db:
                existing = from_db

        dlg = DailySlotEditDialog(self.db, plan_date, int(slot_number), existing, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.on_admin_data_changed()
            return True
        return False

    def handle_admin_review_topic(self, topic_id: str) -> bool:
        if not self.is_admin or not topic_id:
            return False
        dlg = AdminReviewDialog(self.db, topic_id, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.on_admin_data_changed()
            return True
        return False

    def handle_admin_edit_topic(
        self,
        topic_id: Optional[str] = None,
        default_subject_id: Optional[str] = None,
    ) -> bool:
        if not self.is_admin:
            return False
        topic = self.db.get_topic_by_id(topic_id, include_admin_comment=True) if topic_id else None
        dlg = TopicEditDialog(
            self.db,
            topic=topic,
            default_subject_id=default_subject_id,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.on_admin_data_changed()
            return True
        return False

    def handle_open_lesson(self, lesson_data: dict[str, Any]) -> None:
        """
        Открывает окно «Задания для выполнения» для выбранного урока/темы.
        В режиме ученика комментарий админа не загружается; в режиме админа
        доступно прямое редактирование заданий, оценки и приватного комментария.
        """
        plan_id = lesson_data.get("id")
        while True:
            fresh_data = dict(lesson_data)
            if plan_id is not None:
                from_db = self.db.get_daily_plan_by_id(
                    int(plan_id),
                    include_admin_comment=self.is_admin,
                )
                if from_db:
                    fresh_data = from_db

            dlg = LessonTasksDialog(
                fresh_data,
                db=self.db,
                on_rate_click=None if self.is_admin else self.handle_rate_topic,
                on_subtasks_changed=self.refresh_all_screens,
                on_reward_event=self._handle_reward_event,
                is_admin=self.is_admin,
                on_admin_edit_lesson=self.handle_admin_edit_lesson if self.is_admin else None,
                on_admin_review_topic=self.handle_admin_review_topic if self.is_admin else None,
                parent=self,
            )
            dlg.exec()
            if not dlg.reopen_requested:
                break

    def handle_rate_topic(self, topic_id: str, plan_id: Optional[int] = None) -> None:
        """
        Открывает обязательное окно оценки темы (1–5), сохраняет результат в БД,
        обновляет XP/уровень/стрик и все экраны приложения.
        Доступно в режиме ученика; администратор выставляет свою оценку через AdminReviewDialog.
        """
        if self.is_admin:
            self.handle_admin_review_topic(topic_id)
            return
        if plan_id is not None:
            can_rate, done_cnt, total_cnt = self.db.can_rate_plan(plan_id)
            if not can_rate:
                QMessageBox.information(
                    self,
                    "Сначала выполните задание",
                    f"У этого урока есть задания (выполнено {done_cnt} из {total_cnt}).\n"
                    "Отметьте галочкой хотя бы одно выполненное задание, чтобы оценить тему.",
                )
                return

        topic = self.db.get_topic_by_id(topic_id, include_admin_comment=False)
        if not topic:
            QMessageBox.warning(self, "Тема не найдена", "Не удалось найти выбранную тему в базе данных.")
            return

        old_level = int(self.db.get_profile().get("level") or 1)
        dlg = TopicRatingDialog(topic, force_mandatory=False, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted or dlg.selected_score is None:
            return

        score = int(dlg.selected_score)
        res = self.db.record_topic_score(
            topic_id=topic_id,
            score=score,
            notes=dlg.notes,
            plan_id=plan_id,
        )
        self.refresh_all_screens()

        new_profile = res.get("profile") or {}
        new_level = int(new_profile.get("level") or old_level)
        xp_delta = int(res.get("xp_delta") or 0)
        admin_grade = res.get("admin_grade")
        final_status = res.get("status")
        newly_ach = res.get("newly_unlocked") or []
        ach_suffix = ""
        if newly_ach:
            ach_names = ", ".join(f"«{a['title']}» (+{a['reward_coins']} 🪙)" for a in newly_ach)
            ach_suffix = f"\n🧪 Достижение Ксено: {ach_names}"

        if final_status == "review" and admin_grade is not None and 1 <= int(admin_grade) <= 2 and score >= 3:
            msg = (
                f"Оценка {score} сохранена (+{xp_delta} XP), но тема остаётся в «Темах для повторения», "
                f"так как оценка администратора — {int(admin_grade)}."
                + ach_suffix
            )
            self.toast.show_message("Тема остаётся на повторении", msg, duration_ms=6000)
        elif score in (1, 2):
            msg = (
                f"Оценка {score} сохранена (+{xp_delta} XP). "
                "Тема добавлена в «Темы для повторения» и поставлена в ближайший урок."
                + ach_suffix
            )
            self.toast.show_message("Тема отправлена на повторение", msg, duration_ms=5500)
        elif new_level > old_level:
            msg = (
                f"Новый уровень {new_level}! Оценка {score} (+{xp_delta} XP). "
                "Отличная работа, продолжай в том же духе!"
                + ach_suffix
            )
            self.toast.show_message("Повышение уровня!", msg, duration_ms=6000)
        elif newly_ach:
            msg = f"Оценка {score} сохранена (+{xp_delta} XP).{ach_suffix}"
            self.toast.show_message("🧪 Новое достижение Ксено!", msg, duration_ms=6500)
        else:
            msg = f"Оценка {score} сохранена (+{xp_delta} XP). Прогресс и статистика обновлены."
            self.toast.show_message("Тема отмечена", msg)

    def on_admin_data_changed(self) -> None:
        """Вызывается после любых правок в «Настройках и Администрировании»."""
        self._fired_notifications.clear()
        self.refresh_all_screens()
        self._update_clock_label()
        self.toast.show_message("Изменения сохранены", "Расписание, задания и все разделы обновлены.")

    def refresh_all_screens(self) -> None:
        for key, widget in self.screens.items():
            if key == "settings" and self.current_page != "settings":
                continue
            if hasattr(widget, "refresh"):
                widget.refresh()
        self._update_clock_label()
        self._update_coins_badge()

    def _update_clock_label(self) -> None:
        now = self.db.get_now()
        manual = self.db.get_setting("manual_datetime_enabled", "0") == "1"
        suffix = " (ручное)" if manual else ""
        self.clock_lbl.setText(f"🕒 {now.strftime('%d.%m.%Y  %H:%M')}{suffix}")

    def _on_tick(self) -> None:
        try:
            self._update_clock_label()
            self._check_reminders()
        except Exception:
            pass
        self._poll_chat()

    def _poll_chat(self) -> None:
        if hasattr(self, "chat_overlay") and self.chat_overlay is not None:
            self.chat_overlay.poll_messages(notify=True)

    def _on_new_chat_message(self, msg: dict[str, Any]) -> None:
        try:
            if self.db.get_setting("notifications_enabled", "1") != "1":
                return
        except Exception:
            pass

        s_role = str(msg.get("sender_role") or "student")
        sender_name = str(msg.get("sender_name") or "").strip() or (
            "Мама" if s_role == "mom" else ("Папа" if s_role == "dad" else ("Разработчик" if s_role == "dev" else "Ученик"))
        )
        text = str(msg.get("text") or "").strip()
        has_img = bool(msg.get("image_filename"))
        if text and has_img:
            preview = f"📷 {text}"
        elif text:
            preview = text
        else:
            preview = "📷 Отправлено изображение"
        if len(preview) > 120:
            preview = preview[:117] + "..."

        title = f"💬 Новое сообщение — {sender_name}"
        self._tray_last_kind = "chat"
        if hasattr(self, "toast") and self.toast is not None:
            self.toast.show_message(title, preview, duration_ms=5500)
        if self._tray is not None:
            self._tray.showMessage(title, preview, QSystemTrayIcon.MessageIcon.Information, 6000)

    def _on_tray_message_clicked(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if self._tray_last_kind == "chat" and hasattr(self, "chat_overlay") and self.chat_overlay is not None:
            self.chat_overlay.open_chat()

    def _start_update_check(self) -> None:
        if self._update_worker is not None and self._update_worker.isRunning():
            return
        self._update_worker = UpdateCheckWorker(self.db, parent=self)
        self._update_worker.update_available.connect(self._on_update_available)
        self._update_worker.start()

    def _prepare_for_update_exit(self) -> None:
        """Останавливает таймеры, скрывает иконку в трее и окно перед os._exit(0) при автообновлении."""
        try:
            if hasattr(self, "_clock_timer") and self._clock_timer is not None:
                self._clock_timer.stop()
        except Exception:
            pass
        try:
            if self._tray is not None:
                self._tray.hide()
                self._tray.setVisible(False)
        except Exception:
            pass
        try:
            self.hide()
            QApplication.processEvents()
        except Exception:
            pass
        try:
            self.db.close()
        except Exception:
            pass

    def _on_update_available(self, remote_version: str, changelog: str) -> None:
        if not getattr(sys, "frozen", False):
            return
        dlg = UpdateDialog(
            self.db,
            remote_version=remote_version,
            changelog=changelog,
            on_before_exit=self._prepare_for_update_exit,
            parent=self,
        )
        dlg.exec()

    def _check_reminders(self) -> None:
        if self.db.get_setting("notifications_enabled", "1") != "1":
            return

        now = self.db.get_now()
        today = now.date()
        # В выходные, праздничные дни по календарю РФ и вне периода обучения напоминания не срабатывают
        if not self.db.is_study_day(today):
            return

        minutes_before = max(0, int(self.db.get_setting("notify_minutes_before", "5") or "5"))
        notify_breakfast = self.db.get_setting("notify_breakfast", "1") == "1"
        notify_lessons = self.db.get_setting("notify_lessons", "1") == "1"
        notify_lunch = self.db.get_setting("notify_lunch", "1") == "1"

        plan = self.db.ensure_daily_schedule(today)
        plan_by_slot = {int(item["slot_number"]): item for item in plan}

        for slot_meta in DAILY_SLOTS:
            slot_num = int(slot_meta["slot"])
            slot_type = slot_meta["kind"]
            start_str = slot_meta["start"]
            end_str = slot_meta["end"]
            default_label = slot_meta["label"]

            if slot_type == "breakfast" and not notify_breakfast:
                continue
            if slot_type == "lunch" and not notify_lunch:
                continue
            if slot_type == "lesson" and not notify_lessons:
                continue

            hh, mm = map(int, start_str.split(":"))
            event_dt = datetime(today.year, today.month, today.day, hh, mm)
            remind_dt = event_dt - timedelta(minutes=minutes_before)
            delta_sec = (now - remind_dt).total_seconds()

            if 0 <= delta_sec < 60:
                fire_key = f"{today.isoformat()}::{slot_num}::{remind_dt.strftime('%H:%M')}"
                if fire_key in self._fired_notifications:
                    continue
                self._fired_notifications.add(fire_key)

                if slot_type == "lesson":
                    item = plan_by_slot.get(slot_num)
                    if item:
                        title = f"Скоро урок: {item.get('subject_name', 'Занятие')} ({start_str}–{end_str})"
                        body = item.get("topic_title") or "Запланированное занятие по расписанию."
                    else:
                        title = f"Скоро {default_label} ({start_str}–{end_str})"
                        body = "Пора подготовиться к занятию."
                else:
                    title = f"Напоминание: {default_label} ({start_str}–{end_str})"
                    body = "Время сделать перерыв и восстановить силы."

                self._tray_last_kind = "reminder"
                self.toast.show_message(title, body, duration_ms=6500)
                if self._tray is not None:
                    self._tray.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information, 6000)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange:
            if self.isActiveWindow() and not self.isMinimized():
                if hasattr(self, "chat_overlay") and self.chat_overlay is not None:
                    self.chat_overlay.on_window_activated()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "toast") and self.toast is not None:
            self.toast.reposition()
        if hasattr(self, "chat_overlay") and self.chat_overlay is not None:
            self.chat_overlay.reposition()

    def closeEvent(self, event) -> None:
        if self._update_worker is not None and self._update_worker.isRunning():
            self._update_worker.quit()
            self._update_worker.wait(1000)
        if self._tray is not None:
            self._tray.hide()
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("StudyDiary7")
    app.setOrganizationName("StudyDiary7Local")
    apply_forced_light_theme(app)

    icon = create_app_icon()
    app.setWindowIcon(icon)

    db = StudyDatabase()

    # Первоначальная настройка персонажа и пароля администратора при самом первом запуске
    profile = db.get_profile()
    if not int(profile.get("onboarding_done") or 0):
        first_dlg = FirstRunDialog(db)
        first_dlg.setWindowIcon(icon)
        first_dlg.exec()

    # Выбор роли доступа при запуске (Ученик без пароля / Администратор по паролю)
    initial_role = "student"
    if db.get_setting("ask_role_on_startup", "1") == "1":
        login_dlg = RoleLoginDialog(db)
        login_dlg.setWindowIcon(icon)
        if login_dlg.exec() != QDialog.DialogCode.Accepted or not login_dlg.selected_role:
            db.close()
            return 0
        initial_role = login_dlg.selected_role

    win = MainWindow(db, icon, initial_role=initial_role)
    win.show()

    code = app.exec()
    db.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
