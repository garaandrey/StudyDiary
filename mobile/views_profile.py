# -*- coding: utf-8 -*-
"""Вкладка «Профиль»: статистика, достижения, смена роли, проверка обновлений и выход."""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Optional

import flet as ft

from api_client import ApiError, DiaryApiClient
from theme import COLORS, ROLE_META, is_parent_role, role_label
from updater import check_and_prompt_update
from version import MOBILE_VERSION


class ProfileTab:
    """Экран профиля, статистики, достижений и настроек роли/обновлений."""

    def __init__(
        self,
        page: ft.Page,
        get_client: Callable[[], Optional[DiaryApiClient]],
        get_role: Callable[[], str],
        on_change_role: Callable[[str], Awaitable[None]],
        on_logout: Callable[[], Awaitable[None]],
        notify: Callable[[str, str], None],
        on_test_chat_sound: Optional[Callable[[], Awaitable[None]]] = None,
    ) -> None:
        self.page = page
        self._get_client = get_client
        self._get_role = get_role
        self._on_change_role = on_change_role
        self._on_logout = on_logout
        self._notify = notify
        self._on_test_chat_sound = on_test_chat_sound

        self.content_col = ft.Column(spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)
        self.root = ft.Container(expand=True, content=self.content_col)

    async def _test_chat_sound(self) -> None:
        if self._on_test_chat_sound is not None:
            await self._on_test_chat_sound()

    async def refresh(self) -> None:
        client = self._get_client()
        if client is None:
            return
        try:
            profile = await client.get_profile()
            stats = await client.get_overall_stats()
            balance = await client.get_coin_balance()
            achievements = await client.get_achievements()
            self._render(profile, stats, balance, achievements)
        except ApiError as exc:
            self._notify(str(exc), COLORS["red_fg"])
        self.page.update()

    @staticmethod
    def _stat_box(label: str, value: str) -> ft.Control:
        return ft.Column(
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=2,
            controls=[
                ft.Text(value, size=16, weight=ft.FontWeight.BOLD, color=COLORS["purple"]),
                ft.Text(label, size=11, color=COLORS["muted"]),
            ],
        )

    def _render(
        self,
        profile: dict[str, Any],
        stats: dict[str, Any],
        balance: int,
        achievements: list[dict[str, Any]],
    ) -> None:
        cur_role = self._get_role()
        nickname = str(profile.get("nickname") or "Ученик")
        level = int(stats.get("level") or profile.get("level") or 1)
        xp = int(stats.get("xp") or profile.get("xp") or 0)
        streak = int(stats.get("current_streak") or profile.get("streak_days") or 0)
        passed = int(stats.get("passed_topics") or 0)
        total = int(stats.get("total_topics") or 109)
        pct = float(stats.get("completion_pct") or (100.0 * passed / max(1, total)))
        avg_score = stats.get("avg_score")
        avg_str = f"{float(avg_score):.2f}" if avg_score is not None else "—"
        unlocked_cnt = sum(1 for a in achievements if a.get("unlocked"))

        role_buttons = [
            ft.ElevatedButton(
                f"{meta['icon']} {meta['label']}",
                expand=True,
                bgcolor=COLORS["purple"] if cur_role == rkey else COLORS["subcard"],
                color="#FFFFFF" if cur_role == rkey else COLORS["text"],
                on_click=lambda e, rk=rkey: self.page.run_task(self._on_change_role, rk),
            )
            for rkey, meta in ROLE_META.items()
        ]

        settings_controls: list[ft.Control] = []
        if is_parent_role(cur_role):
            settings_controls.extend(
                [
                    ft.Text("Сменить роль", size=14.5, weight=ft.FontWeight.BOLD, color=COLORS["text"]),
                    ft.Row(spacing=8, controls=role_buttons),
                    ft.Divider(height=6, color=COLORS["border"]),
                ]
            )
        settings_controls.extend(
            [
                ft.Text(f"Версия: {MOBILE_VERSION}", size=12.5, color=COLORS["muted"]),
                ft.Row(
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                    controls=[
                        ft.OutlinedButton(
                            "Проверить обновления",
                            icon=ft.Icons.SYSTEM_UPDATE_ALT,
                            on_click=lambda e: self.page.run_task(check_and_prompt_update, self.page, MOBILE_VERSION, True),
                        ),
                        ft.OutlinedButton(
                            "Проверить звук чата",
                            icon=ft.Icons.VOLUME_UP,
                            on_click=lambda e: self.page.run_task(self._test_chat_sound),
                        ),
                    ],
                ),
                ft.OutlinedButton(
                    "Выйти из аккаунта",
                    icon=ft.Icons.LOGOUT,
                    style=ft.ButtonStyle(color=COLORS["red_fg"]),
                    on_click=lambda e: self.page.run_task(self._on_logout),
                ),
            ]
        )

        controls: list[ft.Control] = [
            ft.Container(
                gradient=ft.LinearGradient(colors=[COLORS["purple"], COLORS["purple_2"]]),
                border_radius=18,
                padding=16,
                content=ft.Column(
                    spacing=6,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Text(nickname, size=20, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                                ft.Container(
                                    bgcolor="#33FFFFFF",
                                    border_radius=10,
                                    padding=ft.padding.symmetric(horizontal=10, vertical=4),
                                    content=ft.Text(role_label(cur_role), size=12, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                                ),
                            ],
                        ),
                        ft.Text(f"Уровень {level} • {xp} XP • 🔥 {streak} дн. • 🪙 {balance}", size=13, color="#EDE9FE"),
                    ],
                ),
            ),
            ft.Container(
                bgcolor=COLORS["card"],
                border=ft.border.all(1, COLORS["border"]),
                border_radius=16,
                padding=14,
                content=ft.Column(
                    spacing=8,
                    controls=[
                        ft.Text("Статистика обучения", size=15, weight=ft.FontWeight.BOLD, color=COLORS["text"]),
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_AROUND,
                            controls=[
                                self._stat_box("Пройдено тем", f"{passed}/{total}"),
                                self._stat_box("Средний балл", avg_str),
                                self._stat_box("Достижения", f"{unlocked_cnt}/{len(achievements)}"),
                            ],
                        ),
                        ft.ProgressBar(value=min(1.0, pct / 100.0), color=COLORS["purple"], bgcolor="#E2E8F0"),
                        ft.Text(f"Общий прогресс курса: {pct:.1f}%", size=12, color=COLORS["muted"]),
                    ],
                ),
            ),
            ft.Container(
                bgcolor=COLORS["card"],
                border=ft.border.all(1, COLORS["border"]),
                border_radius=16,
                padding=14,
                content=ft.Column(spacing=10, controls=settings_controls),
            ),
            ft.Text("Достижения", size=15, weight=ft.FontWeight.BOLD, color=COLORS["text"]),
        ]
        for ach in achievements:
            controls.append(self._build_achievement_card(ach))
        self.content_col.controls = controls

    @staticmethod
    def _build_achievement_card(ach: dict[str, Any]) -> ft.Control:
        unlocked = bool(ach.get("unlocked"))
        prog = int(ach.get("progress") or 0)
        target = max(1, int(ach.get("target") or 1))
        return ft.Container(
            bgcolor=COLORS["purple_soft"] if unlocked else COLORS["card"],
            border=ft.border.all(1, COLORS["purple_2"] if unlocked else COLORS["border"]),
            border_radius=14,
            padding=12,
            content=ft.Row(
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text(str(ach.get("icon") or "🏆"), size=24),
                    ft.Column(
                        expand=True,
                        spacing=3,
                        controls=[
                            ft.Text(str(ach.get("title") or ""), size=13.5, weight=ft.FontWeight.BOLD, color=COLORS["text"]),
                            ft.Text(str(ach.get("desc") or ""), size=11.5, color=COLORS["muted"]),
                            ft.ProgressBar(
                                value=min(1.0, prog / target),
                                color=COLORS["purple"] if unlocked else COLORS["blue"],
                                bgcolor="#E2E8F0",
                            ),
                        ],
                    ),
                    ft.Text(
                        "✅" if unlocked else f"{prog}/{target}",
                        size=12,
                        weight=ft.FontWeight.BOLD,
                        color=COLORS["green_fg"] if unlocked else COLORS["muted"],
                    ),
                ],
            ),
        )
