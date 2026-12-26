# -*- coding: utf-8 -*-
"""
Клиентский контроллер БД приложения «Дневник самообучающегося» (7 класс).
Сохраняет 100% совместимость со всеми функциями, константами и методами StudyDatabase,
но выполняет все операции с общей базой через удалённый REST API сервер (FastAPI) по HTTP.

Параметры подключения (DIARY_SERVER_URL, DIARY_API_KEY) загружаются из:
1. Аргументов конструктора StudyDatabase(server_url=..., api_key=...)
2. Переменных окружения (DIARY_SERVER_URL, DIARY_API_KEY, DIARY_REQUEST_TIMEOUT)
3. Файла .env рядом с приложением (.exe или скриптом)
4. Локального конфига config.json / diary_client.json рядом с приложением

Аватарки и фоны автоматически загружаются на сервер и кэшируются локально в
./local_data/avatars и ./local_data/backgrounds.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import secrets
import shutil
import stat
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# -----------------------------------------------------------------------------
# Константы учебного периода и производственного календаря РФ (2026–2027)
# -----------------------------------------------------------------------------

STUDY_START_DATE = date(2026, 12, 3)    # Четверг, 3 декабря 2026
REVIEW_START_DATE = date(2027, 3, 1)    # Понедельник, 1 марта 2027 (последние 4 недели — повторение)
STUDY_END_DATE = date(2027, 3, 30)      # Вторник, 30 марта 2027 (включительно)
MAX_MAIN_BLOCK_LESSONS = 6              # Максимум уроков подряд на одну тему в основном курсе

# Официальные нерабочие праздничные и перенесённые выходные дни РФ
# (Постановления Правительства РФ № 1466 от 24.09.2025 и № 1187 от 17.09.2026)
RF_HOLIDAYS: dict[str, str] = {
    '2026-12-31': 'Новогодние каникулы (перенос выходного с 04.01.2026)',
    '2027-01-01': 'Новогодние каникулы (Новый год)',
    '2027-01-02': 'Новогодние каникулы',
    '2027-01-03': 'Новогодние каникулы',
    '2027-01-04': 'Новогодние каникулы',
    '2027-01-05': 'Новогодние каникулы',
    '2027-01-06': 'Новогодние каникулы',
    '2027-01-07': 'Рождество Христово',
    '2027-01-08': 'Новогодние каникулы',
    '2027-01-09': 'Новогодние каникулы (выходной)',
    '2027-01-10': 'Новогодние каникулы (выходной)',
    '2027-02-22': 'Выходной (перенос с субботы 20.02 — День защитника Отечества)',
    '2027-02-23': 'День защитника Отечества',
    '2027-03-08': 'Международный женский день',
}

# Перенесённые рабочие субботы/воскресенья по производственному календарю РФ
# template_weekday: какой день недельного шаблона (0=Пн..4=Пт) используется
RF_WORKING_WEEKENDS: dict[str, dict[str, Any]] = {
    '2027-02-20': {'template_weekday': 0, 'label': 'Рабочая суббота (перенос за пн 22.02)'},
}

MAX_TASK_TEXT_LEN = 400
MAX_ADMIN_COMMENT_LEN = 300
MAX_LESSON_SUBTASKS = 10

# -----------------------------------------------------------------------------
# Каталог магазина (купоны Wildberries и самоцветы Genshin Impact)
# -----------------------------------------------------------------------------

SHOP_CATALOG: list[dict[str, Any]] = [
    {'id': 'WB-250', 'category': 'wb', 'title': 'Купон Wildberries 250 ₽', 'value_label': '250 ₽', 'price': 350, 'icon': '🛍', 'accent': '#A855F7', 'desc': 'Приятный стартовый сертификат на небольшие покупки на WB.'},
    {'id': 'WB-500', 'category': 'wb', 'title': 'Купон Wildberries 500 ₽', 'value_label': '500 ₽', 'price': 680, 'icon': '🛍', 'accent': '#9333EA', 'desc': 'Канцелярия, стикеры, книга или вкусняшки на Wildberries.'},
    {'id': 'WB-1000', 'category': 'wb', 'title': 'Купон Wildberries 1 000 ₽', 'value_label': '1 000 ₽', 'price': 1300, 'icon': '🎁', 'accent': '#7E22CE', 'desc': 'Полноценный подарочный сертификат WB на тысячу рублей.'},
    {'id': 'WB-1500', 'category': 'wb', 'title': 'Купон Wildberries 1 500 ₽', 'value_label': '1 500 ₽', 'price': 1900, 'icon': '🎁', 'accent': '#6B21A8', 'desc': 'Настолка, мерч или полезный гаджет на Wildberries.'},
    {'id': 'WB-2500', 'category': 'wb', 'title': 'Купон Wildberries 2 500 ₽', 'value_label': '2 500 ₽', 'price': 3100, 'icon': '💎', 'accent': '#7C3AED', 'desc': 'Солидная награда за стабильную и упорную учёбу.'},
    {'id': 'WB-3500', 'category': 'wb', 'title': 'Купон Wildberries 3 500 ₽', 'value_label': '3 500 ₽', 'price': 4250, 'icon': '💎', 'accent': '#6D28D9', 'desc': 'Большой сертификат для серьёзных желаний на WB.'},
    {'id': 'WB-5000', 'category': 'wb', 'title': 'Купон Wildberries 5 000 ₽', 'value_label': '5 000 ₽', 'price': 5900, 'icon': '👑', 'accent': '#5B21B6', 'desc': 'Премиальный приз за выдающееся упорство в учебном полугодии.'},
    {'id': 'WB-7000', 'category': 'wb', 'title': 'Купон Wildberries 7 000 ₽', 'value_label': '7 000 ₽', 'price': 8000, 'icon': '🏆', 'accent': '#4C1D95', 'desc': 'Главный суперприз магазина Wildberries!'},
    {'id': 'GI-300', 'category': 'genshin', 'title': 'Genshin: 300 самоцветов', 'value_label': '300 ✦', 'price': 420, 'icon': '✦', 'accent': '#0EA5E9', 'desc': 'Базовый набор кристаллов/самоцветов для путешественника.'},
    {'id': 'GI-600', 'category': 'genshin', 'title': 'Genshin: 600 самоцветов', 'value_label': '600 ✦', 'price': 800, 'icon': '✦', 'accent': '#0284C7', 'desc': 'Пополнение запаса самоцветов перед новым баннером.'},
    {'id': 'GI-980', 'category': 'genshin', 'title': 'Genshin: 980 самоцветов', 'value_label': '980 ✦', 'price': 1250, 'icon': '🌠', 'accent': '#2563EB', 'desc': 'Популярный набор самоцветов для заветных молитв.'},
    {'id': 'GI-1500', 'category': 'genshin', 'title': 'Genshin: 1 500 самоцветов', 'value_label': '1 500 ✦', 'price': 1880, 'icon': '🌠', 'accent': '#1D4ED8', 'desc': 'Почти десятка молитв за отличную учёбу!'},
    {'id': 'GI-2280', 'category': 'genshin', 'title': 'Genshin: 2 280 самоцветов', 'value_label': '2 280 ✦', 'price': 2800, 'icon': '💫', 'accent': '#4F46E5', 'desc': 'Крупный запас звёздного света для любимого персонажа.'},
    {'id': 'GI-3280', 'category': 'genshin', 'title': 'Genshin: 3 280 самоцветов', 'value_label': '3 280 ✦', 'price': 3950, 'icon': '💫', 'accent': '#4338CA', 'desc': 'Мощный комплект кристаллов для настоящих легенд Тейвата.'},
    {'id': 'GI-4000', 'category': 'genshin', 'title': 'Genshin: 4 000 самоцветов', 'value_label': '4 000 ✦', 'price': 4750, 'icon': '🌌', 'accent': '#3730A3', 'desc': 'Максимальный купон Genshin Impact — 25 молитв за знания!'},
]

# -----------------------------------------------------------------------------
# Система достижений в стиле аниме «Доктор Стоун» (основа — доктор Ксено)
# -----------------------------------------------------------------------------

ACHIEVEMENTS_CATALOG: list[dict[str, Any]] = [
    {'code': 'XENO_FIRST_TASK', 'category': 'streaks', 'title': 'Первая искра элегантности', 'desc': 'Выполнить первое учебное задание в чек-листе.', 'quote': '«Наука начинается с первого точного расчёта. Воистину элегантно!» — Д-р Ксено', 'icon': '⚗', 'target': 1, 'metric': 'total_subtasks_done', 'reward_coins': 25},
    {'code': 'XENO_STREAK_3', 'category': 'streaks', 'title': 'Три дня в лаборатории NASA', 'desc': 'Удерживать серию учебных дней 3 дня подряд.', 'quote': '«Постоянство — фундамент любого великого эксперимента.» — Д-р Ксено', 'icon': '🔬', 'target': 3, 'metric': 'best_streak', 'reward_coins': 50},
    {'code': 'XENO_STREAK_7', 'category': 'streaks', 'title': 'Неделя без единого сбоя', 'desc': 'Удерживать серию учебных дней 7 дней подряд.', 'quote': '«Семь дней идеальной дисциплины. Элегантность в чистом виде!» — Д-р Ксено', 'icon': '⚡', 'target': 7, 'metric': 'best_streak', 'reward_coins': 120},
    {'code': 'XENO_STREAK_14', 'category': 'streaks', 'title': 'Протокол «Железная воля»', 'desc': 'Удерживать серию учебных дней 14 дней подряд.', 'quote': '«Пока мир спит в камне, разум неумолимо движется вперёд.» — Д-р Ксено', 'icon': '🛡', 'target': 14, 'metric': 'best_streak', 'reward_coins': 250},
    {'code': 'XENO_STREAK_30', 'category': 'streaks', 'title': 'Империя Разума Ксено', 'desc': 'Удерживать серию учебных дней 30 дней подряд.', 'quote': '«Тридцать дней безупречной науки! Вот истинное превосходство интеллекта.» — Д-р Ксено', 'icon': '👑', 'target': 30, 'metric': 'best_streak', 'reward_coins': 500},
    {'code': 'XENO_DAILY_5', 'category': 'streaks', 'title': 'Элегантный рывок', 'desc': 'Выполнить 5 заданий за один учебный день.', 'quote': '«Ускорение темпа без потери точности — признак настоящего учёного.» — Д-р Ксено', 'icon': '🚀', 'target': 5, 'metric': 'max_subtasks_in_day', 'reward_coins': 60},
    {'code': 'XENO_DAILY_10', 'category': 'streaks', 'title': 'Форсаж ракетного двигателя', 'desc': 'Выполнить 10 заданий за один учебный день.', 'quote': '«Десять задач за сутки! Тяга на максимуме — воистину элегантно!» — Д-р Ксено', 'icon': '🔥', 'target': 10, 'metric': 'max_subtasks_in_day', 'reward_coins': 150},
    {'code': 'XENO_TASKS_50', 'category': 'streaks', 'title': 'Архив научных трудов', 'desc': 'Выполнить 50 заданий суммарно за курс.', 'quote': '«Полсотни безупречных шагов на пути к вершине цивилизации.» — Д-р Ксено', 'icon': '📘', 'target': 50, 'metric': 'total_subtasks_done', 'reward_coins': 180},
    {'code': 'XENO_TASKS_150', 'category': 'streaks', 'title': 'Главный конструктор', 'desc': 'Выполнить 150 заданий суммарно за курс.', 'quote': '«Наука — это элегантность, возведённая в абсолют.» — Д-р Ксено', 'icon': '⚙', 'target': 150, 'metric': 'total_subtasks_done', 'reward_coins': 400},
    {'code': 'XENO_FIRST_TOPIC', 'category': 'topics', 'title': 'Первый чертёж', 'desc': 'Изучить и оценить первую тему курса.', 'quote': '«Чертёж готов. С этого момента мир меняется по нашим формулам.» — Д-р Ксено', 'icon': '📐', 'target': 1, 'metric': 'passed_topics', 'reward_coins': 30},
    {'code': 'XENO_TOPICS_10', 'category': 'topics', 'title': 'Инженер первой категории', 'desc': 'Освоить 10 тем на оценку 3 и выше.', 'quote': '«Десять узлов системы собраны без единого люфта.» — Д-р Ксено', 'icon': '🔧', 'target': 10, 'metric': 'passed_topics', 'reward_coins': 90},
    {'code': 'XENO_TOPICS_30', 'category': 'topics', 'title': 'Архитектор проекта «Персей»', 'desc': 'Освоить 30 тем на оценку 3 и выше.', 'quote': '«Корабль знаний обретает форму. На десять миллиардов процентов элегантно!»', 'icon': '🚢', 'target': 30, 'metric': 'passed_topics', 'reward_coins': 200},
    {'code': 'XENO_TOPICS_60', 'category': 'topics', 'title': 'Крепость науки', 'desc': 'Освоить 60 тем на оценку 3 и выше.', 'quote': '«Знания — единственная неприступная крепость в этом мире.» — Д-р Ксено', 'icon': '🏰', 'target': 60, 'metric': 'passed_topics', 'reward_coins': 350},
    {'code': 'XENO_TOPICS_ALL', 'category': 'topics', 'title': 'Абсолютная элегантность науки', 'desc': 'Освоить все темы учебного плана 7 класса.', 'quote': '«От каменного века до космических высот — миссия выполнена элегантно!» — Д-р Ксено', 'icon': '🌌', 'target': 109, 'metric': 'passed_topics_all', 'reward_coins': 1000},
    {'code': 'XENO_FIVE_STREAK_5', 'category': 'topics', 'title': 'Калибровка до микрона', 'desc': 'Получить 5 оценок «5» подряд.', 'quote': '«Пять из пяти. Погрешность стремится к нулю — блестяще!» — Д-р Ксено', 'icon': '🎯', 'target': 5, 'metric': 'max_five_streak', 'reward_coins': 150},
    {'code': 'XENO_FIVE_20', 'category': 'topics', 'title': 'Точность Стэнли Снайдера', 'desc': 'Получить 20 оценок «5» за весь курс.', 'quote': '«Выстрел точно в цель — Стэнли бы одобрил такую точность.» — Д-р Ксено', 'icon': '🎖', 'target': 20, 'metric': 'total_fives', 'reward_coins': 280},
    {'code': 'XENO_COMEBACK', 'category': 'topics', 'title': 'Элегантный реванш', 'desc': 'Улучшить тему после оценки 1–2 до оценки 4 или 5.', 'quote': '«Неудача в опыте — лишь ценные данные для идеального реванша!» — Д-р Ксено', 'icon': '🔄', 'target': 1, 'metric': 'comebacks', 'reward_coins': 100},
    {'code': 'XENO_SUBJ_ALG', 'category': 'subjects', 'title': 'Формулы баллистики', 'desc': 'Пройти 10 занятий по Алгебре.', 'quote': '«Без алгебры не рассчитать ни одну орбиту. Воистину элегантно!» — Д-р Ксено', 'icon': '∑', 'target': 10, 'metric': 'subj_SUB-01', 'reward_coins': 120},
    {'code': 'XENO_SUBJ_GEO', 'category': 'subjects', 'title': 'Чертежи крыла самолёта', 'desc': 'Пройти 8 занятий по Геометрии.', 'quote': '«Идеальные углы и линии — родной язык настоящего конструктора.» — Д-р Ксено', 'icon': '△', 'target': 8, 'metric': 'subj_SUB-02', 'reward_coins': 120},
    {'code': 'XENO_SUBJ_PHY', 'category': 'subjects', 'title': 'Законы ракетной тяги', 'desc': 'Пройти 10 занятий по Физике.', 'quote': '«Физика не терпит догадок — только строгие и прекрасные законы природы.» — Д-р Ксено', 'icon': '⚛', 'target': 10, 'metric': 'subj_SUB-04', 'reward_coins': 120},
    {'code': 'XENO_SUBJ_ENG', 'category': 'subjects', 'title': 'Трансатлантический радиосигнал', 'desc': 'Пройти 10 занятий по Английскому языку.', 'quote': '«Учёный из Америки и учёный из Японии поймут друг друга без помех.» — Д-р Ксено', 'icon': '📡', 'target': 10, 'metric': 'subj_SUB-05', 'reward_coins': 120},
    {'code': 'XENO_SUBJ_RUS', 'category': 'subjects', 'title': 'Безупречный научный отчёт', 'desc': 'Пройти 8 занятий по Русскому языку.', 'quote': '«Точная формулировка мысли так же важна, как точная формула.» — Д-р Ксено', 'icon': '✒', 'target': 8, 'metric': 'subj_SUB-06', 'reward_coins': 110},
    {'code': 'XENO_SUBJ_INF', 'category': 'subjects', 'title': 'Вычислительный центр', 'desc': 'Пройти 5 занятий по Информатике.', 'quote': '«Алгоритмы — это автоматизированная элегантность разума.» — Д-р Ксено', 'icon': '💻', 'target': 5, 'metric': 'subj_SUB-08', 'reward_coins': 110},
    {'code': 'XENO_ALL_SUBJECTS', 'category': 'subjects', 'title': 'Совет великих умов', 'desc': 'Провести хотя бы по 1 занятию по всем 11 предметам.', 'quote': '«Узкий специалист строит деталь. Энциклопедист строит цивилизацию!» — Д-р Ксено', 'icon': '🌍', 'target': 11, 'metric': 'distinct_subjects', 'reward_coins': 300},
]


def calculate_subtask_coin_reward(level: int, daily_completed_rank: int) -> dict[str, Any]:
    """
    Прогрессивная шкала награды монетами за выполненное задание:
    чем выше уровень ученика и чем больше заданий выполнено за день — тем выше награда.
    """
    lvl = max(1, min(100, int(level or 1)))
    rank = max(1, int(daily_completed_rank or 1))
    base = 10
    level_mult = 1.0 + (lvl - 1) * 0.02
    if rank <= 2:
        daily_mult = 1.0
    elif rank <= 4:
        daily_mult = 1.25
    elif rank <= 7:
        daily_mult = 1.5
    elif rank <= 10:
        daily_mult = 1.8
    else:
        daily_mult = 2.2
    coins = max(base, int(round(base * level_mult * daily_mult)))
    return {
        "coins": coins,
        "base": base,
        "level": lvl,
        "daily_rank": rank,
        "level_mult": round(level_mult, 2),
        "daily_mult": daily_mult,
    }


def sanitize_task_text(text: Optional[str]) -> str:
    """Нормализует и обрезает текст задания к уроку до MAX_TASK_TEXT_LEN символов."""
    if not text:
        return ""
    cleaned = str(text).replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(cleaned) > MAX_TASK_TEXT_LEN:
        cleaned = cleaned[:MAX_TASK_TEXT_LEN]
    return cleaned


def sanitize_admin_comment(text: Optional[str]) -> str:
    """Нормализует и обрезает комментарий администратора до MAX_ADMIN_COMMENT_LEN символов."""
    if not text:
        return ""
    cleaned = str(text).replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(cleaned) > MAX_ADMIN_COMMENT_LEN:
        cleaned = cleaned[:MAX_ADMIN_COMMENT_LEN]
    return cleaned


def sanitize_admin_grade(grade: Optional[int]) -> Optional[int]:
    """Нормализует оценку администратора (1..5 или None)."""
    if grade is None or grade == "":
        return None
    val = int(grade)
    return max(1, min(5, val))


def is_review_period(target_date: date) -> bool:
    """True, если дата попадает на финальный этап повторений (01.03.2027 — 30.03.2027)."""
    return REVIEW_START_DATE <= target_date <= STUDY_END_DATE


def get_day_info(target_date: date) -> dict[str, Any]:
    """
    Возвращает информацию о дате с учётом учебного периода (03.12.2026–30.03.2027),
    этапа повторения (01.03.2027–30.03.2027) и производственного календаря РФ.
    """
    iso = target_date.isoformat()
    in_review = is_review_period(target_date)
    if target_date < STUDY_START_DATE:
        return {
            "is_study_day": False,
            "is_review_period": False,
            "template_weekday": None,
            "reason_kind": "before_start",
            "label": f"Обучение начнётся {STUDY_START_DATE.strftime('%d.%m.%Y')}",
        }
    if target_date > STUDY_END_DATE:
        return {
            "is_study_day": False,
            "is_review_period": False,
            "template_weekday": None,
            "reason_kind": "after_end",
            "label": f"Обучение завершено {STUDY_END_DATE.strftime('%d.%m.%Y')}",
        }
    if iso in RF_HOLIDAYS:
        return {
            "is_study_day": False,
            "is_review_period": in_review,
            "template_weekday": None,
            "reason_kind": "holiday",
            "label": RF_HOLIDAYS[iso],
        }
    if iso in RF_WORKING_WEEKENDS:
        meta = RF_WORKING_WEEKENDS[iso]
        return {
            "is_study_day": True,
            "is_review_period": in_review,
            "template_weekday": int(meta["template_weekday"]),
            "reason_kind": "working_weekend",
            "label": str(meta["label"]),
        }
    if target_date.weekday() >= 5:
        return {
            "is_study_day": False,
            "is_review_period": in_review,
            "template_weekday": None,
            "reason_kind": "weekend",
            "label": "Выходной день",
        }
    return {
        "is_study_day": True,
        "is_review_period": in_review,
        "template_weekday": target_date.weekday(),
        "reason_kind": "study",
        "label": "Повторение" if in_review else "Учебный день",
    }


def is_study_day(target_date: date) -> bool:
    """True, если дата является учебным днём в рамках периода и календаря РФ."""
    return bool(get_day_info(target_date)["is_study_day"])


def get_template_weekday(target_date: date) -> Optional[int]:
    """Возвращает номер дня недели в weekly_template (0..4) или None для неучебного дня."""
    return get_day_info(target_date)["template_weekday"]


def get_app_base_dir() -> Path:
    """Возвращает папку рядом с .exe (PyInstaller) или рядом со скриптом."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_local_data_dir() -> Path:
    env_dir = os.environ.get("DIARY_DATA_DIR", "").strip()
    if env_dir:
        data_dir = Path(env_dir).expanduser().resolve()
    else:
        data_dir = get_app_base_dir() / "local_data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_avatars_dir() -> Path:
    av_dir = get_local_data_dir() / "avatars"
    av_dir.mkdir(parents=True, exist_ok=True)
    return av_dir


