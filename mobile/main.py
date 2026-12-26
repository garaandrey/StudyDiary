# -*- coding: utf-8 -*-
"""
Точка входа нативного Android-приложения «Дневник» на базе Flet.

- При первом запуске (нет DIARY_API_KEY в client_storage) показывает экран входа
  с проверкой ключа на сервере и выбором роли (Ученик / Папа / Мама).
- Строго при запуске проверяет обновления через /updates/mobile_version.json.
- Содержит нижнюю навигацию (План, Чат, Магазин, Профиль) и фоновый опрос чата каждые 4 с.
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from typing import Any, Optional

import flet as ft

try:
    import flet_audio as fta

    _AudioControl = fta.Audio
    _AudioReleaseMode = getattr(fta, "ReleaseMode", None)
except Exception:
    _AudioControl = getattr(ft, "Audio", None)
    _AudioReleaseMode = None

if _AudioReleaseMode is None:
    _ft_audio_mod = getattr(ft, "audio", None)
    _AudioReleaseMode = getattr(_ft_audio_mod, "ReleaseMode", None) if _ft_audio_mod is not None else None

from api_client import ApiError, DiaryApiClient
from theme import COLORS, ROLE_META, role_label
from updater import check_and_prompt_update
from version import DEFAULT_SERVER_URL, MOBILE_VERSION
from views_chat import ChatTab
from views_plan import PlanTab
from views_profile import ProfileTab
from views_shop import ShopTab

STORAGE_API_KEY = "diary_api_key"
STORAGE_ROLE = "diary_role"
STORAGE_LAST_SEEN_CHAT_ID = "last_seen_chat_id"
CHAT_POLL_SECONDS = 4.0


def _prepare_chat_sound_file() -> Optional[Path]:
    """Копирует assets/icq_uhoh.wav во внутренний файл приложения для предзагрузки Audio."""
    src_path = Path(__file__).parent / "assets" / "icq_uhoh.wav"
    dst_path = Path(tempfile.gettempdir()) / "icq_uhoh.wav"
    try:
        if src_path.is_file():
            raw = src_path.read_bytes()
            if not dst_path.is_file() or dst_path.stat().st_size != len(raw):
                dst_path.write_bytes(raw)
            return dst_path
        if dst_path.is_file():
            return dst_path
    except Exception:
        pass
    return None


class StudyDiaryMobileApp:
    """Главный контроллер мобильного Flet-приложения «Дневник»."""

    def __init__(self, page: ft.Page) -> None:
        self.page = page
        self.client: Optional[DiaryApiClient] = None
        self.role: str = "student"
        self.current_tab: int = 0
        self._poll_running: bool = False
        self._unread_count: int = 0
        self.is_app_resumed: bool = True

        self.page.title = "Дневник"
        self.page.theme_mode = ft.ThemeMode.LIGHT
        self.page.bgcolor = COLORS["bg"]
        self.page.padding = 0
        self.page.on_app_lifecycle_state_change = self._on_app_lifecycle_change

        self.coin_pill = ft.Container(
            bgcolor=COLORS["gold_bg"],
            border=ft.border.all(1, COLORS["gold_border"]),
            border_radius=12,
            padding=ft.padding.symmetric(horizontal=10, vertical=4),
            content=ft.Text("🪙 0", size=12.5, weight=ft.FontWeight.BOLD, color=COLORS["gold_fg"]),
        )
        self.role_pill = ft.Text(role_label(self.role), size=12, weight=ft.FontWeight.W_600, color="#EDE9FE")
        self.header_title = ft.Text("План", size=17, weight=ft.FontWeight.BOLD, color="#FFFFFF")

        self.plan_tab = PlanTab(
            page=self.page,
            get_client=lambda: self.client,
            get_role=lambda: self.role,
            on_balance_changed=self._set_coin_badge,
            notify=self._notify,
        )
        self.chat_audio = None

        self.chat_tab = ChatTab(
            page=self.page,
            get_client=lambda: self.client,
            get_role=lambda: self.role,
            on_unread_changed=self._set_unread_badge,
            on_new_incoming_message=self._on_incoming_chat_message,
            notify=self._notify,
        )
        self.shop_tab = ShopTab(
            page=self.page,
            get_client=lambda: self.client,
            get_role=lambda: self.role,
            on_balance_changed=self._set_coin_badge,
            notify=self._notify,
        )
        self.profile_tab = ProfileTab(
            page=self.page,
            get_client=lambda: self.client,
            get_role=lambda: self.role,
            on_change_role=self._change_role,
            on_logout=self._logout,
            notify=self._notify,
            on_test_chat_sound=self.play_chat_sound,
        )

        self.tab_body = ft.Container(expand=True, padding=ft.padding.all(10))
        self.chat_badge = ft.Badge(
            text="",
            label_visible=False,
            bgcolor="#EF4444",
            text_color="#FFFFFF",
        )
        self.chat_dest = ft.NavigationBarDestination(
            icon=ft.Icon(ft.Icons.CHAT_BUBBLE_OUTLINE, badge=self.chat_badge),
            selected_icon=ft.Icons.CHAT_BUBBLE,
            label="Чат",
        )
        self.nav_bar = ft.NavigationBar(
            selected_index=0,
            bgcolor=COLORS["card"],
            indicator_color=COLORS["purple_soft"],
            on_change=lambda e: self.page.run_task(self._on_nav_change, int(e.control.selected_index)),
            destinations=[
                ft.NavigationBarDestination(
                    icon=ft.Icons.CALENDAR_TODAY_OUTLINED,
                    selected_icon=ft.Icons.CALENDAR_TODAY,
                    label="План",
                ),
                self.chat_dest,
                ft.NavigationBarDestination(
                    icon=ft.Icons.SHOPPING_BAG_OUTLINED,
                    selected_icon=ft.Icons.SHOPPING_BAG,
                    label="Магазин",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.PERSON_OUTLINE,
                    selected_icon=ft.Icons.PERSON,
                    label="Профиль",
                ),
            ],
        )

    def _notify(self, message: str, bgcolor: str = "#334155") -> None:
        self.page.open(ft.SnackBar(content=ft.Text(message, color="#FFFFFF"), bgcolor=bgcolor))
        self.page.update()

    def _set_coin_badge(self, balance: int) -> None:
        self.coin_pill.content = ft.Text(f"🪙 {balance}", size=12.5, weight=ft.FontWeight.BOLD, color=COLORS["gold_fg"])
        try:
            self.page.update()
        except Exception:
            pass

    def _on_app_lifecycle_change(self, e) -> None:
        lifecycle_enum = getattr(ft, "AppLifecycleState", None)
        resumed_enum = getattr(lifecycle_enum, "RESUMED", None) if lifecycle_enum is not None else None
        state = getattr(e, "state", None)
        if resumed_enum is not None and state is not None:
            self.is_app_resumed = state == resumed_enum
            return
        raw = str(getattr(e, "data", "") or "").strip().lower()
        self.is_app_resumed = raw in ("resume", "resumed")

    def _init_chat_audio(self) -> None:
        if _AudioControl is None or self.chat_audio is not None:
            return
        wav_path = _prepare_chat_sound_file()
        if wav_path is None:
            return
        try:
            kwargs: dict[str, Any] = {
                "src": str(wav_path),
                "autoplay": False,
                "volume": 1.0,
            }
            if _AudioReleaseMode is not None and hasattr(_AudioReleaseMode, "STOP"):
                kwargs["release_mode"] = _AudioReleaseMode.STOP
            self.chat_audio = _AudioControl(**kwargs)
            self.page.overlay.append(self.chat_audio)
            self.page.update()
        except Exception:
            self.chat_audio = None

    async def play_chat_sound(self) -> None:
        if self.chat_audio is None:
            self._init_chat_audio()
        if self.chat_audio is None:
            return
        try:
            self.chat_audio.seek(0)
        except Exception:
            pass
        await asyncio.sleep(0.05)
        try:
            self.chat_audio.play()
        except Exception:
            pass

    def _on_incoming_chat_message(self) -> None:
        # Строго 3 условия: приложение активно на экране, открыта НЕ вкладка «Чат»,
        # и пришло новое сообщение от другого члена семьи (проверено в ChatTab).
        if not self.is_app_resumed or self.current_tab == 1:
            return
        self.page.run_task(self.play_chat_sound)

    def _set_unread_badge(self, count: int) -> None:
        self._unread_count = max(0, int(count or 0))
        if self._unread_count > 0 and self.current_tab != 1:
            self.chat_badge.text = str(self._unread_count)
            self.chat_badge.label_visible = True
        else:
            self.chat_badge.text = ""
            self.chat_badge.label_visible = False
        try:
            self.page.update()
        except Exception:
            pass

    async def start(self) -> None:
        # Предзагрузка звука уведомлений во внутренний файл и память при старте
        self._init_chat_audio()
        # Проверка обновлений строго при запуске приложения
        self.page.run_task(check_and_prompt_update, self.page, MOBILE_VERSION, False)

        saved_key = await self.page.client_storage.get_async(STORAGE_API_KEY)
        saved_role = await self.page.client_storage.get_async(STORAGE_ROLE)
        if saved_role in ROLE_META:
            self.role = str(saved_role)

        if saved_key and str(saved_key).strip():
            self.client = DiaryApiClient(api_key=str(saved_key).strip(), base_url=DEFAULT_SERVER_URL)
            await self._show_main_shell()
        else:
            self._show_login_screen()

    def _show_login_screen(self) -> None:
        self._poll_running = False
        self.page.navigation_bar = None
        selected_role = {"val": self.role if self.role in ROLE_META else "student"}

        key_field = ft.TextField(
            label="Ключ доступа (DIARY_API_KEY)",
            password=True,
            can_reveal_password=True,
            border_radius=12,
            bgcolor=COLORS["card"],
            border_color=COLORS["border"],
            focused_border_color=COLORS["purple"],
        )
        error_text = ft.Text("", size=12.5, color=COLORS["red_fg"], visible=False)
        role_row = ft.Row(spacing=8)

        def _render_role_btns() -> None:
            role_row.controls = [
                ft.ElevatedButton(
                    f"{meta['icon']} {meta['label']}",
                    expand=True,
                    bgcolor=COLORS["purple"] if selected_role["val"] == rk else COLORS["card"],
                    color="#FFFFFF" if selected_role["val"] == rk else COLORS["text"],
                    on_click=lambda e, k=rk: _pick_role(k),
                )
                for rk, meta in ROLE_META.items()
            ]

        def _pick_role(rkey: str) -> None:
            selected_role["val"] = rkey
            _render_role_btns()
            self.page.update()

        _render_role_btns()

        login_btn = ft.ElevatedButton(
            "Войти в дневник",
            icon=ft.Icons.LOGIN,
            bgcolor=COLORS["purple"],
            color="#FFFFFF",
            height=46,
            expand=True,
        )

        async def _submit_login(_e=None) -> None:
            raw_key = (key_field.value or "").strip()
            if not raw_key:
                error_text.value = "Введите ключ доступа DIARY_API_KEY."
                error_text.visible = True
                self.page.update()
                return

            login_btn.disabled = True
            error_text.visible = False
            self.page.update()

            probe = DiaryApiClient(api_key=raw_key, base_url=DEFAULT_SERVER_URL)
            try:
                await probe.health()
            except ApiError as exc:
                await probe.close()
                error_text.value = str(exc)
                error_text.visible = True
                login_btn.disabled = False
                self.page.update()
                return

            self.client = probe
            self.role = selected_role["val"]
            await self.page.client_storage.set_async(STORAGE_API_KEY, raw_key)
            await self.page.client_storage.set_async(STORAGE_ROLE, self.role)
            await self._show_main_shell()

        login_btn.on_click = lambda e: self.page.run_task(_submit_login, e)

        card = ft.Container(
            bgcolor=COLORS["card"],
            border=ft.border.all(1, COLORS["border"]),
            border_radius=20,
            padding=22,
            width=420,
            content=ft.Column(
                tight=True,
                spacing=14,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                width=58,
                                height=58,
                                border_radius=16,
                                gradient=ft.LinearGradient(colors=[COLORS["purple"], COLORS["purple_2"]]),
                                alignment=ft.alignment.center,
                                content=ft.Text("7", size=30, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                            )
                        ],
                    ),
                    ft.Text(
                        "Дневник самообучающегося",
                        size=19,
                        weight=ft.FontWeight.BOLD,
                        text_align=ft.TextAlign.CENTER,
                        color=COLORS["text"],
                    ),
                    ft.Text(
                        f"Сервер: {DEFAULT_SERVER_URL}",
                        size=11.5,
                        text_align=ft.TextAlign.CENTER,
                        color=COLORS["muted"],
                    ),
                    key_field,
                    ft.Text("Кто вы?", size=13, weight=ft.FontWeight.W_600, color=COLORS["text"]),
                    role_row,
                    error_text,
                    ft.Row(controls=[login_btn]),
                ],
            ),
        )

        self.page.controls = [
            ft.SafeArea(
                expand=True,
                content=ft.Container(expand=True, alignment=ft.alignment.center, padding=16, content=card),
            )
        ]
        self.page.update()

    async def _show_main_shell(self) -> None:
        self.role_pill.value = role_label(self.role)
        header = ft.Container(
            gradient=ft.LinearGradient(colors=[COLORS["purple"], COLORS["purple_2"]]),
            padding=ft.padding.symmetric(horizontal=14, vertical=10),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Column(spacing=1, controls=[self.header_title, self.role_pill]),
                    ft.Row(
                        spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            self.coin_pill,
                            ft.IconButton(
                                icon=ft.Icons.REFRESH,
                                icon_color="#FFFFFF",
                                tooltip="Обновить",
                                on_click=lambda e: self.page.run_task(self._refresh_active_tab),
                            ),
                        ],
                    ),
                ],
            ),
        )

        self.page.navigation_bar = self.nav_bar
        self.page.controls = [
            ft.SafeArea(
                expand=True,
                content=ft.Column(expand=True, spacing=0, controls=[header, self.tab_body]),
            )
        ]

        await self._on_nav_change(self.current_tab)
        await self._refresh_coin_badge()
        if not self._poll_running:
            self._poll_running = True
            self.page.run_task(self._chat_poll_loop)

    async def _refresh_coin_badge(self) -> None:
        if self.client is None:
            return
        try:
            bal = await self.client.get_coin_balance()
            self._set_coin_badge(bal)
        except ApiError:
            pass

    async def _on_nav_change(self, index: int) -> None:
        self.current_tab = index
        self.nav_bar.selected_index = index
        titles = ["План", "Чат", "Магазин", "Профиль"]
        self.header_title.value = titles[index]
        self.chat_tab.set_active(index == 1)

        if index == 0:
            self.tab_body.content = self.plan_tab.root
        elif index == 1:
            self.tab_body.content = self.chat_tab.root
            self._set_unread_badge(0)
        elif index == 2:
            self.tab_body.content = self.shop_tab.root
        else:
            self.tab_body.content = self.profile_tab.root

        self.page.update()
        await self._refresh_active_tab()

    async def _refresh_active_tab(self) -> None:
        if self.current_tab == 0:
            await self.plan_tab.refresh()
        elif self.current_tab == 1:
            await self.chat_tab.refresh(force=True)
        elif self.current_tab == 2:
            await self.shop_tab.refresh()
        else:
            await self.profile_tab.refresh()

    async def _chat_poll_loop(self) -> None:
        """Фоновое автообновление семейного чата каждые 4 секунды."""
        while self._poll_running and self.client is not None:
            try:
                await self.chat_tab.refresh(force=False)
            except Exception:
                pass
            await asyncio.sleep(CHAT_POLL_SECONDS)

    async def _change_role(self, new_role: str) -> None:
        if self.role == "student" or new_role not in ROLE_META:
            return
        self.role = new_role
        self.role_pill.value = role_label(self.role)
        await self.page.client_storage.set_async(STORAGE_ROLE, self.role)
        self.chat_tab.reset_state()
        self._notify(f"Роль изменена: {role_label(self.role)}", COLORS["purple"])
        await self._refresh_active_tab()

    async def _logout(self) -> None:
        self._poll_running = False
        if self.client is not None:
            await self.client.close()
            self.client = None
        self.chat_tab.reset_state(clear_seen=True)
        self._set_unread_badge(0)
        await self.page.client_storage.remove_async(STORAGE_API_KEY)
        await self.page.client_storage.remove_async(STORAGE_LAST_SEEN_CHAT_ID)
        self.current_tab = 0
        self._show_login_screen()


async def main(page: ft.Page) -> None:
    app = StudyDiaryMobileApp(page)
    await app.start()


if __name__ == "__main__":
    ft.app(target=main, assets_dir="assets")
