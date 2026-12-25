# -*- coding: utf-8 -*-
"""Палитра и вспомогательные функции оформления мобильного приложения «Дневник»."""

from __future__ import annotations

from datetime import date

COLORS = {
    "bg": "#F4F6FC",
    "card": "#FFFFFF",
    "subcard": "#F8FAFE",
    "text": "#161926",
    "muted": "#5B6478",
    "border": "#E5E7F0",
    "purple": "#6229EE",
    "purple_2": "#9267FE",
    "purple_soft": "#EFE8FF",
    "blue": "#0EA5E9",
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

ROLE_META = {
    "student": {"label": "Ученик", "icon": "🎓", "color": "#6229EE", "reader_role": "student"},
    "dad": {"label": "Папа", "icon": "👨", "color": "#0284C7", "reader_role": "parents"},
    "mom": {"label": "Мама", "icon": "👩", "color": "#DB2777", "reader_role": "parents"},
}

WEEKDAYS_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
MONTHS_RU = [
    "",
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]


def is_parent_role(role: str) -> bool:
    return role in ("dad", "mom")


def role_label(role: str) -> str:
    meta = ROLE_META.get(role, ROLE_META["student"])
    return f"{meta['icon']} {meta['label']}"


def score_palette(score: int | None) -> tuple[str, str, str]:
    if score is None:
        return "#F1F5F9", COLORS["muted"], "Нет оценки"
    val = int(score)
    if val >= 5:
        return COLORS["green_bg"], COLORS["green_fg"], "5 • Отлично"
    if val == 4:
        return COLORS["green_bg"], COLORS["green_fg"], "4 • Хорошо"
    if val == 3:
        return COLORS["yellow_bg"], COLORS["yellow_fg"], "3 • Закрепить"
    return COLORS["red_bg"], COLORS["red_fg"], f"{val} • Повторить"


def format_date_ru(d: date) -> str:
    wd = WEEKDAYS_RU[d.weekday()]
    return f"{wd}, {d.day} {MONTHS_RU[d.month]}"


def format_chat_time(raw: str) -> str:
    s = str(raw or "").strip()
    if len(s) >= 16:
        return f"{s[8:10]}.{s[5:7]} {s[11:16]}"
    return s