def get_backgrounds_dir() -> Path:
    bg_dir = get_local_data_dir() / "backgrounds"
    bg_dir.mkdir(parents=True, exist_ok=True)
    return bg_dir


def get_chat_media_dir() -> Path:
    chat_dir = get_local_data_dir() / "chat_media"
    chat_dir.mkdir(parents=True, exist_ok=True)
    return chat_dir


def get_saved_auth_path() -> Path:
    """Путь к локальному файлу сохранённых паролей (НЕ синхронизируется с сервером)."""
    return get_local_data_dir() / "saved_auth.json"


def load_saved_auth() -> dict[str, Any]:
    """Читает локально сохранённые пароли (admin/dev) из local_data/saved_auth.json."""
    auth_file = get_saved_auth_path()
    if not auth_file.is_file():
        return {}
    try:
        raw = json.loads(auth_file.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def save_local_auth(role: str, password: str) -> None:
    """Сохраняет пароль выбранной роли строго локально в local_data/saved_auth.json."""
    clean_role = "dev" if role == "dev" else "admin"
    data = load_saved_auth()
    data[clean_role] = str(password or "")
    data["last_role"] = clean_role
    auth_file = get_saved_auth_path()
    auth_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = auth_file.parent / f".{auth_file.name}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, auth_file)
    except OSError:
        pass
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def clear_local_auth(role: Optional[str] = None) -> None:
    """Удаляет локально сохранённый пароль для указанной роли (или для всех ролей)."""
    auth_file = get_saved_auth_path()
    if role is None:
        try:
            auth_file.unlink(missing_ok=True)
        except OSError:
            pass
        return
    clean_role = "dev" if role == "dev" else "admin"
    data = load_saved_auth()
    data.pop(clean_role, None)
    if data.get("last_role") == clean_role:
        data.pop("last_role", None)
    remaining = {k: v for k, v in data.items() if k in ("admin", "dev") and v}
    if not remaining:
        try:
            auth_file.unlink(missing_ok=True)
        except OSError:
            pass
        return
    tmp = auth_file.parent / f".{auth_file.name}.{secrets.token_hex(4)}.tmp"
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, auth_file)
    except OSError:
        pass
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


AVATARS_DIR = get_avatars_dir()
BACKGROUNDS_DIR = get_backgrounds_dir()
CHAT_MEDIA_DIR = get_chat_media_dir()

# -----------------------------------------------------------------------------
# Справочные константы: 11 предметов 7 класса (без физ-ры, труда, ИЗО, музыки)
# -----------------------------------------------------------------------------

