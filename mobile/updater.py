# -*- coding: utf-8 -*-
"""
Модуль автообновления Android-приложения «Дневник» (Flet).

Проверяет https://72.4.65.77.sslip.io/updates/mobile_version.json строго при запуске
(и по нажатию кнопки в Профиле), скачивает StudyDiary.apk с прогресс-баром
и запускает системную установку APK на Android.
"""

from __future__ import annotations

import inspect
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urljoin

import flet as ft
import httpx

from version import DEFAULT_SERVER_URL, MOBILE_APK_URL, MOBILE_VERSION, MOBILE_VERSION_URL


def parse_version(raw: str) -> tuple[int, ...]:
    """Преобразует строку версии ('1.2.3' / 'v1.2.0') в кортеж целых чисел."""
    nums = [int(p) for p in re.findall(r"\d+", str(raw or ""))]
    return tuple(nums) if nums else (0,)


def is_newer_version(remote_version: str, current_version: str = MOBILE_VERSION) -> bool:
    """True, если remote_version строго новее current_version."""
    rem = parse_version(remote_version)
    cur = parse_version(current_version)
    max_len = max(len(rem), len(cur))
    rem_pad = rem + (0,) * (max_len - len(rem))
    cur_pad = cur + (0,) * (max_len - len(cur))
    return rem_pad > cur_pad


async def fetch_mobile_version_info(
    version_url: str = MOBILE_VERSION_URL,
    timeout: float = 10.0,
) -> Optional[dict[str, Any]]:
    """Загружает JSON-метаданные последней мобильной версии с сервера."""
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=7.0),
            follow_redirects=True,
        ) as client:
            resp = await client.get(version_url)
            if resp.status_code != 200:
                return None
            data = resp.json()
            return data if isinstance(data, dict) else None
    except Exception:
        return None


def _resolve_apk_download_url(version_info: dict[str, Any]) -> str:
    raw_url = str(version_info.get("download_url") or "").strip()
    if not raw_url:
        return MOBILE_APK_URL
    if raw_url.startswith(("http://", "https://")):
        return raw_url
    return urljoin(DEFAULT_SERVER_URL.rstrip("/") + "/", raw_url.lstrip("/"))


def _resolve_apk_dest_path(remote_version: str = "") -> Path:
    """
    Возвращает путь внутри приватной директории приложения (temp/cache),
    где у приложения всегда есть полные права на запись, переименование и удаление
    без ограничений Android 11+ Scoped Storage.
    """
    safe_ver = re.sub(r"[^0-9A-Za-z._-]+", "_", str(remote_version or "").strip()).strip("._-") or "latest"
    app_updates_dir = Path(tempfile.gettempdir()) / "study_diary_updates"
    app_updates_dir.mkdir(parents=True, exist_ok=True)
    return app_updates_dir / f"StudyDiary_{safe_ver}.apk"


