# -*- coding: utf-8 -*-
"""
Модальные окна:
- FirstRunDialog: мастер первого запуска (создание персонажа, никнейм, аватар, пароль)
- LessonTasksDialog: окно «Задания для выполнения» (тема + текст задания + независимый чек-лист урока)
- TopicRatingDialog: обязательный диалог завершения и оценки темы (1–5)
- PasswordDialog: ввод пароля для доступа к Настройкам и Администрированию
"""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from database import (
    AVATARS_DIR,
    STUDY_START_DATE,
    StudyDatabase,
    clear_local_auth,
    load_saved_auth,
    save_local_auth,
)
from styles import score_palette


def make_circular_avatar(image_path: str, size: int = 72, fallback_letter: str = "У") -> QPixmap:
    """Возвращает круглую миниатюру аватара (или стилизованную заглушку с инициалом)."""
    result = QPixmap(size, size)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    clip = QPainterPath()
    clip.addEllipse(0, 0, size, size)
    painter.setClipPath(clip)

    loaded = False
    if image_path and Path(image_path).exists():
        src = QPixmap(image_path)
        if not src.isNull():
            scaled = src.scaled(
                size,
                size,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (scaled.width() - size) // 2
            y = (scaled.height() - size) // 2
            painter.drawPixmap(0, 0, scaled, x, y, size, size)
            loaded = True

    if not loaded:
        painter.fillRect(0, 0, size, size, QColor("#6229EE"))
        painter.setPen(QColor("#FFFFFF"))
        f = QFont("Segoe UI", max(14, size // 3), QFont.Weight.Bold)
        painter.setFont(f)
        painter.drawText(result.rect(), Qt.AlignmentFlag.AlignCenter, (fallback_letter or "У")[0].upper())

    painter.end()
    return result


def copy_avatar_locally(src_path: str) -> str:
    """Копирует выбранный файл аватара в локальную папку local_data/avatars."""
    src = Path(src_path)
    if not src.exists():
        return ""
    AVATARS_DIR.mkdir(parents=True, exist_ok=True)
    ext = src.suffix.lower() or ".png"
    dst = AVATARS_DIR / f"avatar{ext}"
    shutil.copy2(src, dst)
    return str(dst)


class FirstRunDialog(QDialog):
    """Окно первоначальной настройки персонажа и пароля администратора."""

    def __init__(self, db: StudyDatabase, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.avatar_path = ""
        self.setWindowTitle("Добро пожаловать в «Дневник самообучающегося» (7 класс)")
        self.setMinimumWidth(520)
        self.setModal(True)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)

        title = QLabel("Создание персонажа")
        title.setStyleSheet("font-size: 22px; font-weight: 700; color: #161926;")
        root.addWidget(title)

        sub = QLabel(
            "Приложение работает полностью автономно на вашем компьютере. "
            "Заполните профиль ученика, чтобы начать курс за 7 класс."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #5B6478; font-size: 13px;")
        root.addWidget(sub)

        # Блок аватара
        av_row = QHBoxLayout()
        av_row.setSpacing(16)
        self.av_preview = QLabel()
        self.av_preview.setFixedSize(76, 76)
        self.av_preview.setPixmap(make_circular_avatar("", 76, "У"))
        av_row.addWidget(self.av_preview)

        av_col = QVBoxLayout()
        av_lbl = QLabel("Аватар персонажа (необязательно)")
        av_lbl.setStyleSheet("font-weight: 600;")
        av_btn = QPushButton("Загрузить изображение...")
        av_btn.setProperty("btn", "secondary")
        av_btn.clicked.connect(self._pick_avatar)
        av_col.addWidget(av_lbl)
        av_col.addWidget(av_btn)
        av_col.addStretch()
        av_row.addLayout(av_col)
        av_row.addStretch()
        root.addLayout(av_row)

        # Никнейм
        root.addWidget(QLabel("Никнейм ученика:"))
        self.nick_edit = QLineEdit()
        self.nick_edit.setPlaceholderText("Например: Макс7 или Алиса")
        self.nick_edit.textChanged.connect(self._refresh_avatar_preview)
        root.addWidget(self.nick_edit)

        # Дата старта курса
        root.addWidget(QLabel("Дата начала учебной программы:"))
        self.start_date_edit = QDateEdit()
        self.start_date_edit.setCalendarPopup(True)
        self.start_date_edit.setDate(QDate(STUDY_START_DATE.year, STUDY_START_DATE.month, STUDY_START_DATE.day))
        self.start_date_edit.setDisplayFormat("dd.MM.yyyy")
        root.addWidget(self.start_date_edit)

        # Пароль администратора
        root.addWidget(QLabel("Пароль администратора (для добавления заданий, комментариев и настроек):"))
        self.pwd_edit = QLineEdit()
        self.pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pwd_edit.setText("1234")
        self.pwd_edit.setPlaceholderText("Минимум 3 символа (по умолчанию 1234)")
        root.addWidget(self.pwd_edit)

        hint = QLabel("Пароль можно изменить позже внутри раздела «Настройки».")
        hint.setStyleSheet("color: #64748B; font-size: 12px;")
        root.addWidget(hint)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        start_btn = QPushButton("Начать обучение")
        start_btn.setProperty("btn", "primary")
        start_btn.setMinimumHeight(42)
        start_btn.clicked.connect(self._save)
        btn_row.addWidget(start_btn)
        root.addLayout(btn_row)

    def _pick_avatar(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите аватар",
            "",
            "Изображения (*.png *.jpg *.jpeg *.bmp *.webp)",
        )
        if path:
            self.avatar_path = copy_avatar_locally(path)
            self._refresh_avatar_preview()

    def _refresh_avatar_preview(self) -> None:
        letter = (self.nick_edit.text().strip() or "У")[0]
        self.av_preview.setPixmap(make_circular_avatar(self.avatar_path, 76, letter))

    def _save(self) -> None:
        nick = self.nick_edit.text().strip()
        if not nick:
            QMessageBox.warning(self, "Укажите никнейм", "Пожалуйста, введите имя или никнейм персонажа.")
            return
        pwd = self.pwd_edit.text().strip()
        if len(pwd) < 3:
            QMessageBox.warning(self, "Слишком короткий пароль", "Пароль должен содержать минимум 3 символа.")
            return
        qd = self.start_date_edit.date()
        start_iso = f"{qd.year():04d}-{qd.month():02d}-{qd.day():02d}"
        self.db.complete_onboarding(nick, self.avatar_path, pwd, start_iso)
        self.accept()


class _SubtaskCheckRow(QFrame):
    """Строка подзадачи с надёжной галочкой, учебником (если указан) и бейджем монет."""

    def __init__(
        self,
        subtask_id: int,
        text: str,
        completed: bool,
        on_toggle: Callable[[int, bool], None],
        textbook_title: str = "",
        coins_awarded: int = 0,
        read_only: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.subtask_id = subtask_id
        self._completed = bool(completed)
        self._on_toggle = on_toggle
        self._textbook_title = (textbook_title or "").strip()
        self._coins_awarded = int(coins_awarded or 0)
        self._read_only = bool(read_only)

        if not self._read_only:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 12, 8)
        lay.setSpacing(10)

        self.check_btn = QPushButton()
        self.check_btn.setFixedSize(22, 22)
        self.check_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if self._read_only:
            self.check_btn.setEnabled(False)
            self.setToolTip("Отметки выполнения выставляет ученик в своём режиме.")
        else:
            self.check_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.check_btn.clicked.connect(self._toggle)
        lay.addWidget(self.check_btn, alignment=Qt.AlignmentFlag.AlignTop)

        content_col = QVBoxLayout()
        content_col.setContentsMargins(0, 0, 0, 0)
        content_col.setSpacing(3)

        self.text_lbl = QLabel(text)
        self.text_lbl.setWordWrap(True)
        self.text_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        content_col.addWidget(self.text_lbl)

        self.book_lbl: Optional[QLabel] = None
        if self._textbook_title:
            self.book_lbl = QLabel(f"📖 {self._textbook_title}")
            self.book_lbl.setWordWrap(True)
            self.book_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            content_col.addWidget(self.book_lbl)

        lay.addLayout(content_col, 1)

        self.coin_lbl = QLabel()
        self.coin_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.coin_lbl, alignment=Qt.AlignmentFlag.AlignTop)

        self._apply_style()

    def set_coins_awarded(self, amount: int) -> None:
        if amount > self._coins_awarded:
            self._coins_awarded = int(amount)
            self._apply_style()

    def mousePressEvent(self, event) -> None:
        if not self._read_only and event.button() == Qt.MouseButton.LeftButton:
            self._toggle()
        super().mousePressEvent(event)

    def _toggle(self) -> None:
        if self._read_only:
            return
        self._completed = not self._completed
        self._apply_style()
        self._on_toggle(self.subtask_id, self._completed)

    def _apply_style(self) -> None:
        if self._completed:
            self.setStyleSheet(
                "QFrame { background: #F5F3FF; border: 1px solid #DDD6FE; border-radius: 10px; }"
                "QFrame:hover { background: #EDE9FE; }"
            )
            self.check_btn.setText("✓")
            self.check_btn.setStyleSheet(
                "QPushButton { background: #6229EE; color: #FFFFFF; border: 1.5px solid #6229EE; "
                "border-radius: 6px; font-size: 13px; font-weight: 800; padding: 0px; }"
            )
            self.text_lbl.setStyleSheet(
                "color: #64748B; font-size: 13.5px; text-decoration: line-through; "
                "background: transparent; border: none;"
            )
            if self.book_lbl is not None:
                self.book_lbl.setStyleSheet(
                    "color: #64748B; font-size: 11.5px; background: transparent; border: none;"
                )
        else:
            self.setStyleSheet(
                "QFrame { background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; }"
                "QFrame:hover { border-color: #9267FE; background: #FDFCFF; }"
            )
            self.check_btn.setText("")
            self.check_btn.setStyleSheet(
                "QPushButton { background: #FFFFFF; color: #FFFFFF; border: 1.5px solid #CBD5E1; "
                "border-radius: 6px; padding: 0px; }"
                "QPushButton:hover { border-color: #6229EE; }"
            )
            self.text_lbl.setStyleSheet(
                "color: #161926; font-size: 13.5px; font-weight: 500; "
                "background: transparent; border: none;"
            )
            if self.book_lbl is not None:
                self.book_lbl.setStyleSheet(
                    "color: #0369A1; font-size: 11.5px; font-weight: 600; "
                    "background: transparent; border: none;"
                )

        if self._coins_awarded > 0:
            self.coin_lbl.setText(f"+{self._coins_awarded} 🪙")
            self.coin_lbl.setStyleSheet(
                "background: #FEF3C7; color: #92400E; border: 1px solid #F59E0B; "
                "border-radius: 8px; padding: 2px 7px; font-size: 11px; font-weight: 800;"
            )
            self.coin_lbl.show()
        else:
            self.coin_lbl.hide()


class LessonTasksDialog(QDialog):
    """
    Окно «Задания для выполнения» — открывается при раскрытии урока/темы в «Расписании» и на «Главном экране».
    - В режиме Ученика (is_admin=False): интерактивный чек-лист заданий, оценка темы (1–5),
      оценка администратора видна, приватный комментарий администратора строго скрыт.
    - В режиме Администратора (is_admin=True): просмотр статуса выполнения, отображение приватного
      комментария администратора и прямые кнопки редактирования заданий и выставления оценки/комментария.
    """

    def __init__(
        self,
        lesson_data: dict,
        db: Optional[StudyDatabase] = None,
        on_rate_click: Optional[Callable[[str, Optional[int]], None]] = None,
        on_subtasks_changed: Optional[Callable[[], None]] = None,
        on_reward_event: Optional[Callable[[dict], None]] = None,
        is_admin: bool = False,
        on_admin_edit_lesson: Optional[Callable[[dict], bool]] = None,
        on_admin_review_topic: Optional[Callable[[str], bool]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.lesson_data = lesson_data
        self.db = db
        self.on_rate_click = on_rate_click
        self.on_subtasks_changed = on_subtasks_changed
        self.on_reward_event = on_reward_event
        self.is_admin = bool(is_admin)
        self.on_admin_edit_lesson = on_admin_edit_lesson
        self.on_admin_review_topic = on_admin_review_topic
        self.reopen_requested = False

        self.rate_btn: Optional[QPushButton] = None
        self.rate_hint_lbl: Optional[QLabel] = None
        self.reward_banner_lbl: Optional[QLabel] = None
        self._row_widgets: dict[int, _SubtaskCheckRow] = {}
        self._subtasks: list[dict] = []
        if self.db is not None and lesson_data.get("id") is not None:
            self._subtasks = self.db.get_subtasks(int(lesson_data["id"]))

        self.setWindowTitle(
            "Задания урока (режим администратора)" if self.is_admin else "Задания для выполнения"
        )
        self.setMinimumWidth(600)
        self.setMaximumWidth(740)
        self.setModal(True)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(14)

        # Верхняя строка: предмет + время/статус + оценки ученика и администратора
        top_row = QHBoxLayout()
        subj_color = self.lesson_data.get("subject_color") or "#6229EE"
        subj_name = self.lesson_data.get("subject_name") or "Урок"
        time_str = ""
        if self.lesson_data.get("start_time") and self.lesson_data.get("end_time"):
            time_str = f" • {self.lesson_data['start_time']}–{self.lesson_data['end_time']}"

        subj_pill = QLabel(f"●  {subj_name}{time_str}")
        subj_pill.setStyleSheet(
            f"background:#EFE8FF; color:{subj_color}; font-weight:700; "
            "font-size:13px; padding:5px 12px; border-radius:10px;"
        )
        top_row.addWidget(subj_pill)

        if self.lesson_data.get("is_review"):
            rev_pill = QLabel("Повторение")
            rev_pill.setStyleSheet(
                "background:#FEF3C7; color:#92400E; font-weight:700; "
                "font-size:12px; padding:5px 10px; border-radius:10px;"
            )
            top_row.addWidget(rev_pill)

        top_row.addStretch()

        sc = self.lesson_data.get("score") or 0
        if sc > 0:
            bg, fg, lbl = score_palette(sc)
            sc_pill = QLabel(f"Оценка {sc} ({lbl})")
            sc_pill.setStyleSheet(
                f"background:{bg}; color:{fg}; font-weight:700; "
                "font-size:12px; padding:5px 10px; border-radius:10px;"
            )
            top_row.addWidget(sc_pill)

        admin_grade = self.lesson_data.get("admin_grade")
        if admin_grade is not None:
            ag = int(admin_grade)
            abg, afg, albl = score_palette(ag)
            ag_pill = QLabel(f"Админ: {ag} ({albl})")
            ag_pill.setStyleSheet(
                f"background:{abg}; color:{afg}; border:1px solid {afg}; font-weight:800; "
                "font-size:12px; padding:4px 10px; border-radius:10px;"
            )
            top_row.addWidget(ag_pill)

        root.addLayout(top_row)

        # Заголовок окна внутри карточки
        hdr = QLabel("Задания для выполнения")
        hdr.setStyleSheet("font-size: 20px; font-weight: 800; color: #161926;")
        root.addWidget(hdr)

        # Блок с темой урока
        topic_box = QFrame()
        topic_box.setProperty("subcard", "true")
        t_lay = QVBoxLayout(topic_box)
        t_lay.setContentsMargins(16, 14, 16, 14)
        t_lay.setSpacing(6)

        t_caption = QLabel("ТЕМА УРОКА")
        t_caption.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748B;")
        t_lay.addWidget(t_caption)

        topic_title = self.lesson_data.get("topic_title") or "Свободная практика по предмету"
        t_title = QLabel(topic_title)
        t_title.setWordWrap(True)
        t_title.setStyleSheet("font-size: 15px; font-weight: 700; color: #161926;")
        t_lay.addWidget(t_title)

        section = self.lesson_data.get("section") or ""
        if section:
            sec_lbl = QLabel(f"Раздел: {section}")
            sec_lbl.setWordWrap(True)
            sec_lbl.setStyleSheet("font-size: 12px; color: #475569;")
            t_lay.addWidget(sec_lbl)

        book_parts = []
        if self.lesson_data.get("textbook_title"):
            book_parts.append(self.lesson_data["textbook_title"])
        if self.lesson_data.get("pages_ref"):
            book_parts.append(self.lesson_data["pages_ref"])
        if book_parts:
            book_lbl = QLabel("Учебник: " + " • ".join(book_parts))
            book_lbl.setWordWrap(True)
            book_lbl.setStyleSheet("font-size: 12px; color: #0369A1; font-weight: 600;")
            t_lay.addWidget(book_lbl)

        root.addWidget(topic_box)

        # Блок с текстом задания от администратора
        task_box = QFrame()
        task_box.setProperty("accentcard", "true")
        tk_lay = QVBoxLayout(task_box)
        tk_lay.setContentsMargins(16, 14, 16, 14)
        tk_lay.setSpacing(8)

        tk_caption = QLabel("ЗАДАНИЕ ОТ АДМИНИСТРАТОРА")
        tk_caption.setStyleSheet("font-size: 11px; font-weight: 800; color: #0369A1;")
        tk_lay.addWidget(tk_caption)

        task_text = (self.lesson_data.get("task_text") or "").strip()
        if task_text:
            tk_lbl = QLabel(task_text)
            tk_lbl.setWordWrap(True)
            tk_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            tk_lbl.setStyleSheet("font-size: 14px; color: #161926; line-height: 1.45;")
            tk_lay.addWidget(tk_lbl)
        else:
            empty_lbl = QLabel(
                "Дополнительный текст задания для этого урока пока не задан. "
                "Изучите тему по учебнику и оцените результат после завершения."
            )
            empty_lbl.setWordWrap(True)
            empty_lbl.setStyleSheet("font-size: 13px; color: #475569; font-style: italic;")
            tk_lay.addWidget(empty_lbl)

        root.addWidget(task_box)

        # Блок со списком подзадач с галочками
        sub_box = QFrame()
        sub_box.setProperty("subcard", "true")
        sb_lay = QVBoxLayout(sub_box)
        sb_lay.setContentsMargins(16, 14, 16, 14)
        sb_lay.setSpacing(10)

        sb_head = QHBoxLayout()
        sb_caption = QLabel("ЧЕК-ЛИСТ ЗАДАНИЙ НА ЭТОТ УРОК")
        sb_caption.setStyleSheet("font-size: 11px; font-weight: 800; color: #6229EE;")
        sb_head.addWidget(sb_caption)
        sb_head.addStretch()

        self.subtasks_badge = QLabel()
        sb_head.addWidget(self.subtasks_badge)
        sb_lay.addLayout(sb_head)

        if self._subtasks:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
            scroll_content = QWidget()
            scroll_content.setStyleSheet("background: transparent;")
            items_lay = QVBoxLayout(scroll_content)
            items_lay.setContentsMargins(0, 0, 4, 0)
            items_lay.setSpacing(7)

            for sub in self._subtasks:
                sid = int(sub["id"])
                row_w = _SubtaskCheckRow(
                    subtask_id=sid,
                    text=str(sub.get("text") or ""),
                    completed=bool(sub.get("completed")),
                    on_toggle=self._handle_subtask_toggled,
                    textbook_title=str(sub.get("textbook_title") or ""),
                    coins_awarded=int(sub.get("coins_awarded") or 0),
                    read_only=self.is_admin,
                )
                self._row_widgets[sid] = row_w
                items_lay.addWidget(row_w)
            items_lay.addStretch()
            scroll.setWidget(scroll_content)
            visible_h = min(280, max(64, len(self._subtasks) * 58 + 10))
            scroll.setFixedHeight(visible_h)
            sb_lay.addWidget(scroll)
            if self.is_admin:
                ro_hint = QLabel(
                    "Режим администратора: отметки выполнения ставит ученик. "
                    "Чтобы добавить или изменить задания, нажмите «✏ Редактировать задание»."
                )
                ro_hint.setWordWrap(True)
                ro_hint.setStyleSheet("font-size: 11.5px; color: #64748B; font-style: italic;")
                sb_lay.addWidget(ro_hint)
        else:
            no_sub_text = (
                "Задания для этого урока пока не заданы. "
                "Нажмите «✏ Редактировать задание», чтобы добавить текст задания и чек-лист."
                if self.is_admin
                else "Задания для этого урока пока не добавлены."
            )
            no_sub_lbl = QLabel(no_sub_text)
            no_sub_lbl.setWordWrap(True)
            no_sub_lbl.setStyleSheet("font-size: 12.5px; color: #64748B; font-style: italic;")
            sb_lay.addWidget(no_sub_lbl)

        root.addWidget(sub_box)

        # Приватный блок комментария администратора (виден ТОЛЬКО администратору!)
        if self.is_admin:
            admin_comment_txt = (self.lesson_data.get("admin_comment") or "").strip()
            comm_box = QFrame()
            comm_box.setStyleSheet(
                "QFrame { background: #FFFBEB; border: 1px solid #F59E0B; border-radius: 14px; }"
            )
            cm_lay = QVBoxLayout(comm_box)
            cm_lay.setContentsMargins(16, 12, 16, 12)
            cm_lay.setSpacing(6)
            cm_cap = QLabel("🔒  КОММЕНТАРИЙ АДМИНИСТРАТОРА (СКРЫТ ОТ УЧЕНИКА)")
            cm_cap.setStyleSheet("font-size: 11px; font-weight: 800; color: #92400E; border: none;")
            cm_lay.addWidget(cm_cap)
            if admin_comment_txt:
                cm_lbl = QLabel(admin_comment_txt)
                cm_lbl.setWordWrap(True)
                cm_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                cm_lbl.setStyleSheet("font-size: 13px; color: #161926; border: none;")
                cm_lay.addWidget(cm_lbl)
            else:
                cm_empty = QLabel(
                    "Комментарий пока не добавлен. Нажмите «💬 Оценка и комментарий», чтобы оставить заметку."
                )
                cm_empty.setWordWrap(True)
                cm_empty.setStyleSheet("font-size: 12px; color: #78350F; font-style: italic; border: none;")
                cm_lay.addWidget(cm_empty)
            root.addWidget(comm_box)

        # Плашка с наградой монетами / достижениями при выполнении задания
        self.reward_banner_lbl = QLabel("")
        self.reward_banner_lbl.setWordWrap(True)
        self.reward_banner_lbl.setStyleSheet(
            "background: #FEF3C7; color: #92400E; border: 1px solid #F59E0B; "
            "border-radius: 10px; padding: 8px 12px; font-size: 12.5px; font-weight: 700;"
        )
        self.reward_banner_lbl.setVisible(False)
        root.addWidget(self.reward_banner_lbl)

        # Подсказка, когда кнопка оценки заблокирована
        self.rate_hint_lbl = QLabel(
            "Чтобы оценить тему, отметьте галочкой хотя бы одно выполненное задание."
        )
        self.rate_hint_lbl.setWordWrap(True)
        self.rate_hint_lbl.setStyleSheet(
            "background: #FEF3C7; color: #92400E; border: 1px solid #FDE68A; "
            "border-radius: 10px; padding: 8px 12px; font-size: 12px; font-weight: 600;"
        )
        self.rate_hint_lbl.setVisible(False)
        root.addWidget(self.rate_hint_lbl)

        # Кнопки внизу
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        topic_id = self.lesson_data.get("topic_id")
        if self.is_admin:
            if self.on_admin_edit_lesson is not None:
                edit_btn = QPushButton("✏  Редактировать задание")
                edit_btn.setProperty("btn", "primary")
                edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                edit_btn.clicked.connect(self._admin_edit)
                btn_row.addWidget(edit_btn)
            if topic_id and self.on_admin_review_topic is not None:
                rev_btn = QPushButton("💬  Оценка и комментарий")
                rev_btn.setProperty("btn", "blue")
                rev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                rev_btn.clicked.connect(self._admin_review)
                btn_row.addWidget(rev_btn)
            btn_row.addStretch()
            close_btn = QPushButton("Закрыть")
            close_btn.setProperty("btn", "secondary")
            close_btn.clicked.connect(self.reject)
            btn_row.addWidget(close_btn)
        else:
            btn_row.addStretch()
            close_btn = QPushButton("Закрыть")
            close_btn.setProperty("btn", "secondary")
            close_btn.clicked.connect(self.reject)
            btn_row.addWidget(close_btn)

            if topic_id and self.on_rate_click is not None:
                self.rate_btn = QPushButton("Переоценить тему" if sc > 0 else "Отметить и оценить тему")
                self.rate_btn.setProperty("btn", "primary")
                self.rate_btn.clicked.connect(self._open_rating)
                btn_row.addWidget(self.rate_btn)

        root.addLayout(btn_row)

        done_init = sum(1 for s in self._subtasks if s.get("completed"))
        total_init = len(self._subtasks)
        self._update_subtasks_badge(done=done_init, total=total_init)
        self._update_rate_button_state(done=done_init, total=total_init)

    def _admin_edit(self) -> None:
        if self.on_admin_edit_lesson is not None:
            if self.on_admin_edit_lesson(self.lesson_data):
                self.reopen_requested = True
                self.accept()

    def _admin_review(self) -> None:
        topic_id = self.lesson_data.get("topic_id")
        if topic_id and self.on_admin_review_topic is not None:
            if self.on_admin_review_topic(str(topic_id)):
                self.reopen_requested = True
                self.accept()

    def _update_subtasks_badge(self, done: int, total: int) -> None:
        if total <= 0:
            self.subtasks_badge.setText("Нет заданий")
            self.subtasks_badge.setStyleSheet(
                "background: #F1F5F9; color: #64748B; font-weight: 700; "
                "font-size: 11.5px; padding: 3px 10px; border-radius: 9px;"
            )
        elif done >= total:
            self.subtasks_badge.setText(f"Выполнено: {done} из {total} ✓")
            self.subtasks_badge.setStyleSheet(
                "background: #DCFCE7; color: #166534; font-weight: 800; "
                "font-size: 11.5px; padding: 3px 10px; border-radius: 9px;"
            )
        else:
            self.subtasks_badge.setText(f"Выполнено: {done} из {total}")
            self.subtasks_badge.setStyleSheet(
                "background: #EDE9FE; color: #5B21B6; font-weight: 700; "
                "font-size: 11.5px; padding: 3px 10px; border-radius: 9px;"
            )

    def _update_rate_button_state(self, done: int, total: int) -> None:
        can_rate = (total == 0) or (done >= 1)
        if self.rate_btn is not None:
            self.rate_btn.setEnabled(can_rate)
            if can_rate:
                self.rate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                self.rate_btn.setStyleSheet("")
                self.rate_btn.setToolTip("")
            else:
                self.rate_btn.setCursor(Qt.CursorShape.ForbiddenCursor)
                self.rate_btn.setStyleSheet(
                    "QPushButton { background: #E2E8F0; color: #94A3B8; border: 1px solid #CBD5E1; "
                    "border-radius: 11px; padding: 9px 18px; font-weight: 600; font-size: 13px; }"
                )
                self.rate_btn.setToolTip(
                    "Отметьте хотя бы одно выполненное задание, чтобы оценить тему."
                )
        if self.rate_hint_lbl is not None:
            self.rate_hint_lbl.setVisible(self.rate_btn is not None and not can_rate)

    def _handle_subtask_toggled(self, subtask_id: int, completed: bool) -> None:
        if self.db is not None:
            stats = self.db.update_subtask(subtask_id, completed)
            self._update_subtasks_badge(stats["done"], stats["total"])
            self._update_rate_button_state(stats["done"], stats["total"])

            coins_awarded = int(stats.get("coins_awarded") or 0)
            reward_info = stats.get("reward_info") or {}
            newly_unlocked = stats.get("newly_unlocked") or []

            if coins_awarded > 0 and subtask_id in self._row_widgets:
                self._row_widgets[subtask_id].set_coins_awarded(coins_awarded)

            if self.reward_banner_lbl is not None and (coins_awarded > 0 or newly_unlocked):
                parts: list[str] = []
                if coins_awarded > 0:
                    lvl_m = reward_info.get("level_mult", 1.0)
                    day_m = reward_info.get("daily_mult", 1.0)
                    rank = reward_info.get("daily_rank", 1)
                    parts.append(
                        f"🪙 +{coins_awarded} монет (задание №{rank} за день • "
                        f"множители: ур. ×{lvl_m:.2f}, комбо ×{day_m:.2f}) • Баланс: {stats.get('balance', 0)} 🪙"
                    )
                for ach in newly_unlocked:
                    parts.append(
                        f"🏆 Новое достижение: «{ach.get('title', '')}» (+{ach.get('reward_coins', 0)} 🪙)"
                    )
                self.reward_banner_lbl.setText("\n".join(parts))
                self.reward_banner_lbl.setVisible(True)

            if self.on_reward_event is not None and (coins_awarded > 0 or newly_unlocked):
                self.on_reward_event(stats)
            if self.on_subtasks_changed is not None:
                self.on_subtasks_changed()

    def _open_rating(self) -> None:
        if self.rate_btn is not None and not self.rate_btn.isEnabled():
            return
        topic_id = self.lesson_data.get("topic_id")
        plan_id = self.lesson_data.get("id")
        self.accept()
        if topic_id and self.on_rate_click:
            self.on_rate_click(topic_id, plan_id)


class TopicRatingDialog(QDialog):
    """Обязательный диалог отметки о прохождении темы и выставления оценки (1–5). Показывает оценку администратора (если она уже выставлена), но строго без его комментария."""

    def __init__(self, topic: dict, force_mandatory: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.topic = topic
        self.force_mandatory = force_mandatory
        self.selected_score: Optional[int] = None
        self.notes: str = ""

        self.setWindowTitle("Завершение темы — Оценка понимания")
        self.setMinimumWidth(520)
        self.setModal(True)
        if force_mandatory:
            self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(14)

        top_badges = QHBoxLayout()
        badge = QLabel(f"{self.topic.get('subject_name', '')}  •  {self.topic.get('section', '')}")
        badge.setStyleSheet(
            "background: #EFE8FF; color: #6229EE; font-weight: 600; "
            "padding: 5px 12px; border-radius: 10px; font-size: 12px;"
        )
        top_badges.addWidget(badge)
        top_badges.addStretch()

        admin_grade = self.topic.get("admin_grade")
        if admin_grade is not None:
            ag = int(admin_grade)
            abg, afg, albl = score_palette(ag)
            ag_badge = QLabel(f"Оценка админа: {ag} ({albl})")
            ag_badge.setStyleSheet(
                f"background: {abg}; color: {afg}; border: 1px solid {afg}; font-weight: 800; "
                "padding: 4px 10px; border-radius: 10px; font-size: 12px;"
            )
            top_badges.addWidget(ag_badge)
        root.addLayout(top_badges)

        title = QLabel(self.topic.get("title", ""))
        title.setWordWrap(True)
        title.setStyleSheet("font-size: 18px; font-weight: 700; color: #161926;")
        root.addWidget(title)

        book_info = self.topic.get("textbook_title", "")
        pages = self.topic.get("pages_ref", "")
        if book_info or pages:
            ref = QLabel(f"Учебник: {book_info} ({pages})")
            ref.setWordWrap(True)
            ref.setStyleSheet("color: #5B6478; font-size: 12px;")
            root.addWidget(ref)

        prompt = QLabel("Насколько хорошо ты понял(а) эту тему? Выбери оценку от 1 до 5:")
        prompt.setStyleSheet("font-weight: 600; font-size: 14px; margin-top: 4px;")

        root.addWidget(prompt)

        # Кнопки оценок 1..5
        self.btn_group = QButtonGroup(self)
        self.btn_group.setExclusive(True)
        scores_row = QHBoxLayout()
        scores_row.setSpacing(10)

        descriptions = {
            1: "1\nНе понял",
            2: "2\nСлабо",
            3: "3\nНормально",
            4: "4\nХорошо",
            5: "5\nОтлично",
        }
        self._score_buttons: dict[int, QPushButton] = {}
        for sc in range(1, 6):
            b = QPushButton(descriptions[sc])
            b.setCheckable(True)
            b.setMinimumHeight(62)
            bg, fg, _ = score_palette(sc)
            b.setStyleSheet(
                f"""
                QPushButton {{
                    background-color: {bg};
                    color: {fg};
                    border: 2px solid transparent;
                    border-radius: 12px;
                    font-weight: 700;
                    font-size: 13px;
                }}
                QPushButton:hover {{
                    border: 2px solid {fg};
                }}
                QPushButton:checked {{
                    border: 3px solid #6229EE;
                    background-color: {bg};
                }}
                """
            )
            self.btn_group.addButton(b, sc)
            self._score_buttons[sc] = b
            scores_row.addWidget(b)

        self.btn_group.idClicked.connect(self._on_score_selected)
        root.addLayout(scores_row)

        self.feedback_lbl = QLabel("Выберите оценку: при 1–2 тема срочно вернётся на повторение, при 3 — на закрепление.")
        self.feedback_lbl.setWordWrap(True)
        self.feedback_lbl.setStyleSheet(
            "background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 10px; "
            "padding: 10px; color: #475569; font-size: 12px;"
        )
        root.addWidget(self.feedback_lbl)

        admin_grade_val = self.topic.get("admin_grade")
        if admin_grade_val is not None and 1 <= int(admin_grade_val) <= 2:
            admin_warn = QLabel(
                f"Внимание: администратор выставил оценку {int(admin_grade_val)}. "
                "Тема останется в списке «Темы для повторения» до повышения оценки администратором."
            )
            admin_warn.setWordWrap(True)
            admin_warn.setStyleSheet(
                "background: #FEE2E2; border: 1px solid #FCA5A5; border-radius: 10px; "
                "padding: 9px 10px; color: #991B1B; font-size: 12px; font-weight: 600;"
            )
            root.addWidget(admin_warn)

        root.addWidget(QLabel("Заметка / что вызвало сложности (необязательно):"))
        self.notes_edit = QTextEdit()
        self.notes_edit.setMaximumHeight(74)
        self.notes_edit.setPlaceholderText("Например: повторить формулы сокращённого умножения")
        if self.topic.get("notes"):
            self.notes_edit.setPlainText(self.topic["notes"])
        root.addWidget(self.notes_edit)

        btn_row = QHBoxLayout()
        if not self.force_mandatory:
            cancel_btn = QPushButton("Отмена")
            cancel_btn.setProperty("btn", "secondary")
            cancel_btn.clicked.connect(self.reject)
            btn_row.addWidget(cancel_btn)

        btn_row.addStretch()
        self.save_btn = QPushButton("Сохранить оценку и завершить")
        self.save_btn.setProperty("btn", "primary")
        self.save_btn.setMinimumHeight(40)
        self.save_btn.clicked.connect(self._confirm)
        btn_row.addWidget(self.save_btn)
        root.addLayout(btn_row)

    def _on_score_selected(self, sc: int) -> None:
        self.selected_score = sc
        if sc in (1, 2):
            self.feedback_lbl.setText(
                f"Оценка {sc}: тема будет автоматически добавлена в «Темы для повторения» "
                "и поставлена в ближайший урок по этому предмету (+10 XP за попытку)."
            )
            self.feedback_lbl.setStyleSheet(
                "background: #FEE2E2; border: 1px solid #FCA5A5; border-radius: 10px; "
                "padding: 10px; color: #991B1B; font-size: 12px; font-weight: 600;"
            )
        elif sc == 3:
            self.feedback_lbl.setText(
                "Оценка 3: тема засчитана как пройденная (+85 XP), "
                "но также добавится на мягкое закрепление."
            )
            self.feedback_lbl.setStyleSheet(
                "background: #FEF3C7; border: 1px solid #FCD34D; border-radius: 10px; "
                "padding: 10px; color: #92400E; font-size: 12px; font-weight: 600;"
            )
        else:
            xp = 110 if sc == 5 else 100
            self.feedback_lbl.setText(
                f"Оценка {sc}: отлично! Тема засчитана в «Пройденные» (+{xp} XP и бонус к стрику)."
            )
            self.feedback_lbl.setStyleSheet(
                "background: #DCFCE7; border: 1px solid #86EFAC; border-radius: 10px; "
                "padding: 10px; color: #166534; font-size: 12px; font-weight: 600;"
            )

    def _confirm(self) -> None:
        if self.selected_score is None:
            QMessageBox.warning(self, "Нужна оценка", "Пожалуйста, выберите оценку от 1 до 5 перед завершением.")
            return
        self.notes = self.notes_edit.toPlainText().strip()
        self.accept()

    def closeEvent(self, event) -> None:
        if self.force_mandatory and self.selected_score is None:
            event.ignore()
            QMessageBox.information(
                self,
                "Обязательная оценка",
                "Чтобы закрыть это окно, необходимо выставить оценку понимания темы (1–5).",
            )
        else:
            super().closeEvent(event)


class PasswordDialog(QDialog):
    """Окно ввода пароля для входа в режим Администратора или Разработчика (с «Запомнить пароль»)."""

    def __init__(self, db: StudyDatabase, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.authenticated_role: str = "admin"
        self.setWindowTitle("Вход в режим управления")
        self.setMinimumWidth(450)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(12)

        title = QLabel("🛡  Вход в режим управления")
        title.setStyleSheet("font-size: 17px; font-weight: 800; color: #161926;")
        root.addWidget(title)

        sub = QLabel(
            "Выберите режим (Администратор или Разработчик) и введите соответствующий пароль."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #5B6478; font-size: 12.5px;")
        root.addWidget(sub)

        role_row = QHBoxLayout()
        role_row.setSpacing(14)
        self.admin_radio = QRadioButton("🛡  Администратор")
        self.dev_radio = QRadioButton("🛠  Разработчик")
        self.admin_radio.setChecked(True)
        self.admin_radio.toggled.connect(self._on_role_switched)
        role_row.addWidget(self.admin_radio)
        role_row.addWidget(self.dev_radio)
        role_row.addStretch()
        root.addLayout(role_row)

        self.pwd_edit = QLineEdit()
        self.pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pwd_edit.setPlaceholderText("Введите пароль")
        self.pwd_edit.returnPressed.connect(self._check)
        root.addWidget(self.pwd_edit)

        self.remember_chk = QCheckBox("Запомнить пароль на этом ПК")
        self.remember_chk.toggled.connect(self._on_remember_toggled)
        root.addWidget(self.remember_chk)

        self.err_lbl = QLabel("")
        self.err_lbl.setStyleSheet("color: #B91C1C; font-size: 12px; font-weight: 600;")
        root.addWidget(self.err_lbl)

        row = QHBoxLayout()
        cancel = QPushButton("Отмена")
        cancel.setProperty("btn", "secondary")
        cancel.setAutoDefault(False)
        cancel.setDefault(False)
        cancel.clicked.connect(self.reject)
        self.ok_btn = QPushButton("Войти")
        self.ok_btn.setProperty("btn", "primary")
        self.ok_btn.setAutoDefault(False)
        self.ok_btn.setDefault(False)
        self.ok_btn.clicked.connect(self._check)
        row.addStretch()
        row.addWidget(cancel)
        row.addWidget(self.ok_btn)
        root.addLayout(row)

        saved = load_saved_auth()
        if saved.get("last_role") == "dev" and saved.get("dev"):
            self.dev_radio.setChecked(True)
        self._apply_saved_for_current_role()
        self.pwd_edit.setFocus()

    def _selected_target_role(self) -> str:
        return "dev" if self.dev_radio.isChecked() else "admin"

    def _on_role_switched(self) -> None:
        self.err_lbl.setText("")
        self._apply_saved_for_current_role()

    def _apply_saved_for_current_role(self) -> None:
        role = self._selected_target_role()
        saved = load_saved_auth()
        saved_pwd = str(saved.get(role) or "")
        self.remember_chk.blockSignals(True)
        if saved_pwd:
            self.pwd_edit.setText(saved_pwd)
            self.remember_chk.setChecked(True)
        else:
            self.pwd_edit.clear()
            self.remember_chk.setChecked(False)
        self.remember_chk.blockSignals(False)
        self.pwd_edit.setPlaceholderText(
            "Пароль разработчика" if role == "dev" else "Пароль администратора"
        )
        self.ok_btn.setText("Войти как разработчик" if role == "dev" else "Войти как администратор")

    def _on_remember_toggled(self, checked: bool) -> None:
        if not checked:
            clear_local_auth(self._selected_target_role())

    def _check(self) -> None:
        role = self._selected_target_role()
        pwd = self.pwd_edit.text()
        valid = self.db.check_dev_password(pwd) if role == "dev" else self.db.verify_password(pwd)
        if valid:
            if self.remember_chk.isChecked():
                save_local_auth(role, pwd)
            else:
                clear_local_auth(role)
            self.authenticated_role = role
            self.accept()
        else:
            self.err_lbl.setText(
                "Неверный пароль разработчика." if role == "dev" else "Неверный пароль администратора."
            )
            self.pwd_edit.selectAll()
            self.pwd_edit.setFocus()


class RoleLoginDialog(QDialog):
    """Стартовое окно выбора роли доступа: Ученик (без пароля) или Администратор (по паролю)."""

    def __init__(self, db: StudyDatabase, parent=None) -> None:
        super().__init__(parent)
        self.db = db
        self.selected_role: Optional[str] = None
        self.setWindowTitle("Вход в «Дневник самообучающегося» (7 класс)")
        self.setMinimumWidth(560)
        self.setModal(True)
        self._build_ui()

    def _build_ui(self) -> None:
        profile = self.db.get_profile()
        nick = (profile.get("nickname") or "Ученик").strip()
        av_path = str(profile.get("avatar_path") or "")

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 22)
        root.setSpacing(15)

        header = QHBoxLayout()
        badge = QLabel("7")
        badge.setFixedSize(44, 44)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6229EE, stop:1 #9267FE);"
            "color: #FFFFFF; font-size: 22px; font-weight: 800; border-radius: 13px;"
        )
        h_col = QVBoxLayout()
        h_col.setSpacing(2)
        title = QLabel("Кто входит в дневник?")
        title.setStyleSheet("font-size: 21px; font-weight: 800; color: #161926;")
        sub = QLabel("Выберите режим доступа: Ученик (только учёба) или Администратор (управление).")
        sub.setStyleSheet("color: #5B6478; font-size: 12.5px;")
        h_col.addWidget(title)
        h_col.addWidget(sub)
        header.addWidget(badge)
        header.addSpacing(10)
        header.addLayout(h_col, 1)
        root.addLayout(header)

        # Карточка 1: Ученик
        student_card = QFrame()
        student_card.setStyleSheet(
            "QFrame { background: #F8FAFE; border: 1.5px solid #C7D2FE; border-radius: 16px; }"
        )
        st_lay = QHBoxLayout(student_card)
        st_lay.setContentsMargins(16, 14, 16, 14)
        st_lay.setSpacing(14)

        av_lbl = QLabel()
        av_lbl.setFixedSize(54, 54)
        av_lbl.setPixmap(make_circular_avatar(av_path, 54, nick[0] if nick else "У"))
        st_lay.addWidget(av_lbl)

        st_info = QVBoxLayout()
        st_info.setSpacing(3)
        st_title = QLabel(f"🎓  Ученик ({nick})")
        st_title.setStyleSheet("font-size: 15.5px; font-weight: 800; color: #161926; border: none;")
        st_desc = QLabel(
            "Расписание, выполнение заданий, самооценка тем, прогресс, достижения и магазин. "
            "Без доступа к настройкам и комментариям админа."
        )
        st_desc.setWordWrap(True)
        st_desc.setStyleSheet("font-size: 12px; color: #475569; border: none;")
        st_info.addWidget(st_title)
        st_info.addWidget(st_desc)
        st_lay.addLayout(st_info, 1)

        st_btn = QPushButton("Войти как ученик")
        st_btn.setProperty("btn", "primary")
        st_btn.setMinimumHeight(40)
        st_btn.setAutoDefault(False)
        st_btn.setDefault(False)
        st_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        st_btn.clicked.connect(self._enter_student)
        st_lay.addWidget(st_btn)
        root.addWidget(student_card)

        # Карточка 2: Администратор
        admin_card = QFrame()
        admin_card.setStyleSheet(
            "QFrame { background: #FFFFFF; border: 1.5px solid #E2E8F0; border-radius: 16px; }"
        )
        ad_lay = QVBoxLayout(admin_card)
        ad_lay.setContentsMargins(16, 14, 16, 14)
        ad_lay.setSpacing(10)

        ad_top = QHBoxLayout()
        ad_icon = QLabel("🛡")
        ad_icon.setFixedSize(46, 46)
        ad_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ad_icon.setStyleSheet(
            "background: #1E1B4B; color: #FFFFFF; font-size: 22px; border-radius: 13px; border: none;"
        )
        ad_info = QVBoxLayout()
        ad_info.setSpacing(2)
        ad_title = QLabel("Администратор (родитель / преподаватель)")
        ad_title.setStyleSheet("font-size: 15px; font-weight: 800; color: #161926; border: none;")
        ad_desc = QLabel(
            "Добавление заданий, оценки и приватные комментарии, расписание, предметы, учебники и купоны."
        )
        ad_desc.setWordWrap(True)
        ad_desc.setStyleSheet("font-size: 12px; color: #475569; border: none;")
        ad_info.addWidget(ad_title)
        ad_info.addWidget(ad_desc)
        ad_top.addWidget(ad_icon)
        ad_top.addSpacing(10)
        ad_top.addLayout(ad_info, 1)
        ad_lay.addLayout(ad_top)

        pwd_row = QHBoxLayout()
        pwd_row.setSpacing(8)
        self.pwd_edit = QLineEdit()
        self.pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pwd_edit.setPlaceholderText("Пароль администратора (по умолчанию 1234)")
        self.pwd_edit.returnPressed.connect(self._enter_admin)

        ad_btn = QPushButton("Войти как админ")
        ad_btn.setProperty("btn", "secondary")
        ad_btn.setMinimumHeight(38)
        ad_btn.setAutoDefault(False)
        ad_btn.setDefault(False)
        ad_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ad_btn.clicked.connect(self._enter_admin)

        pwd_row.addWidget(self.pwd_edit, 1)
        pwd_row.addWidget(ad_btn)
        ad_lay.addLayout(pwd_row)

        self.admin_remember_chk = QCheckBox("Запомнить пароль (только на этом ПК)")
        self.admin_remember_chk.toggled.connect(lambda c: None if c else clear_local_auth("admin"))
        ad_lay.addWidget(self.admin_remember_chk)

        self.err_lbl = QLabel("")
        self.err_lbl.setStyleSheet("color: #B91C1C; font-size: 12px; font-weight: 600; border: none;")
        self.err_lbl.hide()
        ad_lay.addWidget(self.err_lbl)
        root.addWidget(admin_card)

        # Карточка 3: Разработчик
        dev_card = QFrame()
        dev_card.setStyleSheet(
            "QFrame { background: #FFFFFF; border: 1.5px solid #A7F3D0; border-radius: 16px; }"
        )
        dv_lay = QVBoxLayout(dev_card)
        dv_lay.setContentsMargins(16, 14, 16, 14)
        dv_lay.setSpacing(10)

        dv_top = QHBoxLayout()
        dv_icon = QLabel("🛠")
        dv_icon.setFixedSize(46, 46)
        dv_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dv_icon.setStyleSheet(
            "background: #065F46; color: #FFFFFF; font-size: 22px; border-radius: 13px; border: none;"
        )
        dv_info = QVBoxLayout()
        dv_info.setSpacing(2)
        dv_title = QLabel("Разработчик")
        dv_title.setStyleSheet("font-size: 15px; font-weight: 800; color: #161926; border: none;")
        dv_desc = QLabel(
            "Полные права администратора + инструменты разработчика (монеты, пароли, статус сервера, синхронизация)."
        )
        dv_desc.setWordWrap(True)
        dv_desc.setStyleSheet("font-size: 12px; color: #475569; border: none;")
        dv_info.addWidget(dv_title)
        dv_info.addWidget(dv_desc)
        dv_top.addWidget(dv_icon)
        dv_top.addSpacing(10)
        dv_top.addLayout(dv_info, 1)
        dv_lay.addLayout(dv_top)

        dev_pwd_row = QHBoxLayout()
        dev_pwd_row.setSpacing(8)
        self.dev_pwd_edit = QLineEdit()
        self.dev_pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.dev_pwd_edit.setPlaceholderText("Пароль разработчика")
        self.dev_pwd_edit.returnPressed.connect(self._enter_dev)

        dv_btn = QPushButton("Войти как разработчик")
        dv_btn.setProperty("btn", "secondary")
        dv_btn.setMinimumHeight(38)
        dv_btn.setAutoDefault(False)
        dv_btn.setDefault(False)
        dv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        dv_btn.clicked.connect(self._enter_dev)

        dev_pwd_row.addWidget(self.dev_pwd_edit, 1)
        dev_pwd_row.addWidget(dv_btn)
        dv_lay.addLayout(dev_pwd_row)

        self.dev_remember_chk = QCheckBox("Запомнить пароль (только на этом ПК)")
        self.dev_remember_chk.toggled.connect(lambda c: None if c else clear_local_auth("dev"))
        dv_lay.addWidget(self.dev_remember_chk)

        self.dev_err_lbl = QLabel("")
        self.dev_err_lbl.setStyleSheet("color: #B91C1C; font-size: 12px; font-weight: 600; border: none;")
        self.dev_err_lbl.hide()
        dv_lay.addWidget(self.dev_err_lbl)
        root.addWidget(dev_card)

        self._prefill_saved_passwords()

    def _prefill_saved_passwords(self) -> None:
        saved = load_saved_auth()
        saved_admin = str(saved.get("admin") or "")
        saved_dev = str(saved.get("dev") or "")
        if saved_admin:
            self.pwd_edit.setText(saved_admin)
            self.admin_remember_chk.blockSignals(True)
            self.admin_remember_chk.setChecked(True)
            self.admin_remember_chk.blockSignals(False)
        if saved_dev:
            self.dev_pwd_edit.setText(saved_dev)
            self.dev_remember_chk.blockSignals(True)
            self.dev_remember_chk.setChecked(True)
            self.dev_remember_chk.blockSignals(False)

        last_role = str(saved.get("last_role") or "")
        if last_role == "dev" and saved_dev:
            self.dev_pwd_edit.setFocus()
        elif last_role == "admin" and saved_admin:
            self.pwd_edit.setFocus()
        elif saved_dev and not saved_admin:
            self.dev_pwd_edit.setFocus()
        elif saved_admin:
            self.pwd_edit.setFocus()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.dev_pwd_edit.hasFocus():
                self._enter_dev()
                event.accept()
                return
            if self.pwd_edit.hasFocus():
                self._enter_admin()
                event.accept()
                return
            event.accept()
            return
        super().keyPressEvent(event)

    def _enter_student(self) -> None:
        if self.result() == QDialog.DialogCode.Accepted:
            return
        self.selected_role = "student"
        self.accept()

    def _enter_admin(self) -> None:
        if self.result() == QDialog.DialogCode.Accepted:
            return
        pwd = self.pwd_edit.text()
        if self.db.verify_password(pwd):
            if self.admin_remember_chk.isChecked():
                save_local_auth("admin", pwd)
            else:
                clear_local_auth("admin")
            self.selected_role = "admin"
            self.accept()
        else:
            self.err_lbl.setText("Неверный пароль администратора. Попробуйте ещё раз.")
            self.err_lbl.show()
            self.pwd_edit.selectAll()
            self.pwd_edit.setFocus()

    def _enter_dev(self) -> None:
        if self.result() == QDialog.DialogCode.Accepted:
            return
        pwd = self.dev_pwd_edit.text()
        if self.db.check_dev_password(pwd):
            if self.dev_remember_chk.isChecked():
                save_local_auth("dev", pwd)
            else:
                clear_local_auth("dev")
            self.selected_role = "dev"
            self.accept()
        else:
            self.dev_err_lbl.setText("Неверный пароль разработчика. Попробуйте ещё раз.")
            self.dev_err_lbl.show()
            self.dev_pwd_edit.selectAll()
            self.dev_pwd_edit.setFocus()

