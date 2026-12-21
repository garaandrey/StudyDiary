# -*- coding: utf-8 -*-
"""
Основные экраны приложения «Дневник самообучающегося» (7 класс):
- Главный экран (HomeScreen) с профилем, уровнем, стриком и планом дня
- Предметы и темы (SubjectsScreen)
- Расписание на неделю (ScheduleScreen) с учётом производственного календаря РФ
  (03.12.2026 — 30.03.2027, праздники и рабочая суббота 20.02.2027)
- Темы для повторения (ReviewScreen)
- Пройденные темы (CompletedScreen)
- Прогресс (ProgressScreen)
Оценка администратора видна ученику рядом с его собственной оценкой, а комментарий
администратора строго скрыт и не передаётся в ученический интерфейс.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from database import (
    DAILY_SLOTS,
    STUDY_END_DATE,
    STUDY_START_DATE,
    WEEKDAYS_RU,
    StudyDatabase,
    calculate_subtask_coin_reward,
)
from styles import score_palette


def score_badge_style(score: int) -> str:
    bg, fg, _ = score_palette(int(score))
    return f"background: {bg}; color: {fg};"


def _score_text_color(score: int) -> QColor:
    if score <= 2:
        return QColor("#B91C1C")
    if score == 3:
        return QColor("#B45309")
    return QColor("#15803D")


WEEKDAYS_FULL_RU = [
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
    "Воскресенье",
]
WEEKDAYS_SHORT_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def make_circular_pixmap(path_str: str, size: int) -> Optional[QPixmap]:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.exists():
        return None
    src = QPixmap(str(p))
    if src.isNull():
        return None
    scaled = src.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = (scaled.width() - size) // 2
    y = (scaled.height() - size) // 2
    cropped = scaled.copy(x, y, size, size)

    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addEllipse(0, 0, size, size)
    painter.setClipPath(clip)
    painter.drawPixmap(0, 0, cropped)
    painter.end()
    return out


class ClickableFrame(QFrame):
    """Карточка-контейнер, открывающая окно «Задания для выполнения» по клику."""

    def __init__(self, on_click: Optional[Callable[[], None]] = None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._on_click = on_click
        if on_click is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._on_click is not None:
            self._on_click()
        super().mouseReleaseEvent(event)


def _format_subtasks_badge(done: int, total: int) -> str:
    if total <= 0:
        return ""
    if done >= total:
        return f"✓ {done}/{total}"
    return f"☑ {done}/{total}"


class HomeScreen(QWidget):
    """Главный экран: карточка персонажа, XP/уровень, серия, план на сегодня."""

    def __init__(
        self,
        db: StudyDatabase,
        on_rate_topic: Callable[[str, Optional[int]], None],
        on_open_lesson: Callable[[dict[str, Any]], None],
        on_navigate: Callable[[str], None],
        on_admin_edit_lesson: Optional[Callable[[dict[str, Any]], bool]] = None,
        on_admin_review_topic: Optional[Callable[[str], bool]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.on_rate_topic = on_rate_topic
        self.on_open_lesson = on_open_lesson
        self.on_navigate = on_navigate
        self.on_admin_edit_lesson = on_admin_edit_lesson
        self.on_admin_review_topic = on_admin_review_topic
        self.is_admin = False
        self._build_ui()

    def set_admin_mode(self, is_admin: bool) -> None:
        self.is_admin = bool(is_admin)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        container = QWidget()
        container.setObjectName("ScrollContent")
        scroll.setWidget(container)

        root = QVBoxLayout(container)
        root.setContentsMargins(24, 20, 24, 24)
        root.setSpacing(18)

        # ---- Заголовок + дата ----
        header_row = QHBoxLayout()
        header_col = QVBoxLayout()
        header_col.setSpacing(2)
        self.greeting_lbl = QLabel("Привет!")
        self.greeting_lbl.setProperty("role", "h1")
        self.date_sub_lbl = QLabel("")
        self.date_sub_lbl.setProperty("role", "muted")
        header_col.addWidget(self.greeting_lbl)
        header_col.addWidget(self.date_sub_lbl)
        header_row.addLayout(header_col)
        header_row.addStretch()

        self.schedule_btn = QPushButton("📅  Недельное расписание")
        self.schedule_btn.setProperty("btn", "secondary")
        self.schedule_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.schedule_btn.clicked.connect(lambda: self.on_navigate("schedule"))
        header_row.addWidget(self.schedule_btn)
        root.addLayout(header_row)

        # ---- Верхний ряд: Профиль + XP и Серия + Повторение ----
        top_grid = QHBoxLayout()
        top_grid.setSpacing(16)

        # Карточка профиля и XP
        profile_card = QFrame()
        profile_card.setProperty("card", "true")
        p_lay = QHBoxLayout(profile_card)
        p_lay.setContentsMargins(20, 18, 20, 18)
        p_lay.setSpacing(16)

        self.avatar_lbl = QLabel("7")
        self.avatar_lbl.setFixedSize(70, 70)
        self.avatar_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        p_lay.addWidget(self.avatar_lbl)

        p_info = QVBoxLayout()
        p_info.setSpacing(6)
        top_name_row = QHBoxLayout()
        self.nick_lbl = QLabel("Ученик 7 класса")
        self.nick_lbl.setStyleSheet("font-size: 18px; font-weight: 800; color: #161926;")
        self.level_badge = QLabel("Уровень 1")
        self.level_badge.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6229EE, stop:1 #9267FE);"
            "color: #FFFFFF; font-weight: 800; font-size: 12px; padding: 4px 12px; border-radius: 12px;"
        )
        top_name_row.addWidget(self.nick_lbl)
        top_name_row.addSpacing(8)
        top_name_row.addWidget(self.level_badge)
        top_name_row.addStretch()
        p_info.addLayout(top_name_row)

        self.xp_detail_lbl = QLabel("0 XP")
        self.xp_detail_lbl.setProperty("role", "muted")
        p_info.addWidget(self.xp_detail_lbl)

        self.xp_bar = QProgressBar()
        self.xp_bar.setRange(0, 100)
        self.xp_bar.setTextVisible(False)
        self.xp_bar.setFixedHeight(10)
        p_info.addWidget(self.xp_bar)

        self.course_progress_lbl = QLabel("")
        self.course_progress_lbl.setStyleSheet("font-size: 12px; color: #475569; font-weight: 600;")
        p_info.addWidget(self.course_progress_lbl)

        # Строка геймификации: баланс монет, ставка за задание и быстрые переходы
        gamif_row = QHBoxLayout()
        gamif_row.setSpacing(8)
        self.coins_summary_btn = QPushButton("🪙 0 монет")
        self.coins_summary_btn.setProperty("coinpill", "true")
        self.coins_summary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.coins_summary_btn.clicked.connect(lambda: self.on_navigate("shop"))

        self.ach_summary_btn = QPushButton("🏆 Достижения: 0/24")
        self.ach_summary_btn.setProperty("btn", "soft")
        self.ach_summary_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ach_summary_btn.clicked.connect(lambda: self.on_navigate("achievements"))

        self.next_coin_lbl = QLabel("")
        self.next_coin_lbl.setStyleSheet("font-size: 11.5px; color: #92400E; font-weight: 600;")

        gamif_row.addWidget(self.coins_summary_btn)
        gamif_row.addWidget(self.ach_summary_btn)
        gamif_row.addWidget(self.next_coin_lbl, 1)
        p_info.addLayout(gamif_row)

        p_lay.addLayout(p_info, 1)
        top_grid.addWidget(profile_card, 3)

        # Карточка стрика
        streak_card = QFrame()
        streak_card.setProperty("card", "true")
        s_lay = QVBoxLayout(streak_card)
        s_lay.setContentsMargins(20, 18, 20, 18)
        s_lay.setSpacing(6)

        s_title = QLabel("🔥  Серия учебных дней")
        s_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #475569;")
        self.streak_val_lbl = QLabel("0 дней")
        self.streak_val_lbl.setStyleSheet("font-size: 26px; font-weight: 800; color: #6229EE;")
        self.streak_best_lbl = QLabel("Лучшая серия: 0 дн.")
        self.streak_best_lbl.setProperty("role", "muted")
        self.review_alert_btn = QPushButton("🔁  Темы на повторение: 0")
        self.review_alert_btn.setProperty("btn", "soft")
        self.review_alert_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.review_alert_btn.clicked.connect(lambda: self.on_navigate("review"))

        s_lay.addWidget(s_title)
        s_lay.addWidget(self.streak_val_lbl)
        s_lay.addWidget(self.streak_best_lbl)
        s_lay.addStretch()
        s_lay.addWidget(self.review_alert_btn)
        top_grid.addWidget(streak_card, 2)

        root.addLayout(top_grid)

        # ---- Баннер статуса дня (рабочая суббота / праздник / выходной / завершение) ----
        self.day_banner = QFrame()
        self.day_banner.setObjectName("DayStatusBanner")
        b_lay = QHBoxLayout(self.day_banner)
        b_lay.setContentsMargins(16, 12, 16, 12)
        self.day_banner_lbl = QLabel("")
        self.day_banner_lbl.setWordWrap(True)
        b_lay.addWidget(self.day_banner_lbl)
        self.day_banner.hide()
        root.addWidget(self.day_banner)

        # ---- Секция «План на сегодня» ----
        plan_header = QHBoxLayout()
        self.plan_title_lbl = QLabel("План дня")
        self.plan_title_lbl.setProperty("role", "h2")
        self.plan_counter_lbl = QLabel("")
        self.plan_counter_lbl.setStyleSheet(
            "background: #EEF2FF; color: #4338CA; font-weight: 700; font-size: 12px;"
            "padding: 4px 12px; border-radius: 10px;"
        )
        plan_header.addWidget(self.plan_title_lbl)
        plan_header.addSpacing(8)
        plan_header.addWidget(self.plan_counter_lbl)
        plan_header.addStretch()
        root.addLayout(plan_header)

        self.plan_list_layout = QVBoxLayout()
        self.plan_list_layout.setSpacing(10)
        root.addLayout(self.plan_list_layout)
        root.addStretch()

    def refresh(self) -> None:
        profile = self.db.get_profile()
        stats = self.db.get_overall_stats(min_pass_score=self.db.get_review_threshold())
        now = self.db.get_now()
        today = now.date()
        day_info = self.db.get_day_info(today)

        nick = profile.get("nickname") or "Ученик 7 класса"
        wd_name = WEEKDAYS_FULL_RU[today.weekday()]
        self.greeting_lbl.setText(f"Привет, {nick}!")
        self.date_sub_lbl.setText(
            f"{wd_name}, {today.strftime('%d.%m.%Y')}  •  "
            f"Учебный период: {STUDY_START_DATE.strftime('%d.%m.%Y')} — {STUDY_END_DATE.strftime('%d.%m.%Y')}"
        )

        # Аватар
        av_pix = make_circular_pixmap(profile.get("avatar_path") or "", 70)
        if av_pix is not None:
            self.avatar_lbl.setPixmap(av_pix)
            self.avatar_lbl.setText("")
            self.avatar_lbl.setStyleSheet("border-radius: 35px; background: transparent;")
        else:
            self.avatar_lbl.setPixmap(QPixmap())
            initial = (nick.strip()[0] if nick.strip() else "7").upper()
            av_color = profile.get("avatar_color") or "#6229EE"
            self.avatar_lbl.setText(initial)
            self.avatar_lbl.setStyleSheet(
                f"background-color: {av_color}; color: #FFFFFF; font-size: 28px; "
                "font-weight: 800; border-radius: 35px;"
            )

        level = int(profile.get("level") or 1)
        xp = int(profile.get("xp") or 0)
        xp_in = int(profile.get("xp_in_level") or 0)
        xp_need = max(1, int(profile.get("xp_for_next") or 100))
        pct_lvl = int(profile.get("progress_pct") or profile.get("level_progress_pct") or 0)

        self.nick_lbl.setText(nick)
        self.level_badge.setText(f"Уровень {level} / 100")
        if level >= 100:
            self.xp_detail_lbl.setText(f"Всего опыта: {xp} XP  •  Максимальный уровень достигнут!")
        else:
            self.xp_detail_lbl.setText(f"Всего опыта: {xp} XP  •  До уровня {level + 1}: {xp_in} / {xp_need} XP")
        self.xp_bar.setValue(pct_lvl)

        self.course_progress_lbl.setText(
            f"Освоено тем: {stats['passed_topics']} из {stats['total_topics']} ({stats['progress_pct']}%)  •  "
            f"Средний балл: {stats['avg_score']:.2f}"
        )

        coins_bal = int(profile.get("coins") or 0)
        self.coins_summary_btn.setText(f"🪙 {coins_bal} монет")
        ach_list = self.db.get_achievements_status()
        ach_open = sum(1 for a in ach_list if a.get("unlocked"))
        self.ach_summary_btn.setText(f"🏆 Достижения: {ach_open}/{len(ach_list)}")
        next_rew = calculate_subtask_coin_reward(level, 1)
        self.next_coin_lbl.setText(f"Ставка: от +{next_rew['coins']} 🪙/задание")

        streak = int(profile.get("streak_days") or 0)
        best_streak = int(profile.get("best_streak") or 0)
        self.streak_val_lbl.setText(f"{streak} дн.")
        self.streak_best_lbl.setText(f"Лучшая серия: {best_streak} дн. (выходные и праздники РФ не сбрасывают серию)")
        rev_cnt = int(stats.get("review_topics") or 0)
        self.review_alert_btn.setText(f"🔁  Темы на повторение: {rev_cnt}")

        # Баннер статуса дня
        reason_kind = day_info.get("reason_kind", "study")
        if reason_kind == "working_weekend":
            self.day_banner.setStyleSheet(
                "QFrame#DayStatusBanner { background: #FEF3C7; border: 1px solid #F59E0B; border-radius: 14px; }"
            )
            self.day_banner_lbl.setStyleSheet("color: #92400E; font-weight: 700; font-size: 13px;")
            self.day_banner_lbl.setText(f"📅  {day_info['label']} — занятия идут по расписанию понедельника.")
            self.day_banner.show()
        elif not day_info.get("is_study_day"):
            self.day_banner.setStyleSheet(
                "QFrame#DayStatusBanner { background: #E0F2FE; border: 1px solid #38BDF8; border-radius: 14px; }"
            )
            self.day_banner_lbl.setStyleSheet("color: #075985; font-weight: 700; font-size: 13px;")
            self.day_banner_lbl.setText(f"🎉  Сегодня неучебный день: {day_info['label']}.")
            self.day_banner.show()
        else:
            self.day_banner.hide()

        # Список слотов на сегодня
        clear_layout(self.plan_list_layout)
        if not day_info.get("is_study_day"):
            self.plan_title_lbl.setText("План на сегодня")
            self.plan_counter_lbl.setText("Отдых")
            empty_card = QFrame()
            empty_card.setProperty("card", "true")
            ec_lay = QVBoxLayout(empty_card)
            ec_lay.setContentsMargins(24, 28, 24, 28)
            ec_lay.setSpacing(8)
            t_lbl = QLabel(f"Сегодня уроков нет — {day_info['label']}")
            t_lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #161926;")
            d_lbl = QLabel(
                "Можно спокойно отдохнуть, заглянуть в раздел «Темы для повторения» "
                "или посмотреть ближайшие учебные дни в недельном расписании."
            )
            d_lbl.setWordWrap(True)
            d_lbl.setProperty("role", "muted")
            ec_lay.addWidget(t_lbl)
            ec_lay.addWidget(d_lbl)
            self.plan_list_layout.addWidget(empty_card)
            return

        plan = self.db.ensure_daily_schedule(today, include_admin_comment=self.is_admin)
        plan_by_slot = {int(p["slot_number"]): p for p in plan}
        done_lessons = sum(1 for p in plan if int(p.get("completed") or 0) == 1)
        total_lessons = len(plan)
        self.plan_title_lbl.setText("План на сегодня (10:00 — 17:00)")
        self.plan_counter_lbl.setText(f"Выполнено уроков: {done_lessons} / {total_lessons}")

        cur_hm = now.strftime("%H:%M")

        for slot_meta in DAILY_SLOTS:
            slot_num = int(slot_meta["slot"])
            kind = slot_meta["kind"]
            start_s = slot_meta["start"]
            end_s = slot_meta["end"]
            is_now = start_s <= cur_hm < end_s

            if kind != "lesson":
                brk = QFrame()
                brk.setStyleSheet(
                    "QFrame { background: #F0F9FF; border: 1px solid #BAE6FD; border-radius: 14px; }"
                    if not is_now
                    else "QFrame { background: #E0F2FE; border: 2px solid #38BDF8; border-radius: 14px; }"
                )
                bl = QHBoxLayout(brk)
                bl.setContentsMargins(16, 10, 16, 10)
                time_lbl = QLabel(f"{start_s} – {end_s}")
                time_lbl.setFixedWidth(105)
                time_lbl.setStyleSheet("font-weight: 800; color: #0369A1; font-size: 13px;")
                icon_txt = "🍳" if kind == "breakfast" else "🍲"
                name_lbl = QLabel(f"{icon_txt}  {slot_meta['label']}")
                name_lbl.setStyleSheet("font-weight: 700; color: #0C4A6E; font-size: 13.5px;")
                bl.addWidget(time_lbl)
                bl.addWidget(name_lbl)
                bl.addStretch()
                if is_now:
                    now_badge = QLabel("Сейчас")
                    now_badge.setStyleSheet(
                        "background: #0284C7; color: #FFFFFF; font-size: 11px; font-weight: 800;"
                        "padding: 3px 10px; border-radius: 10px;"
                    )
                    bl.addWidget(now_badge)
                self.plan_list_layout.addWidget(brk)
                continue

            item = plan_by_slot.get(slot_num)
            if not item:
                continue

            card = self._build_lesson_card(item, start_s, end_s, is_now)
            self.plan_list_layout.addWidget(card)

    def _build_lesson_card(self, item: dict[str, Any], start_s: str, end_s: str, is_now: bool) -> QFrame:
        completed = int(item.get("completed") or 0) == 1
        is_review = int(item.get("is_review") or 0) == 1
        subj_color = item.get("subject_color") or "#6229EE"
        topic_id = item.get("topic_id")
        plan_id = int(item["id"])
        task_text = (item.get("task_text") or "").strip()
        sub_done = int(item.get("subtasks_done") or 0)
        sub_total = int(item.get("subtasks_total") or 0)
        admin_grade = item.get("admin_grade")

        card = ClickableFrame(on_click=lambda data=dict(item): self.on_open_lesson(data))
        border_col = "#6229EE" if is_now else ("#A7F3D0" if completed else "#E5E7F0")
        border_w = 2 if is_now else 1
        bg_col = "#F0FDF4" if completed else "#FFFFFF"
        card.setStyleSheet(
            f"ClickableFrame {{ background: {bg_col}; border: {border_w}px solid {border_col}; border-radius: 16px; }}"
            f"ClickableFrame:hover {{ border-color: #9267FE; }}"
        )

        row = QHBoxLayout(card)
        row.setContentsMargins(16, 14, 16, 14)
        row.setSpacing(14)

        # Цветная полоска предмета
        stripe = QFrame()
        stripe.setFixedWidth(5)
        stripe.setStyleSheet(f"background-color: {subj_color}; border-radius: 2px;")
        row.addWidget(stripe)

        # Время
        time_col = QVBoxLayout()
        time_col.setSpacing(2)
        t_lbl = QLabel(f"{start_s}\n{end_s}")
        t_lbl.setFixedWidth(64)
        t_lbl.setStyleSheet("font-size: 12.5px; font-weight: 800; color: #334155;")
        time_col.addWidget(t_lbl)
        if is_now:
            now_tag = QLabel("Идёт")
            now_tag.setStyleSheet(
                "background: #6229EE; color: #FFFFFF; font-size: 10px; font-weight: 800;"
                "padding: 2px 6px; border-radius: 6px;"
            )
            now_tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
            time_col.addWidget(now_tag)
        time_col.addStretch()
        row.addLayout(time_col)

        # Основной контент урока
        info_col = QVBoxLayout()
        info_col.setSpacing(4)

        top_badges = QHBoxLayout()
        top_badges.setSpacing(8)
        subj_lbl = QLabel(f"{item.get('subject_icon') or '📘'}  {item.get('subject_name') or ''}")
        subj_lbl.setStyleSheet(f"font-size: 13.5px; font-weight: 800; color: {subj_color};")
        top_badges.addWidget(subj_lbl)

        if is_review:
            rev_tag = QLabel("Повтор")
            rev_tag.setStyleSheet(
                "background: #FEF3C7; color: #B45309; font-size: 11px; font-weight: 800;"
                "padding: 2px 8px; border-radius: 8px;"
            )
            top_badges.addWidget(rev_tag)

        if task_text:
            task_tag = QLabel("📝 Задание")
            task_tag.setStyleSheet(
                "background: #EEF2FF; color: #4338CA; font-size: 11px; font-weight: 700;"
                "padding: 2px 8px; border-radius: 8px;"
            )
            top_badges.addWidget(task_tag)

        if sub_total > 0:
            sb_badge = QLabel(_format_subtasks_badge(sub_done, sub_total))
            sb_bg = "#DCFCE7" if sub_done >= sub_total else "#F1F5F9"
            sb_fg = "#15803D" if sub_done >= sub_total else "#334155"
            sb_badge.setStyleSheet(
                f"background: {sb_bg}; color: {sb_fg}; font-size: 11px; font-weight: 800;"
                "padding: 2px 8px; border-radius: 8px;"
            )
            top_badges.addWidget(sb_badge)

        top_badges.addStretch()
        info_col.addLayout(top_badges)

        topic_title = item.get("topic_title") or "Тема не назначена"
        topic_lbl = QLabel(topic_title)
        topic_lbl.setWordWrap(True)
        topic_lbl.setStyleSheet("font-size: 14.5px; font-weight: 700; color: #161926;")
        info_col.addWidget(topic_lbl)

        meta_parts: list[str] = []
        if item.get("textbook_title"):
            meta_parts.append(str(item["textbook_title"]))
        if item.get("topic_paragraphs"):
            meta_parts.append(str(item["topic_paragraphs"]))
        if meta_parts:
            meta_lbl = QLabel(" • ".join(meta_parts))
            meta_lbl.setWordWrap(True)
            meta_lbl.setStyleSheet("font-size: 12px; color: #64748B;")
            info_col.addWidget(meta_lbl)

        if task_text:
            preview = task_text if len(task_text) <= 120 else task_text[:117] + "..."
            preview_lbl = QLabel(f"Задание: {preview}")
            preview_lbl.setWordWrap(True)
            preview_lbl.setStyleSheet("font-size: 12px; color: #4338CA; font-weight: 600;")
            info_col.addWidget(preview_lbl)

        if self.is_admin:
            adm_comment = (item.get("admin_comment") or "").strip()
            if adm_comment:
                c_prev = adm_comment if len(adm_comment) <= 110 else adm_comment[:107] + "..."
                c_lbl = QLabel(f"🔒 Комментарий админа: {c_prev}")
                c_lbl.setWordWrap(True)
                c_lbl.setStyleSheet(
                    "font-size: 11.5px; color: #92400E; background: #FFFBEB; "
                    "border: 1px solid #FDE68A; border-radius: 7px; padding: 3px 8px; font-weight: 600;"
                )
                info_col.addWidget(c_lbl)

        row.addLayout(info_col, 1)

        # Кнопки и оценки справа
        act_col = QVBoxLayout()
        act_col.setSpacing(6)
        act_col.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        has_student_score = completed and item.get("score") is not None
        if has_student_score or admin_grade is not None:
            grades_row = QHBoxLayout()
            grades_row.setSpacing(6)
            if has_student_score:
                sc = int(item["score"])
                sc_lbl = QLabel(f"Оценка: {sc}")
                sc_lbl.setStyleSheet(score_badge_style(sc) + " padding: 4px 10px; border-radius: 10px; font-weight: 800;")
                sc_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                grades_row.addWidget(sc_lbl)
            if admin_grade is not None:
                ag = int(admin_grade)
                abg, afg, _ = score_palette(ag)
                ag_lbl = QLabel(f"Админ: {ag}")
                ag_lbl.setStyleSheet(
                    f"background: {abg}; color: {afg}; border: 1px solid {afg}; "
                    "padding: 3px 9px; border-radius: 10px; font-weight: 800;"
                )
                ag_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                grades_row.addWidget(ag_lbl)
            act_col.addLayout(grades_row)

        if self.is_admin:
            admin_btns = QHBoxLayout()
            admin_btns.setSpacing(6)
            if self.on_admin_edit_lesson is not None:
                ed_btn = QPushButton("✏ Задание")
                ed_btn.setProperty("btn", "soft")
                ed_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                ed_btn.clicked.connect(lambda _=False, data=dict(item): self.on_admin_edit_lesson(data))
                admin_btns.addWidget(ed_btn)
            if topic_id and self.on_admin_review_topic is not None:
                rev_btn = QPushButton("💬 Комментарий")
                rev_btn.setProperty("btn", "secondary")
                rev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                rev_btn.clicked.connect(lambda _=False, tid=topic_id: self.on_admin_review_topic(tid))
                admin_btns.addWidget(rev_btn)
            act_col.addLayout(admin_btns)
        else:
            tasks_btn = QPushButton("📋 Задания")
            tasks_btn.setProperty("btn", "soft")
            tasks_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            tasks_btn.clicked.connect(lambda _=False, data=dict(item): self.on_open_lesson(data))
            act_col.addWidget(tasks_btn)

            if topic_id:
                can_rate = (sub_total == 0) or (sub_done >= 1)
                rate_btn = QPushButton("Переоценить" if completed else "Завершить и оценить")
                rate_btn.setProperty("btn", "secondary" if completed else "primary")
                rate_btn.setEnabled(can_rate)
                if can_rate:
                    rate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                else:
                    rate_btn.setCursor(Qt.CursorShape.ForbiddenCursor)
                    rate_btn.setStyleSheet(
                        "QPushButton { background: #E2E8F0; color: #94A3B8; border: 1px solid #CBD5E1; "
                        "border-radius: 11px; padding: 8px 15px; font-weight: 600; font-size: 13px; }"
                    )
                    rate_btn.setToolTip(
                        "Сначала откройте «📋 Задания» и отметьте хотя бы одно выполненное задание."
                    )
                rate_btn.clicked.connect(lambda _=False, tid=topic_id, pid=plan_id: self.on_rate_topic(tid, pid))
                act_col.addWidget(rate_btn)

        row.addLayout(act_col)
        return card


class SubjectsScreen(QWidget):
    """Раздел «Предметы»: список всех предметов и тем с учебниками, параграфами, оценкой ученика и оценкой админа."""

    def __init__(
        self,
        db: StudyDatabase,
        on_rate_topic: Callable[[str, Optional[int]], None],
        on_admin_review_topic: Optional[Callable[[str], bool]] = None,
        on_admin_edit_topic: Optional[Callable[[Optional[str], Optional[str]], bool]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.on_rate_topic = on_rate_topic
        self.on_admin_review_topic = on_admin_review_topic
        self.on_admin_edit_topic = on_admin_edit_topic
        self.is_admin = False
        self._build_ui()

    def set_admin_mode(self, is_admin: bool) -> None:
        self.is_admin = bool(is_admin)
        self.add_topic_btn.setVisible(self.is_admin)
        self.table.setColumnHidden(7, not self.is_admin)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        top_hdr = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Предметы и программа 7 класса")
        title.setProperty("role", "h1")
        sub = QLabel(
            f"Полный список тем, учебников ФПУ и параграфов. "
            f"Период обучения: {STUDY_START_DATE.strftime('%d.%m.%Y')} — {STUDY_END_DATE.strftime('%d.%m.%Y')}."
        )
        sub.setProperty("role", "muted")
        title_col.addWidget(title)
        title_col.addWidget(sub)
        top_hdr.addLayout(title_col, 1)

        self.add_topic_btn = QPushButton("＋  Добавить тему")
        self.add_topic_btn.setProperty("btn", "primary")
        self.add_topic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_topic_btn.clicked.connect(self._on_add_topic)
        self.add_topic_btn.hide()
        top_hdr.addWidget(self.add_topic_btn)
        root.addLayout(top_hdr)

        # Панель фильтров
        filter_card = QFrame()
        filter_card.setProperty("card", "true")
        fl = QHBoxLayout(filter_card)
        fl.setContentsMargins(16, 12, 16, 12)
        fl.setSpacing(12)

        fl.addWidget(QLabel("Предмет:"))
        self.subj_combo = QComboBox()
        self.subj_combo.setMinimumWidth(210)
        self.subj_combo.currentIndexChanged.connect(self._reload_table)
        fl.addWidget(self.subj_combo)

        fl.addWidget(QLabel("Статус:"))
        self.status_combo = QComboBox()
        self.status_combo.addItem("Все статусы", "ALL")
        self.status_combo.addItem("Не начато", "not_started")
        self.status_combo.addItem("На повторении", "review")
        self.status_combo.addItem("Пройдено", "completed")
        self.status_combo.currentIndexChanged.connect(self._reload_table)
        fl.addWidget(self.status_combo)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Поиск по теме или параграфу...")
        self.search_edit.textChanged.connect(self._reload_table)
        fl.addWidget(self.search_edit, 1)

        root.addWidget(filter_card)

        # Таблица тем
        table_card = QFrame()
        table_card.setProperty("card", "true")
        tl = QVBoxLayout(table_card)
        tl.setContentsMargins(14, 14, 14, 14)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(
            [
                "Предмет",
                "№",
                "Тема",
                "Учебник и параграфы",
                "Статус",
                "Оценка",
                "Оценка адм.",
                "Комментарий адм.",
                "Действие",
            ]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(8, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnHidden(7, True)

        tl.addWidget(self.table)
        root.addWidget(table_card, 1)

    def _on_add_topic(self) -> None:
        if not self.is_admin or self.on_admin_edit_topic is None:
            return
        sid = self.subj_combo.currentData()
        default_sid = sid if sid and sid != "ALL" else None
        self.on_admin_edit_topic(None, default_sid)

    def refresh(self) -> None:
        current_sid = self.subj_combo.currentData()
        self.subj_combo.blockSignals(True)
        self.subj_combo.clear()
        self.subj_combo.addItem("Все предметы", "ALL")
        for s in self.db.get_subjects():
            self.subj_combo.addItem(f"{s.get('icon') or '📘'} {s['name']}", s["id"])
        if current_sid:
            idx = self.subj_combo.findData(current_sid)
            if idx >= 0:
                self.subj_combo.setCurrentIndex(idx)
        self.subj_combo.blockSignals(False)
        self._reload_table()

    def _reload_table(self) -> None:
        sid = self.subj_combo.currentData()
        status = self.status_combo.currentData()
        q = self.search_edit.text().strip()
        topics = self.db.get_topics(
            subject_id=sid,
            status=status,
            search=q,
            include_admin_comment=self.is_admin,
        )
        self.table.setColumnHidden(7, not self.is_admin)

        self.table.setRowCount(len(topics))
        status_map = {
            "not_started": ("Не начато", "#64748B"),
            "review": ("Повторение", "#D97706"),
            "completed": ("Пройдено", "#15803D"),
        }
        for row_idx, t in enumerate(topics):
            self.table.setRowHeight(row_idx, 46)

            s_item = QTableWidgetItem(f"{t.get('subject_icon') or ''} {t.get('subject_name') or ''}")
            s_item.setForeground(QBrush(QColor(t.get("subject_color") or "#161926")))
            self.table.setItem(row_idx, 0, s_item)

            num_item = QTableWidgetItem(str(t.get("order_index") or ""))
            num_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row_idx, 1, num_item)

            self.table.setItem(row_idx, 2, QTableWidgetItem(t.get("title") or ""))

            book_parts = [p for p in [t.get("textbook_title"), t.get("paragraphs")] if p]
            self.table.setItem(row_idx, 3, QTableWidgetItem(" • ".join(book_parts)))

            st_lbl, st_col = status_map.get(t.get("status") or "not_started", ("Не начато", "#64748B"))
            st_item = QTableWidgetItem(st_lbl)
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            st_item.setForeground(QBrush(QColor(st_col)))
            self.table.setItem(row_idx, 4, st_item)

            sc = t.get("last_score")
            sc_item = QTableWidgetItem("—" if sc is None else str(sc))
            sc_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if sc is not None:
                sc_item.setForeground(QBrush(_score_text_color(int(sc))))
            else:
                sc_item.setForeground(QBrush(QColor("#94A3B8")))
            self.table.setItem(row_idx, 5, sc_item)

            ag = t.get("admin_grade")
            ag_item = QTableWidgetItem("—" if ag is None else str(ag))
            ag_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if ag is not None:
                ag_item.setForeground(QBrush(_score_text_color(int(ag))))
                abg, _, _ = score_palette(int(ag))
                ag_item.setBackground(QBrush(QColor(abg)))
            else:
                ag_item.setForeground(QBrush(QColor("#94A3B8")))
            self.table.setItem(row_idx, 6, ag_item)

            comm_txt = (t.get("admin_comment") or "").strip() if self.is_admin else ""
            comm_item = QTableWidgetItem(comm_txt if comm_txt else "—")
            if comm_txt:
                comm_item.setToolTip(comm_txt)
                comm_item.setForeground(QBrush(QColor("#92400E")))
            else:
                comm_item.setForeground(QBrush(QColor("#94A3B8")))
            self.table.setItem(row_idx, 7, comm_item)

            btn_wrap = QWidget()
            bl = QHBoxLayout(btn_wrap)
            bl.setContentsMargins(4, 4, 4, 4)
            bl.setSpacing(5)
            if self.is_admin:
                if self.on_admin_review_topic is not None:
                    rev_btn = QPushButton("💬 Проверка")
                    rev_btn.setProperty("btn", "soft")
                    rev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    rev_btn.clicked.connect(lambda _=False, tid=t["id"]: self.on_admin_review_topic(tid))
                    bl.addWidget(rev_btn)
                if self.on_admin_edit_topic is not None:
                    ed_btn = QPushButton("✏")
                    ed_btn.setProperty("btn", "secondary")
                    ed_btn.setToolTip("Редактировать тему и задания по умолчанию")
                    ed_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    ed_btn.clicked.connect(lambda _=False, tid=t["id"]: self.on_admin_edit_topic(tid, None))
                    bl.addWidget(ed_btn)
            else:
                btn = QPushButton("Оценить" if sc is None else "Обновить")
                btn.setProperty("btn", "soft")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _=False, tid=t["id"]: self.on_rate_topic(tid, None))
                bl.addWidget(btn)
            self.table.setCellWidget(row_idx, 8, btn_wrap)


class ScheduleScreen(QWidget):
    """Раздел «Расписание»: недельная сетка уроков (Пн–Пт + рабочие субботы по календарю РФ), с отображением праздничных дней, причин отсутствия уроков и переходом в окно заданий."""

    def __init__(
        self,
        db: StudyDatabase,
        on_rate_topic: Callable[[str, Optional[int]], None],
        on_open_lesson: Callable[[dict[str, Any]], None],
        on_open_schedule_editor: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.on_rate_topic = on_rate_topic
        self.on_open_lesson = on_open_lesson
        self.on_open_schedule_editor = on_open_schedule_editor
        self.is_admin = False
        self.current_week_anchor: date = self.db.get_today()
        self._build_ui()

    def set_admin_mode(self, is_admin: bool) -> None:
        self.is_admin = bool(is_admin)
        self.edit_sched_btn.setVisible(self.is_admin and self.on_open_schedule_editor is not None)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Заголовок и навигация по неделям
        top_row = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Расписание занятий")
        title.setProperty("role", "h1")
        self.period_lbl = QLabel(
            f"Учебный период: {STUDY_START_DATE.strftime('%d.%m.%Y')} — {STUDY_END_DATE.strftime('%d.%m.%Y')} "
            "(с учётом производственного календаря РФ и всех праздников)"
        )
        self.period_lbl.setProperty("role", "muted")
        title_col.addWidget(title)
        title_col.addWidget(self.period_lbl)
        top_row.addLayout(title_col)
        top_row.addStretch()

        self.prev_btn = QPushButton("← Пред. неделя")
        self.prev_btn.setProperty("btn", "secondary")
        self.prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prev_btn.clicked.connect(lambda: self._shift_week(-7))

        self.today_btn = QPushButton("Текущая неделя")
        self.today_btn.setProperty("btn", "primary")
        self.today_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.today_btn.clicked.connect(self._go_current_week)

        self.next_btn = QPushButton("След. неделя →")
        self.next_btn.setProperty("btn", "secondary")
        self.next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.next_btn.clicked.connect(lambda: self._shift_week(7))

        self.edit_sched_btn = QPushButton("⚙ Редактор расписания")
        self.edit_sched_btn.setProperty("btn", "soft")
        self.edit_sched_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_sched_btn.clicked.connect(
            lambda: self.on_open_schedule_editor() if self.on_open_schedule_editor else None
        )
        self.edit_sched_btn.hide()

        top_row.addWidget(self.edit_sched_btn)
        top_row.addWidget(self.prev_btn)
        top_row.addWidget(self.today_btn)
        top_row.addWidget(self.next_btn)
        root.addLayout(top_row)

        # Подзаголовок недели
        self.week_range_lbl = QLabel("")
        self.week_range_lbl.setStyleSheet("font-size: 14px; font-weight: 800; color: #4338CA;")
        root.addWidget(self.week_range_lbl)

        # Прокручиваемая сетка дней недели
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        root.addWidget(scroll, 1)

        self.grid_host = QWidget()
        self.grid_host.setObjectName("ScrollContent")
        self.grid_layout = QHBoxLayout(self.grid_host)
        self.grid_layout.setContentsMargins(0, 4, 0, 12)
        self.grid_layout.setSpacing(12)
        scroll.setWidget(self.grid_host)

    def _shift_week(self, delta_days: int) -> None:
        self.current_week_anchor = self.current_week_anchor + timedelta(days=delta_days)
        self.refresh()

    def _go_current_week(self) -> None:
        today = self.db.get_today()
        if today < STUDY_START_DATE:
            self.current_week_anchor = STUDY_START_DATE
        elif today > STUDY_END_DATE:
            self.current_week_anchor = STUDY_END_DATE
        else:
            self.current_week_anchor = today
        self.refresh()

    def refresh(self) -> None:
        week_data = self.db.get_week_schedule(
            self.current_week_anchor,
            include_admin_comment=self.is_admin,
        )
        days = sorted(week_data.keys())
        if not days:
            return

        first_day, last_day = days[0], days[-1]
        extra_note = "  •  включая рабочую субботу (перенос по календарю РФ)" if len(days) > 5 else ""
        self.week_range_lbl.setText(
            f"Неделя: {first_day.strftime('%d.%m.%Y')} — {last_day.strftime('%d.%m.%Y')}{extra_note}"
        )

        clear_layout(self.grid_layout)
        today = self.db.get_today()

        for day_date in days:
            day_col_card = self._build_day_column(day_date, week_data[day_date], is_today=(day_date == today))
            self.grid_layout.addWidget(day_col_card, 1)

    def _build_day_column(self, day_date: date, plan: list[dict[str, Any]], is_today: bool) -> QFrame:
        day_info = self.db.get_day_info(day_date)
        is_study = bool(day_info["is_study_day"])
        reason_kind = day_info.get("reason_kind", "study")

        col_frame = QFrame()
        if is_today:
            col_frame.setStyleSheet(
                "QFrame { background: #FFFFFF; border: 2px solid #6229EE; border-radius: 16px; }"
            )
        elif reason_kind == "working_weekend":
            col_frame.setStyleSheet(
                "QFrame { background: #FFFBEB; border: 1.5px solid #F59E0B; border-radius: 16px; }"
            )
        elif not is_study:
            col_frame.setStyleSheet(
                "QFrame { background: #F8FAFC; border: 1px dashed #CBD5E1; border-radius: 16px; }"
            )
        else:
            col_frame.setProperty("card", "true")

        col_frame.setMinimumWidth(205)
        lay = QVBoxLayout(col_frame)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        # Шапка колонки дня
        wd_idx = day_date.weekday()
        wd_title = WEEKDAYS_FULL_RU[wd_idx]
        hdr_row = QHBoxLayout()
        hdr_lbl = QLabel(f"{wd_title}\n{day_date.strftime('%d.%m.%Y')}")
        hdr_lbl.setStyleSheet(
            "font-size: 13.5px; font-weight: 800; color: #6229EE;"
            if is_today
            else "font-size: 13.5px; font-weight: 800; color: #161926;"
        )
        hdr_row.addWidget(hdr_lbl)
        hdr_row.addStretch()
        if is_today:
            t_badge = QLabel("Сегодня")
            t_badge.setStyleSheet(
                "background: #6229EE; color: #FFFFFF; font-size: 10.5px; font-weight: 800;"
                "padding: 3px 8px; border-radius: 8px;"
            )
            hdr_row.addWidget(t_badge)
        elif reason_kind == "working_weekend":
            w_badge = QLabel("Перенос")
            w_badge.setStyleSheet(
                "background: #FEF3C7; color: #B45309; font-size: 10.5px; font-weight: 800;"
                "padding: 3px 8px; border-radius: 8px;"
            )
            hdr_row.addWidget(w_badge)
        lay.addLayout(hdr_row)

        if reason_kind == "working_weekend":
            note = QLabel(day_info["label"])
            note.setWordWrap(True)
            note.setStyleSheet("font-size: 11px; color: #92400E; font-weight: 600;")
            lay.addWidget(note)

        if not is_study:
            holiday_box = QFrame()
            holiday_box.setStyleSheet(
                "QFrame { background: #E0F2FE; border: 1px solid #7DD3FC; border-radius: 12px; }"
                if reason_kind == "holiday"
                else "QFrame { background: #F1F5F9; border: 1px solid #E2E8F0; border-radius: 12px; }"
            )
            hl = QVBoxLayout(holiday_box)
            hl.setContentsMargins(10, 14, 10, 14)
            hl.setSpacing(4)
            icon_lbl = QLabel("🎉 Праздничный день" if reason_kind == "holiday" else "📌 Неучебный день")
            icon_lbl.setStyleSheet(
                "font-size: 12px; font-weight: 800; color: #0369A1;"
                if reason_kind == "holiday"
                else "font-size: 12px; font-weight: 800; color: #475569;"
            )
            reason_lbl = QLabel(day_info["label"])
            reason_lbl.setWordWrap(True)
            reason_lbl.setStyleSheet("font-size: 12px; color: #334155;")
            hl.addWidget(icon_lbl)
            hl.addWidget(reason_lbl)
            lay.addWidget(holiday_box)
            lay.addStretch()
            return col_frame

        plan_by_slot = {int(p["slot_number"]): p for p in plan}
        for slot_meta in DAILY_SLOTS:
            slot_num = int(slot_meta["slot"])
            kind = slot_meta["kind"]
            start_s = slot_meta["start"]
            end_s = slot_meta["end"]

            if kind != "lesson":
                brk = QLabel(f"{start_s}–{end_s}  •  {slot_meta['label']}")
                brk.setStyleSheet(
                    "background: #F0F9FF; color: #0369A1; font-size: 11px; font-weight: 700;"
                    "padding: 5px 8px; border-radius: 8px;"
                )
                lay.addWidget(brk)
                continue

            item = plan_by_slot.get(slot_num)
            if not item:
                continue

            completed = int(item.get("completed") or 0) == 1
            is_review = int(item.get("is_review") or 0) == 1
            subj_color = item.get("subject_color") or "#6229EE"
            task_text = (item.get("task_text") or "").strip()
            sub_done = int(item.get("subtasks_done") or 0)
            sub_total = int(item.get("subtasks_total") or 0)
            admin_grade = item.get("admin_grade")

            slot_card = ClickableFrame(on_click=lambda data=dict(item): self.on_open_lesson(data))
            bg = "#F0FDF4" if completed else "#F8FAFE"
            border = "#86EFAC" if completed else "#E2E8F0"
            slot_card.setStyleSheet(
                f"ClickableFrame {{ background: {bg}; border: 1px solid {border}; border-left: 4px solid {subj_color}; border-radius: 10px; }}"
                f"ClickableFrame:hover {{ border-color: #9267FE; background: #FFFFFF; }}"
            )
            sl = QVBoxLayout(slot_card)
            sl.setContentsMargins(9, 7, 9, 7)
            sl.setSpacing(3)

            top_line = QHBoxLayout()
            t_lbl = QLabel(f"{start_s}–{end_s}")
            t_lbl.setStyleSheet("font-size: 10.5px; font-weight: 700; color: #64748B;")
            top_line.addWidget(t_lbl)
            top_line.addStretch()

            if is_review:
                r_tag = QLabel("Повтор")
                r_tag.setStyleSheet(
                    "background: #FEF3C7; color: #B45309; font-size: 9.5px; font-weight: 800;"
                    "padding: 1px 6px; border-radius: 6px;"
                )
                top_line.addWidget(r_tag)
            if completed and item.get("score") is not None:
                sc_val = int(item["score"])
                sc_tag = QLabel(f"★ {sc_val}")
                sc_tag.setStyleSheet(score_badge_style(sc_val) + " font-size: 10px; padding: 1px 6px; border-radius: 6px;")
                top_line.addWidget(sc_tag)
            if admin_grade is not None:
                ag_val = int(admin_grade)
                abg, afg, _ = score_palette(ag_val)
                ag_tag = QLabel(f"Адм: {ag_val}")
                ag_tag.setStyleSheet(
                    f"background: {abg}; color: {afg}; border: 1px solid {afg}; "
                    "font-size: 9.5px; font-weight: 800; padding: 0px 5px; border-radius: 6px;"
                )
                top_line.addWidget(ag_tag)
            sl.addLayout(top_line)

            s_lbl = QLabel(item.get("subject_short") or item.get("subject_name") or "")
            s_lbl.setStyleSheet(f"font-size: 12px; font-weight: 800; color: {subj_color};")
            sl.addWidget(s_lbl)

            topic_lbl = QLabel(item.get("topic_title") or "Тема не назначена")
            topic_lbl.setWordWrap(True)
            topic_lbl.setStyleSheet("font-size: 11.5px; color: #161926; font-weight: 600;")
            sl.addWidget(topic_lbl)

            adm_comm = (item.get("admin_comment") or "").strip() if self.is_admin else ""
            if task_text or sub_total > 0 or adm_comm:
                meta_row = QHBoxLayout()
                meta_row.setSpacing(5)
                if task_text:
                    tk_lbl = QLabel("📝 Задание")
                    tk_lbl.setStyleSheet("font-size: 10px; color: #4338CA; font-weight: 700;")
                    meta_row.addWidget(tk_lbl)
                if sub_total > 0:
                    sb_lbl = QLabel(_format_subtasks_badge(sub_done, sub_total))
                    sb_lbl.setStyleSheet(
                        "font-size: 10px; font-weight: 800; color: #15803D;"
                        if sub_done >= sub_total
                        else "font-size: 10px; font-weight: 700; color: #475569;"
                    )
                    meta_row.addWidget(sb_lbl)
                if adm_comm:
                    cm_lbl = QLabel("💬 Коммент.")
                    cm_lbl.setToolTip(adm_comm)
                    cm_lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #92400E;")
                    meta_row.addWidget(cm_lbl)
                meta_row.addStretch()
                sl.addLayout(meta_row)

            lay.addWidget(slot_card)

        lay.addStretch()
        return col_frame


class ReviewScreen(QWidget):
    """Раздел «Темы для повторения»: темы с оценками ниже порога или оценкой администратора 1–2."""

    def __init__(
        self,
        db: StudyDatabase,
        on_rate_topic: Callable[[str, Optional[int]], None],
        on_admin_review_topic: Optional[Callable[[str], bool]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.on_rate_topic = on_rate_topic
        self.on_admin_review_topic = on_admin_review_topic
        self.is_admin = False
        self._build_ui()

    def set_admin_mode(self, is_admin: bool) -> None:
        self.is_admin = bool(is_admin)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        hdr_row = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(2)
        title = QLabel("Темы для повторения")
        title.setProperty("role", "h1")
        self.sub_lbl = QLabel("")
        self.sub_lbl.setProperty("role", "muted")
        self.sub_lbl.setWordWrap(True)
        col.addWidget(title)
        col.addWidget(self.sub_lbl)
        hdr_row.addLayout(col, 1)

        hdr_row.addWidget(QLabel("Предмет:"))
        self.subj_combo = QComboBox()
        self.subj_combo.setMinimumWidth(210)
        self.subj_combo.currentIndexChanged.connect(self._reload_list)
        hdr_row.addWidget(self.subj_combo)
        root.addLayout(hdr_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        root.addWidget(scroll, 1)

        container = QWidget()
        container.setObjectName("ScrollContent")
        self.list_layout = QVBoxLayout(container)
        self.list_layout.setContentsMargins(0, 4, 0, 12)
        self.list_layout.setSpacing(10)
        scroll.setWidget(container)

    def refresh(self) -> None:
        threshold = self.db.get_review_threshold()
        self.sub_lbl.setText(
            f"Сюда попадают темы с оценкой ученика ниже {threshold}, а также темы с оценкой администратора 1 или 2. "
            "Они автоматически приоритетно ставятся на повторение."
        )
        cur_sid = self.subj_combo.currentData()
        self.subj_combo.blockSignals(True)
        self.subj_combo.clear()
        self.subj_combo.addItem("Все предметы", "ALL")
        for s in self.db.get_subjects():
            self.subj_combo.addItem(f"{s.get('icon') or '📘'} {s['name']}", s["id"])
        if cur_sid:
            idx = self.subj_combo.findData(cur_sid)
            if idx >= 0:
                self.subj_combo.setCurrentIndex(idx)
        self.subj_combo.blockSignals(False)
        self._reload_list()

    def _reload_list(self) -> None:
        clear_layout(self.list_layout)
        sid = self.subj_combo.currentData()
        topics = self.db.get_review_topics(subject_id=sid, include_admin_comment=self.is_admin)

        if not topics:
            empty = QFrame()
            empty.setProperty("card", "true")
            el = QVBoxLayout(empty)
            el.setContentsMargins(24, 30, 24, 30)
            t = QLabel("Отлично! Тем на срочном повторении сейчас нет 🎉")
            t.setStyleSheet("font-size: 16px; font-weight: 800; color: #15803D;")
            d = QLabel("Все оценённые темы усвоены выше порога повторения.")
            d.setProperty("role", "muted")
            el.addWidget(t)
            el.addWidget(d)
            self.list_layout.addWidget(empty)
            self.list_layout.addStretch()
            return

        for t in topics:
            card = QFrame()
            card.setProperty("card", "true")
            row = QHBoxLayout(card)
            row.setContentsMargins(16, 14, 16, 14)
            row.setSpacing(14)

            stripe = QFrame()
            stripe.setFixedWidth(5)
            stripe.setStyleSheet(f"background: {t.get('subject_color') or '#F59E0B'}; border-radius: 2px;")
            row.addWidget(stripe)

            info = QVBoxLayout()
            info.setSpacing(4)
            s_lbl = QLabel(f"{t.get('subject_icon') or '📘'}  {t.get('subject_name') or ''}")
            s_lbl.setStyleSheet(f"font-size: 13px; font-weight: 800; color: {t.get('subject_color') or '#6229EE'};")
            t_lbl = QLabel(t.get("title") or "")
            t_lbl.setWordWrap(True)
            t_lbl.setStyleSheet("font-size: 14.5px; font-weight: 700; color: #161926;")
            meta = " • ".join([p for p in [t.get("textbook_title"), t.get("paragraphs")] if p])
            m_lbl = QLabel(meta)
            m_lbl.setWordWrap(True)
            m_lbl.setProperty("role", "muted")

            info.addWidget(s_lbl)
            info.addWidget(t_lbl)
            if meta:
                info.addWidget(m_lbl)
            if self.is_admin:
                adm_comm = (t.get("admin_comment") or "").strip()
                if adm_comm:
                    c_lbl = QLabel(f"🔒 Комментарий админа: {adm_comm}")
                    c_lbl.setWordWrap(True)
                    c_lbl.setStyleSheet(
                        "font-size: 12px; color: #92400E; background: #FFFBEB; "
                        "border: 1px solid #FDE68A; border-radius: 8px; padding: 4px 8px; font-weight: 600;"
                    )
                    info.addWidget(c_lbl)
            row.addLayout(info, 1)

            sc = t.get("last_score")
            if sc is not None:
                sc_lbl = QLabel(f"Оценка: {sc}")
                sc_lbl.setStyleSheet(score_badge_style(int(sc)) + " padding: 5px 12px; border-radius: 10px; font-weight: 800;")
                row.addWidget(sc_lbl)

            ag = t.get("admin_grade")
            if ag is not None:
                abg, afg, _ = score_palette(int(ag))
                ag_lbl = QLabel(f"Админ: {int(ag)}")
                ag_lbl.setStyleSheet(
                    f"background: {abg}; color: {afg}; border: 1px solid {afg}; "
                    "padding: 4px 11px; border-radius: 10px; font-weight: 800;"
                )
                row.addWidget(ag_lbl)

            if self.is_admin:
                if self.on_admin_review_topic is not None:
                    btn = QPushButton("💬 Оценка / комментарий")
                    btn.setProperty("btn", "soft")
                    btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn.clicked.connect(lambda _=False, tid=t["id"]: self.on_admin_review_topic(tid))
                    row.addWidget(btn)
            else:
                btn = QPushButton("Повторить и оценить")
                btn.setProperty("btn", "primary")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _=False, tid=t["id"]: self.on_rate_topic(tid, None))
                row.addWidget(btn)

            self.list_layout.addWidget(card)

        self.list_layout.addStretch()


class CompletedScreen(QWidget):
    """Раздел «Пройденные темы»: таблица пройденных тем с оценкой ученика, оценкой админа и подзадачами."""

    def __init__(
        self,
        db: StudyDatabase,
        on_rate_topic: Callable[[str, Optional[int]], None],
        on_admin_review_topic: Optional[Callable[[str], bool]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.on_rate_topic = on_rate_topic
        self.on_admin_review_topic = on_admin_review_topic
        self.is_admin = False
        self._build_ui()

    def set_admin_mode(self, is_admin: bool) -> None:
        self.is_admin = bool(is_admin)
        self.table.setColumnHidden(7, not self.is_admin)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        title = QLabel("Пройденные темы")
        title.setProperty("role", "h1")
        root.addWidget(title)

        filter_card = QFrame()
        filter_card.setProperty("card", "true")
        fl = QHBoxLayout(filter_card)
        fl.setContentsMargins(16, 12, 16, 12)
        fl.setSpacing(12)

        fl.addWidget(QLabel("Предмет:"))
        self.subj_combo = QComboBox()
        self.subj_combo.setMinimumWidth(190)
        self.subj_combo.currentIndexChanged.connect(self._reload_table)
        fl.addWidget(self.subj_combo)

        fl.addWidget(QLabel("Оценка от:"))
        self.min_score_combo = QComboBox()
        self.min_score_combo.addItem("От 3 (зачёт)", 3)
        self.min_score_combo.addItem("От 4 (хорошо)", 4)
        self.min_score_combo.addItem("Только 5 (отлично)", 5)
        self.min_score_combo.addItem("Все оценки (1–5)", 1)
        self.min_score_combo.currentIndexChanged.connect(self._reload_table)
        fl.addWidget(self.min_score_combo)

        fl.addWidget(QLabel("Период:"))
        self.days_combo = QComboBox()
        self.days_combo.addItem("За всё время", 0)
        self.days_combo.addItem("За 7 дней", 7)
        self.days_combo.addItem("За 30 дней", 30)
        self.days_combo.currentIndexChanged.connect(self._reload_table)
        fl.addWidget(self.days_combo)

        fl.addStretch()
        self.count_lbl = QLabel("Всего: 0")
        self.count_lbl.setStyleSheet("font-weight: 800; color: #4338CA;")
        fl.addWidget(self.count_lbl)
        root.addWidget(filter_card)

        table_card = QFrame()
        table_card.setProperty("card", "true")
        tl = QVBoxLayout(table_card)
        tl.setContentsMargins(14, 14, 14, 14)

        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(
            [
                "Дата",
                "Предмет",
                "Тема",
                "Оценка",
                "Оценка адм.",
                "Подзадачи",
                "Попыток",
                "Комментарий адм.",
                "Действие",
            ]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)

        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(8, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnHidden(7, True)

        tl.addWidget(self.table)
        root.addWidget(table_card, 1)

    def refresh(self) -> None:
        cur_sid = self.subj_combo.currentData()
        self.subj_combo.blockSignals(True)
        self.subj_combo.clear()
        self.subj_combo.addItem("Все предметы", "ALL")
        for s in self.db.get_subjects():
            self.subj_combo.addItem(f"{s.get('icon') or '📘'} {s['name']}", s["id"])
        if cur_sid:
            idx = self.subj_combo.findData(cur_sid)
            if idx >= 0:
                self.subj_combo.setCurrentIndex(idx)
        self.subj_combo.blockSignals(False)
        self._reload_table()

    def _reload_table(self) -> None:
        sid = self.subj_combo.currentData()
        min_sc = int(self.min_score_combo.currentData() or 3)
        days = int(self.days_combo.currentData() or 0)
        rows = self.db.get_completed_topics(
            subject_id=sid,
            min_score=min_sc,
            days_filter=days if days > 0 else None,
            include_admin_comment=self.is_admin,
        )
        self.table.setColumnHidden(7, not self.is_admin)
        self.count_lbl.setText(f"Найдено тем: {len(rows)}")
        self.table.setRowCount(len(rows))

        for i, r in enumerate(rows):
            self.table.setRowHeight(i, 46)
            dt_str = (r.get("completed_at") or "—")[:16]
            self.table.setItem(i, 0, QTableWidgetItem(dt_str))

            s_item = QTableWidgetItem(f"{r.get('subject_icon') or ''} {r.get('subject_name') or ''}")
            s_item.setForeground(QBrush(QColor(r.get("subject_color") or "#161926")))
            self.table.setItem(i, 1, s_item)

            self.table.setItem(i, 2, QTableWidgetItem(r.get("title") or ""))

            sc = int(r.get("last_score") or 0)
            sc_item = QTableWidgetItem(str(sc))
            sc_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            sc_item.setForeground(QBrush(_score_text_color(sc)))
            self.table.setItem(i, 3, sc_item)

            ag = r.get("admin_grade")
            ag_item = QTableWidgetItem("—" if ag is None else str(int(ag)))
            ag_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if ag is not None:
                ag_item.setForeground(QBrush(_score_text_color(int(ag))))
                abg, _, _ = score_palette(int(ag))
                ag_item.setBackground(QBrush(QColor(abg)))
            else:
                ag_item.setForeground(QBrush(QColor("#94A3B8")))
            self.table.setItem(i, 4, ag_item)

            sub_done = int(r.get("subtasks_done") or 0)
            sub_total = int(r.get("subtasks_total") or 0)
            sub_txt = "—" if sub_total == 0 else f"✓ {sub_done} / {sub_total}"
            sub_item = QTableWidgetItem(sub_txt)
            sub_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if sub_total > 0:
                sub_item.setForeground(QBrush(QColor("#15803D" if sub_done >= sub_total else "#334155")))
            self.table.setItem(i, 5, sub_item)

            att_item = QTableWidgetItem(str(int(r.get("attempts") or 0)))
            att_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(i, 6, att_item)

            comm_txt = (r.get("admin_comment") or "").strip() if self.is_admin else ""
            comm_item = QTableWidgetItem(comm_txt if comm_txt else "—")
            if comm_txt:
                comm_item.setToolTip(comm_txt)
                comm_item.setForeground(QBrush(QColor("#92400E")))
            else:
                comm_item.setForeground(QBrush(QColor("#94A3B8")))
            self.table.setItem(i, 7, comm_item)

            wrap = QWidget()
            wl = QHBoxLayout(wrap)
            wl.setContentsMargins(4, 4, 4, 4)
            if self.is_admin:
                if self.on_admin_review_topic is not None:
                    btn = QPushButton("💬 Проверка")
                    btn.setProperty("btn", "soft")
                    btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn.clicked.connect(lambda _=False, tid=r["id"]: self.on_admin_review_topic(tid))
                    wl.addWidget(btn)
            else:
                btn = QPushButton("Переоценить")
                btn.setProperty("btn", "soft")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _=False, tid=r["id"]: self.on_rate_topic(tid, None))
                wl.addWidget(btn)
            self.table.setCellWidget(i, 8, wrap)


class ProgressScreen(QWidget):
    """Раздел «Прогресс»: общая статистика и карточки прогресса по каждому предмету с фильтром проходного балла."""

    def __init__(self, db: StudyDatabase, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.db = db
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        container = QWidget()
        container.setObjectName("ScrollContent")
        scroll.setWidget(container)

        root = QVBoxLayout(container)
        root.setContentsMargins(24, 20, 24, 24)
        root.setSpacing(16)

        hdr = QHBoxLayout()
        col = QVBoxLayout()
        title = QLabel("Прогресс обучения")
        title.setProperty("role", "h1")
        sub = QLabel(
            f"Освоение программы 7 класса за период "
            f"{STUDY_START_DATE.strftime('%d.%m.%Y')} — {STUDY_END_DATE.strftime('%d.%m.%Y')}"
        )
        sub.setProperty("role", "muted")
        col.addWidget(title)
        col.addWidget(sub)
        hdr.addLayout(col)
        hdr.addStretch()

        hdr.addWidget(QLabel("Засчитывать темы с оценкой от:"))
        self.pass_combo = QComboBox()
        self.pass_combo.addItem("3 и выше", 3)
        self.pass_combo.addItem("4 и выше", 4)
        self.pass_combo.addItem("Только 5", 5)
        self.pass_combo.currentIndexChanged.connect(self.refresh)
        hdr.addWidget(self.pass_combo)
        root.addLayout(hdr)

        # Сводные KPI
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(14)
        self.kpi_total = self._make_kpi_card("Освоено тем", "0 / 0", "#6229EE")
        self.kpi_pct = self._make_kpi_card("Общий прогресс", "0%", "#0284C7")
        self.kpi_avg = self._make_kpi_card("Средний балл", "0.00", "#15803D")
        self.kpi_review = self._make_kpi_card("На повторении", "0", "#D97706")
        for c, _ in (self.kpi_total, self.kpi_pct, self.kpi_avg, self.kpi_review):
            kpi_row.addWidget(c, 1)
        root.addLayout(kpi_row)

        # Сетка карточек предметов
        self.subj_grid = QGridLayout()
        self.subj_grid.setSpacing(14)
        root.addLayout(self.subj_grid)
        root.addStretch()

    def _make_kpi_card(self, title: str, val: str, color: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setProperty("card", "true")
        l = QVBoxLayout(card)
        l.setContentsMargins(18, 14, 18, 14)
        l.setSpacing(4)
        t = QLabel(title)
        t.setProperty("role", "muted")
        v = QLabel(val)
        v.setStyleSheet(f"font-size: 24px; font-weight: 800; color: {color};")
        l.addWidget(t)
        l.addWidget(v)
        return card, v

    def refresh(self) -> None:
        min_pass = int(self.pass_combo.currentData() or 3)
        overall = self.db.get_overall_stats(min_pass_score=min_pass)
        self.kpi_total[1].setText(f"{overall['passed_topics']} / {overall['total_topics']}")
        self.kpi_pct[1].setText(f"{overall['progress_pct']}%")
        self.kpi_avg[1].setText(f"{overall['avg_score']:.2f}")
        self.kpi_review[1].setText(str(overall["review_topics"]))

        clear_layout(self.subj_grid)
        subj_stats = self.db.get_subject_stats(min_pass_score=min_pass)
        for idx, s in enumerate(subj_stats):
            card = QFrame()
            card.setProperty("card", "true")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(16, 14, 16, 14)
            cl.setSpacing(8)

            top = QHBoxLayout()
            name_lbl = QLabel(f"{s.get('icon') or '📘'}  {s['name']}")
            name_lbl.setStyleSheet(f"font-size: 14px; font-weight: 800; color: {s.get('color') or '#161926'};")
            pct_lbl = QLabel(f"{s['progress_pct']}%")
            pct_lbl.setStyleSheet("font-size: 14px; font-weight: 800; color: #161926;")
            top.addWidget(name_lbl)
            top.addStretch()
            top.addWidget(pct_lbl)
            cl.addLayout(top)

            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(round(s["progress_pct"])))
            bar.setTextVisible(False)
            bar.setFixedHeight(9)
            cl.addWidget(bar)

            meta = QLabel(
                f"Освоено: {s['passed_topics']} / {s['total_topics']}  •  "
                f"Повтор: {s['review_topics']}  •  "
                f"Ср. балл: {s['avg_score']:.2f}"
            )
            meta.setProperty("role", "muted")
            cl.addWidget(meta)

            self.subj_grid.addWidget(card, idx // 2, idx % 2)