async def download_apk_file(
    download_url: str,
    dest_path: Path,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> Path:
    """Потоково скачивает StudyDiary.apk во внутренний каталог приложения с обновлением прогресса."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(".apk.part")
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(180.0, connect=15.0),
            follow_redirects=True,
        ) as client:
            async with client.stream("GET", download_url) as resp:
                if resp.status_code != 200:
                    raise RuntimeError(f"Сервер вернул код {resp.status_code} при скачивании APK.")
                total = int(resp.headers.get("content-length") or 0)
                downloaded = 0
                with tmp_path.open("wb") as fh:
                    async for chunk in resp.aiter_bytes(chunk_size=1024 * 128):
                        if not chunk:
                            continue
                        fh.write(chunk)
                        downloaded += len(chunk)
                        if on_progress is not None:
                            on_progress(downloaded, total)

        if not tmp_path.is_file() or tmp_path.stat().st_size < 1024:
            raise RuntimeError("Скачанный APK-файл повреждён или пуст.")
        with tmp_path.open("rb") as fh:
            if fh.read(2) != b"PK":
                raise RuntimeError("Полученный файл не является корректным APK-архивом.")

        try:
            os.replace(tmp_path, dest_path)
        except OSError:
            shutil.copyfile(tmp_path, dest_path)
            tmp_path.unlink(missing_ok=True)
        return dest_path
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


async def _launch_url_safe(page: ft.Page, url: str) -> bool:
    """Безопасно вызывает page.launch_url (совместимо и с sync, и с async реализацией Flet)."""
    try:
        res = page.launch_url(url)
        if inspect.isawaitable(res):
            await res
        return True
    except Exception:
        return False


def _try_android_native_apk_install(apk_path: Path) -> bool:
    """Пытается открыть системный установщик Android для локального APK-файла."""
    # Вариант 1: Android Intent через FileProvider (pyjnius)
    try:
        from jnius import autoclass  # type: ignore

        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        Intent = autoclass("android.content.Intent")
        File = autoclass("java.io.File")
        FileProvider = autoclass("androidx.core.content.FileProvider")

        activity = PythonActivity.mActivity
        context = activity.getApplicationContext()
        uri = FileProvider.getUriForFile(context, f"{context.getPackageName()}.fileprovider", File(str(apk_path)))
        intent = Intent(Intent.ACTION_VIEW)
        intent.setDataAndType(uri, "application/vnd.android.package-archive")
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_GRANT_READ_URI_PERMISSION)
        activity.startActivity(intent)
        return True
    except Exception:
        pass

    # Вариант 2: пакет open_file / open_filex (если доступен)
    try:
        import open_file  # type: ignore

        if hasattr(open_file, "open"):
            open_file.open(str(apk_path))
            return True
    except Exception:
        pass

    # Вариант 3: am start (работает на части прошивок/эмуляторов)
    try:
        res = subprocess.run(
            [
                "am",
                "start",
                "-a",
                "android.intent.action.VIEW",
                "-d",
                f"file://{apk_path}",
                "-t",
                "application/vnd.android.package-archive",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )
        if res.returncode == 0:
            return True
    except Exception:
        pass
    return False


async def check_and_prompt_update(
    page: ft.Page,
    current_version: str = MOBILE_VERSION,
    manual: bool = False,
) -> bool:
    """Проверяет наличие новой версии и показывает диалог обновления."""
    info = await fetch_mobile_version_info()
    if not info:
        if manual:
            page.open(ft.SnackBar(content=ft.Text("Не удалось проверить обновления."), bgcolor="#334155"))
            page.update()
        return False

    remote_ver = str(info.get("version") or "").strip()
    changelog = str(info.get("changelog") or "").strip()
    download_ok = info.get("download_available", True)

    if not remote_ver or not download_ok or not is_newer_version(remote_ver, current_version):
        if manual:
            page.open(
                ft.SnackBar(
                    content=ft.Text(f"Установлена актуальная версия {current_version} ✅"),
                    bgcolor="#166534",
                )
            )
            page.update()
        return False

    apk_url = _resolve_apk_download_url(info)
    status_text = ft.Text("Нажмите «Обновить», чтобы скачать новую версию.", size=13, color="#5B6478")
    progress_bar = ft.ProgressBar(value=0.0, visible=False, color="#6229EE", bgcolor="#E2E8F0")
    later_btn = ft.TextButton("Позже")
    update_btn = ft.ElevatedButton("Обновить", icon=ft.Icons.DOWNLOAD, bgcolor="#6229EE", color="#FFFFFF")

    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text(f"🚀 Обновление {remote_ver}", size=17, weight=ft.FontWeight.BOLD),
        content=ft.Column(
            tight=True,
            spacing=10,
            controls=[
                ft.Container(
                    bgcolor="#EFE8FF",
                    border_radius=12,
                    padding=12,
                    content=ft.Column(
                        spacing=4,
                        tight=True,
                        controls=[
                            ft.Text(
                                f"Версия {current_version} → {remote_ver}",
                                weight=ft.FontWeight.BOLD,
                                color="#4C1D95",
                            ),
                            ft.Text(changelog or "Исправления и улучшения стабильности.", size=12.5, color="#161926"),
                        ],
                    ),
                ),
                status_text,
                progress_bar,
            ],
        ),
        actions=[later_btn, update_btn],
        actions_alignment=ft.MainAxisAlignment.END,
    )

    def _close(_e=None) -> None:
        page.close(dialog)
        page.update()

    async def _run_download(_e=None) -> None:
        update_btn.disabled = True
        later_btn.disabled = True
        progress_bar.visible = True
        progress_bar.value = None
        status_text.value = "Скачивание StudyDiary.apk..."
        status_text.color = "#6229EE"
        page.update()

        dest = _resolve_apk_dest_path(remote_ver)
        last_pct = {"val": -1}

        def _on_prog(downloaded: int, total: int) -> None:
            dl_mb = downloaded / (1024 * 1024)
            if total > 0:
                pct = min(100, int((downloaded / total) * 100))
                if pct != last_pct["val"]:
                    last_pct["val"] = pct
                    progress_bar.value = pct / 100.0
                    status_text.value = f"Загрузка: {dl_mb:.1f} / {total / (1024 * 1024):.1f} МБ ({pct}%)"
                    page.update()
            else:
                status_text.value = f"Загрузка: {dl_mb:.1f} МБ..."
                page.update()

        try:
            saved_apk = await download_apk_file(apk_url, dest, on_progress=_on_prog)
            progress_bar.value = 1.0
            status_text.value = "Запуск системного установщика Android..."
            page.update()

            native_ok = False
            try:
                native_ok = _try_android_native_apk_install(saved_apk)
            except Exception:
                native_ok = False

            if native_ok:
                status_text.value = "Установщик запущен. Подтвердите установку на экране Android."
                status_text.color = "#166534"
            else:
                # Безопасный фолбэк для Android 11+: открываем прямую ссылку APK в системном загрузчике
                fallback_url = apk_url or MOBILE_APK_URL
                opened = await _launch_url_safe(page, fallback_url)
                if opened:
                    status_text.value = (
                        "Открыта прямая загрузка StudyDiary.apk в системном загрузчике Android.\n"
                        "Нажмите на скачанный файл в шторке уведомлений для установки."
                    )
                    status_text.color = "#166534"
                else:
                    status_text.value = f"Не удалось открыть установщик автоматически.\nСсылка: {fallback_url}"
                    status_text.color = "#B45309"

            later_btn.text = "Закрыть"
            later_btn.disabled = False
            page.update()
        except Exception as exc:
            # Даже при сбое локального скачивания пробуем открыть прямую ссылку в системном загрузчике
            progress_bar.visible = False
            fallback_url = apk_url or MOBILE_APK_URL
            opened = await _launch_url_safe(page, fallback_url)
            if opened:
                status_text.value = (
                    "Переключились на системный загрузчик Android для установки StudyDiary.apk."
                )
                status_text.color = "#166534"
                later_btn.text = "Закрыть"
            else:
                status_text.value = f"Ошибка загрузки: {exc}"
                status_text.color = "#B91C1C"
                update_btn.disabled = False
            later_btn.disabled = False
            page.update()

    later_btn.on_click = _close
    update_btn.on_click = lambda e: page.run_task(_run_download, e)
    page.open(dialog)
    page.update()
    return True
