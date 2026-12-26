# -*- coding: utf-8 -*-
"""
Экран «Настройки и Администрирование» для приложения «Дневник самообучающегося» (7 класс):
- Общие настройки (дата/время, уведомления, пароль администратора, профиль, порог повторения)
- Редактор расписания (недельная матрица + конкретная дата по календарю РФ, задания до 400 символов и подзадачи)
- Администрирование справочников: Предметы, Темы (включая оценку и комментарий администратора до 300 симв. и подзадачи по умолчанию), Учебники ФПУ, История оценок
- Экспорт всех таблиц в CSV (UTF-8 с BOM для Excel)
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import QDate, QDateTime, QTime, Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from database import (
    DAILY_SLOTS,
    MAX_ADMIN_COMMENT_LEN,
    MAX_LESSON_SUBTASKS,
    MAX_TASK_TEXT_LEN,
    STUDY_END_DATE,
    STUDY_START_DATE,
    WEEKDAYS_RU,
    StudyDatabase,
    get_avatars_dir,
)
from version import APP_VERSION

LESSON_SLOTS = [s for s in DAILY_SLOTS if s["kind"] == "lesson"]


def _grade_bg_color(grade: int) -> QColor:
    if grade >= 4:
        return QColor("#DCFCE7")
    if grade == 3:
        return QColor("#FEF3C7")
    return QColor("#FEE2E2")


class _SubtaskItemEditDialog(QDialog):
    """Мини-диалог редактирования одного задания: выбор учебника из БД + текст задания."""

    def __init__(
        self,
        textbooks: list[dict[str, Any]],
        current_title: str,
        current_textbook_id: Optional[str],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Редактировать задание")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)
        self.tb_combo = QComboBox()
        self.tb_combo.addItem("— Без учебника —", None)
        for b in textbooks:
            label = f"{b.get('subject_name', '')}: {b['title']}" if b.get("subject_name") else b["title"]
            self.tb_combo.addItem(label, b["id"])
        if current_textbook_id:
            idx = self.tb_combo.findData(current_textbook_id)
            if idx >= 0:
                self.tb_combo.setCurrentIndex(idx)

        self.title_edit = QLineEdit(current_title)
        self.title_edit.setPlaceholderText("Текст задания (например: §5, упр. 41–45)...")

        form.addRow("Учебник:", self.tb_combo)
        form.addRow("Задание:", self.title_edit)
        lay.addLayout(form)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("btn", "secondary")
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("Сохранить")
        ok_btn.setProperty("btn", "primary")
        ok_btn.clicked.connect(self._on_ok)
        btns.addWidget(cancel_btn)
        btns.addWidget(ok_btn)
        lay.addLayout(btns)

    def _on_ok(self) -> None:
        if not self.title_edit.text().strip():
            QMessageBox.warning(self, "Проверка", "Введите текст задания.")
            return
        self.accept()

    def get_result(self) -> tuple[str, Optional[str]]:
        return self.title_edit.text().strip(), self.tb_combo.currentData()


class SubtasksEditorWidget(QWidget):
    """Переиспользуемый редактор списка заданий к уроку/теме (до 10 заданий): - выпадающий список учебников из базы данных; - рядом свободное поле ввода текста задания; - редактирование по двойному клику, сортировка ↑/↓, удаление."""

    def __init__(
        self,
        db: Optional[StudyDatabase] = None,
        initial_items: Optional[list[Any]] = None,
        default_subject_id: Optional[str] = None,
        allow_add: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self._textbooks: list[dict[str, Any]] = self.db.get_textbooks() if self.db is not None else []
        self._tb_by_id: dict[str, dict[str, Any]] = {b["id"]: b for b in self._textbooks}
        self._default_subject_id = default_subject_id
        self._allow_add = allow_add
        self._build_ui()
        if default_subject_id:
            self.set_preferred_subject(default_subject_id)
        if initial_items:
            self.set_items(initial_items)
        self._update_counter()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # Строка добавления: выпадающий список учебников + свободное поле ввода + кнопка добавления
        add_row = QHBoxLayout()
        add_row.setSpacing(6)

        self.textbook_combo = QComboBox()
        self.textbook_combo.setMinimumWidth(190)
        self.textbook_combo.setMaximumWidth(260)
        self.textbook_combo.setToolTip("Выберите учебник из базы данных (необязательно)")
        self._populate_textbook_combo()

        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("Текст задания (напр.: §5, решить №41–45)...")
        self.input_edit.returnPressed.connect(self._add_item)

        self.add_btn = QPushButton("+ Добавить")
        self.add_btn.setProperty("btn", "soft")
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.clicked.connect(self._add_item)

        add_row.addWidget(self.textbook_combo)
        add_row.addWidget(self.input_edit, 1)
        add_row.addWidget(self.add_btn)
        lay.addLayout(add_row)

        self.list_widget = QListWidget()
        self.list_widget.setMinimumHeight(125)
        self.list_widget.setMaximumHeight(210)
        self.list_widget.itemDoubleClicked.connect(self._edit_selected)
        lay.addWidget(self.list_widget)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(6)
        self.counter_lbl = QLabel(f"Заданий: 0 / {MAX_LESSON_SUBTASKS}")
        self.counter_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #6229EE;")

        hint = QLabel("Двойной клик — изменить учебник или текст")
        hint.setProperty("role", "muted")

        edit_btn = QPushButton("✎")
        edit_btn.setFixedWidth(36)
        edit_btn.setToolTip("Редактировать выбранное задание")
        edit_btn.setProperty("btn", "secondary")
        edit_btn.clicked.connect(self._edit_selected)

        up_btn = QPushButton("↑")
        up_btn.setFixedWidth(36)
        up_btn.setProperty("btn", "secondary")
        up_btn.clicked.connect(lambda: self._move(-1))

        down_btn = QPushButton("↓")
        down_btn.setFixedWidth(36)
        down_btn.setProperty("btn", "secondary")
        down_btn.clicked.connect(lambda: self._move(1))

        del_btn = QPushButton("Удалить")
        del_btn.setProperty("btn", "danger")
        del_btn.clicked.connect(self._delete_selected)

        ctrl_row.addWidget(self.counter_lbl)
        ctrl_row.addSpacing(6)
        ctrl_row.addWidget(hint)
        ctrl_row.addStretch()
        ctrl_row.addWidget(edit_btn)
        ctrl_row.addWidget(up_btn)
        ctrl_row.addWidget(down_btn)
        ctrl_row.addWidget(del_btn)
        lay.addLayout(ctrl_row)

    def _populate_textbook_combo(self) -> None:
        self.textbook_combo.clear()
        self.textbook_combo.addItem("— Без учебника —", None)
        for b in self._textbooks:
            subj = b.get("subject_name") or ""
            short_title = b.get("title") or b["id"]
            label = f"[{subj}] {short_title}" if subj else short_title
            self.textbook_combo.addItem(label, b["id"])

    def set_preferred_subject(self, subject_id: Optional[str]) -> None:
        """Автоматически подбирает учебник для выбранного предмета, если он есть в базе."""
        self._default_subject_id = subject_id
        if not subject_id:
            return
        for idx in range(1, self.textbook_combo.count()):
            tb_id = self.textbook_combo.itemData(idx)
            tb = self._tb_by_id.get(tb_id)
            if tb and tb.get("subject_id") == subject_id:
                self.textbook_combo.setCurrentIndex(idx)
                return

    def _format_display_text(self, title: str, textbook_id: Optional[str]) -> str:
        if textbook_id and textbook_id in self._tb_by_id:
            tb_title = self._tb_by_id[textbook_id].get("title") or textbook_id
            short_tb = tb_title if len(tb_title) <= 44 else tb_title[:41] + "…"
            return f"📖 {short_tb}  |  {title}"
        return title

    def _make_list_item(self, title: str, textbook_id: Optional[str]) -> QListWidgetItem:
        item = QListWidgetItem(self._format_display_text(title, textbook_id))
        item.setData(Qt.ItemDataRole.UserRole, {"title": title, "textbook_id": textbook_id})
        if textbook_id and textbook_id in self._tb_by_id:
            tb = self._tb_by_id[textbook_id]
            item.setToolTip(f"Учебник: {tb.get('title', '')}\nЗадание: {title}")
        else:
            item.setToolTip(title)
        return item

    def _update_counter(self) -> None:
        cnt = self.list_widget.count()
        self.counter_lbl.setText(f"Заданий: {cnt} / {MAX_LESSON_SUBTASKS}")
        at_limit = cnt >= MAX_LESSON_SUBTASKS
        can_add = self._allow_add and not at_limit
        self.add_btn.setEnabled(can_add)
        if not self._allow_add:
            self.add_btn.setCursor(Qt.CursorShape.ForbiddenCursor)
            self.add_btn.setToolTip("Добавление заданий доступно во вкладке «Задания на конкретную дату».")
        elif at_limit:
            self.add_btn.setCursor(Qt.CursorShape.ForbiddenCursor)
            self.add_btn.setToolTip(f"Достигнут лимит ({MAX_LESSON_SUBTASKS} заданий на урок).")
        else:
            self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.add_btn.setToolTip("")
        if at_limit:
            self.counter_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #B45309;")
            self.input_edit.setPlaceholderText(f"Достигнут лимит ({MAX_LESSON_SUBTASKS} заданий на урок)")
        else:
            self.counter_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #6229EE;")
            self.input_edit.setPlaceholderText("Текст задания (напр.: §5, решить №41–45)...")

    def set_items(self, items: list[Any]) -> None:
        self.list_widget.clear()
        for raw in items[:MAX_LESSON_SUBTASKS]:
            if isinstance(raw, dict):
                txt = str(raw.get("title") or raw.get("text") or "").strip()
                tb_id = raw.get("textbook_id") or None
            else:
                txt = str(raw or "").strip()
                tb_id = None
            if txt:
                self.list_widget.addItem(self._make_list_item(txt, tb_id))
        self._update_counter()

    def set_titles(self, titles: list[str]) -> None:
        self.set_items(titles)

    def get_items(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for i in range(self.list_widget.count()):
            data = self.list_widget.item(i).data(Qt.ItemDataRole.UserRole)
            if isinstance(data, dict):
                txt = str(data.get("title") or "").strip()
                tb_id = data.get("textbook_id") or None
            else:
                txt = self.list_widget.item(i).text().strip()
                tb_id = None
            if txt:
                out.append({"title": txt, "textbook_id": tb_id})
                if len(out) >= MAX_LESSON_SUBTASKS:
                    break
        return out

    def get_titles(self) -> list[str]:
        return [it["title"] for it in self.get_items()]

    def _add_item(self) -> None:
        if not self._allow_add:
            return
        if self.list_widget.count() >= MAX_LESSON_SUBTASKS:
            QMessageBox.information(
                self,
                "Лимит заданий",
                f"К одному уроку можно добавить не более {MAX_LESSON_SUBTASKS} заданий.",
            )
            return
        txt = self.input_edit.text().strip()
        if not txt:
            return
        tb_id = self.textbook_combo.currentData()
        self.list_widget.addItem(self._make_list_item(txt, tb_id))
        self.input_edit.clear()
        self._update_counter()

    def _edit_selected(self, *_args) -> None:
        row = self.list_widget.currentRow()
        if row < 0:
            return
        item = self.list_widget.item(row)
        data = item.data(Qt.ItemDataRole.UserRole) or {"title": item.text(), "textbook_id": None}
        dlg = _SubtaskItemEditDialog(
            textbooks=self._textbooks,
            current_title=str(data.get("title") or ""),
            current_textbook_id=data.get("textbook_id"),
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_title, new_tb = dlg.get_result()
            item.setText(self._format_display_text(new_title, new_tb))
            item.setData(Qt.ItemDataRole.UserRole, {"title": new_title, "textbook_id": new_tb})

    def _move(self, delta: int) -> None:
        row = self.list_widget.currentRow()
        if row < 0:
            return
        new_row = row + delta
        if 0 <= new_row < self.list_widget.count():
            item = self.list_widget.takeItem(row)
            self.list_widget.insertItem(new_row, item)
            self.list_widget.setCurrentRow(new_row)

    def _delete_selected(self) -> None:
        row = self.list_widget.currentRow()
        if row >= 0:
            self.list_widget.takeItem(row)
            self._update_counter()


class AdminReviewDialog(QDialog):
    """Быстрый диалог выставления оценки администратора (1–5 или не выставлена) и приватного комментария администратора (до 300 символов, скрытого от ученика)."""

    def __init__(
        self,
        db: StudyDatabase,
        topic_id: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.topic_id = topic_id
        self.topic = self.db.get_topic_by_id(topic_id, include_admin_comment=True) or {}

        self.setWindowTitle("Оценка и комментарий администратора")
        self.setMinimumWidth(520)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(12)

        subj_name = self.topic.get("subject_name") or ""
        title_txt = self.topic.get("title") or self.topic_id
        header = QLabel(f"{subj_name}  •  {title_txt}")
        header.setWordWrap(True)
        header.setStyleSheet("font-weight: 800; font-size: 14.5px; color: #161926;")
        root.addWidget(header)

        st_score = self.topic.get("last_score")
        st_lbl = QLabel(f"Оценка ученика: {st_score if st_score is not None else 'не выставлена'}")
        st_lbl.setProperty("role", "muted")
        root.addWidget(st_lbl)

        form = QFormLayout()
        form.setSpacing(10)
        self.admin_grade_combo = QComboBox()
        self.admin_grade_combo.addItem("— Не выставлена —", None)
        for g in range(1, 6):
            self.admin_grade_combo.addItem(str(g), g)
        if self.topic.get("admin_grade") is not None:
            idx = self.admin_grade_combo.findData(int(self.topic["admin_grade"]))
            if idx >= 0:
                self.admin_grade_combo.setCurrentIndex(idx)
        form.addRow("Оценка администратора (1–5):", self.admin_grade_combo)
        root.addLayout(form)

        rule_hint = QLabel(
            "Если выставить оценку 1 или 2, тема автоматически попадёт в список «Темы для повторения» "
            "— независимо от оценки, которую поставил сам ученик."
        )
        rule_hint.setWordWrap(True)
        rule_hint.setStyleSheet(
            "background: #FEF3C7; color: #92400E; border: 1px solid #FDE68A; "
            "border-radius: 10px; padding: 8px 10px; font-size: 12px; font-weight: 600;"
        )
        root.addWidget(rule_hint)

        c_hdr = QHBoxLayout()
        c_lbl = QLabel(f"Комментарий администратора (скрыт от ученика, до {MAX_ADMIN_COMMENT_LEN} симв.):")
        c_lbl.setStyleSheet("font-weight: 700;")
        self.comment_counter = QLabel(f"0 / {MAX_ADMIN_COMMENT_LEN}")
        self.comment_counter.setProperty("role", "muted")
        c_hdr.addWidget(c_lbl)
        c_hdr.addStretch()
        c_hdr.addWidget(self.comment_counter)
        root.addLayout(c_hdr)

        self.comment_edit = QTextEdit()
        self.comment_edit.setMaximumHeight(110)
        self.comment_edit.setPlaceholderText("Служебный комментарий (ученику не показывается)...")
        self.comment_edit.setPlainText(self.topic.get("admin_comment") or "")
        self.comment_edit.textChanged.connect(self._enforce_comment_limit)
        root.addWidget(self.comment_edit)
        self._enforce_comment_limit()

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("btn", "secondary")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Сохранить проверку")
        save_btn.setProperty("btn", "primary")
        save_btn.clicked.connect(self._save)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        root.addLayout(btns)

    def _enforce_comment_limit(self) -> None:
        txt = self.comment_edit.toPlainText()
        if len(txt) > MAX_ADMIN_COMMENT_LEN:
            cursor = self.comment_edit.textCursor()
            pos = min(cursor.position(), MAX_ADMIN_COMMENT_LEN)
            self.comment_edit.blockSignals(True)
            self.comment_edit.setPlainText(txt[:MAX_ADMIN_COMMENT_LEN])
            cursor = self.comment_edit.textCursor()
            cursor.setPosition(pos)
            self.comment_edit.setTextCursor(cursor)
            self.comment_edit.blockSignals(False)
            txt = txt[:MAX_ADMIN_COMMENT_LEN]
        self.comment_counter.setText(f"{len(txt)} / {MAX_ADMIN_COMMENT_LEN}")

    def _save(self) -> None:
        self.db.set_topic_admin_review(
            topic_id=self.topic_id,
            admin_grade=self.admin_grade_combo.currentData(),
            admin_comment=self.comment_edit.toPlainText().strip(),
        )
        self.accept()


class SubjectEditDialog(QDialog):
    """Диалог добавления/редактирования предмета."""

    def __init__(
        self,
        db: StudyDatabase,
        subject: Optional[dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.subject = subject
        self.setWindowTitle("Редактировать предмет" if subject else "Добавить предмет")
        self.setMinimumWidth(460)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self.id_edit = QLineEdit(self.subject["id"] if self.subject else "")
        self.id_edit.setPlaceholderText("Например: SUB-12")
        if self.subject:
            self.id_edit.setReadOnly(True)

        self.name_edit = QLineEdit(self.subject["name"] if self.subject else "")
        self.short_edit = QLineEdit(self.subject["short_name"] if self.subject else "")

        self.priority_combo = QComboBox()
        self.priority_combo.addItems(["Высокий", "Средний", "Базовый"])
        if self.subject and self.subject.get("priority") in ("Высокий", "Средний", "Базовый"):
            self.priority_combo.setCurrentText(self.subject["priority"])

        self.lessons_spin = QSpinBox()
        self.lessons_spin.setRange(0, 15)
        self.lessons_spin.setValue(int(self.subject["lessons_per_week"]) if self.subject else 2)

        self.color_edit = QLineEdit(self.subject["color"] if self.subject else "#6229EE")
        self.icon_edit = QLineEdit(self.subject["icon"] if self.subject else "📘")

        self.sort_spin = QSpinBox()
        self.sort_spin.setRange(1, 200)
        self.sort_spin.setValue(int(self.subject["sort_order"]) if self.subject else 20)

        form.addRow("Код (ID):", self.id_edit)
        form.addRow("Название:", self.name_edit)
        form.addRow("Краткое имя:", self.short_edit)
        form.addRow("Приоритет:", self.priority_combo)
        form.addRow("Уроков в неделю:", self.lessons_spin)
        form.addRow("Цвет (#HEX):", self.color_edit)
        form.addRow("Иконка:", self.icon_edit)
        form.addRow("Порядок:", self.sort_spin)
        root.addLayout(form)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("btn", "secondary")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Сохранить")
        save_btn.setProperty("btn", "primary")
        save_btn.clicked.connect(self._save)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        root.addLayout(btns)

    def _save(self) -> None:
        sid = self.id_edit.text().strip()
        name = self.name_edit.text().strip()
        if not sid or not name:
            QMessageBox.warning(self, "Проверка", "Укажите код (ID) и название предмета.")
            return
        self.db.upsert_subject(
            subject_id=sid,
            name=name,
            short_name=self.short_edit.text().strip() or name,
            priority=self.priority_combo.currentText(),
            lessons_per_week=self.lessons_spin.value(),
            color=self.color_edit.text().strip() or "#6229EE",
            icon=self.icon_edit.text().strip() or "📘",
            sort_order=self.sort_spin.value(),
        )
        self.accept()


class TextbookEditDialog(QDialog):
    """Диалог добавления/редактирования учебника ФПУ."""

    def __init__(
        self,
        db: StudyDatabase,
        textbook: Optional[dict[str, Any]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.textbook = textbook
        self.setWindowTitle("Учебник" if textbook else "Добавить учебник")
        self.setMinimumWidth(520)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self.id_edit = QLineEdit(self.textbook["id"] if self.textbook else "")
        self.id_edit.setPlaceholderText("Например: BOOK-12")
        if self.textbook:
            self.id_edit.setReadOnly(True)

        self.subject_combo = QComboBox()
        for s in self.db.get_subjects():
            self.subject_combo.addItem(f"{s['name']} ({s['id']})", s["id"])
        if self.textbook:
            idx = self.subject_combo.findData(self.textbook.get("subject_id"))
            if idx >= 0:
                self.subject_combo.setCurrentIndex(idx)

        self.title_edit = QLineEdit(self.textbook["title"] if self.textbook else "")
        self.authors_edit = QLineEdit(self.textbook["authors"] if self.textbook else "")
        self.publisher_edit = QLineEdit(self.textbook["publisher"] if self.textbook else "М.: Просвещение")
        self.year_edit = QLineEdit(self.textbook["year_info"] if self.textbook else "2023–2025")
        self.fpu_edit = QLineEdit(self.textbook["fpu_status"] if self.textbook else "Действующий ФПУ")

        form.addRow("Код (ID):", self.id_edit)
        form.addRow("Предмет:", self.subject_combo)
        form.addRow("Название:", self.title_edit)
        form.addRow("Авторы:", self.authors_edit)
        form.addRow("Издательство:", self.publisher_edit)
        form.addRow("Годы:", self.year_edit)
        form.addRow("Статус ФПУ:", self.fpu_edit)
        root.addLayout(form)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("btn", "secondary")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Сохранить")
        save_btn.setProperty("btn", "primary")
        save_btn.clicked.connect(self._save)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        root.addLayout(btns)

    def _save(self) -> None:
        bid = self.id_edit.text().strip()
        title = self.title_edit.text().strip()
        sid = self.subject_combo.currentData()
        if not bid or not title or not sid:
            QMessageBox.warning(self, "Проверка", "Укажите код, предмет и название учебника.")
            return
        self.db.upsert_textbook(
            book_id=bid,
            subject_id=sid,
            title=title,
            authors=self.authors_edit.text().strip(),
            publisher=self.publisher_edit.text().strip(),
            year_info=self.year_edit.text().strip(),
            fpu_status=self.fpu_edit.text().strip(),
        )
        self.accept()


class TopicEditDialog(QDialog):
    """Диалог добавления/редактирования темы, оценки/комментария администратора и подзадач по умолчанию."""

    def __init__(
        self,
        db: StudyDatabase,
        topic: Optional[dict[str, Any]] = None,
        default_subject_id: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.topic = topic
        self.default_subject_id = default_subject_id
        self.setWindowTitle("Редактировать тему" if topic else "Добавить тему")
        self.setMinimumWidth(620)
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        root = QVBoxLayout(body)
        root.setContentsMargins(6, 6, 10, 6)
        root.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)

        self.id_edit = QLineEdit(self.topic["id"] if self.topic else "")
        self.id_edit.setPlaceholderText("Например: ALG-18")
        if self.topic:
            self.id_edit.setReadOnly(True)

        self.subject_combo = QComboBox()
        for s in self.db.get_subjects():
            self.subject_combo.addItem(f"{s['name']} ({s['id']})", s["id"])
        target_sid = self.topic["subject_id"] if self.topic else self.default_subject_id
        if target_sid:
            idx = self.subject_combo.findData(target_sid)
            if idx >= 0:
                self.subject_combo.setCurrentIndex(idx)

        self.textbook_combo = QComboBox()
        self.textbook_combo.addItem("— Не указан —", None)
        for b in self.db.get_textbooks():
            self.textbook_combo.addItem(f"[{b['id']}] {b['title']}", b["id"])
        if self.topic and self.topic.get("textbook_id"):
            idx = self.textbook_combo.findData(self.topic["textbook_id"])
            if idx >= 0:
                self.textbook_combo.setCurrentIndex(idx)

        self.order_spin = QSpinBox()
        self.order_spin.setRange(1, 500)
        self.order_spin.setValue(int(self.topic["order_index"]) if self.topic else 1)

        self.title_edit = QLineEdit(self.topic["title"] if self.topic else "")
        self.paragraphs_edit = QLineEdit(self.topic.get("paragraphs", "") if self.topic else "")
        self.month_edit = QLineEdit(self.topic.get("month_plan", "Месяц 1") if self.topic else "Месяц 1")

        self.status_combo = QComboBox()
        self.status_combo.addItem("Не пройдена", "not_started")
        self.status_combo.addItem("На повторении", "review")
        self.status_combo.addItem("Пройдена", "completed")
        if self.topic:
            idx = self.status_combo.findData(self.topic.get("status", "not_started"))
            if idx >= 0:
                self.status_combo.setCurrentIndex(idx)

        self.score_combo = QComboBox()
        self.score_combo.addItem("Нет оценки", None)
        for sc in range(1, 6):
            self.score_combo.addItem(str(sc), sc)
        if self.topic and self.topic.get("last_score") is not None:
            idx = self.score_combo.findData(int(self.topic["last_score"]))
            if idx >= 0:
                self.score_combo.setCurrentIndex(idx)

        self.admin_grade_combo = QComboBox()
        self.admin_grade_combo.addItem("— Не выставлена —", None)
        for g in range(1, 6):
            self.admin_grade_combo.addItem(str(g), g)
        if self.topic and self.topic.get("admin_grade") is not None:
            idx = self.admin_grade_combo.findData(int(self.topic["admin_grade"]))
            if idx >= 0:
                self.admin_grade_combo.setCurrentIndex(idx)

        form.addRow("Код темы (ID):", self.id_edit)
        form.addRow("Предмет:", self.subject_combo)
        form.addRow("Учебник:", self.textbook_combo)
        form.addRow("Порядковый №:", self.order_spin)
        form.addRow("Название темы:", self.title_edit)
        form.addRow("Параграфы / стр.:", self.paragraphs_edit)
        form.addRow("План (месяц):", self.month_edit)
        form.addRow("Статус:", self.status_combo)
        form.addRow("Оценка ученика:", self.score_combo)
        form.addRow("Оценка администратора:", self.admin_grade_combo)
        root.addLayout(form)

        # Комментарий администратора (скрыт от ученика, лимит 300 символов)
        ac_hdr = QHBoxLayout()
        ac_lbl = QLabel(
            f"Комментарий администратора (скрыт от ученика, до {MAX_ADMIN_COMMENT_LEN} симв.):"
        )
        ac_lbl.setStyleSheet("font-weight: 700; color: #161926;")
        self.admin_comment_counter = QLabel(f"0 / {MAX_ADMIN_COMMENT_LEN}")
        self.admin_comment_counter.setProperty("role", "muted")
        ac_hdr.addWidget(ac_lbl)
        ac_hdr.addStretch()
        ac_hdr.addWidget(self.admin_comment_counter)
        root.addLayout(ac_hdr)

        self.admin_comment_edit = QTextEdit()
        self.admin_comment_edit.setMaximumHeight(82)
        self.admin_comment_edit.setPlaceholderText(
            "Служебный комментарий администратора (ученик его не видит)..."
        )
        if self.topic:
            self.admin_comment_edit.setPlainText(self.topic.get("admin_comment") or "")
        self.admin_comment_edit.textChanged.connect(self._enforce_admin_comment_limit)
        root.addWidget(self.admin_comment_edit)
        self._enforce_admin_comment_limit()

        ac_note = QLabel(
            "Подсказка: при оценке администратора 1 или 2 статус темы автоматически станет «На повторении» "
            "независимо от оценки ученика."
        )
        ac_note.setWordWrap(True)
        ac_note.setProperty("role", "muted")
        root.addWidget(ac_note)

        sub_lbl = QLabel(
            f"Шаблон заданий темы по умолчанию (до {MAX_LESSON_SUBTASKS} заданий, копируется только в новые уроки):"
        )
        sub_lbl.setStyleSheet("font-weight: 700; color: #161926; margin-top: 4px;")
        root.addWidget(sub_lbl)

        init_subs: list[dict[str, Any]] = []
        if self.topic:
            init_subs = self.db.get_topic_subtasks(self.topic["id"])
        self.subtasks_editor = SubtasksEditorWidget(
            db=self.db,
            initial_items=init_subs,
            default_subject_id=self.subject_combo.currentData(),
            parent=self,
        )
        self.subject_combo.currentIndexChanged.connect(
            lambda: self.subtasks_editor.set_preferred_subject(self.subject_combo.currentData())
        )
        root.addWidget(self.subtasks_editor)

        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("btn", "secondary")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Сохранить")
        save_btn.setProperty("btn", "primary")
        save_btn.clicked.connect(self._save)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        outer.addLayout(btns)
        self.resize(650, 720)

    def _enforce_admin_comment_limit(self) -> None:
        txt = self.admin_comment_edit.toPlainText()
        if len(txt) > MAX_ADMIN_COMMENT_LEN:
            cursor = self.admin_comment_edit.textCursor()
            pos = min(cursor.position(), MAX_ADMIN_COMMENT_LEN)
            self.admin_comment_edit.blockSignals(True)
            self.admin_comment_edit.setPlainText(txt[:MAX_ADMIN_COMMENT_LEN])
            cursor = self.admin_comment_edit.textCursor()
            cursor.setPosition(pos)
            self.admin_comment_edit.setTextCursor(cursor)
            self.admin_comment_edit.blockSignals(False)
            txt = txt[:MAX_ADMIN_COMMENT_LEN]
        self.admin_comment_counter.setText(f"{len(txt)} / {MAX_ADMIN_COMMENT_LEN}")

    def _save(self) -> None:
        tid = self.id_edit.text().strip()
        title = self.title_edit.text().strip()
        sid = self.subject_combo.currentData()
        if not tid or not title or not sid:
            QMessageBox.warning(self, "Проверка", "Укажите код темы, предмет и название.")
            return
        self.db.upsert_topic(
            topic_id=tid,
            subject_id=sid,
            textbook_id=self.textbook_combo.currentData(),
            order_index=self.order_spin.value(),
            title=title,
            paragraphs=self.paragraphs_edit.text().strip(),
            month_plan=self.month_edit.text().strip(),
            status=self.status_combo.currentData(),
            last_score=self.score_combo.currentData(),
            admin_grade=self.admin_grade_combo.currentData(),
            admin_comment=self.admin_comment_edit.toPlainText().strip(),
            update_admin_fields=True,
        )
        self.db.set_topic_subtasks(tid, self.subtasks_editor.get_items())
        self.accept()


class HistoryScoreEditDialog(QDialog):
    """Редактирование оценки ученика, оценки администратора и служебного комментария в истории прохождения."""

    def __init__(
        self,
        db: StudyDatabase,
        entry: dict[str, Any],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.entry = entry
        self.setWindowTitle("Редактировать запись истории и оценку администратора")
        self.setMinimumWidth(520)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(12)

        info = QLabel(f"{entry.get('subject_name', '')} — {entry.get('topic_title', '')}")
        info.setWordWrap(True)
        info.setStyleSheet("font-weight: 700; font-size: 14px;")
        root.addWidget(info)

        form = QFormLayout()
        form.setSpacing(8)
        self.score_spin = QSpinBox()
        self.score_spin.setRange(1, 5)
        self.score_spin.setValue(int(entry.get("score") or 3))

        self.admin_grade_combo = QComboBox()
        self.admin_grade_combo.addItem("— Не выставлена —", None)
        for g in range(1, 6):
            self.admin_grade_combo.addItem(str(g), g)
        if entry.get("admin_grade") is not None:
            idx = self.admin_grade_combo.findData(int(entry["admin_grade"]))
            if idx >= 0:
                self.admin_grade_combo.setCurrentIndex(idx)

        form.addRow("Оценка ученика (1–5):", self.score_spin)
        form.addRow("Оценка администратора (1–5):", self.admin_grade_combo)
        root.addLayout(form)

        ac_hdr = QHBoxLayout()
        ac_lbl = QLabel(f"Комментарий администратора (скрыт от ученика, до {MAX_ADMIN_COMMENT_LEN} симв.):")
        ac_lbl.setStyleSheet("font-weight: 700;")
        self.admin_comment_counter = QLabel(f"0 / {MAX_ADMIN_COMMENT_LEN}")
        self.admin_comment_counter.setProperty("role", "muted")
        ac_hdr.addWidget(ac_lbl)
        ac_hdr.addStretch()
        ac_hdr.addWidget(self.admin_comment_counter)
        root.addLayout(ac_hdr)

        self.admin_comment_edit = QTextEdit()
        self.admin_comment_edit.setMaximumHeight(92)
        self.admin_comment_edit.setPlaceholderText("Комментарий виден только администратору...")
        self.admin_comment_edit.setPlainText(entry.get("admin_comment") or "")
        self.admin_comment_edit.textChanged.connect(self._enforce_admin_comment_limit)
        root.addWidget(self.admin_comment_edit)
        self._enforce_admin_comment_limit()

        hint = QLabel(
            "При оценке администратора 1 или 2 тема автоматически отправляется в «Темы для повторения» "
            "независимо от оценки ученика."
        )
        hint.setWordWrap(True)
        hint.setProperty("role", "muted")
        root.addWidget(hint)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("btn", "secondary")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Сохранить")
        save_btn.setProperty("btn", "primary")
        save_btn.clicked.connect(self._save)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        root.addLayout(btns)

    def _enforce_admin_comment_limit(self) -> None:
        txt = self.admin_comment_edit.toPlainText()
        if len(txt) > MAX_ADMIN_COMMENT_LEN:
            cursor = self.admin_comment_edit.textCursor()
            pos = min(cursor.position(), MAX_ADMIN_COMMENT_LEN)
            self.admin_comment_edit.blockSignals(True)
            self.admin_comment_edit.setPlainText(txt[:MAX_ADMIN_COMMENT_LEN])
            cursor = self.admin_comment_edit.textCursor()
            cursor.setPosition(pos)
            self.admin_comment_edit.setTextCursor(cursor)
            self.admin_comment_edit.blockSignals(False)
            txt = txt[:MAX_ADMIN_COMMENT_LEN]
        self.admin_comment_counter.setText(f"{len(txt)} / {MAX_ADMIN_COMMENT_LEN}")

    def _save(self) -> None:
        self.db.update_history_entry(
            history_id=int(self.entry["id"]),
            score=self.score_spin.value(),
            notes=str(self.entry.get("notes") or ""),
        )
        topic_id = self.entry.get("topic_id")
        if topic_id:
            self.db.set_topic_admin_review(
                topic_id=str(topic_id),
                admin_grade=self.admin_grade_combo.currentData(),
                admin_comment=self.admin_comment_edit.toPlainText().strip(),
            )
        self.accept()


class WeeklySlotEditDialog(QDialog):
    """Редактирование ячейки недельного шаблона (предмет, текст задания до 400 символов, подзадачи)."""

    def __init__(
        self,
        db: StudyDatabase,
        weekday: int,
        slot_number: int,
        current_subject_id: str,
        current_task_text: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.weekday = weekday
        self.slot_number = slot_number
        slot_meta = next((s for s in DAILY_SLOTS if s["slot"] == slot_number), None)
        time_str = f"{slot_meta['start']}–{slot_meta['end']}" if slot_meta else f"Урок {slot_number}"
        self.setWindowTitle(f"Шаблон: {WEEKDAYS_RU[weekday]}, {time_str}")
        self.setMinimumWidth(560)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(10)

        form = QFormLayout()
        self.subject_combo = QComboBox()
        for s in self.db.get_subjects():
            self.subject_combo.addItem(f"{s['icon']} {s['name']}", s["id"])
        idx = self.subject_combo.findData(current_subject_id)
        if idx >= 0:
            self.subject_combo.setCurrentIndex(idx)
        form.addRow("Предмет:", self.subject_combo)
        root.addLayout(form)

        hdr = QHBoxLayout()
        lbl = QLabel(f"Текст задания по умолчанию (до {MAX_TASK_TEXT_LEN} символов):")
        lbl.setStyleSheet("font-weight: 700;")
        self.counter_lbl = QLabel(f"0 / {MAX_TASK_TEXT_LEN}")
        self.counter_lbl.setProperty("role", "muted")
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(self.counter_lbl)
        root.addLayout(hdr)

        self.task_edit = QTextEdit()
        self.task_edit.setMaximumHeight(95)
        self.task_edit.setPlainText(current_task_text or "")
        self.task_edit.textChanged.connect(self._enforce_limit)
        root.addWidget(self.task_edit)
        self._enforce_limit()

        sub_lbl = QLabel(
            f"Задания шаблона (до {MAX_LESSON_SUBTASKS} заданий — учебник + текст, подставляются в новые дни):"
        )
        sub_lbl.setStyleSheet("font-weight: 700; margin-top: 4px;")
        root.addWidget(sub_lbl)

        init_subs = self.db.get_weekly_template_subtasks(weekday, slot_number)
        self.subtasks_editor = SubtasksEditorWidget(
            db=self.db,
            initial_items=init_subs,
            default_subject_id=self.subject_combo.currentData(),
            allow_add=False,
            parent=self,
        )
        self.subject_combo.currentIndexChanged.connect(
            lambda: self.subtasks_editor.set_preferred_subject(self.subject_combo.currentData())
        )
        root.addWidget(self.subtasks_editor)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("btn", "secondary")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Сохранить ячейку")
        save_btn.setProperty("btn", "primary")
        save_btn.clicked.connect(self._save)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        root.addLayout(btns)

    def _enforce_limit(self) -> None:
        txt = self.task_edit.toPlainText()
        if len(txt) > MAX_TASK_TEXT_LEN:
            cursor = self.task_edit.textCursor()
            pos = min(cursor.position(), MAX_TASK_TEXT_LEN)
            self.task_edit.blockSignals(True)
            self.task_edit.setPlainText(txt[:MAX_TASK_TEXT_LEN])
            cursor = self.task_edit.textCursor()
            cursor.setPosition(pos)
            self.task_edit.setTextCursor(cursor)
            self.task_edit.blockSignals(False)
            txt = txt[:MAX_TASK_TEXT_LEN]
        self.counter_lbl.setText(f"{len(txt)} / {MAX_TASK_TEXT_LEN}")

    def _save(self) -> None:
        sid = self.subject_combo.currentData()
        if not sid:
            return
        self.db.set_weekly_slot(
            weekday=self.weekday,
            slot_number=self.slot_number,
            subject_id=sid,
            task_text=self.task_edit.toPlainText().strip(),
        )
        self.db.set_weekly_template_subtasks(
            weekday=self.weekday,
            slot_number=self.slot_number,
            items=self.subtasks_editor.get_items(),
        )
        self.accept()


class DailySlotEditDialog(QDialog):
    """Редактирование конкретного урока в расписании на выбранную дату."""

    def __init__(
        self,
        db: StudyDatabase,
        plan_date: date,
        slot_number: int,
        existing_row: Optional[dict[str, Any]],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.plan_date = plan_date
        self.slot_number = slot_number
        self.existing_row = existing_row

        slot_meta = next((s for s in DAILY_SLOTS if s["slot"] == slot_number), None)
        time_str = f"{slot_meta['start']}–{slot_meta['end']}" if slot_meta else f"Урок {slot_number}"
        self.setWindowTitle(f"Урок на {plan_date.strftime('%d.%m.%Y')} • {time_str}")
        self.setMinimumWidth(580)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(10)

        form = QFormLayout()
        self.subject_combo = QComboBox()
        for s in self.db.get_subjects():
            self.subject_combo.addItem(f"{s['icon']} {s['name']}", s["id"])
        if existing_row:
            idx = self.subject_combo.findData(existing_row.get("subject_id"))
            if idx >= 0:
                self.subject_combo.setCurrentIndex(idx)
        self.subject_combo.currentIndexChanged.connect(self._reload_topics)

        self.topic_combo = QComboBox()
        self._reload_topics()
        if existing_row and existing_row.get("topic_id"):
            t_idx = self.topic_combo.findData(existing_row["topic_id"])
            if t_idx >= 0:
                self.topic_combo.setCurrentIndex(t_idx)

        self.review_chk = QCheckBox("Пометить урок как «Повтор»")
        self.review_chk.setChecked(bool(existing_row.get("is_review")) if existing_row else False)

        form.addRow("Предмет:", self.subject_combo)
        form.addRow("Тема:", self.topic_combo)
        form.addRow("", self.review_chk)
        root.addLayout(form)

        hdr = QHBoxLayout()
        lbl = QLabel(f"Текст задания для ученика (до {MAX_TASK_TEXT_LEN} символов):")
        lbl.setStyleSheet("font-weight: 700;")
        self.counter_lbl = QLabel(f"0 / {MAX_TASK_TEXT_LEN}")
        self.counter_lbl.setProperty("role", "muted")
        hdr.addWidget(lbl)
        hdr.addStretch()
        hdr.addWidget(self.counter_lbl)
        root.addLayout(hdr)

        self.task_edit = QTextEdit()
        self.task_edit.setMaximumHeight(95)
        self.task_edit.setPlainText((existing_row.get("task_text") or "") if existing_row else "")
        self.task_edit.textChanged.connect(self._enforce_limit)
        root.addWidget(self.task_edit)
        self._enforce_limit()

        sub_lbl = QLabel(
            f"Чек-лист заданий только для этого урока (до {MAX_LESSON_SUBTASKS} шт., учебник + текст):"
        )
        sub_lbl.setStyleSheet("font-weight: 700; margin-top: 4px;")
        root.addWidget(sub_lbl)

        init_subs: list[dict[str, Any]] = []
        if existing_row and existing_row.get("id"):
            init_subs = self.db.get_daily_plan_subtasks(int(existing_row["id"]))
        self.subtasks_editor = SubtasksEditorWidget(
            db=self.db,
            initial_items=init_subs,
            default_subject_id=self.subject_combo.currentData(),
            parent=self,
        )
        self.subject_combo.currentIndexChanged.connect(
            lambda: self.subtasks_editor.set_preferred_subject(self.subject_combo.currentData())
        )
        root.addWidget(self.subtasks_editor)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("btn", "secondary")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Сохранить урок")
        save_btn.setProperty("btn", "primary")
        save_btn.clicked.connect(self._save)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        root.addLayout(btns)

    def _reload_topics(self) -> None:
        sid = self.subject_combo.currentData()
        self.topic_combo.clear()
        self.topic_combo.addItem("— Без привязки к теме —", None)
        if not sid:
            return
        for t in self.db.get_topics(subject_id=sid, include_admin_comment=False):
            self.topic_combo.addItem(f"№{t['order_index']}. {t['title']}", t["id"])

    def _enforce_limit(self) -> None:
        txt = self.task_edit.toPlainText()
        if len(txt) > MAX_TASK_TEXT_LEN:
            cursor = self.task_edit.textCursor()
            pos = min(cursor.position(), MAX_TASK_TEXT_LEN)
            self.task_edit.blockSignals(True)
            self.task_edit.setPlainText(txt[:MAX_TASK_TEXT_LEN])
            cursor = self.task_edit.textCursor()
            cursor.setPosition(pos)
            self.task_edit.setTextCursor(cursor)
            self.task_edit.blockSignals(False)
            txt = txt[:MAX_TASK_TEXT_LEN]
        self.counter_lbl.setText(f"{len(txt)} / {MAX_TASK_TEXT_LEN}")

    def _save(self) -> None:
        sid = self.subject_combo.currentData()
        if not sid:
            return
        plan_id = self.db.update_daily_plan_slot(
            plan_date=self.plan_date,
            slot_number=self.slot_number,
            subject_id=sid,
            topic_id=self.topic_combo.currentData(),
            is_review=1 if self.review_chk.isChecked() else 0,
            task_text=self.task_edit.toPlainText().strip(),
        )
        self.db.set_daily_plan_subtasks(plan_id, self.subtasks_editor.get_items())
        self.accept()


class SettingsAdminScreen(QWidget):
    """Защищённый паролем экран «Настройки и Администрирование»."""

    def __init__(
        self,
        db: StudyDatabase,
        on_data_changed: Callable[[], None],
        on_force_sync: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.on_data_changed = on_data_changed
        self.on_force_sync = on_force_sync
        self.is_dev = False
        self._avatar_selected_path = ""
        self._build_ui()

    def set_dev_mode(self, is_dev: bool) -> None:
        self.is_dev = bool(is_dev)
        if hasattr(self, "dev_tools_card") and self.dev_tools_card is not None:
            self.dev_tools_card.setVisible(self.is_dev)
        if hasattr(self, "tabs") and hasattr(self, "_dev_tab_index"):
            self.tabs.setTabVisible(self._dev_tab_index, self.is_dev)
            if not self.is_dev and self.tabs.currentIndex() == self._dev_tab_index:
                self.tabs.setCurrentIndex(0)
        if self.is_dev:
            self._load_dev_tools_status()

    def _notify_changed(self) -> None:
        if self.on_data_changed:
            self.on_data_changed()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)

        head = QHBoxLayout()
        title = QLabel("Настройки и Администрирование")
        title.setStyleSheet("font-size: 22px; font-weight: 800; color: #161926;")
        period_pill = QLabel(
            f"Учебный период: {STUDY_START_DATE.strftime('%d.%m.%Y')} — {STUDY_END_DATE.strftime('%d.%m.%Y')} (календарь РФ)"
        )
        period_pill.setStyleSheet(
            "background: #E0F2FE; color: #0369A1; font-weight: 700; "
            "font-size: 12px; padding: 5px 12px; border-radius: 10px;"
        )
        head.addWidget(title)
        head.addStretch()
        head.addWidget(period_pill)
        root.addLayout(head)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_general_tab(), "Общие настройки")
        self.tabs.addTab(self._build_schedule_tab(), "Редактор расписания")
        self.tabs.addTab(self._build_subjects_tab(), "Админ: Предметы")
        self.tabs.addTab(self._build_topics_tab(), "Админ: Темы")
        self.tabs.addTab(self._build_textbooks_tab(), "Админ: Учебники")
        self.tabs.addTab(self._build_history_tab(), "Админ: Пройденные темы")
        self._dev_tab_index = self.tabs.addTab(self._build_dev_tools_tab(), "🛠 Инструменты разработчика")
        self.tabs.setTabVisible(self._dev_tab_index, self.is_dev)
        root.addWidget(self.tabs, 1)

    def refresh(self) -> None:
        self._load_general_settings()
        self._load_weekly_matrix()
        self._load_date_schedule()
        self._load_subjects_table()
        self._refresh_topic_subject_filter()
        self._load_topics_table()
        self._load_textbooks_table()
        self._load_history_table()

    # ------------------------------------------------------------------
    # Вкладка 1: Общие настройки
    # ------------------------------------------------------------------
    def _build_general_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(14)

        # Карточка 1: Профиль ученика
        prof_card = QFrame()
        prof_card.setProperty("card", "true")
        pf = QVBoxLayout(prof_card)
        pf.setContentsMargins(18, 16, 18, 16)
        pf.setSpacing(10)
        p_hdr = QLabel("Профиль ученика")
        p_hdr.setStyleSheet("font-size: 16px; font-weight: 800;")
        pf.addWidget(p_hdr)

        p_form = QFormLayout()
        p_form.setSpacing(8)
        self.nick_edit = QLineEdit()
        av_row = QHBoxLayout()
        self.av_path_lbl = QLabel("Не выбран")
        self.av_path_lbl.setProperty("role", "muted")
        av_btn = QPushButton("Выбрать аватар...")
        av_btn.setProperty("btn", "secondary")
        av_btn.clicked.connect(self._pick_avatar)
        av_row.addWidget(self.av_path_lbl, 1)
        av_row.addWidget(av_btn)
        p_form.addRow("Никнейм:", self.nick_edit)
        p_form.addRow("Аватар:", av_row)
        pf.addLayout(p_form)

        save_prof_btn = QPushButton("Сохранить профиль")
        save_prof_btn.setProperty("btn", "primary")
        save_prof_btn.clicked.connect(self._save_profile)
        pf.addWidget(save_prof_btn, alignment=Qt.AlignmentFlag.AlignRight)
        lay.addWidget(prof_card)

        # Карточка 2: Дата/время, напоминания и порог повторения
        time_card = QFrame()
        time_card.setProperty("card", "true")
        tf = QVBoxLayout(time_card)
        tf.setContentsMargins(18, 16, 18, 16)
        tf.setSpacing(10)
        t_hdr = QLabel("Дата и время, напоминания и алгоритм повторения")
        t_hdr.setStyleSheet("font-size: 16px; font-weight: 800;")
        tf.addWidget(t_hdr)

        self.manual_dt_chk = QCheckBox("Использовать вручную заданные дату и время (для тестирования расписания)")
        self.manual_dt_edit = QDateTimeEdit()
        self.manual_dt_edit.setCalendarPopup(True)
        self.manual_dt_edit.setDisplayFormat("dd.MM.yyyy HH:mm")
        self.manual_dt_chk.toggled.connect(self.manual_dt_edit.setEnabled)

        self.notif_chk = QCheckBox("Включить всплывающие напоминания о завтраке, уроках и обеде")
        self.sound_chk = QCheckBox("Звуковой сигнал напоминания")
        self.ask_role_chk = QCheckBox(
            "Запрашивать выбор роли (Ученик / Администратор) при каждом запуске приложения"
        )
        self.ask_role_chk.setToolTip(
            "Если снять галочку, приложение сразу откроется в безопасном режиме Ученика. "
            "Войти как Администратор всегда можно кнопкой смены роли в верхней панели."
        )

        thr_row = QHBoxLayout()
        thr_lbl = QLabel("Порог отправки темы на повторение (оценка ниже указанной):")
        self.threshold_spin = QSpinBox()
        self.threshold_spin.setRange(2, 5)
        self.threshold_spin.setToolTip("При значении 3 темы с оценками 1 и 2 идут на обязательный повтор")
        thr_row.addWidget(thr_lbl)
        thr_row.addWidget(self.threshold_spin)
        thr_row.addStretch()

        cal_note = QLabel(
            f"Производственный календарь РФ: обучение с {STUDY_START_DATE.strftime('%d.%m.%Y')} "
            f"по {STUDY_END_DATE.strftime('%d.%m.%Y')}. Исключены праздники "
            "(31.12.2026–10.01.2027, 21–23.02.2027, 06–08.03.2027), "
            "суббота 20.02.2027 — учебный день по расписанию понедельника. "
            "Повторные уроки идут строго по очереди тем предмета."
        )
        cal_note.setWordWrap(True)
        cal_note.setStyleSheet(
            "background: #F8FAFE; border: 1px solid #E2E8F0; border-radius: 10px; "
            "padding: 10px 12px; color: #475569; font-size: 12.5px;"
        )

        tf.addWidget(self.manual_dt_chk)
        tf.addWidget(self.manual_dt_edit)
        tf.addWidget(self.notif_chk)
        tf.addWidget(self.sound_chk)
        tf.addWidget(self.ask_role_chk)
        tf.addLayout(thr_row)
        tf.addWidget(cal_note)

        save_sys_btn = QPushButton("Сохранить системные настройки")
        save_sys_btn.setProperty("btn", "primary")
        save_sys_btn.clicked.connect(self._save_system_settings)
        tf.addWidget(save_sys_btn, alignment=Qt.AlignmentFlag.AlignRight)
        lay.addWidget(time_card)

        # Карточка 3: Смена пароля администратора
        pwd_card = QFrame()
        pwd_card.setProperty("card", "true")
        pwf = QVBoxLayout(pwd_card)
        pwf.setContentsMargins(18, 16, 18, 16)
        pwf.setSpacing(10)
        pw_hdr = QLabel("Пароль администратора")
        pw_hdr.setStyleSheet("font-size: 16px; font-weight: 800;")
        pwf.addWidget(pw_hdr)

        pw_form = QFormLayout()
        self.old_pwd_edit = QLineEdit()
        self.old_pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.new_pwd_edit = QLineEdit()
        self.new_pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm_pwd_edit = QLineEdit()
        self.confirm_pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        pw_form.addRow("Текущий пароль:", self.old_pwd_edit)
        pw_form.addRow("Новый пароль:", self.new_pwd_edit)
        pw_form.addRow("Повтор нового пароля:", self.confirm_pwd_edit)
        pwf.addLayout(pw_form)

        change_pwd_btn = QPushButton("Сменить пароль")
        change_pwd_btn.setProperty("btn", "secondary")
        change_pwd_btn.clicked.connect(self._change_password)
        pwf.addWidget(change_pwd_btn, alignment=Qt.AlignmentFlag.AlignRight)
        lay.addWidget(pwd_card)

        lay.addStretch()
        scroll.setWidget(body)
        return scroll

    def _build_dev_tools_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(14)

        self.dev_tools_card = self._build_dev_tools_card()
        self.dev_tools_card.setVisible(self.is_dev)
        lay.addWidget(self.dev_tools_card)
        lay.addStretch()
        scroll.setWidget(body)
        return scroll

    def _build_dev_tools_card(self) -> QFrame:
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background: #ECFDF5; border: 1.5px solid #6EE7B7; border-radius: 16px; }"
        )
        dl = QVBoxLayout(card)
        dl.setContentsMargins(18, 16, 18, 16)
        dl.setSpacing(10)

        hdr = QLabel("🛠  Инструменты разработчика")
        hdr.setStyleSheet("font-size: 16px; font-weight: 800; color: #065F46; border: none;")
        dl.addWidget(hdr)

        status_row = QHBoxLayout()
        self.dev_status_lbl = QLabel(f"Версия клиента: v{APP_VERSION} • Сервер: ...")
        self.dev_status_lbl.setWordWrap(True)
        self.dev_status_lbl.setStyleSheet("font-size: 12.5px; font-weight: 600; color: #064E3B; border: none;")
        sync_btn = QPushButton("🔄 Полная синхронизация")
        sync_btn.setProperty("btn", "primary")
        sync_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        sync_btn.clicked.connect(self._dev_force_sync)
        status_row.addWidget(self.dev_status_lbl, 1)
        status_row.addWidget(sync_btn)
        dl.addLayout(status_row)

        coin_row = QHBoxLayout()
        coin_row.setSpacing(8)
        self.dev_coin_bal_lbl = QLabel("Баланс: 🪙 0")
        self.dev_coin_bal_lbl.setStyleSheet("font-size: 13px; font-weight: 800; color: #92400E; border: none;")
        self.dev_coin_spin = QSpinBox()
        self.dev_coin_spin.setRange(1, 100000)
        self.dev_coin_spin.setValue(100)
        self.dev_coin_reason = QLineEdit()
        self.dev_coin_reason.setPlaceholderText("Причина (необязательно)")
        add_coin_btn = QPushButton("+ Добавить")
        add_coin_btn.setProperty("btn", "primary")
        add_coin_btn.clicked.connect(lambda: self._dev_adjust_coins(+self.dev_coin_spin.value()))
        sub_coin_btn = QPushButton("− Списать")
        sub_coin_btn.setProperty("btn", "danger")
        sub_coin_btn.clicked.connect(lambda: self._dev_adjust_coins(-self.dev_coin_spin.value()))
        coin_row.addWidget(self.dev_coin_bal_lbl)
        coin_row.addWidget(self.dev_coin_spin)
        coin_row.addWidget(self.dev_coin_reason, 1)
        coin_row.addWidget(add_coin_btn)
        coin_row.addWidget(sub_coin_btn)
        dl.addLayout(coin_row)

        pwd_grid = QFormLayout()
        pwd_grid.setSpacing(8)
        dev_pw_row = QHBoxLayout()
        self.dev_new_pwd_edit = QLineEdit()
        self.dev_new_pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.dev_new_pwd_edit.setPlaceholderText("Новый пароль разработчика (мин. 3 символа)")
        dev_pw_btn = QPushButton("Сменить пароль разработчика")
        dev_pw_btn.setProperty("btn", "secondary")
        dev_pw_btn.clicked.connect(self._dev_change_dev_password)
        dev_pw_row.addWidget(self.dev_new_pwd_edit, 1)
        dev_pw_row.addWidget(dev_pw_btn)
        pwd_grid.addRow("Пароль разработчика:", dev_pw_row)

        adm_pw_row = QHBoxLayout()
        self.dev_admin_pwd_edit = QLineEdit()
        self.dev_admin_pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.dev_admin_pwd_edit.setPlaceholderText("Новый пароль админа без ввода старого")
        adm_pw_btn = QPushButton("Сменить пароль админа")
        adm_pw_btn.setProperty("btn", "secondary")
        adm_pw_btn.clicked.connect(self._dev_change_admin_password)
        adm_pw_row.addWidget(self.dev_admin_pwd_edit, 1)
        adm_pw_row.addWidget(adm_pw_btn)
        pwd_grid.addRow("Пароль админа:", adm_pw_row)
        dl.addLayout(pwd_grid)

        return card

    def _load_dev_tools_status(self) -> None:
        if not self.is_dev or not hasattr(self, "dev_status_lbl"):
            return
        try:
            bal = self.db.get_coin_balance()
            self.dev_coin_bal_lbl.setText(f"Баланс: 🪙 {bal}")
        except Exception:
            self.dev_coin_bal_lbl.setText("Баланс: —")
        try:
            health = self.db.get_health()
            srv_time = str(health.get("server_time") or "")[:19].replace("T", " ")
            self.dev_status_lbl.setText(
                f"Версия: v{APP_VERSION} • 🟢 Подключено ({self.db.base_url}) • Сервер: {srv_time}"
            )
        except Exception as exc:
            self.dev_status_lbl.setText(
                f"Версия: v{APP_VERSION} • 🔴 Ошибка подключения ({self.db.base_url}): {exc}"
            )

    def _dev_adjust_coins(self, delta: int) -> None:
        if not self.is_dev:
            return
        reason = self.dev_coin_reason.text().strip()
        try:
            res = self.db.adjust_coin_balance(delta=delta, reason=reason)
            new_bal = int(res.get("balance") or 0)
            applied = int(res.get("delta") or 0)
            self.dev_coin_reason.clear()
            self._load_dev_tools_status()
            self._notify_changed()
            sign = "+" if applied >= 0 else ""
            QMessageBox.information(
                self,
                "Баланс обновлён",
                f"Изменение: {sign}{applied} 🪙\nНовый баланс ученика: {new_bal} 🪙",
            )
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка", f"Не удалось изменить баланс монет:\n{exc}")

    def _dev_change_dev_password(self) -> None:
        if not self.is_dev:
            return
        new_p = self.dev_new_pwd_edit.text().strip()
        if len(new_p) < 3:
            QMessageBox.warning(self, "Ошибка", "Пароль разработчика должен содержать минимум 3 символа.")
            return
        try:
            self.db.set_dev_password(new_p)
            self.dev_new_pwd_edit.clear()
            QMessageBox.information(self, "Готово", "Пароль разработчика успешно изменён.")
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка", f"Не удалось сменить пароль разработчика:\n{exc}")

    def _dev_change_admin_password(self) -> None:
        if not self.is_dev:
            return
        new_p = self.dev_admin_pwd_edit.text().strip()
        if len(new_p) < 3:
            QMessageBox.warning(self, "Ошибка", "Пароль администратора должен содержать минимум 3 символа.")
            return
        try:
            self.db.set_admin_password(new_p)
            self.dev_admin_pwd_edit.clear()
            QMessageBox.information(self, "Готово", "Пароль администратора успешно изменён.")
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка", f"Не удалось сменить пароль администратора:\n{exc}")

    def _dev_force_sync(self) -> None:
        if not self.is_dev:
            return
        self._load_dev_tools_status()
        if self.on_force_sync is not None:
            self.on_force_sync()
        else:
            self.refresh()
            self._notify_changed()

    def _load_general_settings(self) -> None:
        profile = self.db.get_profile()
        self.nick_edit.setText(profile.get("nickname") or "Ученик")
        self._avatar_selected_path = profile.get("avatar_path") or ""
        self.av_path_lbl.setText(Path(self._avatar_selected_path).name if self._avatar_selected_path else "Не выбран")

        manual_on = self.db.get_setting("manual_datetime_enabled", "0") == "1"
        self.manual_dt_chk.setChecked(manual_on)
        self.manual_dt_edit.setEnabled(manual_on)
        now_dt = self.db.get_now()
        self.manual_dt_edit.setDateTime(
            QDateTime(QDate(now_dt.year, now_dt.month, now_dt.day), QTime(now_dt.hour, now_dt.minute))
        )

        self.notif_chk.setChecked(self.db.get_setting("notifications_enabled", "1") == "1")
        self.sound_chk.setChecked(self.db.get_setting("sound_enabled", "1") == "1")
        self.ask_role_chk.setChecked(self.db.get_setting("ask_role_on_startup", "1") == "1")
        self.threshold_spin.setValue(self.db.get_review_threshold())
        if self.is_dev:
            self._load_dev_tools_status()

    def _pick_avatar(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите изображение аватара", "", "Изображения (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if not path:
            return
        import shutil

        src = Path(path)
        dst = get_avatars_dir() / f"avatar{src.suffix.lower() or '.png'}"
        try:
            shutil.copy2(src, dst)
            self._avatar_selected_path = str(dst)
            self.av_path_lbl.setText(dst.name)
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка", f"Не удалось скопировать аватар: {exc}")

    def _save_profile(self) -> None:
        nick = self.nick_edit.text().strip()
        if not nick:
            QMessageBox.warning(self, "Проверка", "Введите никнейм ученика.")
            return
        self.db.update_profile(nickname=nick, avatar_path=self._avatar_selected_path)
        self._notify_changed()
        QMessageBox.information(self, "Сохранено", "Профиль ученика обновлён.")

    def _save_system_settings(self) -> None:
        self.db.set_setting("manual_datetime_enabled", "1" if self.manual_dt_chk.isChecked() else "0")
        qdt = self.manual_dt_edit.dateTime()
        dt_str = f"{qdt.date().year():04d}-{qdt.date().month():02d}-{qdt.date().day():02d} {qdt.time().hour():02d}:{qdt.time().minute():02d}"
        self.db.set_setting("manual_datetime_iso", dt_str)
        self.db.set_setting("notifications_enabled", "1" if self.notif_chk.isChecked() else "0")
        self.db.set_setting("sound_enabled", "1" if self.sound_chk.isChecked() else "0")
        self.db.set_setting("ask_role_on_startup", "1" if self.ask_role_chk.isChecked() else "0")
        self.db.set_setting("review_threshold", str(self.threshold_spin.value()))
        self._notify_changed()
        QMessageBox.information(self, "Сохранено", "Системные настройки сохранены.")

    def _change_password(self) -> None:
        old_p = self.old_pwd_edit.text()
        new_p = self.new_pwd_edit.text().strip()
        conf_p = self.confirm_pwd_edit.text().strip()
        if not self.db.check_admin_password(old_p):
            QMessageBox.warning(self, "Ошибка", "Текущий пароль указан неверно.")
            return
        if len(new_p) < 3:
            QMessageBox.warning(self, "Ошибка", "Новый пароль должен содержать минимум 3 символа.")
            return
        if new_p != conf_p:
            QMessageBox.warning(self, "Ошибка", "Пароли не совпадают.")
            return
        self.db.set_admin_password(new_p)
        self.old_pwd_edit.clear()
        self.new_pwd_edit.clear()
        self.confirm_pwd_edit.clear()
        QMessageBox.information(self, "Готово", "Пароль администратора изменён.")

    # ------------------------------------------------------------------
    # Вкладка 2: Редактор расписания (недельная матрица + конкретная дата)
    # ------------------------------------------------------------------
    def _build_schedule_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)

        sub_tabs = QTabWidget()

        # --- Подвкладка A: Недельная матрица (Пн–Пт) ---
        weekly_w = QWidget()
        wl = QVBoxLayout(weekly_w)
        wl.setContentsMargins(10, 10, 10, 10)
        wl.setSpacing(10)

        w_top = QHBoxLayout()
        w_hint = QLabel(
            "Двойной клик по ячейке — изменить предмет, текст задания по умолчанию и подзадачи. "
            "Суббота 20.02.2027 использует столбец «Понедельник»."
        )
        w_hint.setWordWrap(True)
        w_hint.setProperty("role", "muted")
        rebuild_btn = QPushButton("Пересобрать будущие дни по шаблону")
        rebuild_btn.setProperty("btn", "soft")
        rebuild_btn.clicked.connect(self._rebuild_future_plans)
        w_top.addWidget(w_hint, 1)
        w_top.addWidget(rebuild_btn)
        wl.addLayout(w_top)

        self.weekly_table = QTableWidget(len(LESSON_SLOTS), 5)
        self.weekly_table.setHorizontalHeaderLabels(WEEKDAYS_RU)
        self.weekly_table.setVerticalHeaderLabels(
            [f"{s['start']}–{s['end']}\n{s['label']}" for s in LESSON_SLOTS]
        )
        self.weekly_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.weekly_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.weekly_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.weekly_table.verticalHeader().setDefaultSectionSize(76)
        self.weekly_table.cellDoubleClicked.connect(self._on_weekly_cell_double_clicked)
        wl.addWidget(self.weekly_table, 1)

        w_btns = QHBoxLayout()
        w_btns.addStretch()
        edit_w_btn = QPushButton("Редактировать выбранную ячейку")
        edit_w_btn.setProperty("btn", "primary")
        edit_w_btn.clicked.connect(self._edit_selected_weekly_cell)
        w_btns.addWidget(edit_w_btn)
        wl.addLayout(w_btns)

        sub_tabs.addTab(weekly_w, "Недельная матрица (Пн–Пт)")

        # --- Подвкладка B: Уроки и задания на конкретную дату ---
        daily_w = QWidget()
        dl = QVBoxLayout(daily_w)
        dl.setContentsMargins(10, 10, 10, 10)
        dl.setSpacing(10)

        d_top = QHBoxLayout()
        d_top.addWidget(QLabel("Дата:"))
        self.date_picker = QDateEdit()
        self.date_picker.setCalendarPopup(True)
        self.date_picker.setDisplayFormat("dd.MM.yyyy")
        today = self.db.get_today()
        init_d = today
        if init_d < STUDY_START_DATE:
            init_d = STUDY_START_DATE
        elif init_d > STUDY_END_DATE:
            init_d = STUDY_END_DATE
        self.date_picker.setDate(QDate(init_d.year, init_d.month, init_d.day))
        self.date_picker.dateChanged.connect(lambda _: self._load_date_schedule())
        d_top.addWidget(self.date_picker)

        today_d_btn = QPushButton("Сегодня")
        today_d_btn.setProperty("btn", "secondary")
        today_d_btn.clicked.connect(self._jump_date_picker_today)
        d_top.addWidget(today_d_btn)

        self.day_status_lbl = QLabel("")
        self.day_status_lbl.setWordWrap(True)
        d_top.addWidget(self.day_status_lbl, 1)
        dl.addLayout(d_top)

        self.daily_table = QTableWidget(len(LESSON_SLOTS), 6)
        self.daily_table.setHorizontalHeaderLabels(
            ["Время", "Предмет", "Тема", "Повтор", "Задание (текст)", "Подзадачи"]
        )
        self.daily_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.daily_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.daily_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.daily_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.daily_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.daily_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.daily_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.daily_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.daily_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        self.daily_table.verticalHeader().setDefaultSectionSize(44)
        self.daily_table.cellDoubleClicked.connect(lambda r, _c: self._edit_daily_slot_row(r))
        dl.addWidget(self.daily_table, 1)

        d_btns = QHBoxLayout()
        d_hint = QLabel("Двойной клик по строке — задать предмет, тему, текст задания (до 400 симв.) и подзадачи.")
        d_hint.setProperty("role", "muted")
        edit_d_btn = QPushButton("Редактировать урок")
        edit_d_btn.setProperty("btn", "primary")
        edit_d_btn.clicked.connect(self._edit_selected_daily_row)
        d_btns.addWidget(d_hint, 1)
        d_btns.addWidget(edit_d_btn)
        dl.addLayout(d_btns)

        sub_tabs.addTab(daily_w, "Задания на конкретную дату")
        lay.addWidget(sub_tabs, 1)
        return w

    def _load_weekly_matrix(self) -> None:
        tpl_rows = self.db.get_weekly_template()
        by_key = {(int(r["weekday"]), int(r["slot_number"])): r for r in tpl_rows}
        self._weekly_cache = by_key

        for row_idx, slot_meta in enumerate(LESSON_SLOTS):
            slot_num = int(slot_meta["slot"])
            for wd in range(5):
                rec = by_key.get((wd, slot_num))
                if rec:
                    sub_cnt = len(self.db.get_weekly_template_subtasks(wd, slot_num))
                    parts = [f"{rec.get('subject_icon', '')} {rec.get('subject_name', '')}".strip()]
                    if (rec.get("task_text") or "").strip():
                        parts.append("📝 Есть текст задания")
                    if sub_cnt > 0:
                        parts.append(f"☑ Подзадач: {sub_cnt}")
                    item = QTableWidgetItem("\n".join(parts))
                    item.setBackground(QBrush(QColor("#F8FAFE")))
                else:
                    item = QTableWidgetItem("—")
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.weekly_table.setItem(row_idx, wd, item)

    def _on_weekly_cell_double_clicked(self, row: int, col: int) -> None:
        if row < 0 or row >= len(LESSON_SLOTS) or col < 0 or col >= 5:
            return
        slot_num = int(LESSON_SLOTS[row]["slot"])
        rec = self._weekly_cache.get((col, slot_num), {})
        dlg = WeeklySlotEditDialog(
            self.db,
            weekday=col,
            slot_number=slot_num,
            current_subject_id=rec.get("subject_id", ""),
            current_task_text=rec.get("task_text", ""),
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._load_weekly_matrix()
            self._notify_changed()

    def _edit_selected_weekly_cell(self) -> None:
        r = self.weekly_table.currentRow()
        c = self.weekly_table.currentColumn()
        if r < 0 or c < 0:
            QMessageBox.information(self, "Выбор ячейки", "Выберите ячейку в таблице недельной матрицы.")
            return
        self._on_weekly_cell_double_clicked(r, c)

    def _rebuild_future_plans(self) -> None:
        ans = QMessageBox.question(
            self,
            "Пересборка расписания",
            "Удалить незавершённые будущие уроки начиная с сегодняшнего дня и заново построить их "
            "по текущему недельному шаблону и календарю РФ?\n\n"
            "Уже выставленные оценки и история прохождения сохранятся.",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.db.clear_future_uncompleted_plans(self.db.get_today())
        self._load_date_schedule()
        self._notify_changed()
        QMessageBox.information(self, "Готово", "Незавершённые будущие дни пересобраны по шаблону.")

    def _jump_date_picker_today(self) -> None:
        t = self.db.get_today()
        self.date_picker.setDate(QDate(t.year, t.month, t.day))

    def _selected_plan_date(self) -> date:
        qd = self.date_picker.date()
        return date(qd.year(), qd.month(), qd.day())

    def _load_date_schedule(self) -> None:
        target_date = self._selected_plan_date()
        info = self.db.get_day_info(target_date)
        self._daily_rows_by_slot: dict[int, dict[str, Any]] = {}

        if not info["is_study_day"]:
            self.day_status_lbl.setText(f"Неучебный день: {info['label']}")
            self.day_status_lbl.setStyleSheet(
                "background: #E0F2FE; color: #0369A1; font-weight: 700; padding: 5px 10px; border-radius: 8px;"
            )
            plan_rows = self.db.get_daily_plan(target_date)
        else:
            if info["reason_kind"] == "working_weekend":
                self.day_status_lbl.setText(f"Учебный день • {info['label']}")
                self.day_status_lbl.setStyleSheet(
                    "background: #FEF3C7; color: #92400E; font-weight: 700; padding: 5px 10px; border-radius: 8px;"
                )
            else:
                self.day_status_lbl.setText(f"Учебный день ({WEEKDAYS_RU[info['template_weekday']]})")
                self.day_status_lbl.setStyleSheet(
                    "background: #DCFCE7; color: #166534; font-weight: 700; padding: 5px 10px; border-radius: 8px;"
                )
            plan_rows = self.db.ensure_daily_schedule(target_date)

        for r in plan_rows:
            self._daily_rows_by_slot[int(r["slot_number"])] = r

        for idx, slot_meta in enumerate(LESSON_SLOTS):
            slot_num = int(slot_meta["slot"])
            rec = self._daily_rows_by_slot.get(slot_num)
            time_str = f"{slot_meta['start']}–{slot_meta['end']}"
            self.daily_table.setItem(idx, 0, QTableWidgetItem(time_str))
            if rec:
                self.daily_table.setItem(idx, 1, QTableWidgetItem(rec.get("subject_name") or ""))
                self.daily_table.setItem(idx, 2, QTableWidgetItem(rec.get("topic_title") or "—"))
                rev_item = QTableWidgetItem("Повтор" if rec.get("is_review") else "Основной")
                if rec.get("is_review"):
                    rev_item.setBackground(QBrush(QColor("#FEF3C7")))
                self.daily_table.setItem(idx, 3, rev_item)
                t_txt = (rec.get("task_text") or "").strip().replace("\n", " ")
                if len(t_txt) > 65:
                    t_txt = t_txt[:65] + "…"
                self.daily_table.setItem(idx, 4, QTableWidgetItem(t_txt or "—"))
                tot = int(rec.get("subtasks_total") or 0)
                dn = int(rec.get("subtasks_done") or 0)
                self.daily_table.setItem(idx, 5, QTableWidgetItem(f"{dn}/{tot}" if tot > 0 else "0"))
            else:
                for c in range(1, 6):
                    self.daily_table.setItem(idx, c, QTableWidgetItem("—"))

    def _edit_daily_slot_row(self, row: int) -> None:
        if row < 0 or row >= len(LESSON_SLOTS):
            return
        target_date = self._selected_plan_date()
        info = self.db.get_day_info(target_date)
        if not info["is_study_day"]:
            ans = QMessageBox.question(
                self,
                "Неучебный день",
                f"Дата {target_date.strftime('%d.%m.%Y')} отмечена как неучебный день ({info['label']}).\n"
                "Всё равно добавить/отредактировать урок вручную?",
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        slot_num = int(LESSON_SLOTS[row]["slot"])
        rec = self._daily_rows_by_slot.get(slot_num)
        dlg = DailySlotEditDialog(self.db, target_date, slot_num, rec, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._load_date_schedule()
            self._notify_changed()

    def _edit_selected_daily_row(self) -> None:
        r = self.daily_table.currentRow()
        if r < 0:
            QMessageBox.information(self, "Выбор урока", "Выберите строку урока в таблице.")
            return
        self._edit_daily_slot_row(r)

    # ------------------------------------------------------------------
    # Вкладка 3: Админ — Предметы
    # ------------------------------------------------------------------
    def _build_subjects_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        add_btn = QPushButton("+ Добавить предмет")
        add_btn.setProperty("btn", "primary")
        add_btn.clicked.connect(self._add_subject)
        edit_btn = QPushButton("Редактировать")
        edit_btn.setProperty("btn", "secondary")
        edit_btn.clicked.connect(self._edit_subject)
        del_btn = QPushButton("Удалить")
        del_btn.setProperty("btn", "danger")
        del_btn.clicked.connect(self._delete_subject)
        exp_btn = QPushButton("Экспорт CSV")
        exp_btn.setProperty("btn", "soft")
        exp_btn.clicked.connect(lambda: self._export_csv("subjects", "subjects_7_class.csv"))
        bar.addWidget(add_btn)
        bar.addWidget(edit_btn)
        bar.addWidget(del_btn)
        bar.addStretch()
        bar.addWidget(exp_btn)
        lay.addLayout(bar)

        self.subjects_table = QTableWidget(0, 7)
        self.subjects_table.setHorizontalHeaderLabels(
            ["Код", "Иконка", "Название", "Краткое", "Приоритет", "Уроков/нед", "Цвет"]
        )
        self.subjects_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.subjects_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.subjects_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.subjects_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.subjects_table.cellDoubleClicked.connect(lambda _r, _c: self._edit_subject())
        lay.addWidget(self.subjects_table, 1)
        return w

    def _load_subjects_table(self) -> None:
        self._subjects_rows = self.db.get_subjects()
        self.subjects_table.setRowCount(len(self._subjects_rows))
        for i, s in enumerate(self._subjects_rows):
            self.subjects_table.setItem(i, 0, QTableWidgetItem(s["id"]))
            self.subjects_table.setItem(i, 1, QTableWidgetItem(s.get("icon", "")))
            self.subjects_table.setItem(i, 2, QTableWidgetItem(s["name"]))
            self.subjects_table.setItem(i, 3, QTableWidgetItem(s.get("short_name", "")))
            self.subjects_table.setItem(i, 4, QTableWidgetItem(s.get("priority", "")))
            self.subjects_table.setItem(i, 5, QTableWidgetItem(str(s.get("lessons_per_week", 0))))
            c_item = QTableWidgetItem(s.get("color", ""))
            c_item.setBackground(QBrush(QColor(s.get("color") or "#6229EE")))
            c_item.setForeground(QBrush(QColor("#FFFFFF")))
            self.subjects_table.setItem(i, 6, c_item)

    def _add_subject(self) -> None:
        if SubjectEditDialog(self.db, None, self).exec() == QDialog.DialogCode.Accepted:
            self.refresh()
            self._notify_changed()

    def _edit_subject(self) -> None:
        r = self.subjects_table.currentRow()
        if r < 0 or r >= len(self._subjects_rows):
            return
        if SubjectEditDialog(self.db, self._subjects_rows[r], self).exec() == QDialog.DialogCode.Accepted:
            self.refresh()
            self._notify_changed()

    def _delete_subject(self) -> None:
        r = self.subjects_table.currentRow()
        if r < 0 or r >= len(self._subjects_rows):
            return
        subj = self._subjects_rows[r]
        ans = QMessageBox.question(
            self,
            "Удалить предмет",
            f"Удалить предмет «{subj['name']}» ({subj['id']}) и все связанные с ним темы?",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.db.delete_subject(subj["id"])
            self.refresh()
            self._notify_changed()

    # ------------------------------------------------------------------
    # Вкладка 4: Админ — Темы (с оценкой/комментарием админа и подзадачами)
    # ------------------------------------------------------------------
    def _build_topics_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        self.topics_subj_filter = QComboBox()
        self.topics_subj_filter.setMinimumWidth(190)
        self.topics_subj_filter.currentIndexChanged.connect(lambda _: self._load_topics_table())
        self.topics_search = QLineEdit()
        self.topics_search.setPlaceholderText("Поиск по коду или названию темы...")
        self.topics_search.textChanged.connect(lambda _: self._load_topics_table())

        admin_rate_btn = QPushButton("★ Оценка админа")
        admin_rate_btn.setProperty("btn", "blue")
        admin_rate_btn.clicked.connect(self._admin_review_topic)
        add_btn = QPushButton("+ Добавить тему")
        add_btn.setProperty("btn", "primary")
        add_btn.clicked.connect(self._add_topic)
        edit_btn = QPushButton("Редактировать")
        edit_btn.setProperty("btn", "secondary")
        edit_btn.clicked.connect(self._edit_topic)
        del_btn = QPushButton("Удалить")
        del_btn.setProperty("btn", "danger")
        del_btn.clicked.connect(self._delete_topic)
        exp_btn = QPushButton("Экспорт CSV")
        exp_btn.setProperty("btn", "soft")
        exp_btn.clicked.connect(lambda: self._export_csv("topics", "topics_7_class.csv"))

        bar.addWidget(self.topics_subj_filter)
        bar.addWidget(self.topics_search, 1)
        bar.addWidget(admin_rate_btn)
        bar.addWidget(add_btn)
        bar.addWidget(edit_btn)
        bar.addWidget(del_btn)
        bar.addWidget(exp_btn)
        lay.addLayout(bar)

        self.topics_table = QTableWidget(0, 10)
        self.topics_table.setHorizontalHeaderLabels(
            [
                "Код",
                "Предмет",
                "№",
                "Тема",
                "Параграфы",
                "Статус",
                "Оценка уч.",
                "Оценка адм.",
                "Комментарий адм.",
                "Подзадачи",
            ]
        )
        self.topics_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.topics_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.topics_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        hdr = self.topics_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(9, QHeaderView.ResizeMode.ResizeToContents)
        self.topics_table.cellDoubleClicked.connect(lambda _r, _c: self._edit_topic())
        lay.addWidget(self.topics_table, 1)
        return w

    def _refresh_topic_subject_filter(self) -> None:
        prev = self.topics_subj_filter.currentData()
        self.topics_subj_filter.blockSignals(True)
        self.topics_subj_filter.clear()
        self.topics_subj_filter.addItem("Все предметы", None)
        for s in self.db.get_subjects():
            self.topics_subj_filter.addItem(s["name"], s["id"])
        idx = self.topics_subj_filter.findData(prev)
        if idx >= 0:
            self.topics_subj_filter.setCurrentIndex(idx)
        self.topics_subj_filter.blockSignals(False)

    def _load_topics_table(self) -> None:
        sid = self.topics_subj_filter.currentData()
        q = self.topics_search.text().strip()
        self._topics_rows = self.db.get_topics(subject_id=sid, search=q, include_admin_comment=True)
        self.topics_table.setRowCount(len(self._topics_rows))

        status_map = {"not_started": "Не пройдена", "review": "На повторении", "completed": "Пройдена"}
        for i, t in enumerate(self._topics_rows):
            self.topics_table.setItem(i, 0, QTableWidgetItem(t["id"]))
            self.topics_table.setItem(i, 1, QTableWidgetItem(t.get("subject_name", "")))
            self.topics_table.setItem(i, 2, QTableWidgetItem(str(t.get("order_index", ""))))
            self.topics_table.setItem(i, 3, QTableWidgetItem(t["title"]))
            self.topics_table.setItem(i, 4, QTableWidgetItem(t.get("paragraphs", "")))

            st_val = t.get("status", "not_started")
            st_item = QTableWidgetItem(status_map.get(st_val, st_val))
            sc = t.get("last_score")
            sc_item = QTableWidgetItem(str(sc) if sc is not None else "—")
            sc_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if sc is not None:
                sc_item.setBackground(QBrush(_grade_bg_color(int(sc))))

            ag = t.get("admin_grade")
            ag_item = QTableWidgetItem(str(ag) if ag is not None else "—")
            ag_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if ag is not None:
                ag_item.setBackground(QBrush(_grade_bg_color(int(ag))))

            if st_val == "review":
                st_item.setBackground(QBrush(QColor("#FEE2E2")))
            elif st_val == "completed":
                st_item.setBackground(QBrush(QColor("#DCFCE7")))

            comment_full = (t.get("admin_comment") or "").strip()
            comment_preview = comment_full.replace("\n", " ")
            if len(comment_preview) > 55:
                comment_preview = comment_preview[:52] + "…"
            c_item = QTableWidgetItem(comment_preview or "—")
            if comment_full:
                c_item.setToolTip(comment_full)

            tot = int(t.get("subtasks_total") or 0)
            dn = int(t.get("subtasks_done") or 0)
            sub_item = QTableWidgetItem(f"{dn}/{tot}" if tot > 0 else "0")
            sub_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            self.topics_table.setItem(i, 5, st_item)
            self.topics_table.setItem(i, 6, sc_item)
            self.topics_table.setItem(i, 7, ag_item)
            self.topics_table.setItem(i, 8, c_item)
            self.topics_table.setItem(i, 9, sub_item)

    def _admin_review_topic(self) -> None:
        r = self.topics_table.currentRow()
        if r < 0 or r >= len(self._topics_rows):
            QMessageBox.information(self, "Выбор темы", "Выберите тему в таблице, чтобы выставить оценку администратора.")
            return
        topic_id = self._topics_rows[r]["id"]
        if AdminReviewDialog(self.db, topic_id, self).exec() == QDialog.DialogCode.Accepted:
            self._load_topics_table()
            self._load_history_table()
            self._notify_changed()

    def _add_topic(self) -> None:
        default_sid = self.topics_subj_filter.currentData()
        if TopicEditDialog(self.db, None, default_subject_id=default_sid, parent=self).exec() == QDialog.DialogCode.Accepted:
            self._load_topics_table()
            self._notify_changed()

    def _edit_topic(self) -> None:
        r = self.topics_table.currentRow()
        if r < 0 or r >= len(self._topics_rows):
            return
        if TopicEditDialog(self.db, self._topics_rows[r], parent=self).exec() == QDialog.DialogCode.Accepted:
            self._load_topics_table()
            self._load_history_table()
            self._notify_changed()

    def _delete_topic(self) -> None:
        r = self.topics_table.currentRow()
        if r < 0 or r >= len(self._topics_rows):
            return
        t = self._topics_rows[r]
        ans = QMessageBox.question(self, "Удалить тему", f"Удалить тему «{t['title']}» ({t['id']})?")
        if ans == QMessageBox.StandardButton.Yes:
            self.db.delete_topic(t["id"])
            self._load_topics_table()
            self._notify_changed()

    # ------------------------------------------------------------------
    # Вкладка 5: Админ — Учебники ФПУ
    # ------------------------------------------------------------------
    def _build_textbooks_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        add_btn = QPushButton("+ Добавить учебник")
        add_btn.setProperty("btn", "primary")
        add_btn.clicked.connect(self._add_textbook)
        edit_btn = QPushButton("Редактировать")
        edit_btn.setProperty("btn", "secondary")
        edit_btn.clicked.connect(self._edit_textbook)
        del_btn = QPushButton("Удалить")
        del_btn.setProperty("btn", "danger")
        del_btn.clicked.connect(self._delete_textbook)
        exp_btn = QPushButton("Экспорт CSV")
        exp_btn.setProperty("btn", "soft")
        exp_btn.clicked.connect(lambda: self._export_csv("textbooks", "textbooks_7_class.csv"))
        bar.addWidget(add_btn)
        bar.addWidget(edit_btn)
        bar.addWidget(del_btn)
        bar.addStretch()
        bar.addWidget(exp_btn)
        lay.addLayout(bar)

        self.textbooks_table = QTableWidget(0, 7)
        self.textbooks_table.setHorizontalHeaderLabels(
            ["Код", "Предмет", "Название", "Авторы", "Издательство", "Годы", "ФПУ"]
        )
        self.textbooks_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.textbooks_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.textbooks_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.textbooks_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.textbooks_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.textbooks_table.cellDoubleClicked.connect(lambda _r, _c: self._edit_textbook())
        lay.addWidget(self.textbooks_table, 1)
        return w

    def _load_textbooks_table(self) -> None:
        self._textbooks_rows = self.db.get_textbooks()
        self.textbooks_table.setRowCount(len(self._textbooks_rows))
        for i, b in enumerate(self._textbooks_rows):
            self.textbooks_table.setItem(i, 0, QTableWidgetItem(b["id"]))
            self.textbooks_table.setItem(i, 1, QTableWidgetItem(b.get("subject_name", "")))
            self.textbooks_table.setItem(i, 2, QTableWidgetItem(b["title"]))
            self.textbooks_table.setItem(i, 3, QTableWidgetItem(b.get("authors", "")))
            self.textbooks_table.setItem(i, 4, QTableWidgetItem(b.get("publisher", "")))
            self.textbooks_table.setItem(i, 5, QTableWidgetItem(b.get("year_info", "")))
            self.textbooks_table.setItem(i, 6, QTableWidgetItem(b.get("fpu_status", "")))

    def _add_textbook(self) -> None:
        if TextbookEditDialog(self.db, None, self).exec() == QDialog.DialogCode.Accepted:
            self._load_textbooks_table()
            self._notify_changed()

    def _edit_textbook(self) -> None:
        r = self.textbooks_table.currentRow()
        if r < 0 or r >= len(self._textbooks_rows):
            return
        if TextbookEditDialog(self.db, self._textbooks_rows[r], self).exec() == QDialog.DialogCode.Accepted:
            self._load_textbooks_table()
            self._notify_changed()

    def _delete_textbook(self) -> None:
        r = self.textbooks_table.currentRow()
        if r < 0 or r >= len(self._textbooks_rows):
            return
        b = self._textbooks_rows[r]
        ans = QMessageBox.question(self, "Удалить учебник", f"Удалить учебник «{b['title']}» ({b['id']})?")
        if ans == QMessageBox.StandardButton.Yes:
            self.db.delete_textbook(b["id"])
            self._load_textbooks_table()
            self._notify_changed()

    # ------------------------------------------------------------------
    # Вкладка 6: Админ — История пройденных тем и оценок
    # ------------------------------------------------------------------
    def _build_history_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        admin_rate_btn = QPushButton("★ Оценка и комментарий админа")
        admin_rate_btn.setProperty("btn", "blue")
        admin_rate_btn.clicked.connect(self._admin_review_history_topic)
        edit_btn = QPushButton("Изменить запись")
        edit_btn.setProperty("btn", "secondary")
        edit_btn.clicked.connect(self._edit_history_entry)
        del_btn = QPushButton("Удалить запись")
        del_btn.setProperty("btn", "danger")
        del_btn.clicked.connect(self._delete_history_entry)
        exp_btn = QPushButton("Экспорт CSV")
        exp_btn.setProperty("btn", "soft")
        exp_btn.clicked.connect(lambda: self._export_csv("completed", "completed_topics_history.csv"))
        bar.addWidget(admin_rate_btn)
        bar.addWidget(edit_btn)
        bar.addWidget(del_btn)
        bar.addStretch()
        bar.addWidget(exp_btn)
        lay.addLayout(bar)

        self.history_table = QTableWidget(0, 8)
        self.history_table.setHorizontalHeaderLabels(
            [
                "Дата",
                "Предмет",
                "Тема",
                "Оценка уч.",
                "Оценка адм.",
                "Комментарий адм.",
                "XP",
                "Подзадачи",
            ]
        )
        self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        hdr = self.history_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.cellDoubleClicked.connect(lambda _r, _c: self._edit_history_entry())
        lay.addWidget(self.history_table, 1)
        return w

    def _load_history_table(self) -> None:
        self._history_rows = self.db.get_completed_history(limit=1000, include_admin_comment=True)
        self.history_table.setRowCount(len(self._history_rows))
        for i, h in enumerate(self._history_rows):
            self.history_table.setItem(i, 0, QTableWidgetItem((h.get("completed_at") or "")[:16]))
            self.history_table.setItem(i, 1, QTableWidgetItem(h.get("subject_name") or ""))
            self.history_table.setItem(i, 2, QTableWidgetItem(h.get("topic_title") or ""))

            sc = int(h.get("score") or 0)
            sc_item = QTableWidgetItem(str(sc))
            sc_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            sc_item.setBackground(QBrush(_grade_bg_color(sc)))
            self.history_table.setItem(i, 3, sc_item)

            ag = h.get("admin_grade")
            ag_item = QTableWidgetItem(str(ag) if ag is not None else "—")
            ag_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if ag is not None:
                ag_item.setBackground(QBrush(_grade_bg_color(int(ag))))
            self.history_table.setItem(i, 4, ag_item)

            c_full = (h.get("admin_comment") or "").strip()
            c_preview = c_full.replace("\n", " ")
            if len(c_preview) > 55:
                c_preview = c_preview[:52] + "…"
            c_item = QTableWidgetItem(c_preview or "—")
            if c_full:
                c_item.setToolTip(c_full)
            self.history_table.setItem(i, 5, c_item)

            xp_item = QTableWidgetItem(f"+{int(h.get('xp_earned') or 0)}")
            xp_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.history_table.setItem(i, 6, xp_item)

            tot = int(h.get("subtasks_total") or 0)
            dn = int(h.get("subtasks_done") or 0)
            sub_item = QTableWidgetItem(f"✓ {dn}/{tot}" if tot > 0 else "—")
            sub_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if tot > 0 and dn >= tot:
                sub_item.setBackground(QBrush(QColor("#DCFCE7")))
            elif tot > 0 and dn > 0:
                sub_item.setBackground(QBrush(QColor("#EDE9FE")))
            self.history_table.setItem(i, 7, sub_item)

    def _admin_review_history_topic(self) -> None:
        r = self.history_table.currentRow()
        if r < 0 or r >= len(self._history_rows):
            QMessageBox.information(self, "Выбор записи", "Выберите строку в истории прохождения.")
            return
        topic_id = self._history_rows[r].get("topic_id")
        if not topic_id:
            return
        if AdminReviewDialog(self.db, str(topic_id), self).exec() == QDialog.DialogCode.Accepted:
            self._load_history_table()
            self._load_topics_table()
            self._notify_changed()

    def _edit_history_entry(self) -> None:
        r = self.history_table.currentRow()
        if r < 0 or r >= len(self._history_rows):
            return
        if HistoryScoreEditDialog(self.db, self._history_rows[r], self).exec() == QDialog.DialogCode.Accepted:
            self._load_history_table()
            self._load_topics_table()
            self._notify_changed()

    def _delete_history_entry(self) -> None:
        r = self.history_table.currentRow()
        if r < 0 or r >= len(self._history_rows):
            return
        h = self._history_rows[r]
        ans = QMessageBox.question(
            self,
            "Удалить запись",
            f"Удалить запись оценки ({h.get('score')}) по теме «{h.get('topic_title')}»?",
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.db.delete_history_entry(int(h["id"]))
            self._load_history_table()
            self._load_topics_table()
            self._notify_changed()

    # ------------------------------------------------------------------
    # Экспорт в CSV
    # ------------------------------------------------------------------
    def _export_csv(self, table_key: str, default_name: str) -> None:
        filepath, _ = QFileDialog.getSaveFileName(
            self, "Экспорт таблицы в CSV", default_name, "CSV-файлы (*.csv)"
        )
        if not filepath:
            return
        try:
            cnt = self.db.export_table_to_csv(table_key, filepath)
            QMessageBox.information(self, "Экспорт завершён", f"Выгружено записей: {cnt}\nФайл: {filepath}")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка экспорта", str(exc))