SEED_SUBJECTS: list[dict[str, Any]] = [
    {'id': 'SUB-01', 'name': 'Алгебра', 'short_name': 'Алгебра', 'priority': 'Высокий', 'lessons_per_week': 5, 'color': '#6229EE', 'icon': '∑', 'sort_order': 1},
    {'id': 'SUB-02', 'name': 'Геометрия', 'short_name': 'Геометрия', 'priority': 'Высокий', 'lessons_per_week': 3, 'color': '#7C3AED', 'icon': '△', 'sort_order': 2},
    {'id': 'SUB-03', 'name': 'Вероятность и статистика', 'short_name': 'Вероятность', 'priority': 'Средний', 'lessons_per_week': 1, 'color': '#8B5CF6', 'icon': '📊', 'sort_order': 3},
    {'id': 'SUB-04', 'name': 'Физика', 'short_name': 'Физика', 'priority': 'Высокий', 'lessons_per_week': 5, 'color': '#0EA5E9', 'icon': '⚛', 'sort_order': 4},
    {'id': 'SUB-05', 'name': 'Английский язык', 'short_name': 'Английский', 'priority': 'Высокий', 'lessons_per_week': 5, 'color': '#2563EB', 'icon': 'A+', 'sort_order': 5},
    {'id': 'SUB-06', 'name': 'Русский язык', 'short_name': 'Русский', 'priority': 'Средний', 'lessons_per_week': 3, 'color': '#EC4899', 'icon': 'Ая', 'sort_order': 6},
    {'id': 'SUB-07', 'name': 'Литература', 'short_name': 'Литература', 'priority': 'Базовый', 'lessons_per_week': 1, 'color': '#F43F5E', 'icon': '📖', 'sort_order': 7},
    {'id': 'SUB-08', 'name': 'Информатика', 'short_name': 'Информатика', 'priority': 'Средний', 'lessons_per_week': 2, 'color': '#06B6D4', 'icon': '💻', 'sort_order': 8},
    {'id': 'SUB-09', 'name': 'История', 'short_name': 'История', 'priority': 'Средний', 'lessons_per_week': 2, 'color': '#D97706', 'icon': '🏛', 'sort_order': 9},
    {'id': 'SUB-10', 'name': 'География', 'short_name': 'География', 'priority': 'Базовый', 'lessons_per_week': 2, 'color': '#10B981', 'icon': '🌍', 'sort_order': 10},
    {'id': 'SUB-11', 'name': 'Биология', 'short_name': 'Биология', 'priority': 'Базовый', 'lessons_per_week': 1, 'color': '#16A34A', 'icon': '🌿', 'sort_order': 11},
]

SEED_TEXTBOOKS: list[dict[str, Any]] = [
    {'id': 'BOOK-01', 'subject_id': 'SUB-01', 'title': 'Математика. Алгебра. 7 класс. Базовый уровень', 'authors': 'Макарычев Ю. Н., Миндюк Н. Г., Нешков К. И., Суворова С. Б. / Под ред. Теляковского С. А.', 'publisher': 'М.: Просвещение', 'year_info': '2023–2025', 'fpu_status': 'Действующий ФПУ'},
    {'id': 'BOOK-02', 'subject_id': 'SUB-02', 'title': 'Математика. Геометрия. 7–9 классы. Базовый уровень', 'authors': 'Атанасян Л. С., Бутузов В. Ф., Кадомцев С. Б., Позняк Э. Г., Юдина И. И.', 'publisher': 'М.: Просвещение', 'year_info': '2023–2025', 'fpu_status': 'Действующий ФПУ'},
    {'id': 'BOOK-03', 'subject_id': 'SUB-03', 'title': 'Математика. Вероятность и статистика. 7–9 классы. Базовый уровень (в 2 ч., ч. 1)', 'authors': 'Высоцкий И. Р., Ященко И. В.', 'publisher': 'М.: Просвещение', 'year_info': '2023–2025', 'fpu_status': 'Действующий ФПУ'},
    {'id': 'BOOK-04', 'subject_id': 'SUB-04', 'title': 'Физика. 7 класс. Базовый уровень', 'authors': 'Пёрышкин И. М., Иванов А. И.', 'publisher': 'М.: Просвещение', 'year_info': '2023–2025', 'fpu_status': 'Действующий ФПУ'},
    {'id': 'BOOK-05', 'subject_id': 'SUB-05', 'title': 'Английский язык. 7 класс (серия «Английский в фокусе» / Spotlight)', 'authors': 'Ваулина Ю. Е., Дули Д., Подоляко О. Е., Эванс В.', 'publisher': 'М.: Просвещение', 'year_info': '2023–2025', 'fpu_status': 'Действующий ФПУ'},
    {'id': 'BOOK-06', 'subject_id': 'SUB-06', 'title': 'Русский язык. 7 класс (в 2 частях)', 'authors': 'Баранов М. Т., Ладыженская Т. А., Тростенцова Л. А. и др.', 'publisher': 'М.: Просвещение', 'year_info': '2023–2025', 'fpu_status': 'Действующий ФПУ'},
    {'id': 'BOOK-07', 'subject_id': 'SUB-07', 'title': 'Литература. 7 класс (в 2 частях)', 'authors': 'Коровина В. Я., Журавлёв В. П., Коровин В. И.', 'publisher': 'М.: Просвещение', 'year_info': '2023–2025', 'fpu_status': 'Действующий ФПУ'},
    {'id': 'BOOK-08', 'subject_id': 'SUB-08', 'title': 'Информатика. 7 класс. Базовый уровень', 'authors': 'Босова Л. Л., Босова А. Ю.', 'publisher': 'М.: Просвещение (БИНОМ)', 'year_info': '2023–2025', 'fpu_status': 'Действующий ФПУ'},
    {'id': 'BOOK-09', 'subject_id': 'SUB-09', 'title': 'История России (XVI–XVII вв.) и Всеобщая история (Новое время). 7 класс', 'authors': 'Арсентьев Н. М., Данилов А. А. и др. / Юдовская А. Я. и др.', 'publisher': 'М.: Просвещение', 'year_info': '2023–2025', 'fpu_status': 'Действующий ФПУ'},
    {'id': 'BOOK-10', 'subject_id': 'SUB-10', 'title': 'География. 7 класс (серия «Полярная звезда»)', 'authors': 'Алексеев А. И., Николина В. В., Липкина Е. К. и др.', 'publisher': 'М.: Просвещение', 'year_info': '2023–2025', 'fpu_status': 'Действующий ФПУ'},
    {'id': 'BOOK-11', 'subject_id': 'SUB-11', 'title': 'Биология. 7 класс. Базовый уровень (линия «Линия жизни»)', 'authors': 'Пасечник В. В., Суматохин С. В., Гапонюк З. Г., Швецов Г. Г.', 'publisher': 'М.: Просвещение', 'year_info': '2023–2025', 'fpu_status': 'Действующий ФПУ'},
]

# Фиксированная сетка рабочего дня (10:00–17:00)
DAILY_SLOTS: list[dict[str, Any]] = [
    {'slot': 0, 'kind': 'breakfast', 'start': '10:00', 'end': '11:00', 'label': 'Завтрак'},
    {'slot': 1, 'kind': 'lesson', 'start': '11:00', 'end': '11:45', 'label': 'Урок 1'},
    {'slot': 2, 'kind': 'lesson', 'start': '11:55', 'end': '12:40', 'label': 'Урок 2'},
    {'slot': 3, 'kind': 'lesson', 'start': '12:50', 'end': '13:35', 'label': 'Урок 3'},
    {'slot': 4, 'kind': 'lunch', 'start': '14:00', 'end': '15:00', 'label': 'Обед'},
    {'slot': 5, 'kind': 'lesson', 'start': '15:00', 'end': '15:45', 'label': 'Урок 4'},
    {'slot': 6, 'kind': 'lesson', 'start': '15:55', 'end': '16:40', 'label': 'Урок 5'},
    {'slot': 7, 'kind': 'lesson', 'start': '16:45', 'end': '17:00', 'label': 'Урок 6 (итоги / практика)'},
]

WEEKDAYS_RU = ['Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница']

# Сбалансированная матрица 30 уроков/неделю (Пн–Пт × 6 уроков)
DEFAULT_WEEKLY_MATRIX: dict[int, list[tuple[int, str]]] = {
    0: [(1, 'SUB-01'), (2, 'SUB-04'), (3, 'SUB-05'), (5, 'SUB-06'), (6, 'SUB-02'), (7, 'SUB-09')],
    1: [(1, 'SUB-04'), (2, 'SUB-01'), (3, 'SUB-05'), (5, 'SUB-08'), (6, 'SUB-10'), (7, 'SUB-06')],
    2: [(1, 'SUB-01'), (2, 'SUB-02'), (3, 'SUB-04'), (5, 'SUB-05'), (6, 'SUB-11'), (7, 'SUB-07')],
    3: [(1, 'SUB-04'), (2, 'SUB-01'), (3, 'SUB-05'), (5, 'SUB-06'), (6, 'SUB-09'), (7, 'SUB-03')],
    4: [(1, 'SUB-01'), (2, 'SUB-02'), (3, 'SUB-04'), (5, 'SUB-05'), (6, 'SUB-08'), (7, 'SUB-10')],
}

