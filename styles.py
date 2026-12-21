# -*- coding: utf-8 -*-
"""
Единая палитра и QSS-стили приложения «Дневник самообучающегося» (7 класс).
Жёстко фиксирует светлую тему, чтобы системная тёмная тема Windows не ломала диалоги и кнопки,
и поддерживает отображение пользовательского фонового изображения поверх RootCanvas.
"""

COLORS = {
    "bg_pink": "#FCE5E6",
    "bg_blue": "#DDEEF8",
    "card": "#FFFFFF",
    "text": "#161926",
    "muted": "#5B6478",
    "border": "#E5E7F0",
    "purple_1": "#6229EE",
    "purple_2": "#9267FE",
    "purple_soft": "#EFE8FF",
    "blue_1": "#0EA5E9",
    "blue_2": "#38BDF8",
    "blue_soft": "#E0F2FE",
    "green_bg": "#DCFCE7",
    "green_fg": "#166534",
    "yellow_bg": "#FEF3C7",
    "yellow_fg": "#92400E",
    "red_bg": "#FEE2E2",
    "red_fg": "#991B1B",
    "gold_bg": "#FEF3C7",
    "gold_fg": "#B45309",
    "gold_border": "#F59E0B",
}


def score_palette(score: int) -> tuple[str, str, str]:
    """Возвращает (фон, цвет текста, подпись статуса) по оценке 1–5."""
    if score >= 5:
        return COLORS["green_bg"], COLORS["green_fg"], "Отлично"
    if score == 4:
        return COLORS["green_bg"], COLORS["green_fg"], "Хорошо"
    if score == 3:
        return COLORS["yellow_bg"], COLORS["yellow_fg"], "Закрепить"
    if score in (1, 2):
        return COLORS["red_bg"], COLORS["red_fg"], "Повторить!"
    return "#F1F5F9", COLORS["muted"], "Не пройдена"


