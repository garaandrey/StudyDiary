# -*- coding: utf-8 -*-
"""
Экраны и диалоги геймификации и персонализации:
- ShopScreen: Магазин купонов Wildberries (250–7000 ₽) и Genshin Impact (300–4000 самоцветов),
  список купленных сертификатов и история монет
- AchievementsScreen: Достижения в стиле аниме «Доктор Стоун» (персонаж — доктор Ксено)
- PersonalizationDialog: Загрузка и настройка фонового изображения для всего приложения
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from database import StudyDatabase, calculate_subtask_coin_reward, get_backgrounds_dir


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class ShopScreen(QWidget):
    """
    Магазин наград за внутренние монеты:
    - Купоны Wildberries (250 — 7000 ₽)
    - Купоны Genshin Impact (300 — 4000 самоцветов)
    - Вкладка «Мои купоны» с кодами и статусом использования
    - Вкладка «История монет» + памятка по прогрессивной шкале начисления
    """

    def __init__(
        self,
        db: StudyDatabase,
        on_balance_changed: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.on_balance_changed = on_balance_changed
        self.is_admin = False
        self._build_ui()

    def set_admin_mode(self, is_admin: bool) -> None:
        self.is_admin = bool(is_admin)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(14)

        # ---- Верхний баннер магазина ----
        banner = QFrame()
        banner.setProperty("shopbanner", "true")
        b_lay = QHBoxLayout(banner)
        b_lay.setContentsMargins(22, 18, 22, 18)
        b_lay.setSpacing(16)

        left_col = QVBoxLayout()
        left_col.setSpacing(4)
        title = QLabel("🛒  Магазин наград")
        title.setStyleSheet("font-size: 22px; font-weight: 800; color: #FFFFFF;")
        self.banner_sub_lbl = QLabel(
            "Выполняй учебные задания, копи монеты по прогрессивной шкале и обменивай их "
            "на купоны Wildberries (250–7 000 ₽) и самоцветы Genshin Impact (300–4 000 ✦)."
        )
        self.banner_sub_lbl.setWordWrap(True)
        self.banner_sub_lbl.setStyleSheet("font-size: 12.5px; color: #E0E7FF;")
        self.rate_hint_lbl = QLabel("")
        self.rate_hint_lbl.setWordWrap(True)
        self.rate_hint_lbl.setStyleSheet("font-size: 12px; color: #FDE68A; font-weight: 600;")
        left_col.addWidget(title)
        left_col.addWidget(self.banner_sub_lbl)
        left_col.addWidget(self.rate_hint_lbl)
        b_lay.addLayout(left_col, 1)

        bal_box = QFrame()
        bal_box.setStyleSheet(
            "QFrame { background: rgba(255, 255, 255, 0.14); border: 1px solid rgba(255, 255, 255, 0.30); "
            "border-radius: 14px; }"
        )
        bb_lay = QVBoxLayout(bal_box)
        bb_lay.setContentsMargins(18, 12, 18, 12)
        bb_lay.setSpacing(2)
        bb_cap = QLabel("ТВОЙ БАЛАНС")
        bb_cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bb_cap.setStyleSheet("font-size: 10.5px; font-weight: 700; color: #E0E7FF;")
        self.balance_val_lbl = QLabel("0 🪙")
        self.balance_val_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.balance_val_lbl.setStyleSheet("font-size: 24px; font-weight: 800; color: #FDE68A;")
        self.earned_lbl = QLabel("Всего заработано: 0 🪙")
        self.earned_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.earned_lbl.setStyleSheet("font-size: 11px; color: #E0E7FF;")
        bb_lay.addWidget(bb_cap)
        bb_lay.addWidget(self.balance_val_lbl)
        bb_lay.addWidget(self.earned_lbl)
        b_lay.addWidget(bal_box)

        outer.addWidget(banner)

        # ---- Вкладки магазина ----
        self.tabs = QTabWidget()

        # 1. Wildberries
        self.wb_grid, wb_scroll = self._make_scroll_grid()
        self.tabs.addTab(wb_scroll, "🛍  Wildberries (250–7 000 ₽)")

        # 2. Genshin Impact
        self.gi_grid, gi_scroll = self._make_scroll_grid()
        self.tabs.addTab(gi_scroll, "✦  Genshin Impact (300–4 000 ✦)")

        # 3. Мои купоны
        coupons_tab = QWidget()
        coupons_tab.setObjectName("ScrollContent")
        c_lay = QVBoxLayout(coupons_tab)
        c_lay.setContentsMargins(6, 10, 6, 6)
        c_lay.setSpacing(10)

        c_info = QLabel(
            "Здесь хранятся все купленные купоны. Покажи код администратору (родителям) для получения приза — "
            "статус выдачи отмечает администратор в своём режиме."
        )
        c_info.setWordWrap(True)
        c_info.setProperty("role", "muted")
        c_lay.addWidget(c_info)

        self.coupons_table = QTableWidget(0, 6)
        self.coupons_table.setHorizontalHeaderLabels(
            ["Дата", "Приз", "Номинал", "Код купона", "Статус", "Действие"]
        )
        self.coupons_table.setAlternatingRowColors(True)
        self.coupons_table.verticalHeader().setVisible(False)
        self.coupons_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.coupons_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        hdr = self.coupons_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        c_lay.addWidget(self.coupons_table, 1)
        self.tabs.addTab(coupons_tab, "🎟  Мои купоны")

        # 4. История монет
        tx_tab = QWidget()
        tx_tab.setObjectName("ScrollContent")
        tx_lay = QVBoxLayout(tx_tab)
        tx_lay.setContentsMargins(6, 10, 6, 6)
        tx_lay.setSpacing(10)

        self.tx_table = QTableWidget(0, 4)
        self.tx_table.setHorizontalHeaderLabels(["Дата и время", "Источник", "Сумма", "Описание"])
        self.tx_table.setAlternatingRowColors(True)
        self.tx_table.verticalHeader().setVisible(False)
        self.tx_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        th = self.tx_table.horizontalHeader()
        th.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        tx_lay.addWidget(self.tx_table, 1)
        self.tabs.addTab(tx_tab, "📜  История монет")

        outer.addWidget(self.tabs, 1)

    def _make_scroll_grid(self) -> tuple[QGridLayout, QScrollArea]:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        container = QWidget()
        container.setObjectName("ScrollContent")
        grid = QGridLayout(container)
        grid.setContentsMargins(6, 12, 10, 12)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        scroll.setWidget(container)
        return grid, scroll

    def _build_item_card(self, item: dict[str, Any], balance: int) -> QFrame:
        card = QFrame()
        card.setProperty("card", "true")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(8)

        accent = item.get("accent") or "#6229EE"
        price = int(item.get("price") or 0)
        can_buy = balance >= price

        top = QHBoxLayout()
        icon_lbl = QLabel(item.get("icon") or "🎁")
        icon_lbl.setFixedSize(42, 42)
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_lbl.setStyleSheet(
            f"background: {accent}; color: #FFFFFF; font-size: 20px; border-radius: 12px;"
        )
        val_lbl = QLabel(item.get("value_label") or "")
        val_lbl.setStyleSheet(
            f"background: #F5F3FF; color: {accent}; font-weight: 800; font-size: 14px; "
            "padding: 5px 11px; border-radius: 10px;"
        )
        top.addWidget(icon_lbl)
        top.addStretch()
        top.addWidget(val_lbl)
        lay.addLayout(top)

        t_lbl = QLabel(item.get("title") or "")
        t_lbl.setWordWrap(True)
        t_lbl.setStyleSheet("font-size: 15px; font-weight: 800; color: #161926;")
        lay.addWidget(t_lbl)

        d_lbl = QLabel(item.get("desc") or "")
        d_lbl.setWordWrap(True)
        d_lbl.setStyleSheet("font-size: 12px; color: #5B6478;")
        lay.addWidget(d_lbl)

        lay.addStretch()

        # Прогресс накопления до покупки
        if not can_buy and price > 0:
            pct = min(100, int(round((balance / price) * 100)))
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(pct)
            bar.setTextVisible(False)
            bar.setFixedHeight(6)
            lay.addWidget(bar)
            need = price - balance
            need_lbl = QLabel(f"Не хватает ещё {need} 🪙 ({pct}%)")
            need_lbl.setStyleSheet("font-size: 11px; color: #64748B; font-weight: 600;")
            lay.addWidget(need_lbl)

        bottom = QHBoxLayout()
        price_lbl = QLabel(f"🪙 {price}")
        price_lbl.setStyleSheet("font-size: 16px; font-weight: 800; color: #B45309;")
        if self.is_admin:
            buy_btn = QPushButton("Покупает ученик")
            buy_btn.setProperty("btn", "secondary")
            buy_btn.setEnabled(False)
            buy_btn.setToolTip("Покупать награды за монеты может только ученик в своём режиме.")
        else:
            buy_btn = QPushButton("Купить купон" if can_buy else "Копим монеты")
            buy_btn.setProperty("btn", "primary" if can_buy else "secondary")
            buy_btn.setEnabled(can_buy)
            buy_btn.setCursor(
                Qt.CursorShape.PointingHandCursor if can_buy else Qt.CursorShape.ForbiddenCursor
            )
            buy_btn.clicked.connect(lambda _=False, iid=item["id"]: self._buy_item(iid))
        bottom.addWidget(price_lbl)
        bottom.addStretch()
        bottom.addWidget(buy_btn)
        lay.addLayout(bottom)

        return card

    def _buy_item(self, item_id: str) -> None:
        if self.is_admin:
            return
        item = next((i for i in self.db.get_shop_catalog() if i["id"] == item_id), None)
        if not item:
            return
        reply = QMessageBox.question(
            self,
            "Подтверждение покупки",
            f"Купить «{item['title']}» за {item['price']} 🪙?\n\n"
            "После покупки купон с уникальным кодом появится во вкладке «Мои купоны».",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        res = self.db.buy_shop_item(item_id)
        if not res.get("ok"):
            QMessageBox.warning(self, "Не удалось купить", res.get("error") or "Ошибка покупки.")
            return

        QMessageBox.information(
            self,
            "Купон куплен!",
            f"Поздравляем! Вы приобрели: {item['title']}\n"
            f"Код купона: {res['coupon_code']}\n\n"
            f"Остаток на счёте: {res['new_balance']} 🪙",
        )
        self.refresh()
        self.tabs.setCurrentIndex(2)
        if self.on_balance_changed is not None:
            self.on_balance_changed()

    def _toggle_coupon_status(self, purchase_id: int, current_status: str) -> None:
        if not self.is_admin:
            return
        new_status = "used" if current_status == "active" else "active"
        self.db.set_purchase_status(purchase_id, new_status)
        self.refresh()

    def _copy_code(self, code: str) -> None:
        QApplication.clipboard().setText(code)
        QMessageBox.information(self, "Скопировано", f"Код купона {code} скопирован в буфер обмена.")

    def refresh(self) -> None:
        profile = self.db.get_profile()
        balance = int(profile.get("coins") or 0)
        total_earned = int(profile.get("total_coins_earned") or 0)
        level = int(profile.get("level") or 1)

        self.balance_val_lbl.setText(f"{balance} 🪙")
        self.earned_lbl.setText(f"Всего заработано: {total_earned} 🪙")

        sample_1 = calculate_subtask_coin_reward(level, 1)
        sample_5 = calculate_subtask_coin_reward(level, 5)
        sample_11 = calculate_subtask_coin_reward(level, 11)
        self.rate_hint_lbl.setText(
            f"Твой уровень {level} (×{sample_1['level_mult']:.2f}): "
            f"1-е задание дня = +{sample_1['coins']} 🪙  •  "
            f"5-е задание = +{sample_5['coins']} 🪙 (×{sample_5['daily_mult']:.2f})  •  "
            f"11+ задание = +{sample_11['coins']} 🪙 (×{sample_11['daily_mult']:.2f})"
        )

        # Заполняем Wildberries
        _clear_layout(self.wb_grid)
        wb_items = self.db.get_shop_catalog("wb")
        for idx, it in enumerate(wb_items):
            self.wb_grid.addWidget(self._build_item_card(it, balance), idx // 3, idx % 3)
        self.wb_grid.setRowStretch((len(wb_items) // 3) + 1, 1)

        # Заполняем Genshin Impact
        _clear_layout(self.gi_grid)
        gi_items = self.db.get_shop_catalog("genshin")
        for idx, it in enumerate(gi_items):
            self.gi_grid.addWidget(self._build_item_card(it, balance), idx // 3, idx % 3)
        self.gi_grid.setRowStretch((len(gi_items) // 3) + 1, 1)

        # Заполняем «Мои купоны»
        purchases = self.db.get_shop_purchases()
        self.tabs.setTabText(2, f"🎟  Мои купоны ({len(purchases)})")
        self.coupons_table.setRowCount(len(purchases))
        for r, p in enumerate(purchases):
            self.coupons_table.setItem(r, 0, QTableWidgetItem(str(p.get("purchased_at") or "")))
            self.coupons_table.setItem(r, 1, QTableWidgetItem(str(p.get("title") or "")))
            self.coupons_table.setItem(r, 2, QTableWidgetItem(str(p.get("value_label") or "")))

            code = str(p.get("coupon_code") or "")
            code_item = QTableWidgetItem(code)
            code_item.setForeground(QColor("#6229EE"))
            self.coupons_table.setItem(r, 3, code_item)

            st = str(p.get("status") or "active")
            st_item = QTableWidgetItem("Активен" if st == "active" else "Использован ✓")
            st_item.setForeground(QColor("#166534" if st == "active" else "#64748B"))
            self.coupons_table.setItem(r, 4, st_item)

            act_w = QWidget()
            act_lay = QHBoxLayout(act_w)
            act_lay.setContentsMargins(4, 2, 4, 2)
            act_lay.setSpacing(6)
            copy_b = QPushButton("Копировать")
            copy_b.setProperty("btn", "soft")
            copy_b.clicked.connect(lambda _=False, c=code: self._copy_code(c))
            act_lay.addWidget(copy_b)
            if self.is_admin:
                toggle_b = QPushButton("Отметить выданным" if st == "active" else "Вернуть")
                toggle_b.setProperty("btn", "secondary")
                toggle_b.clicked.connect(
                    lambda _=False, pid=int(p["id"]), s=st: self._toggle_coupon_status(pid, s)
                )
                act_lay.addWidget(toggle_b)
            self.coupons_table.setCellWidget(r, 5, act_w)
            self.coupons_table.setRowHeight(r, 42)

        # Заполняем «История монет»
        txs = self.db.get_coin_transactions(limit=100)
        src_map = {
            "subtask": "Задание",
            "achievement": "Достижение",
            "shop": "Магазин",
        }
        self.tx_table.setRowCount(len(txs))
        for r, tx in enumerate(txs):
            self.tx_table.setItem(r, 0, QTableWidgetItem(str(tx.get("created_at") or "")))
            src = src_map.get(str(tx.get("source") or ""), str(tx.get("source") or ""))
            self.tx_table.setItem(r, 1, QTableWidgetItem(src))
            amt = int(tx.get("amount") or 0)
            amt_str = f"+{amt} 🪙" if amt >= 0 else f"{amt} 🪙"
            amt_item = QTableWidgetItem(amt_str)
            amt_item.setForeground(QColor("#166534" if amt >= 0 else "#B91C1C"))
            self.tx_table.setItem(r, 2, amt_item)
            self.tx_table.setItem(r, 3, QTableWidgetItem(str(tx.get("description") or "")))

class AchievementsScreen(QWidget):
    """
    Раздел «Достижения» в стиле аниме «Доктор Стоун» (доктор Ксено):
    - Достижения за серии учебных дней и дневные рывки по заданиям
    - Активность и мастерство по темам
    - Число пройденных занятий по предметам
    """

    CATEGORY_TABS = [
        ("all", "🧪  Все достижения"),
        ("streaks", "⚡  Серии и задания"),
        ("topics", "📐  Активность по темам"),
        ("subjects", "📚  Занятия по предметам"),
    ]

    def __init__(
        self,
        db: StudyDatabase,
        on_data_changed: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.on_data_changed = on_data_changed
        self._active_category = "all"
        self._cat_buttons: dict[str, QPushButton] = {}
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

        # ---- Баннер доктора Ксено ----
        banner = QFrame()
        banner.setProperty("xenobanner", "true")
        b_lay = QHBoxLayout(banner)
        b_lay.setContentsMargins(22, 18, 22, 18)
        b_lay.setSpacing(18)

        emblem = QLabel("🧪")
        emblem.setFixedSize(62, 62)
        emblem.setAlignment(Qt.AlignmentFlag.AlignCenter)
        emblem.setStyleSheet(
            "background: rgba(99, 102, 241, 0.28); border: 1.5px solid #818CF8; "
            "border-radius: 18px; font-size: 30px;"
        )
        b_lay.addWidget(emblem)

        left = QVBoxLayout()
        left.setSpacing(5)
        title_lbl = QLabel("Лаборатория достижений доктора Ксено")
        title_lbl.setStyleSheet("color: #FFFFFF; font-size: 21px; font-weight: 800;")
        quote_lbl = QLabel(
            "«Наука — это элегантность! Выполняй серии заданий, покоряй темы и предметы, "
            "открывай звания и получай щедрые награды в монетах.»"
        )
        quote_lbl.setWordWrap(True)
        quote_lbl.setStyleSheet("color: #C7D2FE; font-size: 13px; font-style: italic;")
        left.addWidget(title_lbl)
        left.addWidget(quote_lbl)
        b_lay.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(6)
        right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.summary_badge = QLabel("Открыто: 0 / 24")
        self.summary_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.summary_badge.setStyleSheet(
            "background: rgba(255, 255, 255, 0.14); color: #FFFFFF; "
            "font-size: 15px; font-weight: 800; padding: 7px 16px; border-radius: 12px; "
            "border: 1px solid rgba(165, 180, 252, 0.45);"
        )
        self.coins_earned_lbl = QLabel("Бонус за достижения: 0 🪙")
        self.coins_earned_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.coins_earned_lbl.setStyleSheet("color: #FDE68A; font-size: 12.5px; font-weight: 700;")
        right.addWidget(self.summary_badge)
        right.addWidget(self.coins_earned_lbl)
        b_lay.addLayout(right)

        root.addWidget(banner)

        # ---- Прогресс-бар общего открытия ----
        prog_card = QFrame()
        prog_card.setProperty("card", "true")
        p_lay = QVBoxLayout(prog_card)
        p_lay.setContentsMargins(18, 14, 18, 14)
        p_lay.setSpacing(8)

        p_top = QHBoxLayout()
        self.prog_title = QLabel("Общий прогресс научной кампании")
        self.prog_title.setStyleSheet("font-weight: 700; font-size: 13.5px; color: #161926;")
        self.prog_pct_lbl = QLabel("0%")
        self.prog_pct_lbl.setStyleSheet("font-weight: 800; font-size: 13.5px; color: #6229EE;")
        p_top.addWidget(self.prog_title)
        p_top.addStretch()
        p_top.addWidget(self.prog_pct_lbl)
        p_lay.addLayout(p_top)

        self.overall_bar = QProgressBar()
        self.overall_bar.setRange(0, 100)
        self.overall_bar.setTextVisible(False)
        self.overall_bar.setFixedHeight(10)
        p_lay.addWidget(self.overall_bar)

        root.addWidget(prog_card)

        # ---- Фильтр по категориям ----
        cat_row = QHBoxLayout()
        cat_row.setSpacing(8)
        for cat_key, cat_label in self.CATEGORY_TABS:
            btn = QPushButton(cat_label)
            btn.setProperty("topbtn", "true")
            btn.setProperty("active", "true" if cat_key == self._active_category else "false")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, ck=cat_key: self._select_category(ck))
            cat_row.addWidget(btn)
            self._cat_buttons[cat_key] = btn
        cat_row.addStretch()
        root.addLayout(cat_row)

        # ---- Сетка карточек достижений (2 колонки) ----
        self.grid_layout = QGridLayout()
        self.grid_layout.setSpacing(14)
        root.addLayout(self.grid_layout)
        root.addStretch()

    def _select_category(self, category: str) -> None:
        self._active_category = category
        for key, btn in self._cat_buttons.items():
            btn.setProperty("active", "true" if key == category else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.refresh()

    def _build_achievement_card(self, ach: dict[str, Any]) -> QFrame:
        unlocked = bool(ach.get("unlocked"))
        card = QFrame()
        if unlocked:
            card.setStyleSheet(
                "QFrame { background: rgba(255, 255, 255, 0.97); "
                "border: 1.5px solid #818CF8; border-radius: 16px; }"
            )
        else:
            card.setStyleSheet(
                "QFrame { background: rgba(248, 250, 254, 0.94); "
                "border: 1px solid #E2E8F0; border-radius: 16px; }"
            )

        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        # Шапка карточки: иконка + название + награда
        head = QHBoxLayout()
        head.setSpacing(12)

        icon_lbl = QLabel(str(ach.get("icon") or "🧪"))
        icon_lbl.setFixedSize(46, 46)
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if unlocked:
            icon_lbl.setStyleSheet(
                "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #4F46E5, stop:1 #7C3AED); "
                "color: #FFFFFF; border-radius: 13px; font-size: 22px; border: none;"
            )
        else:
            icon_lbl.setStyleSheet(
                "background: #E2E8F0; color: #64748B; border-radius: 13px; "
                "font-size: 21px; border: none;"
            )
        head.addWidget(icon_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel(str(ach.get("title") or ""))
        title_lbl.setWordWrap(True)
        title_lbl.setStyleSheet(
            f"font-size: 14.5px; font-weight: 800; color: {'#161926' if unlocked else '#475569'}; border: none;"
        )
        desc_lbl = QLabel(str(ach.get("desc") or ""))
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet("font-size: 12px; color: #64748B; border: none;")
        title_col.addWidget(title_lbl)
        title_col.addWidget(desc_lbl)
        head.addLayout(title_col, 1)

        reward_coins = int(ach.get("reward_coins") or 0)
        reward_pill = QLabel(f"+{reward_coins} 🪙")
        reward_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if unlocked:
            reward_pill.setStyleSheet(
                "background: #DCFCE7; color: #166534; font-weight: 800; font-size: 12px; "
                "padding: 4px 10px; border-radius: 9px; border: 1px solid #86EFAC;"
            )
        else:
            reward_pill.setStyleSheet(
                "background: #FEF3C7; color: #92400E; font-weight: 800; font-size: 12px; "
                "padding: 4px 10px; border-radius: 9px; border: 1px solid #FCD34D;"
            )
        head.addWidget(reward_pill, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)

        # Цитата в стиле доктора Ксено
        quote = str(ach.get("quote") or "")
        if quote:
            q_lbl = QLabel(quote)
            q_lbl.setWordWrap(True)
            if unlocked:
                q_lbl.setStyleSheet(
                    "background: #EEF2FF; color: #312E81; font-size: 11.8px; font-style: italic; "
                    "padding: 7px 10px; border-radius: 9px; border: none;"
                )
            else:
                q_lbl.setStyleSheet(
                    "background: #F1F5F9; color: #64748B; font-size: 11.8px; font-style: italic; "
                    "padding: 7px 10px; border-radius: 9px; border: none;"
                )
            lay.addWidget(q_lbl)

        # Прогресс-бар и статус
        current = int(ach.get("current") or 0)
        target = max(1, int(ach.get("target_effective") or ach.get("target") or 1))
        pct = int(ach.get("progress_pct") or 0)

        p_row = QHBoxLayout()
        p_row.setSpacing(8)
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(pct)
        bar.setTextVisible(False)
        bar.setFixedHeight(8)
        if unlocked:
            bar.setStyleSheet(
                "QProgressBar { background: #E0E7FF; border-radius: 4px; border: none; }"
                "QProgressBar::chunk { background: #4F46E5; border-radius: 4px; }"
            )
        p_row.addWidget(bar, 1)

        if unlocked:
            unlocked_at = str(ach.get("unlocked_at") or "")[:10]
            st_lbl = QLabel(f"✓ Открыто {unlocked_at}".strip())
            st_lbl.setStyleSheet("color: #166534; font-weight: 700; font-size: 11.5px; border: none;")
        else:
            st_lbl = QLabel(f"{current} / {target} ({pct}%)")
            st_lbl.setStyleSheet("color: #64748B; font-weight: 700; font-size: 11.5px; border: none;")
        p_row.addWidget(st_lbl)
        lay.addLayout(p_row)

        return card

    def refresh(self) -> None:
        all_items = self.db.get_achievements_status()
        unlocked_items = [a for a in all_items if a.get("unlocked")]
        total_cnt = len(all_items)
        unlocked_cnt = len(unlocked_items)
        pct_all = int(round((unlocked_cnt / max(1, total_cnt)) * 100))
        earned_coins = sum(int(a.get("reward_coins") or 0) for a in unlocked_items)
        possible_coins = sum(int(a.get("reward_coins") or 0) for a in all_items)

        self.summary_badge.setText(f"Открыто: {unlocked_cnt} / {total_cnt}")
        self.coins_earned_lbl.setText(f"Получено за достижения: {earned_coins} из {possible_coins} 🪙")
        self.prog_pct_lbl.setText(f"{pct_all}%")
        self.overall_bar.setValue(pct_all)

        if self._active_category == "all":
            filtered = all_items
        else:
            filtered = [a for a in all_items if a.get("category") == self._active_category]

        # Сначала открытые, затем ближайшие к открытию
        filtered = sorted(
            filtered,
            key=lambda a: (0 if a.get("unlocked") else 1, -int(a.get("progress_pct") or 0)),
        )

        _clear_layout(self.grid_layout)
        for idx, ach in enumerate(filtered):
            self.grid_layout.addWidget(self._build_achievement_card(ach), idx // 2, idx % 2)
        self.grid_layout.setRowStretch((len(filtered) // 2) + 1, 1)

class PersonalizationDialog(QDialog):
    """
    Окно «Персонализация» (кнопка рядом с «Настройками»):
    позволяет загрузить любую картинку с компьютера в качестве фона для всего приложения,
    настроить мягкую светлую вуаль для комфортной читаемости и сбросить фон к стандартному.
    """

    def __init__(
        self,
        db: StudyDatabase,
        on_background_changed: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.on_background_changed = on_background_changed

        cur = self.db.get_custom_background()
        self._selected_path: str = str(cur.get("path") or "")
        self._overlay_val: int = int(cur.get("overlay") if cur.get("overlay") is not None else 38)

        self.setWindowTitle("Персонализация — Фон приложения")
        self.setMinimumWidth(560)
        self.setModal(True)
        self._build_ui()
        self._refresh_preview()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(14)

        title = QLabel("🎨  Персонализация интерфейса")
        title.setProperty("role", "h2")
        sub = QLabel(
            "Загрузите свою картинку (PNG, JPG, WEBP, BMP), чтобы использовать её в качестве фона "
            "для всего приложения. Картинка сохраняется локально в папке программы."
        )
        sub.setWordWrap(True)
        sub.setProperty("role", "muted")
        root.addWidget(title)
        root.addWidget(sub)

        # Карточка предпросмотра
        preview_box = QFrame()
        preview_box.setProperty("subcard", "true")
        pv_lay = QVBoxLayout(preview_box)
        pv_lay.setContentsMargins(14, 14, 14, 14)
        pv_lay.setSpacing(10)

        self.preview_lbl = QLabel("Стандартный пастельный фон")
        self.preview_lbl.setFixedSize(490, 210)
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #FCE5E6, stop:1 #DDEEF8); "
            "border: 1px solid #CBD5E1; border-radius: 12px; color: #475569; font-weight: 700;"
        )
        pv_lay.addWidget(self.preview_lbl, 0, Qt.AlignmentFlag.AlignCenter)

        self.path_lbl = QLabel("")
        self.path_lbl.setProperty("role", "muted")
        self.path_lbl.setWordWrap(True)
        pv_lay.addWidget(self.path_lbl)

        btn_pick_row = QHBoxLayout()
        btn_pick_row.setSpacing(10)
        self.choose_btn = QPushButton("🖼  Загрузить картинку...")
        self.choose_btn.setProperty("btn", "primary")
        self.choose_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.choose_btn.clicked.connect(self._choose_image)

        self.reset_btn = QPushButton("↺  Стандартный фон")
        self.reset_btn.setProperty("btn", "secondary")
        self.reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_btn.clicked.connect(self._reset_background)

        btn_pick_row.addWidget(self.choose_btn)
        btn_pick_row.addWidget(self.reset_btn)
        btn_pick_row.addStretch()
        pv_lay.addLayout(btn_pick_row)

        root.addWidget(preview_box)

        # Ползунок светлой вуали
        ov_card = QFrame()
        ov_card.setProperty("subcard", "true")
        ov_lay = QVBoxLayout(ov_card)
        ov_lay.setContentsMargins(14, 12, 14, 12)
        ov_lay.setSpacing(8)

        ov_top = QHBoxLayout()
        ov_title = QLabel("Светлая вуаль поверх картинки (для читаемости текста)")
        ov_title.setStyleSheet("font-weight: 700; font-size: 12.5px; color: #161926;")
        self.ov_val_lbl = QLabel(f"{self._overlay_val}%")
        self.ov_val_lbl.setStyleSheet("font-weight: 800; font-size: 13px; color: #6229EE;")
        ov_top.addWidget(ov_title)
        ov_top.addStretch()
        ov_top.addWidget(self.ov_val_lbl)
        ov_lay.addLayout(ov_top)

        self.overlay_slider = QSlider(Qt.Orientation.Horizontal)
        self.overlay_slider.setRange(0, 85)
        self.overlay_slider.setValue(self._overlay_val)
        self.overlay_slider.valueChanged.connect(self._on_overlay_changed)
        ov_lay.addWidget(self.overlay_slider)

        root.addWidget(ov_card)

        # Кнопки сохранения / отмены
        footer = QHBoxLayout()
        footer.addStretch()
        cancel_btn = QPushButton("Отмена")
        cancel_btn.setProperty("btn", "secondary")
        cancel_btn.clicked.connect(self.reject)

        apply_btn = QPushButton("Применить фон")
        apply_btn.setProperty("btn", "primary")
        apply_btn.clicked.connect(self._apply)

        footer.addWidget(cancel_btn)
        footer.addWidget(apply_btn)
        root.addLayout(footer)

    def _choose_image(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите картинку для фона приложения",
            "",
            "Изображения (*.png *.jpg *.jpeg *.webp *.bmp);;Все файлы (*.*)",
        )
        if not file_path:
            return
        src = Path(file_path)
        pix = QPixmap(str(src))
        if pix.isNull():
            QMessageBox.warning(
                self,
                "Не удалось открыть файл",
                "Выбранный файл не является корректным изображением.",
            )
            return

        # Копируем в локальную папку local_data/backgrounds/, чтобы фон работал автономно
        ext = src.suffix.lower() if src.suffix else ".png"
        dst = get_backgrounds_dir() / f"custom_wallpaper{ext}"
        try:
            # Очищаем старые фоновые файлы других расширений, чтобы не захламлять папку
            for old in get_backgrounds_dir().glob("custom_wallpaper.*"):
                if old != dst:
                    try:
                        old.unlink()
                    except OSError:
                        pass
            if src.resolve() != dst.resolve():
                shutil.copy2(src, dst)
            self._selected_path = str(dst)
        except Exception as exc:
            QMessageBox.warning(
                self,
                "Ошибка сохранения",
                f"Не удалось скопировать картинку в папку программы:\n{exc}",
            )
            return

        self._refresh_preview()

    def _reset_background(self) -> None:
        self._selected_path = ""
        self._refresh_preview()

    def _on_overlay_changed(self, value: int) -> None:
        self._overlay_val = int(value)
        self.ov_val_lbl.setText(f"{self._overlay_val}%")
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        from PySide6.QtGui import QPainter

        if self._selected_path and Path(self._selected_path).exists():
            src = QPixmap(self._selected_path)
            if not src.isNull():
                w, h = self.preview_lbl.width(), self.preview_lbl.height()
                scaled = src.scaled(
                    w,
                    h,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                x = max(0, (scaled.width() - w) // 2)
                y = max(0, (scaled.height() - h) // 2)
                cropped = scaled.copy(x, y, w, h)

                out = QPixmap(w, h)
                painter = QPainter(out)
                painter.drawPixmap(0, 0, cropped)
                if self._overlay_val > 0:
                    alpha = int(round((self._overlay_val / 100.0) * 255))
                    painter.fillRect(0, 0, w, h, QColor(255, 255, 255, alpha))
                painter.end()

                self.preview_lbl.setPixmap(out)
                self.preview_lbl.setText("")
                self.path_lbl.setText(f"Выбран файл: {Path(self._selected_path).name}")
                return

        self.preview_lbl.setPixmap(QPixmap())
        self.preview_lbl.setText("Стандартный пастельный фон (градиент)")
        self.path_lbl.setText("Сейчас используется стандартный светлый фон приложения.")

    def _apply(self) -> None:
        self.db.set_custom_background(path=self._selected_path, overlay=self._overlay_val)
        if self.on_background_changed is not None:
            self.on_background_changed()
        self.accept()