# Полный учебный план 7 класса РФ (109 тем по 11 предметам)
SEED_TOPICS: list[tuple[str, str, str, int, str, str, str]] = [
    ('ALG-01', 'SUB-01', 'BOOK-01', 1, 'Числовые выражения и выражения с переменными', '§1, п. 1–2', 'Месяц 1'),
    ('ALG-02', 'SUB-01', 'BOOK-01', 2, 'Сравнение значений выражений. Свойства действий над числами', '§1, п. 3–4', 'Месяц 1'),
    ('ALG-03', 'SUB-01', 'BOOK-01', 3, 'Тождества и тождественные преобразования выражений', '§2, п. 5–6', 'Месяц 1'),
    ('ALG-04', 'SUB-01', 'BOOK-01', 4, 'Уравнение и его корни. Линейное уравнение с одной переменной', '§3, п. 7–8', 'Месяц 1'),
    ('ALG-05', 'SUB-01', 'BOOK-01', 5, 'Решение текстовых задач с помощью линейных уравнений', '§3, п. 9', 'Месяц 1'),
    ('ALG-06', 'SUB-01', 'BOOK-01', 6, 'Понятие функции. Вычисление значений функции по формуле', '§4, п. 10–11', 'Месяц 2'),
    ('ALG-07', 'SUB-01', 'BOOK-01', 7, 'График функции. Прямая пропорциональность и её график', '§4–5, п. 12–13', 'Месяц 2'),
    ('ALG-08', 'SUB-01', 'BOOK-01', 8, 'Линейная функция и её график. Взаимное расположение графиков', '§5, п. 14', 'Месяц 2'),
    ('ALG-09', 'SUB-01', 'BOOK-01', 9, 'Степень с натуральным показателем. Умножение и деление степеней', '§6, п. 15–16', 'Месяц 2'),
    ('ALG-10', 'SUB-01', 'BOOK-01', 10, 'Возведение в степень произведения и степени', '§6, п. 17', 'Месяц 2'),
    ('ALG-11', 'SUB-01', 'BOOK-01', 11, 'Одночлен и его стандартный вид. Умножение и возведение одночленов в степень', '§7, п. 18–19', 'Месяц 3'),
    ('ALG-12', 'SUB-01', 'BOOK-01', 12, 'Многочлен и его стандартный вид. Сложение и вычитание многочленов', '§8, п. 21–22', 'Месяц 3'),
    ('ALG-13', 'SUB-01', 'BOOK-01', 13, 'Умножение одночлена на многочлен и многочлена на многочлен', '§9–10, п. 23–25', 'Месяц 3'),
    ('ALG-14', 'SUB-01', 'BOOK-01', 14, 'Разложение многочленов на множители: вынесение общего множителя и группировка', '§9–10, п. 24, 26', 'Месяц 3'),
    ('ALG-15', 'SUB-01', 'BOOK-01', 15, 'Формулы сокращённого умножения: квадрат суммы/разности, разность квадратов, кубы', '§11–13, п. 27–32', 'Месяц 4'),
    ('ALG-16', 'SUB-01', 'BOOK-01', 16, 'Линейное уравнение с двумя переменными и его график', '§14, п. 33–35', 'Месяц 4'),
    ('ALG-17', 'SUB-01', 'BOOK-01', 17, 'Системы линейных уравнений: способы подстановки, сложения и текстовые задачи', '§15, п. 36–39', 'Месяц 5'),
    ('GEO-01', 'SUB-02', 'BOOK-02', 1, 'Прямая и отрезок. Луч и угол. Сравнение отрезков и углов', 'Гл. I, §1–3', 'Месяц 1'),
    ('GEO-02', 'SUB-02', 'BOOK-02', 2, 'Измерение отрезков и углов. Смежные и вертикальные углы. Перпендикулярные прямые', 'Гл. I, §4–6', 'Месяц 1'),
    ('GEO-03', 'SUB-02', 'BOOK-02', 3, 'Треугольник. Первый признак равенства треугольников', 'Гл. II, §1', 'Месяц 2'),
    ('GEO-04', 'SUB-02', 'BOOK-02', 4, 'Медианы, биссектрисы и высоты. Свойства равнобедренного треугольника', 'Гл. II, §2', 'Месяц 2'),
    ('GEO-05', 'SUB-02', 'BOOK-02', 5, 'Второй и третий признаки равенства треугольников', 'Гл. II, §3', 'Месяц 3'),
    ('GEO-06', 'SUB-02', 'BOOK-02', 6, 'Окружность и задачи на построение циркулем и линейкой', 'Гл. II, §4', 'Месяц 3'),
    ('GEO-07', 'SUB-02', 'BOOK-02', 7, 'Признаки параллельности двух прямых. Аксиома параллельных прямых', 'Гл. III, §1–2', 'Месяц 4'),
    ('GEO-08', 'SUB-02', 'BOOK-02', 8, 'Свойства параллельных прямых. Сумма углов треугольника', 'Гл. III, §2; Гл. IV, §1', 'Месяц 4'),
    ('GEO-09', 'SUB-02', 'BOOK-02', 9, 'Соотношения между сторонами и углами треугольника. Неравенство треугольника', 'Гл. IV, §2', 'Месяц 5'),
    ('GEO-10', 'SUB-02', 'BOOK-02', 10, 'Прямоугольные треугольники: свойства, признаки равенства и расстояние до прямой', 'Гл. IV, §3–4', 'Месяц 5'),
    ('PRB-01', 'SUB-03', 'BOOK-03', 1, 'Представление данных в таблицах. Упорядочивание и поиск информации', 'Гл. I, §1–3', 'Месяц 1'),
    ('PRB-02', 'SUB-03', 'BOOK-03', 2, 'Столбиковые и круговые диаграммы. Чтение графиков', 'Гл. II, §4–6', 'Месяц 2'),
    ('PRB-03', 'SUB-03', 'BOOK-03', 3, 'Среднее арифметическое, медиана, наибольшее/наименьшее значение, размах', 'Гл. III, §7–10', 'Месяц 3'),
    ('PRB-04', 'SUB-03', 'BOOK-03', 4, 'Случайная изменчивость. Частота значения в массиве данных', 'Гл. IV, §11–13', 'Месяц 4'),
    ('PRB-05', 'SUB-03', 'BOOK-03', 5, 'Графы: вершины, рёбра, степень вершины, цепи и циклы', 'Гл. V, §14–16', 'Месяц 4'),
    ('PRB-06', 'SUB-03', 'BOOK-03', 6, 'Случайные события, вероятность и частота. Опыты с равновозможными исходами', 'Гл. VI, §17–20', 'Месяц 5'),
    ('PHY-01', 'SUB-04', 'BOOK-04', 1, 'Что изучает физика. Физические явления, величины и измерения. Погрешность', 'Гл. 1, §1–6', 'Месяц 1'),
    ('PHY-02', 'SUB-04', 'BOOK-04', 2, 'Строение вещества. Молекулы, диффузия, взаимодействие молекул', 'Гл. 2, §7–11', 'Месяц 1'),
    ('PHY-03', 'SUB-04', 'BOOK-04', 3, 'Три агрегатных состояния вещества и их молекулярное строение', 'Гл. 2, §12–13', 'Месяц 1'),
    ('PHY-04', 'SUB-04', 'BOOK-04', 4, 'Механическое движение. Траектория, путь, равномерное и неравномерное движение', 'Гл. 3, §14–15', 'Месяц 1'),
    ('PHY-05', 'SUB-04', 'BOOK-04', 5, 'Скорость. Расчёт пути и времени движения. Средняя скорость', 'Гл. 3, §16–17', 'Месяц 2'),
    ('PHY-06', 'SUB-04', 'BOOK-04', 6, 'Инерция. Взаимодействие тел. Масса тела и её измерение', 'Гл. 3, §18–20', 'Месяц 2'),
    ('PHY-07', 'SUB-04', 'BOOK-04', 7, 'Плотность вещества. Расчёт массы и объёма тела по плотности', 'Гл. 3, §21–23', 'Месяц 2'),
    ('PHY-08', 'SUB-04', 'BOOK-04', 8, 'Сила. Сила тяжести, сила упругости (закон Гука), вес тела, динамометр', 'Гл. 3, §24–29', 'Месяц 2'),
    ('PHY-09', 'SUB-04', 'BOOK-04', 9, 'Сложение двух сил по одной прямой. Сила трения (покоя, скольжения, качения)', 'Гл. 3, §30–34', 'Месяц 3'),
    ('PHY-10', 'SUB-04', 'BOOK-04', 10, 'Давление твёрдых тел. Давление газа и закон Паскаля', 'Гл. 4, §35–38', 'Месяц 3'),
    ('PHY-11', 'SUB-04', 'BOOK-04', 11, 'Давление в жидкости и газе. Сообщающиеся сосуды', 'Гл. 4, §39–41', 'Месяц 3'),
    ('PHY-12', 'SUB-04', 'BOOK-04', 12, 'Атмосферное давление. Опыт Торричелли, барометры, манометры, гидравлический пресс', 'Гл. 4, §42–49', 'Месяц 4'),
    ('PHY-13', 'SUB-04', 'BOOK-04', 13, 'Выталкивающая (Архимедова) сила. Плавание тел и судов, воздухоплавание', 'Гл. 4, §50–54', 'Месяц 4'),
    ('PHY-14', 'SUB-04', 'BOOK-04', 14, 'Механическая работа и мощность. Единицы измерения и расчётные задачи', 'Гл. 5, §55–56', 'Месяц 4'),
    ('PHY-15', 'SUB-04', 'BOOK-04', 15, 'Простые механизмы: рычаг, момент силы, блоки, «золотое правило» механики, КПД', 'Гл. 5, §57–65', 'Месяц 5'),
    ('PHY-16', 'SUB-04', 'BOOK-04', 16, 'Потенциальная и кинетическая энергия. Закон сохранения механической энергии', 'Гл. 5, §66–68', 'Месяц 5'),
    ('ENG-01', 'SUB-05', 'BOOK-05', 1, "Module 1. Lifestyles: Present Simple vs Present Continuous, советы should/shouldn't", 'Module 1, pp. 5–14', 'Месяц 1'),
    ('ENG-02', 'SUB-05', 'BOOK-05', 2, 'Module 2. Tale time: Past Simple (regular/irregular verbs), конструкция used to', 'Module 2, pp. 15–24', 'Месяц 1'),
    ('ENG-03', 'SUB-05', 'BOOK-05', 3, 'Module 3. Profiles: Relative pronouns/adverbs, -ed/-ing participles, порядок прилагательных', 'Module 3, pp. 25–34', 'Месяц 2'),
    ('ENG-04', 'SUB-05', 'BOOK-05', 4, 'Module 4. In the news: Past Continuous и Past Simple vs Past Continuous', 'Module 4, pp. 35–44', 'Месяц 2'),
    ('ENG-05', 'SUB-05', 'BOOK-05', 5, 'Module 5. What the future holds: Future Simple, be going to, Conditionals 0 & 1', 'Module 5, pp. 45–54', 'Месяц 3'),
    ('ENG-06', 'SUB-05', 'BOOK-05', 6, 'Module 6. Having fun: Present Perfect (already, yet, just, ever, never, since, for)', 'Module 6, pp. 55–64', 'Месяц 3'),
    ('ENG-07', 'SUB-05', 'BOOK-05', 7, 'Module 7. In the spotlight: Степени сравнения прилагательных, Present Perfect vs Past Simple', 'Module 7, pp. 65–74', 'Месяц 4'),
    ('ENG-08', 'SUB-05', 'BOOK-05', 8, "Module 8. Green issues: Present Perfect Continuous, have to/don't have to, Question Tags", 'Module 8, pp. 75–84', 'Месяц 4'),
    ('ENG-09', 'SUB-05', 'BOOK-05', 9, 'Module 9. Shopping time: Countable/Uncountable, quantifiers, Present Perfect vs Continuous', 'Module 9, pp. 85–94', 'Месяц 5'),
    ('ENG-10', 'SUB-05', 'BOOK-05', 10, 'Module 10. Healthy body, healthy mind: модальные глаголы, возвратные местоимения, повторение', 'Module 10, pp. 95–104', 'Месяц 5'),
    ('RUS-01', 'SUB-06', 'BOOK-06', 1, 'Повторение изученного в 5–6 классах: фонетика, орфография, части речи, синтаксис', 'Ч. 1, §1–11', 'Месяц 1'),
    ('RUS-02', 'SUB-06', 'BOOK-06', 2, 'Причастие как часть речи. Действительные и страдательные причастия', 'Ч. 1, §12–19', 'Месяц 1'),
    ('RUS-03', 'SUB-06', 'BOOK-06', 3, 'Причастный оборот и знаки препинания при нём', 'Ч. 1, §14', 'Месяц 2'),
    ('RUS-04', 'SUB-06', 'BOOK-06', 4, 'Правописание Н и НН в причастиях, суффиксов причастий и НЕ с причастиями', 'Ч. 1, §20–26', 'Месяц 2'),
    ('RUS-05', 'SUB-06', 'BOOK-06', 5, 'Деепричастие и деепричастный оборот. Пунктуация и НЕ с деепричастиями', 'Ч. 1, §27–31', 'Месяц 3'),
    ('RUS-06', 'SUB-06', 'BOOK-06', 6, 'Наречие: разряды, степени сравнения, слитное/раздельное/дефисное написание, НЕ и НИ', 'Ч. 2, §32–44', 'Месяц 3'),
    ('RUS-07', 'SUB-06', 'BOOK-06', 7, 'Категория состояния и отличие слов категории состояния от наречий', 'Ч. 2, §45–48', 'Месяц 4'),
    ('RUS-08', 'SUB-06', 'BOOK-06', 8, 'Предлог: производные и непроизводные предлоги, правописание предлогов', 'Ч. 2, §49–56', 'Месяц 4'),
    ('RUS-09', 'SUB-06', 'BOOK-06', 9, 'Союз: сочинительные и подчинительные союзы, слитное/раздельное написание', 'Ч. 2, §57–64', 'Месяц 5'),
    ('RUS-10', 'SUB-06', 'BOOK-06', 10, 'Частица (НЕ и НИ) и междометие. Итоговое повторение орфографии и пунктуации', 'Ч. 2, §65–76', 'Месяц 5'),
    ('LIT-01', 'SUB-07', 'BOOK-07', 1, 'Древнерусская литература и устное народное творчество (предания, былины, поучения)', 'Ч. 1, разд. 1–2', 'Месяц 1'),
    ('LIT-02', 'SUB-07', 'BOOK-07', 2, 'А. С. Пушкин: «Полтава», «Медный всадник», «Повести Белкина» («Станционный смотритель»)', 'Ч. 1, разд. 3', 'Месяц 2'),
    ('LIT-03', 'SUB-07', 'BOOK-07', 3, 'М. Ю. Лермонтов: «Песня про купца Калашникова» и лирика', 'Ч. 1, разд. 3', 'Месяц 2'),
    ('LIT-04', 'SUB-07', 'BOOK-07', 4, 'Н. В. Гоголь: повесть «Тарас Бульба» — проблематика и характеры героев', 'Ч. 1, разд. 3', 'Месяц 3'),
    ('LIT-05', 'SUB-07', 'BOOK-07', 5, 'И. С. Тургенев («Бирюк», стихотворения в прозе) и Н. А. Некрасов («Русские женщины»)', 'Ч. 1, разд. 3', 'Месяц 3'),
    ('LIT-06', 'SUB-07', 'BOOK-07', 6, 'М. Е. Салтыков-Щедрин (сказки), Л. Н. Толстой («Детство»), А. П. Чехов (рассказы)', 'Ч. 2, разд. 1', 'Месяц 4'),
    ('LIT-07', 'SUB-07', 'BOOK-07', 7, 'Литература XX века: М. Горький («Данко»), А. Платонов («Юшка»), Ф. Абрамов, Е. Носов', 'Ч. 2, разд. 2', 'Месяц 4'),
    ('LIT-08', 'SUB-07', 'BOOK-07', 8, 'Поэзия о Великой Отечественной войне и зарубежная классика (О. Генри, Р. Брэдбери)', 'Ч. 2, разд. 3–4', 'Месяц 5'),
    ('INF-01', 'SUB-08', 'BOOK-08', 1, 'Информация и информационные процессы. Представление и кодирование информации', 'Гл. 1, §1.1–1.4', 'Месяц 1'),
    ('INF-02', 'SUB-08', 'BOOK-08', 2, 'Двоичное кодирование и измерение информации (бит, байт, КБ, МБ, формула Хартли)', 'Гл. 1, §1.5–1.6', 'Месяц 2'),
    ('INF-03', 'SUB-08', 'BOOK-08', 3, 'Устройство компьютера, программное обеспечение и файловая система', 'Гл. 2, §2.1–2.5', 'Месяц 3'),
    ('INF-04', 'SUB-08', 'BOOK-08', 4, 'Обработка графической информации: растровая и векторная графика, объём изображения', 'Гл. 3, §3.1–3.3', 'Месяц 3'),
    ('INF-05', 'SUB-08', 'BOOK-08', 5, 'Обработка текстовой информации: структура документа, форматирование, кодировки текста', 'Гл. 4, §4.1–4.6', 'Месяц 4'),
    ('INF-06', 'SUB-08', 'BOOK-08', 6, 'Мультимедиа, звук/видео, презентации и основы алгоритмизации и безопасности в сети', 'Гл. 5, §5.1–5.3', 'Месяц 5'),
    ('HIS-01', 'SUB-09', 'BOOK-09', 1, 'Всеобщая история: Великие географические открытия и становление колониальных империй', 'Всеобщая, §1–4', 'Месяц 1'),
    ('HIS-02', 'SUB-09', 'BOOK-09', 2, 'Эпоха Возрождения, Реформация и Контрреформация в Европе XVI века', 'Всеобщая, §5–10', 'Месяц 1'),
    ('HIS-03', 'SUB-09', 'BOOK-09', 3, 'Европейский абсолютизм, Английская революция XVII века и международные отношения', 'Всеобщая, §11–18', 'Месяц 2'),
    ('HIS-04', 'SUB-09', 'BOOK-09', 4, 'Россия в правление Ивана IV Грозного: реформы Избранной рады и внешняя политика', 'История России, §1–8', 'Месяц 2'),
    ('HIS-05', 'SUB-09', 'BOOK-09', 5, 'Опричнина, Ливонская война и итоги правления Ивана IV. Фёдор Иванович и Борис Годунов', 'История России, §9–13', 'Месяц 3'),
    ('HIS-06', 'SUB-09', 'BOOK-09', 6, 'Смутное время начала XVII века: Лжедмитрий, интервенция, ополчения Минина и Пожарского', 'История России, §14–16', 'Месяц 3'),
    ('HIS-07', 'SUB-09', 'BOOK-09', 7, 'Воцарение Романовых. Михаил Фёдорович и Алексей Михайлович. Соборное уложение 1649 г.', 'История России, §17–21', 'Месяц 4'),
    ('HIS-08', 'SUB-09', 'BOOK-09', 8, '«Бунташный век»: церковный раскол, восстание Степана Разина, внешняя политика XVII в.', 'История России, §22–25', 'Месяц 4'),
    ('HIS-09', 'SUB-09', 'BOOK-09', 9, 'Культура, быт и освоение Сибири и Дальнего Востока в XVI–XVII веках', 'История России, §26–28', 'Месяц 5'),
    ('GGR-01', 'SUB-10', 'BOOK-10', 1, 'Человек на Земле: численность, расселение, народы, языки, религии, страны мира', 'Разд. 1, §1–6', 'Месяц 1'),
    ('GGR-02', 'SUB-10', 'BOOK-10', 2, 'Литосфера и рельеф Земли. Теория литосферных плит, климатические пояса и циркуляция', 'Разд. 2, §7–12', 'Месяц 1'),
    ('GGR-03', 'SUB-10', 'BOOK-10', 3, 'Мировой океан, течения и природные зоны Земли (закон широтной зональности)', 'Разд. 2, §13–17', 'Месяц 2'),
    ('GGR-04', 'SUB-10', 'BOOK-10', 4, 'Африка: географическое положение, рельеф, климат, реки, природные зоны и страны', 'Разд. 3, §18–23', 'Месяц 2'),
    ('GGR-05', 'SUB-10', 'BOOK-10', 5, 'Австралия и Океания: особенности природы, эндемики и хозяйство', 'Разд. 3, §24–27', 'Месяц 3'),
    ('GGR-06', 'SUB-10', 'BOOK-10', 6, 'Антарктида: открытие, ледниковый покров, климат и научные исследования', 'Разд. 3, §28–29', 'Месяц 3'),
    ('GGR-07', 'SUB-10', 'BOOK-10', 7, 'Южная Америка: Анды и равнины, Амазонка, климат, природные зоны и государства', 'Разд. 3, §30–35', 'Месяц 4'),
    ('GGR-08', 'SUB-10', 'BOOK-10', 8, 'Северная Америка: рельеф, климат, Великие озёра, природные зоны, США и Канада', 'Разд. 3, §36–41', 'Месяц 4'),
    ('GGR-09', 'SUB-10', 'BOOK-10', 9, 'Евразия: рельеф, климат, внутренние воды, природные зоны, Европа и Азия', 'Разд. 3, §42–55', 'Месяц 5'),
    ('BIO-01', 'SUB-11', 'BOOK-11', 1, 'Систематика растений и многообразие растительного мира. Водоросли', 'Гл. 1–2, §1–6', 'Месяц 1'),
    ('BIO-02', 'SUB-11', 'BOOK-11', 2, 'Высшие споровые растения: мхи, плауны, хвощи, папоротники (жизненные циклы)', 'Гл. 2, §7–10', 'Месяц 2'),
    ('BIO-03', 'SUB-11', 'BOOK-11', 3, 'Голосеменные растения: строение, размножение и значение хвойных', 'Гл. 2, §11–12', 'Месяц 2'),
    ('BIO-04', 'SUB-11', 'BOOK-11', 4, 'Покрытосеменные (цветковые) растения: классы Двудольные и Однодольные', 'Гл. 2, §13–15', 'Месяц 3'),
    ('BIO-05', 'SUB-11', 'BOOK-11', 5, 'Основные семейства цветковых: Крестоцветные, Розоцветные, Паслёновые, Бобовые, Сложноцветные, Злаки', 'Гл. 2, §16–20', 'Месяц 3'),
    ('BIO-06', 'SUB-11', 'BOOK-11', 6, 'Развитие растительного мира на Земле. Культурные растения и основы селекции', 'Гл. 3, §21–24', 'Месяц 4'),
    ('BIO-07', 'SUB-11', 'BOOK-11', 7, 'Царство Бактерии и Царство Грибы. Лишайники — симбиотические организмы', 'Гл. 4, §25–29', 'Месяц 4'),
    ('BIO-08', 'SUB-11', 'BOOK-11', 8, 'Природные сообщества (экосистемы), цепи питания и охрана растительного мира', 'Гл. 5, §30–33', 'Месяц 5'),
]