MAIN_STYLESHEET = """
QMainWindow {
    background-color: #F3ECF8;
    color: #161926;
    font-family: "Segoe UI", "Arial", sans-serif;
    font-size: 13px;
}

QWidget#RootCanvas {
    background: transparent;
    color: #161926;
    font-family: "Segoe UI", "Arial", sans-serif;
    font-size: 13px;
}

QStackedWidget, QWidget#ScrollContent {
    background: transparent;
}

QDialog, QMessageBox {
    background-color: #FFFFFF;
    color: #161926;
    font-family: "Segoe UI", "Arial", sans-serif;
    font-size: 13px;
}

QDialog QLabel, QMessageBox QLabel {
    color: #161926;
    background: transparent;
}

QLabel {
    color: #161926;
    background: transparent;
}

QLabel[role="h1"] {
    font-size: 23px;
    font-weight: 800;
    color: #161926;
}

QLabel[role="h2"] {
    font-size: 17px;
    font-weight: 800;
    color: #161926;
}

QLabel[role="muted"] {
    color: #5B6478;
    font-size: 12.5px;
}

QCheckBox, QRadioButton {
    color: #161926;
    spacing: 8px;
    background: transparent;
}
QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1.5px solid #CBD5E1;
    background-color: #FFFFFF;
}
QCheckBox::indicator:checked {
    background-color: #6229EE;
    border-color: #6229EE;
}

QFrame#TopBar {
    background-color: rgba(255, 255, 255, 0.90);
    border-bottom: 1px solid #E5E7F0;
}

QFrame#Sidebar {
    background-color: rgba(255, 255, 255, 0.92);
    border-right: 1px solid #E5E7F0;
}

QFrame[card="true"] {
    background-color: rgba(255, 255, 255, 0.95);
    border: 1px solid #E8EAF3;
    border-radius: 18px;
}

QFrame[subcard="true"] {
    background-color: rgba(248, 250, 254, 0.96);
    border: 1px solid #E2E8F0;
    border-radius: 14px;
}

QFrame[accentcard="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #E0F2FE, stop:1 #EFE8FF);
    border: 1px solid #BAE6FD;
    border-radius: 16px;
}

QFrame[xenobanner="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #111827, stop:0.55 #1E1B4B, stop:1 #312E81);
    border: 1px solid #6366F1;
    border-radius: 18px;
}

QFrame[shopbanner="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #3B0764, stop:0.5 #6229EE, stop:1 #0284C7);
    border: 1px solid #9267FE;
    border-radius: 18px;
}

/* Кнопки бокового меню */
QPushButton[nav="true"] {
    text-align: left;
    padding: 11px 14px;
    border-radius: 12px;
    border: none;
    background: transparent;
    color: #161926;
    font-size: 14px;
    font-weight: 500;
}
QPushButton[nav="true"]:hover {
    background-color: #F2EEFF;
    color: #6229EE;
}
QPushButton[nav="true"][active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6229EE, stop:1 #9267FE);
    color: #FFFFFF;
    font-weight: 600;
}

/* Кнопки верхней панели (Достижения, Магазин, Персонализация, Настройки) */
QPushButton[topbtn="true"] {
    background-color: #FFFFFF;
    color: #161926;
    border: 1px solid #D5DBE8;
    border-radius: 11px;
    padding: 7px 13px;
    font-weight: 600;
    font-size: 12.5px;
}
QPushButton[topbtn="true"]:hover {
    background-color: #F4F1FF;
    border-color: #9267FE;
    color: #6229EE;
}
QPushButton[topbtn="true"][active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6229EE, stop:1 #9267FE);
    color: #FFFFFF;
    border: 1px solid #6229EE;
    font-weight: 700;
}

/* Бейдж монет в шапке */
QPushButton[coinpill="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #FEF3C7, stop:1 #FDE68A);
    color: #92400E;
    border: 1px solid #F59E0B;
    border-radius: 11px;
    padding: 6px 12px;
    font-weight: 800;
    font-size: 12.5px;
}
QPushButton[coinpill="true"]:hover {
    background: #FDE68A;
    color: #78350F;
}

/* Бейдж-переключатель роли в шапке */
QPushButton[rolepill="student"] {
    background-color: #EEF2FF;
    color: #3730A3;
    border: 1px solid #C7D2FE;
    border-radius: 11px;
    padding: 6px 12px;
    font-weight: 700;
    font-size: 12px;
}
QPushButton[rolepill="student"]:hover {
    background-color: #E0E7FF;
    border-color: #818CF8;
}
QPushButton[rolepill="admin"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1E1B4B, stop:1 #4338CA);
    color: #FFFFFF;
    border: 1px solid #4F46E5;
    border-radius: 11px;
    padding: 6px 12px;
    font-weight: 700;
    font-size: 12px;
}
QPushButton[rolepill="admin"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #312E81, stop:1 #4F46E5);
}

QFrame#AdminBanner {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1E1B4B, stop:0.6 #312E81, stop:1 #4338CA);
    border-bottom: 1px solid #4F46E5;
}

/* Основные кнопки */
QPushButton[btn="primary"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6229EE, stop:1 #9267FE);
    color: #FFFFFF;
    border: none;
    border-radius: 11px;
    padding: 9px 18px;
    font-weight: 600;
    font-size: 13px;
}
QPushButton[btn="primary"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #5520D6, stop:1 #8252F5);
}
QPushButton[btn="primary"]:pressed {
    background: #4C1D95;
}
QPushButton[btn="primary"]:disabled {
    background: #CBD5E1;
    color: #64748B;
}

QPushButton[btn="blue"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #38BDF8);
    color: #FFFFFF;
    border: none;
    border-radius: 11px;
    padding: 9px 18px;
    font-weight: 600;
    font-size: 13px;
}
QPushButton[btn="blue"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0369A1, stop:1 #0EA5E9);
}

QPushButton[btn="soft"] {
    background-color: #E0F2FE;
    color: #0369A1;
    border: 1px solid #BAE6FD;
    border-radius: 10px;
    padding: 6px 12px;
    font-weight: 600;
    font-size: 12px;
}
QPushButton[btn="soft"]:hover {
    background-color: #BAE6FD;
    color: #0C4A6E;
}
QPushButton[btn="soft"]:disabled {
    background-color: #E2E8F0;
    color: #94A3B8;
    border: 1px solid #CBD5E1;
}

QPushButton[btn="secondary"] {
    background-color: #FFFFFF;
    color: #161926;
    border: 1px solid #D5DBE8;
    border-radius: 11px;
    padding: 8px 15px;
    font-weight: 500;
    font-size: 13px;
}
QPushButton[btn="secondary"]:hover {
    background-color: #F4F6FB;
    border-color: #9267FE;
    color: #6229EE;
}

QPushButton[btn="danger"] {
    background-color: #FFFFFF;
    color: #B91C1C;
    border: 1px solid #FCA5A5;
    border-radius: 11px;
    padding: 8px 14px;
    font-weight: 600;
    font-size: 13px;
}
QPushButton[btn="danger"]:hover {
    background-color: #FEE2E2;
}

/* Поля ввода */
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDateEdit, QTimeEdit, QDateTimeEdit {
    background-color: #FFFFFF;
    color: #161926;
    border: 1.5px solid #D5DBE8;
    border-radius: 10px;
    padding: 7px 11px;
    font-size: 13px;
    selection-background-color: #6229EE;
    selection-color: #FFFFFF;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus, QTimeEdit:focus, QDateTimeEdit:focus {
    border: 1.5px solid #6229EE;
    background-color: #FFFFFF;
}
QLineEdit:disabled, QComboBox:disabled {
    background-color: #F1F5F9;
    color: #64748B;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
    background: transparent;
}
QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    color: #161926;
    border: 1px solid #CBD5E1;
    selection-background-color: #EFE8FF;
    selection-color: #6229EE;
    outline: 0;
}

QListWidget {
    background-color: #FFFFFF;
    color: #161926;
    border: 1.5px solid #D5DBE8;
    border-radius: 10px;
    padding: 4px;
}
QListWidget::item {
    padding: 5px 8px;
    border-radius: 6px;
}
QListWidget::item:selected {
    background-color: #EFE8FF;
    color: #4C1D95;
}

QSlider::groove:horizontal {
    height: 6px;
    background: #E2E8F0;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #6229EE;
    width: 18px;
    height: 18px;
    margin: -6px 0;
    border-radius: 9px;
}
QSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6229EE, stop:1 #9267FE);
    border-radius: 3px;
}

QCalendarWidget QWidget {
    background-color: #FFFFFF;
    color: #161926;
}
QCalendarWidget QAbstractItemView {
    background-color: #FFFFFF;
    color: #161926;
    selection-background-color: #6229EE;
    selection-color: #FFFFFF;
}
QCalendarWidget QToolButton {
    color: #161926;
    background-color: #F8FAFC;
    border-radius: 6px;
    padding: 4px 8px;
}

/* Прогресс-бары */
QProgressBar {
    background-color: #E2E8F0;
    border: none;
    border-radius: 7px;
    height: 12px;
    text-align: center;
    color: #161926;
    font-size: 11px;
    font-weight: 600;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0EA5E9, stop:1 #6229EE);
    border-radius: 7px;
}

/* Таблицы */
QTableWidget, QTableView {
    background-color: #FFFFFF;
    color: #161926;
    border: 1px solid #E2E8F0;
    border-radius: 12px;
    gridline-color: #EEF2F7;
    selection-background-color: #EFE8FF;
    selection-color: #161926;
    alternate-background-color: #FAFBFD;
}
QHeaderView::section {
    background-color: #F6F8FC;
    color: #161926;
    font-weight: 600;
    padding: 9px 10px;
    border: none;
    border-bottom: 1px solid #E2E8F0;
    border-right: 1px solid #EEF2F7;
}

/* Вкладки */
QTabWidget::pane {
    border: 1px solid #E2E8F0;
    border-radius: 14px;
    background: rgba(255, 255, 255, 0.96);
    top: -1px;
}
QTabBar::tab {
    background: #F4F6FB;
    color: #475569;
    padding: 9px 16px;
    margin-right: 5px;
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6229EE, stop:1 #9267FE);
    color: #FFFFFF;
}

/* Скроллбары */
QScrollArea {
    border: none;
    background: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #CBD5E1;
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: #9267FE;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 8px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: #CBD5E1;
    border-radius: 4px;
    min-width: 28px;
}
QScrollBar::handle:horizontal:hover {
    background: #9267FE;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
"""
