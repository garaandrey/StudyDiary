# -*- coding: utf-8 -*-
"""
Вкладка «Чат»: автообновление каждые 4 секунды, отправка текста и фото (FilePicker),
полноэкранный просмотр фото без лишних инструментов (только «Сохранить» и «Закрыть»).
"""

from __future__ import annotations

import secrets
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Optional

import flet as ft

from api_client import ApiError, DiaryApiClient, extract_safe_filename
from theme import COLORS, ROLE_META, format_chat_time, is_parent_role

ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif", ".bmp"}
STORAGE_LAST_SEEN_CHAT_ID = "last_seen_chat_id"


def _build_unique_photo_name(filename: str) -> str:
    """Формирует уникальное имя фото, чтобы избежать перезаписи в Android Scoped Storage."""
    safe_name = extract_safe_filename(filename) or "chat_photo.jpg"
    p = Path(safe_name)
    suffix = p.suffix.lower() if p.suffix else ".jpg"
    stem = p.stem[:48] or "chat_photo"
    stamp = time.strftime("%Y%m%d_%H%M%S")
    return f"{stem}_{stamp}_{secrets.token_hex(2)}{suffix}"


def _try_save_image_to_public_dir(unique_name: str, raw_bytes: bytes) -> Optional[Path]:
    """
    Пытается сохранить фото под уникальным именем в публичную папку Галереи/Загрузок
    (без перезаписи существующих файлов). Возвращает Path при успехе или None при
    ограничении Scoped Storage (Android 11+).
    """
    candidates = [
        Path("/storage/emulated/0/Pictures/StudyDiary"),
        Path("/storage/emulated/0/Download"),
        Path.home() / "Downloads",
    ]
    for folder in candidates:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            dest = folder / unique_name
            with dest.open("xb") as fh:
                fh.write(raw_bytes)
            return dest
        except OSError:
            continue
    return None


def _save_image_to_private_dir(unique_name: str, raw_bytes: bytes) -> Path:
    """Надёжное резервное сохранение во внутренний приватный каталог приложения."""
    folder = Path(tempfile.gettempdir()) / "StudyDiarySavedPhotos"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / unique_name
    dest.write_bytes(raw_bytes)
    return dest