def hash_password(password: str, salt: Optional[str] = None) -> tuple[str, str]:
    """Безопасное локальное хэширование пароля настроек (PBKDF2-HMAC-SHA256)."""
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return dk.hex(), salt


def verify_password(password: str, stored_hash: str, stored_salt: str) -> bool:
    computed, _ = hash_password(password, stored_salt)
    return secrets.compare_digest(computed, stored_hash)


def score_to_xp(score: int) -> int:
    """Награда XP за оценку темы (при 109 темах и средних оценках 4–5 ведёт к 100 уровню)."""
    return {1: 15, 2: 25, 3: 65, 4: 85, 5: 100}.get(int(score), 50)


def xp_to_level_info(total_xp: int, total_topics: int = 109) -> dict[str, int]:
    """Расчёт уровня 1–100 (сбалансировано: 100% тем на «4–5» ≈ 100 уровень)."""
    max_xp = max(1, total_topics * 95)
    clamped = max(0, int(total_xp))
    if clamped >= max_xp:
        return {
            "level": 100,
            "xp_in_level": 100,
            "xp_for_next": 100,
            "progress_pct": 100,
            "max_xp": max_xp,
        }

    exact_level = 1.0 + 99.0 * (clamped / max_xp)
    level = min(99, max(1, int(exact_level)))
    xp_cur_floor = int(((level - 1) / 99.0) * max_xp)
    xp_next_floor = int((level / 99.0) * max_xp)
    span = max(1, xp_next_floor - xp_cur_floor)
    xp_in = max(0, clamped - xp_cur_floor)
    pct = min(100, int((xp_in / span) * 100))
    return {
        "level": level,
        "xp_in_level": xp_in,
        "xp_for_next": span,
        "progress_pct": pct,
        "max_xp": max_xp,
    }



# -----------------------------------------------------------------------------
# Загрузка клиентской конфигурации (.env / config.json) и работа с медиафайлами
# -----------------------------------------------------------------------------

LEGACY_SERVER_URL = "http://72.4.65.77:8000"
DEFAULT_HTTPS_SERVER_URL = "https://72.4.65.77.sslip.io"


def _is_legacy_server_url(raw_url: Optional[str]) -> bool:
    """Проверяет, является ли URL устаревшим HTTP-адресом сервера."""
    if not raw_url:
        return False
    return str(raw_url).strip().rstrip("/").lower() == LEGACY_SERVER_URL


def _migrate_legacy_url_in_env_file(env_path: Path) -> bool:
    """
    Если в .env в DIARY_SERVER_URL указан старый адрес http://72.4.65.77:8000,
    атомарно заменяет его на https://72.4.65.77.sslip.io, сохраняя остальные строки и формат файла.
    """
    if not env_path.is_file():
        return False
    try:
        original_text = env_path.read_text(encoding="utf-8")
    except Exception:
        return False

    changed = False
    new_lines: list[str] = []
    for raw_line in original_text.splitlines(keepends=True):
        if raw_line.endswith("\r\n"):
            body, eol = raw_line[:-2], "\r\n"
        elif raw_line.endswith("\n"):
            body, eol = raw_line[:-1], "\n"
        elif raw_line.endswith("\r"):
            body, eol = raw_line[:-1], "\r"
        else:
            body, eol = raw_line, ""

        stripped = body.lstrip("\ufeff").strip()
        if not stripped or stripped.startswith("#") or "=" not in body:
            new_lines.append(raw_line)
            continue

        raw_key, raw_rhs = body.split("=", 1)
        if raw_key.lstrip("\ufeff").strip() != "DIARY_SERVER_URL":
            new_lines.append(raw_line)
            continue

        val_part = raw_rhs.strip()
        quote_char = ""
        unquoted = val_part
        if len(val_part) >= 2 and val_part[0] == val_part[-1] and val_part[0] in ("'", '"'):
            quote_char = val_part[0]
            unquoted = val_part[1:-1]

        if _is_legacy_server_url(unquoted):
            replaced_val = f"{quote_char}{DEFAULT_HTTPS_SERVER_URL}{quote_char}" if quote_char else DEFAULT_HTTPS_SERVER_URL
            new_lines.append(f"{raw_key}={replaced_val}{eol}")
            changed = True
        else:
            new_lines.append(raw_line)

    if not changed:
        return False

    updated_text = "".join(new_lines)
    tmp_path = env_path.parent / f".{env_path.name}.{secrets.token_hex(4)}.tmp"
    try:
        tmp_path.write_text(updated_text, encoding="utf-8")
        os.replace(tmp_path, env_path)
    except Exception:
        pass
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return True


def _parse_env_file(env_path: Path) -> dict[str, str]:
    """Читает пары KEY=VALUE из .env файла без перезаписи уже заданных env-переменных."""
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    try:
        from dotenv import dotenv_values  # type: ignore

        raw = dotenv_values(str(env_path))
        return {str(k): str(v) for k, v in raw.items() if k and v is not None}
    except Exception:
        pass

    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            if key:
                values[key] = val
    except Exception:
        pass
    return values


def _load_json_config(base_dir: Path) -> dict[str, Any]:
    """Читает локальный JSON-конфиг (config.json или diary_client.json) рядом с программой."""
    for name in ("config.json", "diary_client.json"):
        cfg_path = base_dir / name
        if cfg_path.is_file():
            try:
                data = json.loads(cfg_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                continue
    return {}


def _resolve_client_config(
    server_url: Optional[str] = None,
    api_key: Optional[str] = None,
    timeout: Optional[float] = None,
) -> tuple[str, str, float]:
    """
    Определяет (server_url, api_key, timeout) по приоритету:
    аргументы -> переменные окружения -> .env рядом с программой -> config.json.

    В собранном PyInstaller .exe (getattr(sys, "frozen", False)) файлы .env и
    config.json ищутся СТРОГО в папке рядом с .exe (Path(sys.executable).parent),
    а не в текущей рабочей директории (CWD) и не во временной папке sys._MEIPASS.
    """
    is_frozen = bool(getattr(sys, "frozen", False))
    base_dir = get_app_base_dir()
    env_vals: dict[str, str] = {}
    app_env = base_dir / ".env"
    if app_env.is_file():
        _migrate_legacy_url_in_env_file(app_env)
    if not is_frozen:
        cwd_env = Path.cwd() / ".env"
        if cwd_env.is_file() and cwd_env.resolve() != app_env.resolve():
            env_vals.update(_parse_env_file(cwd_env))
    if app_env.is_file():
        env_vals.update(_parse_env_file(app_env))
    json_cfg = _load_json_config(base_dir)

    def _pick(explicit: Any, env_key: str, json_keys: tuple[str, ...], default: str) -> str:
        if explicit is not None and str(explicit).strip():
            return str(explicit).strip()
        from_os = os.environ.get(env_key, "").strip()
        if from_os:
            return from_os
        from_env_file = str(env_vals.get(env_key, "")).strip()
        if from_env_file:
            return from_env_file
        for jk in json_keys:
            val = json_cfg.get(jk)
            if val is not None and str(val).strip():
                return str(val).strip()
        return default

    resolved_key = _pick(
        api_key,
        "DIARY_API_KEY",
        ("api_key", "DIARY_API_KEY"),
        "",
    )
    fallback_url = DEFAULT_HTTPS_SERVER_URL if resolved_key else "http://127.0.0.1:8000"
    resolved_url = _pick(
        server_url,
        "DIARY_SERVER_URL",
        ("server_url", "api_url", "DIARY_SERVER_URL"),
        fallback_url,
    ).rstrip("/")
    if not (server_url is not None and str(server_url).strip()) and _is_legacy_server_url(resolved_url):
        resolved_url = DEFAULT_HTTPS_SERVER_URL
        if _is_legacy_server_url(os.environ.get("DIARY_SERVER_URL", "")):
            os.environ["DIARY_SERVER_URL"] = DEFAULT_HTTPS_SERVER_URL
    raw_timeout = _pick(
        timeout,
        "DIARY_REQUEST_TIMEOUT",
        ("timeout", "request_timeout", "DIARY_REQUEST_TIMEOUT"),
        "15",
    )
    try:
        resolved_timeout = max(2.0, float(raw_timeout))
    except ValueError:
        resolved_timeout = 15.0

    return resolved_url, resolved_key, resolved_timeout


def _extract_media_filename(raw_path: Optional[str]) -> str:
    """Извлекает безопасное имя файла из Windows/POSIX пути."""
    if not raw_path:
        return ""
    cleaned = str(raw_path).strip().replace("\\", "/")
    if not cleaned:
        return ""
    name = cleaned.rsplit("/", 1)[-1].strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        return ""
    return name


def _to_iso_date(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()[:10]


class StudyDatabase:
    """
    HTTP-клиент к удалённому REST API серверу «Дневника самообучающегося».
    Полностью совместим по сигнатурам и возвращаемым форматам с локальным StudyDatabase.
    """

    def __init__(
        self,
        db_path: Optional[Path] = None,
        server_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> None:
        self.db_path = Path(db_path) if db_path else (get_local_data_dir() / "study_diary.db")
        self.base_url, self.api_key, self.timeout = _resolve_client_config(
            server_url=server_url,
            api_key=api_key,
            timeout=timeout,
        )
        self.session = requests.Session()
        retry = Retry(
            total=2,
            connect=2,
            read=1,
            backoff_factor=0.3,
            status_forcelist=(502, 503, 504),
            allowed_methods=frozenset({"GET", "HEAD", "OPTIONS"}),
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=8)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)
        if self.api_key:
            self.session.headers.update({"X-API-Key": self.api_key})
        self._missing_chat_media: set[str] = set()

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Базовый HTTP-транспорт и синхронизация медиафайлов
    # ------------------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
        files: Any = None,
        expect_json: bool = True,
        allow_404: bool = False,
    ) -> Any:
        url = f"{self.base_url}{path}"
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        try:
            resp = self.session.request(
                method=method,
                url=url,
                params=clean_params or None,
                json=json_body,
                files=files,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ConnectionError(
                f"Не удалось подключиться к серверу дневника ({self.base_url}): {exc}"
            ) from exc

        if allow_404 and resp.status_code == 404:
            return None

        if resp.status_code >= 400:
            detail = ""
            error_type = ""
            try:
                err_data = resp.json()
                if isinstance(err_data, dict):
                    detail = str(err_data.get("detail") or "")
                    error_type = str(err_data.get("error_type") or "")
            except Exception:
                detail = resp.text.strip()[:300]

            if resp.status_code == 400 and error_type == "ValueError":
                raise ValueError(detail or "Некорректные данные запроса")
            if resp.status_code == 401:
                raise ConnectionError(
                    "Ошибка авторизации (401): неверный или отсутствующий DIARY_API_KEY."
                )
            raise ConnectionError(
                f"Ошибка сервера ({resp.status_code}) при {method} {path}: {detail or resp.reason}"
            )

        if not expect_json:
            return resp
        return resp.json()

    def check_connection(self) -> dict[str, Any]:
        """Проверяет доступность удалённого сервера и валидность X-API-Key."""
        return self._request("GET", "/api/health")

    @staticmethod
    def _get_media_cache_dir(kind: str) -> Path:
        if kind == "avatars":
            return get_avatars_dir()
        if kind == "backgrounds":
            return get_backgrounds_dir()
        if kind == "chat_media":
            return get_chat_media_dir()
        raise ValueError(f"Неизвестный тип медиафайлов: {kind}")

    def list_remote_media(self, kind: str) -> list[dict[str, Any]]:
        data = self._request("GET", f"/api/files/{kind}")
        return list(data.get("files", []))

    def upload_media_file(self, kind: str, local_path: str | Path) -> str:
        """Загружает локальную картинку на сервер и кэширует её в local_data/<kind>."""
        src = Path(local_path)
        if not src.is_file():
            raise ValueError(f"Файл не найден: {src}")
        with src.open("rb") as fh:
            data = self._request(
                "POST",
                f"/api/files/{kind}",
                files={"file": (src.name, fh, "application/octet-stream")},
            )
        filename = str(data["filename"])
        cache_dir = self._get_media_cache_dir(kind)
        cache_path = cache_dir / filename
        try:
            if not cache_path.is_file() or src.resolve() != cache_path.resolve():
                shutil.copy2(src, cache_path)
        except Exception:
            pass
        return filename

    def ensure_media_cached(self, kind: str, remote_ref: Optional[str]) -> str:
        """Гарантирует наличие файла в локальном кэше и возвращает локальный путь."""
        if not remote_ref:
            return ""
        raw = str(remote_ref).strip()
        if not raw:
            return ""
        filename = _extract_media_filename(raw)
        if not filename:
            return raw if Path(raw).is_file() else ""

        cache_dir = self._get_media_cache_dir(kind)
        local_file = cache_dir / filename
        if local_file.is_file() and local_file.stat().st_size > 0:
            return str(local_file)

        resp = self._request(
            "GET",
            f"/api/files/{kind}/{quote(filename, safe='')}",
            expect_json=False,
            allow_404=True,
        )
        if resp is None:
            return raw if Path(raw).is_file() else ""

        tmp_file = cache_dir / f".{filename}.{secrets.token_hex(4)}.tmp"
        try:
            tmp_file.write_bytes(resp.content)
            os.replace(tmp_file, local_file)
        finally:
            if tmp_file.exists():
                try:
                    tmp_file.unlink()
                except OSError:
                    pass
        return str(local_file)

    def _prepare_media_ref_for_upload(self, kind: str, raw_path: str) -> str:
        cleaned = str(raw_path or "").strip()
        if not cleaned:
            return ""
        candidate = Path(cleaned)
        if candidate.is_file():
            return self.upload_media_file(kind, candidate)
        return _extract_media_filename(cleaned) or cleaned

    def sync_all_media(self) -> dict[str, int]:
        """Скачивает в локальный кэш все отсутствующие аватарки и фоны с сервера."""
        downloaded = {"avatars": 0, "backgrounds": 0}
        for kind in ("avatars", "backgrounds"):
            cache_dir = self._get_media_cache_dir(kind)
            for item in self.list_remote_media(kind):
                fname = str(item.get("filename") or "")
                if fname and not (cache_dir / fname).is_file():
                    self.ensure_media_cached(kind, fname)
                    downloaded[kind] += 1
        return downloaded

    # ------------------------------------------------------------------
    # Настройки, время, календарь РФ и пароль
    # ------------------------------------------------------------------

    def get_day_info(self, target_date: date) -> dict[str, Any]:
        return get_day_info(target_date)

    def is_study_day(self, target_date: date) -> bool:
        return is_study_day(target_date)

    def is_review_period(self, target_date: date) -> bool:
        return is_review_period(target_date)

    def get_template_weekday(self, target_date: date) -> Optional[int]:
        return get_template_weekday(target_date)

    def get_setting(self, key: str, default: str = "") -> str:
        data = self._request("GET", f"/api/settings/{quote(str(key), safe='')}", params={"default": default})
        return str(data.get("value", default))

    def set_setting(self, key: str, value: str) -> None:
        self._request("PUT", f"/api/settings/{quote(str(key), safe='')}", json_body={"value": str(value)})

    def get_review_threshold(self) -> int:
        data = self._request("GET", "/api/settings-meta/review-threshold")
        return int(data.get("review_threshold", 3))

    def check_admin_password(self, password: str) -> bool:
        data = self._request("POST", "/api/auth/verify", json_body={"password": password})
        return bool(data.get("valid", False))

    def verify_password(self, password: str) -> bool:
        """Псевдоним для совместимости с PasswordDialog."""
        return self.check_admin_password(password)

    def check_dev_password(self, password: str) -> bool:
        """Проверяет отдельный пароль разработчика через сервер (или локальный DEV_PASSWORD при 404)."""
        data = self._request(
            "POST",
            "/api/auth/verify-dev",
            json_body={"password": password},
            allow_404=True,
        )
        if data is not None:
            return bool(data.get("valid", False))
        # Резерв, если клиент обновлён раньше перезапуска сервера
        env_dev = os.environ.get("DEV_PASSWORD", "").strip()
        if not env_dev:
            app_env = get_app_base_dir() / ".env"
            env_dev = _parse_env_file(app_env).get("DEV_PASSWORD", "").strip()
        expected = env_dev or "dev1234"
        return secrets.compare_digest(str(password or ""), expected)

    def set_dev_password(self, new_password: str) -> None:
        self._request("PUT", "/api/auth/dev-password", json_body={"new_password": new_password})

    def get_health(self) -> dict[str, Any]:
        return dict(self._request("GET", "/api/health") or {})

    def complete_onboarding(
        self,
        nickname: str,
        avatar_path: str = "",
        password: str = "1234",
        start_iso: str = "",
    ) -> None:
        remote_avatar = self._prepare_media_ref_for_upload("avatars", avatar_path) if avatar_path else ""
        self._request(
            "POST",
            "/api/onboarding/complete",
            json_body={
                "nickname": nickname,
                "avatar_path": remote_avatar,
                "password": password,
                "start_iso": start_iso,
            },
        )

    def set_admin_password(self, new_password: str) -> None:
        self._request("PUT", "/api/auth/password", json_body={"new_password": new_password})

    def get_now(self) -> datetime:
        data = self._request("GET", "/api/time/now")
        return datetime.fromisoformat(str(data["now"]))

    def get_today(self) -> date:
        return self.get_now().date()

    # ------------------------------------------------------------------
    # Профиль и геймификация
    # ------------------------------------------------------------------

    def get_profile(self) -> dict[str, Any]:
        profile = dict(self._request("GET", "/api/profile") or {})
        raw_avatar = str(profile.get("avatar_path") or "").strip()
        if raw_avatar:
            profile["avatar_path"] = self.ensure_media_cached("avatars", raw_avatar)
        return profile

    def update_profile(
        self,
        nickname: Optional[str] = None,
        avatar_path: Optional[str] = None,
        avatar_color: Optional[str] = None,
        onboarding_done: Optional[int] = None,
    ) -> None:
        remote_avatar: Optional[str] = None
        if avatar_path is not None:
            remote_avatar = self._prepare_media_ref_for_upload("avatars", avatar_path)
        self._request(
            "PATCH",
            "/api/profile",
            json_body={
                "nickname": nickname,
                "avatar_path": remote_avatar,
                "avatar_color": avatar_color,
                "onboarding_done": onboarding_done,
            },
        )
    # ------------------------------------------------------------------
    # Запросы справочников: предметы, учебники, темы, история
    # ------------------------------------------------------------------

    def get_subjects(self) -> list[dict[str, Any]]:
        return list(self._request("GET", "/api/subjects") or [])

    def get_subject_by_id(self, subject_id: str) -> Optional[dict[str, Any]]:
        res = self._request("GET", f"/api/subjects/{quote(str(subject_id), safe='')}")
        return dict(res) if res else None

    def get_textbooks(self) -> list[dict[str, Any]]:
        return list(self._request("GET", "/api/textbooks") or [])

    def get_topics(
        self,
        subject_id: Optional[str] = None,
        status: Optional[str] = None,
        search: str = "",
        include_admin_comment: bool = False,
    ) -> list[dict[str, Any]]:
        return list(
            self._request(
                "GET",
                "/api/topics",
                params={
                    "subject_id": subject_id,
                    "status": status,
                    "search": search,
                    "include_admin_comment": include_admin_comment,
                },
            )
            or []
        )

    def get_topic_by_id(
        self,
        topic_id: str,
        include_admin_comment: bool = False,
    ) -> Optional[dict[str, Any]]:
        res = self._request(
            "GET",
            f"/api/topics/{quote(str(topic_id), safe='')}",
            params={"include_admin_comment": include_admin_comment},
        )
        return dict(res) if res else None

    def get_review_topics(
        self,
        subject_id: Optional[str] = None,
        include_admin_comment: bool = False,
    ) -> list[dict[str, Any]]:
        return list(
            self._request(
                "GET",
                "/api/topics/review",
                params={
                    "subject_id": subject_id,
                    "include_admin_comment": include_admin_comment,
                },
            )
            or []
        )

    def get_completed_topics(
        self,
        subject_id: Optional[str] = None,
        min_score: int = 1,
        days_filter: Optional[int] = None,
        include_admin_comment: bool = False,
    ) -> list[dict[str, Any]]:
        return list(
            self._request(
                "GET",
                "/api/topics/completed",
                params={
                    "subject_id": subject_id,
                    "min_score": int(min_score),
                    "days_filter": int(days_filter) if days_filter is not None else None,
                    "include_admin_comment": include_admin_comment,
                },
            )
            or []
        )

    def get_completed_history(
        self,
        limit: int = 500,
        include_admin_comment: bool = False,
    ) -> list[dict[str, Any]]:
        return list(
            self._request(
                "GET",
                "/api/history",
                params={
                    "limit": int(limit),
                    "include_admin_comment": include_admin_comment,
                },
            )
            or []
        )
    # ------------------------------------------------------------------
    # Расписание: недельный шаблон, автогенерация дня, оценки и подзадачи
    # ------------------------------------------------------------------

    def get_weekly_template(self) -> list[dict[str, Any]]:
        return list(self._request("GET", "/api/weekly-template") or [])

    def set_weekly_slot(
        self,
        weekday: int,
        slot_number: int,
        subject_id: str,
        task_text: Optional[str] = None,
    ) -> None:
        self._request(
            "PUT",
            f"/api/weekly-template/{int(weekday)}/{int(slot_number)}",
            json_body={"subject_id": subject_id, "task_text": task_text},
        )

    def ensure_daily_schedule(
        self,
        target_date: date,
        include_admin_comment: bool = False,
    ) -> list[dict[str, Any]]:
        return list(
            self._request(
                "POST",
                f"/api/schedule/day/{_to_iso_date(target_date)}/ensure",
                params={"include_admin_comment": include_admin_comment},
            )
            or []
        )

    def get_daily_plan(
        self,
        target_date: date,
        include_admin_comment: bool = False,
    ) -> list[dict[str, Any]]:
        return list(
            self._request(
                "GET",
                f"/api/schedule/day/{_to_iso_date(target_date)}",
                params={"include_admin_comment": include_admin_comment},
            )
            or []
        )

    def get_daily_plan_by_id(
        self,
        plan_id: int,
        include_admin_comment: bool = False,
    ) -> Optional[dict[str, Any]]:
        res = self._request(
            "GET",
            f"/api/schedule/plan/{int(plan_id)}",
            params={"include_admin_comment": include_admin_comment},
        )
        return dict(res) if res else None

    def update_daily_plan_slot(
        self,
        plan_date: date,
        slot_number: int,
        subject_id: str,
        topic_id: Optional[str],
        is_review: int = 0,
        task_text: str = "",
    ) -> int:
        data = self._request(
            "PUT",
            f"/api/schedule/day/{_to_iso_date(plan_date)}/slot/{int(slot_number)}",
            json_body={
                "subject_id": subject_id,
                "topic_id": topic_id,
                "is_review": int(is_review),
                "task_text": task_text,
            },
        )
        return int(data["plan_id"])

    def clear_future_uncompleted_plans(self, from_date: Optional[date] = None) -> None:
        params = {"from_date": _to_iso_date(from_date)} if from_date is not None else None
        self._request("DELETE", "/api/schedule/future", params=params)

    def get_week_schedule(
        self,
        any_date_in_week: date,
        include_admin_comment: bool = False,
    ) -> dict[date, list[dict[str, Any]]]:
        raw = self._request(
            "GET",
            f"/api/schedule/week/{_to_iso_date(any_date_in_week)}",
            params={"include_admin_comment": include_admin_comment},
        )
        result: dict[date, list[dict[str, Any]]] = {}
        for iso_day, lessons in (raw or {}).items():
            result[date.fromisoformat(str(iso_day))] = list(lessons)
        return result

    def record_topic_score(
        self,
        topic_id: str,
        score: int,
        notes: str = "",
        plan_id: Optional[int] = None,
    ) -> dict[str, Any]:
        return dict(
            self._request(
                "POST",
                f"/api/topics/{quote(str(topic_id), safe='')}/score",
                json_body={
                    "score": int(score),
                    "notes": notes,
                    "plan_id": int(plan_id) if plan_id is not None else None,
                },
            )
            or {}
        )

    def set_topic_admin_review(
        self,
        topic_id: str,
        admin_grade: Optional[int],
        admin_comment: str = "",
    ) -> dict[str, Any]:
        return dict(
            self._request(
                "PUT",
                f"/api/topics/{quote(str(topic_id), safe='')}/admin-review",
                json_body={
                    "admin_grade": sanitize_admin_grade(admin_grade),
                    "admin_comment": admin_comment,
                },
            )
            or {}
        )

    def get_overall_stats(self, min_pass_score: int = 3) -> dict[str, Any]:
        return dict(
            self._request("GET", "/api/stats/overall", params={"min_pass_score": int(min_pass_score)}) or {}
        )

    def get_subject_stats(self, min_pass_score: int = 3) -> list[dict[str, Any]]:
        return list(
            self._request("GET", "/api/stats/subjects", params={"min_pass_score": int(min_pass_score)}) or []
        )

    def get_topic_subtasks(self, topic_id: str) -> list[dict[str, Any]]:
        return list(self._request("GET", f"/api/topics/{quote(str(topic_id), safe='')}/subtasks") or [])

    def set_topic_subtasks(self, topic_id: str, items: list[Any]) -> None:
        self._request(
            "PUT",
            f"/api/topics/{quote(str(topic_id), safe='')}/subtasks",
            json_body={"items": list(items)},
        )

    def get_weekly_template_subtasks(self, weekday: int, slot_number: int) -> list[dict[str, Any]]:
        return list(
            self._request("GET", f"/api/weekly-template/{int(weekday)}/{int(slot_number)}/subtasks") or []
        )

    def set_weekly_template_subtasks(self, weekday: int, slot_number: int, items: list[Any]) -> None:
        self._request(
            "PUT",
            f"/api/weekly-template/{int(weekday)}/{int(slot_number)}/subtasks",
            json_body={"items": list(items)},
        )

    def get_daily_plan_subtasks(self, plan_id: int) -> list[dict[str, Any]]:
        return list(self._request("GET", f"/api/schedule/plan/{int(plan_id)}/subtasks") or [])

    def set_daily_plan_subtasks(self, plan_id: int, items: list[Any]) -> None:
        self._request(
            "PUT",
            f"/api/schedule/plan/{int(plan_id)}/subtasks",
            json_body={"items": list(items)},
        )

    def get_today_subtask_stats(self) -> dict[str, Any]:
        return dict(self._request("GET", "/api/subtasks/today-stats") or {})

    def toggle_daily_plan_subtask(self, subtask_id: int, is_done: bool) -> dict[str, Any]:
        return dict(
            self._request(
                "PATCH",
                f"/api/subtasks/{int(subtask_id)}",
                json_body={"is_done": bool(is_done)},
            )
            or {}
        )

    def can_rate_plan(self, plan_id: Optional[int]) -> tuple[bool, int, int]:
        if plan_id is None:
            return True, 0, 0
        data = self._request("GET", f"/api/schedule/plan/{int(plan_id)}/can-rate")
        return bool(data["allowed"]), int(data["done"]), int(data["total"])

    def get_subtasks(self, plan_id: int) -> list[dict[str, Any]]:
        """Псевдоним для LessonTasksDialog: возвращает id, title/text, textbook_id, textbook_title, is_done/completed."""
        rows = self.get_daily_plan_subtasks(plan_id)
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["text"] = item.get("title", "")
            item["completed"] = bool(item.get("is_done", 0))
            out.append(item)
        return out

    def update_subtask(self, subtask_id: int, completed: bool) -> dict[str, Any]:
        """Псевдоним для LessonTasksDialog: переключает состояние подзадачи и возвращает статистику и награды."""
        return self.toggle_daily_plan_subtask(subtask_id, completed)
    # ------------------------------------------------------------------
    # Геймификация: внутренняя валюта, магазин купонов, достижения Ксено, фон
    # ------------------------------------------------------------------

    def get_coin_balance(self) -> int:
        data = self._request("GET", "/api/coins/balance")
        return int(data.get("balance", 0))

    def adjust_coin_balance(self, delta: int, reason: str = "") -> dict[str, Any]:
        return dict(
            self._request(
                "POST",
                "/api/coins/adjust",
                json_body={"delta": int(delta), "reason": str(reason or "")},
            )
            or {}
        )

    def get_coin_transactions(self, limit: int = 80) -> list[dict[str, Any]]:
        return list(self._request("GET", "/api/coins/transactions", params={"limit": int(limit)}) or [])

    def get_shop_catalog(self, category: Optional[str] = None) -> list[dict[str, Any]]:
        return list(self._request("GET", "/api/shop/catalog", params={"category": category}) or [])

    def buy_shop_item(self, item_id: str) -> dict[str, Any]:
        return dict(self._request("POST", "/api/shop/buy", json_body={"item_id": item_id}) or {})

    def get_shop_purchases(self) -> list[dict[str, Any]]:
        return list(self._request("GET", "/api/shop/purchases") or [])

    def set_purchase_status(self, purchase_id: int, status: str) -> None:
        self._request("PATCH", f"/api/shop/purchases/{int(purchase_id)}", json_body={"status": status})

    def evaluate_achievements(self) -> list[dict[str, Any]]:
        return list(self._request("POST", "/api/achievements/evaluate") or [])

    def get_achievements_status(self) -> list[dict[str, Any]]:
        return list(self._request("GET", "/api/achievements") or [])

    def get_custom_background(self) -> dict[str, Any]:
        """Возвращает локальный кэшированный путь к пользовательскому фону и уровень светлой вуали (0..85%)."""
        data = dict(self._request("GET", "/api/background") or {"path": "", "overlay": 38})
        raw_path = str(data.get("path") or "").strip()
        if raw_path:
            data["path"] = self.ensure_media_cached("backgrounds", raw_path)
        else:
            data["path"] = ""
        data["overlay"] = max(0, min(85, int(data.get("overlay", 38))))
        return data

    def set_custom_background(self, path: Optional[str] = None, overlay: Optional[int] = None) -> None:
        remote_path: Optional[str] = None
        if path is not None:
            remote_path = self._prepare_media_ref_for_upload("backgrounds", str(path))
        self._request(
            "PUT",
            "/api/background",
            json_body={
                "path": remote_path,
                "overlay": int(overlay) if overlay is not None else None,
            },
        )

    # ------------------------------------------------------------------
    # CRUD операции для раздела «Настройки и Администрирование»
    # ------------------------------------------------------------------

    def upsert_subject(
        self,
        subject_id: str,
        name: str,
        short_name: str,
        priority: str,
        lessons_per_week: int,
        color: str,
        icon: str,
        sort_order: int = 50,
    ) -> None:
        self._request(
            "PUT",
            f"/api/subjects/{quote(str(subject_id), safe='')}",
            json_body={
                "name": name,
                "short_name": short_name,
                "priority": priority,
                "lessons_per_week": int(lessons_per_week),
                "color": color,
                "icon": icon,
                "sort_order": int(sort_order),
            },
        )

    def delete_subject(self, subject_id: str) -> None:
        self._request("DELETE", f"/api/subjects/{quote(str(subject_id), safe='')}")

    def upsert_textbook(
        self,
        book_id: str,
        subject_id: str,
        title: str,
        authors: str,
        publisher: str,
        year_info: str,
        fpu_status: str,
    ) -> None:
        self._request(
            "PUT",
            f"/api/textbooks/{quote(str(book_id), safe='')}",
            json_body={
                "subject_id": subject_id,
                "title": title,
                "authors": authors,
                "publisher": publisher,
                "year_info": year_info,
                "fpu_status": fpu_status,
            },
        )

    def delete_textbook(self, book_id: str) -> None:
        self._request("DELETE", f"/api/textbooks/{quote(str(book_id), safe='')}")

    def upsert_topic(
        self,
        topic_id: str,
        subject_id: str,
        textbook_id: Optional[str],
        order_index: int,
        title: str,
        paragraphs: str,
        month_plan: str,
        status: Optional[str] = None,
        last_score: Optional[int] = None,
        admin_grade: Optional[int] = None,
        admin_comment: Optional[str] = None,
        update_admin_fields: bool = False,
    ) -> None:
        self._request(
            "PUT",
            f"/api/topics/{quote(str(topic_id), safe='')}",
            json_body={
                "subject_id": subject_id,
                "textbook_id": textbook_id,
                "order_index": int(order_index),
                "title": title,
                "paragraphs": paragraphs,
                "month_plan": month_plan,
                "status": status,
                "last_score": int(last_score) if last_score is not None else None,
                "admin_grade": sanitize_admin_grade(admin_grade),
                "admin_comment": admin_comment,
                "update_admin_fields": bool(update_admin_fields),
            },
        )

    def delete_topic(self, topic_id: str) -> None:
        self._request("DELETE", f"/api/topics/{quote(str(topic_id), safe='')}")

    def update_history_entry(self, history_id: int, score: int, notes: str) -> None:
        self._request(
            "PATCH",
            f"/api/history/{int(history_id)}",
            json_body={"score": int(score), "notes": notes},
        )

    def delete_history_entry(self, history_id: int) -> None:
        self._request("DELETE", f"/api/history/{int(history_id)}")

    def export_table_to_csv(self, table_key: str, filepath: str) -> int:
        """Экспорт любой административной таблицы в локальный CSV (UTF-8 с BOM для Excel)."""
        if table_key == "subjects":
            rows = self.get_subjects()
            headers = ["id", "name", "short_name", "priority", "lessons_per_week", "color", "icon", "sort_order"]
        elif table_key == "textbooks":
            rows = self.get_textbooks()
            headers = ["id", "subject_id", "subject_name", "title", "authors", "publisher", "year_info", "fpu_status"]
        elif table_key == "topics":
            rows = self.get_topics(include_admin_comment=True)
            headers = [
                "id",
                "subject_name",
                "order_index",
                "title",
                "paragraphs",
                "month_plan",
                "textbook_title",
                "status",
                "last_score",
                "admin_grade",
                "admin_comment",
                "attempts",
                "completed_at",
            ]
        elif table_key == "completed":
            rows = self.get_completed_history(limit=10000, include_admin_comment=True)
            headers = [
                "id",
                "completed_at",
                "subject_name",
                "topic_title",
                "score",
                "admin_grade",
                "admin_comment",
                "xp_earned",
                "subtasks_done",
                "subtasks_total",
                "notes",
            ]
        else:
            raise ValueError(f"Неизвестная таблица: {table_key}")

        with open(filepath, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f, delimiter=";")
            writer.writerow(headers)
            for r in rows:
                writer.writerow([r.get(h, "") for h in headers])
        return len(rows)

    # ------------------------------------------------------------------
    # Семейный чат со скриншотами (синхронизация + локальный кэш)
    # ------------------------------------------------------------------

    def upload_chat_image(self, local_path: str | Path) -> str:
        """Загружает файл картинки/скриншота в /api/chat/upload и кэширует локально."""
        src = Path(local_path)
        if not src.is_file():
            raise ValueError(f"Файл изображения не найден: {src}")
        with src.open("rb") as fh:
            data = self._request(
                "POST",
                "/api/chat/upload",
                files={"file": (src.name, fh, "application/octet-stream")},
            )
        filename = str(data["filename"])
        self._missing_chat_media.discard(filename)
        cache_dir = self._get_media_cache_dir("chat_media")
        cache_path = cache_dir / filename
        try:
            if not cache_path.is_file() or src.resolve() != cache_path.resolve():
                shutil.copy2(src, cache_path)
        except Exception:
            pass
        return filename

    def upload_chat_image_bytes(self, raw_bytes: bytes, filename: str = "screenshot.png") -> str:
        """Загружает байты скриншота (например, из Ctrl+V) в /api/chat/upload и кэширует локально."""
        if not raw_bytes:
            raise ValueError("Изображение пусто.")
        data = self._request(
            "POST",
            "/api/chat/upload",
            files={"file": (filename, raw_bytes, "application/octet-stream")},
        )
        remote_name = str(data["filename"])
        self._missing_chat_media.discard(remote_name)
        cache_dir = self._get_media_cache_dir("chat_media")
        cache_path = cache_dir / remote_name
        if not cache_path.is_file():
            tmp_file = cache_dir / f".{remote_name}.{secrets.token_hex(4)}.tmp"
            try:
                tmp_file.write_bytes(raw_bytes)
                os.replace(tmp_file, cache_path)
            finally:
                if tmp_file.exists():
                    try:
                        tmp_file.unlink()
                    except OSError:
                        pass
        return remote_name

    def ensure_chat_media_cached(self, filename: Optional[str]) -> str:
        """Скачивает картинку чата с сервера в local_data/chat_media при отсутствии в локальном кэше."""
        safe_name = _extract_media_filename(filename)
        if not safe_name:
            return ""
        if safe_name in self._missing_chat_media:
            return ""
        cache_dir = self._get_media_cache_dir("chat_media")
        local_file = cache_dir / safe_name
        if local_file.is_file() and local_file.stat().st_size > 0:
            return str(local_file)

        resp = self._request(
            "GET",
            f"/api/chat/media/{quote(safe_name, safe='')}",
            expect_json=False,
            allow_404=True,
        )
        if resp is None:
            self._missing_chat_media.add(safe_name)
            return ""

        tmp_file = cache_dir / f".{safe_name}.{secrets.token_hex(4)}.tmp"
        try:
            tmp_file.write_bytes(resp.content)
            os.replace(tmp_file, local_file)
        finally:
            if tmp_file.exists():
                try:
                    tmp_file.unlink()
                except OSError:
                    pass
        return str(local_file)

    def get_chat_messages(
        self,
        role: str = "student",
        limit: int = 100,
        cache_media: bool = True,
    ) -> dict[str, Any]:
        """Возвращает последние сообщения чата и число непрочитанных для указанной роли."""
        data = dict(
            self._request(
                "GET",
                "/api/chat/messages",
                params={"role": role, "limit": int(limit)},
            )
            or {"messages": [], "unread_count": 0, "latest_id": 0}
        )
        msgs = list(data.get("messages") or [])
        if cache_media:
            for m in msgs:
                img_name = str(m.get("image_filename") or "").strip()
                m["image_local_path"] = self.ensure_chat_media_cached(img_name) if img_name else ""
        data["messages"] = msgs
        data["unread_count"] = int(data.get("unread_count") or 0)
        data["latest_id"] = int(data.get("latest_id") or 0)
        return data

    def send_chat_message(
        self,
        sender_role: str,
        text: str = "",
        image_path: Optional[str] = None,
        image_bytes: Optional[bytes] = None,
        image_name: str = "screenshot.png",
        sender_name: str = "",
    ) -> dict[str, Any]:
        """Отправляет текстовое сообщение и/или картинку (файлом или байтами) в семейный чат."""
        remote_img = ""
        if image_bytes:
            remote_img = self.upload_chat_image_bytes(image_bytes, filename=image_name)
        elif image_path:
            candidate = Path(str(image_path))
            if candidate.is_file():
                remote_img = self.upload_chat_image(candidate)
            else:
                remote_img = _extract_media_filename(image_path)

        msg = dict(
            self._request(
                "POST",
                "/api/chat/messages",
                json_body={
                    "sender_role": sender_role,
                    "sender_name": sender_name,
                    "text": text,
                    "image_filename": remote_img,
                },
            )
            or {}
        )
        if msg.get("image_filename"):
            msg["image_local_path"] = self.ensure_chat_media_cached(str(msg["image_filename"]))
        else:
            msg["image_local_path"] = ""
        return msg

    def mark_chat_read(self, role: str = "student", up_to_id: Optional[int] = None) -> dict[str, Any]:
        """Отмечает сообщения прочитанными для указанной роли ('student' или 'parents')."""
        return dict(
            self._request(
                "POST",
                "/api/chat/read",
                json_body={
                    "role": role,
                    "up_to_id": int(up_to_id) if up_to_id is not None else None,
                },
            )
            or {"ok": True, "unread_count": 0}
        )

    # ------------------------------------------------------------------
    # Автообновление клиентского .exe с сервера
    # ------------------------------------------------------------------

    def get_client_version_info(self) -> dict[str, Any]:
        """Запрашивает информацию о последней версии клиента с /api/client/version."""
        return dict(self._request("GET", "/api/client/version") or {})

    def download_client_update(
        self,
        dest_path: str | Path,
        progress_callback: Any = None,
        fallback_path: Optional[str | Path] = None,
        replace_retries: int = 5,
        replace_delay_sec: float = 0.5,
    ) -> Path:
        """
        Потоково скачивает StudyDiary7.exe с /api/client/download с колбэком прогресса.
        Устойчиво к блокировкам Windows Defender ([WinError 5]):
        - перед записью удаляет старый dest_path со сбросом атрибута read-only;
        - делает 5 повторных попыток os.replace с паузой 0.5 с;
        - если dest_path всё равно занят, сохраняет файл в fallback_path (уникальное имя с версией).
        """
        target = Path(dest_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        url = f"{self.base_url}/api/client/download"
        headers = {"X-API-Key": self.api_key} if self.api_key else {}
        tmp_path = target.parent / f".{target.name}.{secrets.token_hex(4)}.tmp"

        def _safe_unlink(p: Path) -> None:
            if not p.exists():
                return
            try:
                os.chmod(p, stat.S_IWRITE)
            except OSError:
                pass
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass

        _safe_unlink(target)

        try:
            with requests.get(
                url,
                headers=headers,
                stream=True,
                timeout=(15.0, 120.0),
            ) as resp:
                if resp.status_code == 401:
                    raise ConnectionError("Ошибка авторизации (401) при скачивании обновления.")
                if resp.status_code >= 400:
                    raise ConnectionError(
                        f"Ошибка сервера ({resp.status_code}) при скачивании обновления."
                    )
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                with tmp_path.open("wb") as fh:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if not chunk:
                            continue
                        fh.write(chunk)
                        downloaded += len(chunk)
                        if callable(progress_callback):
                            progress_callback(downloaded, total)

            if tmp_path.stat().st_size == 0:
                raise ConnectionError("Скачанный файл обновления пуст.")

            last_perm_err: Optional[OSError] = None
            max_attempts = max(1, int(replace_retries)) + 1
            for attempt in range(max_attempts):
                _safe_unlink(target)
                try:
                    os.replace(tmp_path, target)
                    return target
                except PermissionError as exc:
                    last_perm_err = exc
                except OSError as exc:
                    if getattr(exc, "winerror", None) in (5, 32):
                        last_perm_err = exc
                    else:
                        raise
                if attempt < max_attempts - 1:
                    time.sleep(max(0.05, float(replace_delay_sec)))

            # Если StudyDiary7_new.exe всё ещё занят (например, антивирусом) —
            # сохраняем под уникальным именем с версией (StudyDiary7_update_<ver>.exe).
            fb = Path(fallback_path) if fallback_path else (
                target.parent / f"StudyDiary7_update_{secrets.token_hex(3)}.exe"
            )
            if fb.exists():
                _safe_unlink(fb)
            if fb.exists():
                fb = fb.with_name(f"{fb.stem}_{secrets.token_hex(3)}{fb.suffix}")

            for attempt in range(3):
                try:
                    os.replace(tmp_path, fb)
                    return fb
                except PermissionError as exc:
                    last_perm_err = exc
                    if attempt < 2:
                        time.sleep(max(0.05, float(replace_delay_sec)))
                except OSError as exc:
                    if getattr(exc, "winerror", None) in (5, 32):
                        last_perm_err = exc
                        if attempt < 2:
                            time.sleep(max(0.05, float(replace_delay_sec)))
                    else:
                        raise

            # Последний резерв: копируем содержимое (чтение часто разрешено даже во время сканирования Defender)
            try:
                shutil.copyfile(tmp_path, fb)
                if fb.is_file() and fb.stat().st_size > 0:
                    return fb
            except OSError as exc:
                last_perm_err = exc

            if last_perm_err is not None:
                raise last_perm_err
            raise PermissionError(f"Не удалось сохранить обновление в {target}")
        except requests.RequestException as exc:
            raise ConnectionError(f"Ошибка сети при скачивании обновления: {exc}") from exc
        finally:
            _safe_unlink(tmp_path)