class ChatTab:
    """Экран семейного чата с загрузкой фото и полноэкранным просмотром."""

    def __init__(
        self,
        page: ft.Page,
        get_client: Callable[[], Optional[DiaryApiClient]],
        get_role: Callable[[], str],
        on_unread_changed: Callable[[int], None],
        notify: Callable[[str, str], None],
        on_new_incoming_message: Optional[Callable[[], None]] = None,
    ) -> None:
        self.page = page
        self._get_client = get_client
        self._get_role = get_role
        self._on_unread_changed = on_unread_changed
        self._on_new_incoming_message = on_new_incoming_message
        self._notify = notify

        self._messages: list[dict[str, Any]] = []
        self._last_sig: tuple[int, int, int] = (-1, -1, -1)
        self._last_seen_chat_id: Optional[int] = None
        self._seen_loaded: bool = False
        self._poll_initialized: bool = False
        self._notified_max_id: Optional[int] = None
        self._pending_file_path: Optional[str] = None
        self._pending_file_name: str = ""
        self._is_active: bool = False

        self.file_picker = ft.FilePicker(on_result=self._on_file_picked)
        self.page.overlay.append(self.file_picker)

        self._pending_save_bytes: Optional[bytes] = None
        self._pending_save_name: str = ""
        self.save_picker = ft.FilePicker(on_result=self._on_save_file_picked)
        self.page.overlay.append(self.save_picker)

        # Полноэкранный просмотр фото поверх всего интерфейса — строго 2 кнопки: «Сохранить» и «Закрыть»
        self._viewer_filename: str = ""
        self._viewer_img_host = ft.Container(expand=True, alignment=ft.alignment.center)
        self._viewer_overlay = ft.Container(
            visible=False,
            left=0,
            top=0,
            right=0,
            bottom=0,
            bgcolor="#F2000000",
            padding=ft.padding.symmetric(horizontal=12, vertical=16),
            content=ft.SafeArea(
                expand=True,
                content=ft.Column(
                    expand=True,
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        self._viewer_img_host,
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_EVENLY,
                            controls=[
                                ft.ElevatedButton(
                                    "Сохранить",
                                    icon=ft.Icons.DOWNLOAD,
                                    bgcolor=COLORS["purple"],
                                    color="#FFFFFF",
                                    on_click=lambda e: self.page.run_task(self._save_viewer_photo),
                                ),
                                ft.ElevatedButton(
                                    "Закрыть",
                                    icon=ft.Icons.CLOSE,
                                    bgcolor="#334155",
                                    color="#FFFFFF",
                                    on_click=self._close_viewer,
                                ),
                            ],
                        ),
                    ],
                ),
            ),
        )
        self.page.overlay.append(self._viewer_overlay)

        self.feed_list = ft.ListView(expand=True, spacing=10, padding=ft.padding.all(8), auto_scroll=True)
        self.attach_label = ft.Text("", size=12, color=COLORS["purple"], expand=True)
        self.attach_bar = ft.Container(
            visible=False,
            bgcolor=COLORS["purple_soft"],
            border_radius=10,
            padding=ft.padding.symmetric(horizontal=10, vertical=6),
            content=ft.Row(
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.IMAGE_OUTLINED, size=18, color=COLORS["purple"]),
                    self.attach_label,
                    ft.IconButton(
                        icon=ft.Icons.CLOSE,
                        icon_size=18,
                        icon_color=COLORS["red_fg"],
                        on_click=self._clear_attachment,
                    ),
                ],
            ),
        )

        self.input_field = ft.TextField(
            hint_text="Написать сообщение...",
            multiline=True,
            min_lines=1,
            max_lines=3,
            expand=True,
            border_radius=14,
            bgcolor=COLORS["card"],
            border_color=COLORS["border"],
            focused_border_color=COLORS["purple"],
            content_padding=ft.padding.symmetric(horizontal=12, vertical=10),
        )
        self.send_btn = ft.IconButton(
            icon=ft.Icons.SEND_ROUNDED,
            icon_color="#FFFFFF",
            bgcolor=COLORS["purple"],
            tooltip="Отправить",
            on_click=lambda e: self.page.run_task(self._send_message),
        )

        chat_column = ft.Column(
            expand=True,
            spacing=8,
            controls=[
                self.feed_list,
                self.attach_bar,
                ft.Container(
                    bgcolor=COLORS["card"],
                    border=ft.border.all(1, COLORS["border"]),
                    border_radius=16,
                    padding=ft.padding.symmetric(horizontal=6, vertical=6),
                    content=ft.Row(
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=4,
                        controls=[
                            ft.IconButton(
                                icon=ft.Icons.ATTACH_FILE_ROUNDED,
                                icon_color=COLORS["purple"],
                                tooltip="Прикрепить фото",
                                on_click=self._pick_photo,
                            ),
                            self.input_field,
                            self.send_btn,
                        ],
                    ),
                ),
            ],
        )
        self.root = chat_column

    @property
    def reader_role(self) -> str:
        return "parents" if is_parent_role(self._get_role()) else "student"

    def set_active(self, active: bool) -> None:
        self._is_active = active

    def reset_state(self, clear_seen: bool = False) -> None:
        self._last_sig = (-1, -1, -1)
        self._messages = []
        self._poll_initialized = False
        self._notified_max_id = None
        if clear_seen:
            self._last_seen_chat_id = None
            self._seen_loaded = False
        self._clear_attachment()
        self._close_viewer()

    async def _ensure_last_seen_loaded(self, max_id: int) -> int:
        if not self._seen_loaded:
            self._seen_loaded = True
            saved_raw = None
            try:
                saved_raw = await self.page.client_storage.get_async(STORAGE_LAST_SEEN_CHAT_ID)
            except Exception:
                saved_raw = None
            if saved_raw is None:
                self._last_seen_chat_id = int(max_id)
                try:
                    await self.page.client_storage.set_async(STORAGE_LAST_SEEN_CHAT_ID, self._last_seen_chat_id)
                except Exception:
                    pass
            else:
                try:
                    self._last_seen_chat_id = int(saved_raw)
                except (TypeError, ValueError):
                    self._last_seen_chat_id = int(max_id)
        return int(self._last_seen_chat_id or 0)

    async def _save_last_seen_id(self, new_id: int) -> None:
        target = int(new_id)
        if self._last_seen_chat_id is None or target > self._last_seen_chat_id:
            self._last_seen_chat_id = target
            try:
                await self.page.client_storage.set_async(STORAGE_LAST_SEEN_CHAT_ID, self._last_seen_chat_id)
            except Exception:
                pass

    def _pick_photo(self, _e=None) -> None:
        self.file_picker.pick_files(
            allow_multiple=False,
            file_type=ft.FilePickerFileType.IMAGE,
        )

    def _on_file_picked(self, e: ft.FilePickerResultEvent) -> None:
        if not e.files:
            return
        picked = e.files[0]
        if not picked.path:
            self._notify("Не удалось получить путь к выбранному файлу.", COLORS["red_fg"])
            return
        ext = Path(picked.name or picked.path).suffix.lower()
        if ext and ext not in ALLOWED_IMAGE_EXTS:
            self._notify(f"Формат {ext} не поддерживается.", COLORS["red_fg"])
            return
        self._pending_file_path = picked.path
        self._pending_file_name = picked.name or Path(picked.path).name
        self.attach_label.value = f"Фото: {self._pending_file_name}"
        self.attach_bar.visible = True
        self.page.update()

    def _clear_attachment(self, _e=None) -> None:
        self._pending_file_path = None
        self._pending_file_name = ""
        self.attach_label.value = ""
        self.attach_bar.visible = False
        try:
            self.page.update()
        except Exception:
            pass

    def _open_viewer(self, filename: str, img_b64: str) -> None:
        self._viewer_filename = filename
        self._viewer_img_host.content = ft.Image(src_base64=img_b64, fit=ft.ImageFit.CONTAIN, expand=True)
        self._viewer_overlay.visible = True
        self.page.update()

    def _close_viewer(self, _e=None) -> None:
        self._viewer_overlay.visible = False
        self._viewer_filename = ""
        self._viewer_img_host.content = None
        try:
            self.page.update()
        except Exception:
            pass

    async def _save_viewer_photo(self) -> None:
        client = self._get_client()
        if client is None or not self._viewer_filename:
            return
        try:
            raw = await client.download_chat_media(self._viewer_filename)
            if not raw:
                self._notify("Файл недоступен для сохранения.", COLORS["red_fg"])
                return
            unique_name = _build_unique_photo_name(self._viewer_filename)
            saved = _try_save_image_to_public_dir(unique_name, raw)
            if saved is not None:
                self._notify(f"Сохранено: {saved.name}", COLORS["green_fg"])
                return

            # Если Android 11+ Scoped Storage запретил прямую запись в общую папку —
            # открываем системный диалог сохранения FilePicker.save_file
            self._pending_save_bytes = raw
            self._pending_save_name = unique_name
            try:
                self.save_picker.save_file(
                    dialog_title="Сохранить фото",
                    file_name=unique_name,
                    file_type=ft.FilePickerFileType.IMAGE,
                )
            except Exception:
                fallback = _save_image_to_private_dir(unique_name, raw)
                self._pending_save_bytes = None
                self._pending_save_name = ""
                self._notify(f"Сохранено в памяти приложения: {fallback.name}", COLORS["green_fg"])
        except Exception as exc:
            self._notify(f"Не удалось сохранить фото: {exc}", COLORS["red_fg"])

    def _on_save_file_picked(self, e: ft.FilePickerResultEvent) -> None:
        raw = self._pending_save_bytes
        unique_name = self._pending_save_name or "chat_photo.jpg"
        self._pending_save_bytes = None
        self._pending_save_name = ""
        if not raw:
            return
        if not e.path:
            return
        try:
            dest = Path(e.path)
            dest.write_bytes(raw)
            self._notify(f"Фото сохранено: {dest.name}", COLORS["green_fg"])
        except OSError:
            fallback = _save_image_to_private_dir(unique_name, raw)
            self._notify(f"Сохранено в памяти приложения: {fallback.name}", COLORS["green_fg"])

    async def refresh(self, force: bool = False) -> None:
        client = self._get_client()
        if client is None:
            return
        try:
            data = await client.get_chat_messages(role=self.reader_role, limit=80)
        except ApiError:
            return

        msgs = list(data.get("messages") or [])
        self._messages = msgs
        max_id = max((int(m.get("id") or 0) for m in msgs), default=0)
        last_seen = await self._ensure_last_seen_loaded(max_id)
        cur_role = str(self._get_role() or "student")

        # Оригинальный звук ICQ «Uh-oh!»: только при новых входящих от других ролей
        # при фоновом опросе (не при самой первой загрузке истории при запуске)
        if not self._poll_initialized:
            self._poll_initialized = True
            self._notified_max_id = max(max_id, last_seen)
        else:
            sound_threshold = max(last_seen, int(self._notified_max_id or 0))
            new_incoming = [
                m
                for m in msgs
                if int(m.get("id") or 0) > sound_threshold
                and str(m.get("sender_role") or "student") != cur_role
            ]
            if new_incoming:
                self._notified_max_id = max(max_id, int(self._notified_max_id or 0))
                if not self._is_active and self._on_new_incoming_message is not None:
                    try:
                        self._on_new_incoming_message()
                    except Exception:
                        pass
            elif max_id > int(self._notified_max_id or 0):
                self._notified_max_id = max_id

        if self._is_active:
            await self._save_last_seen_id(max_id)
            if int(data.get("unread_count") or 0) > 0:
                try:
                    await client.mark_chat_read(role=self.reader_role)
                except ApiError:
                    pass
            self._on_unread_changed(0)
        else:
            unread = sum(
                1
                for m in msgs
                if int(m.get("id") or 0) > last_seen
                and str(m.get("sender_role") or "student") != cur_role
            )
            self._on_unread_changed(unread)

        latest_id = max_id
        img_cnt = sum(1 for m in msgs if str(m.get("image_filename") or "").strip())
        sig = (len(msgs), latest_id, img_cnt)
        if not force and sig == self._last_sig:
            return
        self._last_sig = sig
        await self._render_messages(msgs)

    async def _render_messages(self, messages: list[dict[str, Any]]) -> None:
        client = self._get_client()
        if not messages:
            self.feed_list.controls = [
                ft.Container(
                    padding=32,
                    alignment=ft.alignment.center,
                    content=ft.Text(
                        "Сообщений пока нет.\nНапишите вопрос или отправьте фото!",
                        text_align=ft.TextAlign.CENTER,
                        color=COLORS["muted"],
                    ),
                )
            ]
            self.page.update()
            return
        cur_parent = is_parent_role(self._get_role())
        rows: list[ft.Control] = []
        for msg in messages:
            rows.append(await self._build_message_row(msg, cur_parent, client))
        self.feed_list.controls = rows
        self.page.update()

    async def _build_message_row(
        self,
        msg: dict[str, Any],
        cur_parent: bool,
        client: Optional[DiaryApiClient],
    ) -> ft.Control:
        s_role = str(msg.get("sender_role") or "student")
        is_own = (s_role in ("dad", "mom")) if cur_parent else (s_role == "student")
        meta = ROLE_META.get(s_role, ROLE_META["student"])
        sender_name = str(msg.get("sender_name") or "").strip() or meta["label"]
        time_str = format_chat_time(str(msg.get("created_at") or ""))

        bubble_controls: list[ft.Control] = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                spacing=10,
                controls=[
                    ft.Text(f"{meta['icon']} {sender_name}", size=11.5, weight=ft.FontWeight.BOLD, color=meta["color"]),
                    ft.Text(time_str, size=10.5, color="#94A3B8"),
                ],
            )
        ]

        img_filename = str(msg.get("image_filename") or "").strip()
        text_val = str(msg.get("text") or "").strip()
        img_rendered = False

        if img_filename and client is not None:
            b64 = await client.get_cached_media_b64(img_filename)
            if b64:
                bubble_controls.append(
                    ft.GestureDetector(
                        on_tap=lambda e, fn=img_filename, data=b64: self._open_viewer(fn, data),
                        content=ft.Container(
                            border_radius=ft.border_radius.all(12),
                            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                            content=ft.Image(
                                src_base64=b64,
                                width=220,
                                height=180,
                                fit=ft.ImageFit.COVER,
                                border_radius=ft.border_radius.all(12),
                            ),
                        ),
                    )
                )
                img_rendered = True

        if not img_rendered and (img_filename or not text_val):
            bubble_controls.append(
                ft.Container(
                    bgcolor="#F1F5F9",
                    border_radius=8,
                    padding=8,
                    content=ft.Text("🖼 Изображение удалено из архива", size=11.5, italic=True, color="#64748B"),
                )
            )

        if text_val:
            bubble_controls.append(ft.Text(text_val, size=13.5, color=COLORS["text"], selectable=True))

        bubble = ft.Container(
            bgcolor=COLORS["purple_soft"] if is_own else COLORS["card"],
            border=ft.border.all(1, "#D8B4FE" if is_own else COLORS["border"]),
            border_radius=14,
            padding=ft.padding.symmetric(horizontal=12, vertical=8),
            width=285,
            content=ft.Column(spacing=5, tight=True, controls=bubble_controls),
        )
        return ft.Row(
            alignment=ft.MainAxisAlignment.END if is_own else ft.MainAxisAlignment.START,
            controls=[bubble],
        )

    async def _send_message(self) -> None:
        client = self._get_client()
        if client is None:
            return
        text = (self.input_field.value or "").strip()
        has_file = bool(self._pending_file_path)
        if not text and not has_file:
            return

        self.send_btn.disabled = True
        self.page.update()
        try:
            image_filename = ""
            if self._pending_file_path:
                raw = Path(self._pending_file_path).read_bytes()
                image_filename = await client.upload_chat_media(self._pending_file_name or "photo.jpg", raw)

            role = self._get_role()
            sender_name = "Папа" if role == "dad" else ("Мама" if role == "mom" else "")
            await client.send_chat_message(
                sender_role=role,
                sender_name=sender_name,
                text=text,
                image_filename=image_filename,
            )
            self.input_field.value = ""
            self._clear_attachment()
            await self.refresh(force=True)
        except Exception as exc:
            self._notify(f"Ошибка отправки: {exc}", COLORS["red_fg"])
        finally:
            self.send_btn.disabled = False
            self.page.update()
