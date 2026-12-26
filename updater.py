# -*- coding: utf-8 -*-
"""
Модуль автообновления клиентского StudyDiary7.exe с нашего VPS-сервера.

Алгоритм:
1. В фоновом потоке QThread проверяет GET /api/client/version.
2. Если версия на сервере новее APP_VERSION и приложение запущено в собранном виде
   (getattr(sys, 'frozen', False)):
   - показывает диалог с описанием изменений и прогресс-баром;
   - скачивает новый файл в StudyDiary7_new.exe рядом с текущим .exe;
   - создаёт временный .bat-скрипт в %TEMP% (с chcp 65001 для кириллицы в путях),
     который ждёт завершения PID процесса, заменяет StudyDiary7.exe на StudyDiary7_new.exe,
     перезапускает обновлённый StudyDiary7.exe и удаляет сам .bat-файл
     (не затрагивая .env и папку local_data).
"""

from __future__ import annotations

import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from database import StudyDatabase
from version import APP_VERSION


def parse_version(raw: str) -> tuple[int, ...]:
    """
    Преобразует строку версии ('1.1.13' / 'v1.1.3') строго в кортеж целых чисел
    tuple(int(x) for x in v.split('.')) для корректного числового сравнения.
    """
    cleaned = str(raw or "").strip().lstrip("vV")
    if not cleaned:
        return (0,)
    parts = [p.strip() for p in cleaned.split(".")]
    if parts and all(p.isdigit() for p in parts):
        return tuple(int(x) for x in parts)
    nums = [int(p) for p in re.findall(r"\d+", cleaned)]
    return tuple(nums) if nums else (0,)


def is_newer_version(remote_version: str, current_version: str = APP_VERSION) -> bool:
    """True, если remote_version строго новее current_version (сравнение по кортежам int)."""
    rem = parse_version(remote_version)
    cur = parse_version(current_version)
    max_len = max(len(rem), len(cur))
    rem_pad = rem + (0,) * (max_len - len(rem))
    cur_pad = cur + (0,) * (max_len - len(cur))
    return rem_pad > cur_pad


def build_fallback_update_path(exe_dir: Path, remote_version: str) -> Path:
    """Формирует уникальное имя файла обновления с номером версии (StudyDiary7_update_<ver>.exe)."""
    safe_ver = re.sub(r"[^0-9A-Za-z._-]+", "_", str(remote_version or "").strip()).strip("._-") or "new"
    return exe_dir / f"StudyDiary7_update_{safe_ver}.exe"


def _clear_stale_update_file(path: Path) -> None:
    """Снимает атрибут read-only (stat.S_IWRITE) и удаляет старый файл обновления, если он остался."""
    if not path.exists():
        return
    try:
        os.chmod(path, stat.S_IWRITE)
    except OSError:
        pass
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def create_windows_update_script(
    current_exe: Path,
    new_exe: Path,
    pid: int = 0,
    temp_dir: Optional[Path] = None,
) -> Path:
    """
    Создаёт временный .bat-скрипт в %TEMP%:
    делает короткую паузу (ping 127.0.0.1 -n 3 >nul), в цикле до 10 попыток
    с паузой 1 сек заменяет старый .exe на новый (move /Y), сразу запускает
    обновлённый .exe и удаляет сам .bat-файл (без tasklist | find).
    """
    _ = pid  # сохранено в сигнатуре для обратной совместимости
    tmp_root = Path(temp_dir) if temp_dir else Path(tempfile.gettempdir())
    tmp_root.mkdir(parents=True, exist_ok=True)
    bat_path = tmp_root / f"study_diary_update_{secrets.token_hex(4)}.bat"

    cur_str = str(current_exe.resolve())
    new_str = str(new_exe.resolve())
    exe_dir_str = str(current_exe.resolve().parent)

    script = "\r\n".join(
        [
            "@echo off",
            "chcp 65001 >nul",
            "setlocal",
            f'set "CUR_EXE={cur_str}"',
            f'set "NEW_EXE={new_str}"',
            f'set "APP_DIR={exe_dir_str}"',
            "",
            "ping 127.0.0.1 -n 3 >nul",
            "",
            "set /a MOVE_TRIES=0",
            ":try_replace",
            'attrib -R "%CUR_EXE%" >nul 2>&1',
            'attrib -R "%NEW_EXE%" >nul 2>&1',
            'move /Y "%NEW_EXE%" "%CUR_EXE%" >nul 2>&1',
            "if errorlevel 1 (",
            "    set /a MOVE_TRIES+=1",
            "    if %MOVE_TRIES% LSS 10 (",
            "        ping 127.0.0.1 -n 2 >nul",
            "        goto try_replace",
            "    )",
            ")",
            "",
            'set "_MEIPASS="',
            'set "_MEIPASS2="',
            'set "PYINSTALLER_RESET_ENVIRONMENT=1"',
            'if exist "%CUR_EXE%" (',
            '    start "" /D "%APP_DIR%" "%CUR_EXE%"',
            ")",
            'del /F /Q "%~f0" >nul 2>&1',
            "",
        ]
    )
    bat_path.write_bytes(script.encode("utf-8"))
    return bat_path


def launch_update_script_and_exit(
    new_exe_path: Path,
    on_before_exit: Optional[Callable[[], None]] = None,
) -> None:
    """
    Полностью скрыто запускает .bat-скрипт замены .exe (без чёрного консольного окна),
    скрывает иконку в трее и завершает текущий процесс через os._exit(0).
    """
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Автозамена .exe доступна только в собранной версии приложения.")
    current_exe = Path(sys.executable).resolve()
    bat_path = create_windows_update_script(
        current_exe=current_exe,
        new_exe=new_exe_path,
        pid=os.getpid(),
    )

    clean_env = os.environ.copy()
    clean_env.pop("_MEIPASS", None)
    clean_env.pop("_MEIPASS2", None)
    clean_env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"

    popen_kwargs: dict = {
        "cwd": str(Path(tempfile.gettempdir())),
        "env": clean_env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform.startswith("win"):
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
        popen_kwargs["startupinfo"] = si

    subprocess.Popen(["cmd.exe", "/c", str(bat_path)], **popen_kwargs)

    if on_before_exit is not None:
        try:
            on_before_exit()
        except Exception:
            pass

    app = QApplication.instance()
    if app is not None:
        try:
            app.processEvents()
        except Exception:
            pass

    os._exit(0)


class UpdateCheckWorker(QThread):
    """Фоновая проверка новой версии на сервере (не блокирует запуск окна)."""

    update_available = Signal(str, str)  # (remote_version, changelog)

    def __init__(self, db: StudyDatabase, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.db = db

    def run(self) -> None:
        try:
            info = self.db.get_client_version_info()
        except Exception:
            return
        remote_ver = str(info.get("version") or "").strip()
        changelog = str(info.get("changelog") or "").strip()
        download_ok = info.get("download_available", True)
        if remote_ver and download_ok and is_newer_version(remote_ver, APP_VERSION):
            self.update_available.emit(remote_ver, changelog)


class UpdateDownloadWorker(QThread):
    """Фоновое потоковое скачивание нового .exe с прогрессом и защитой от WinError 5."""

    progress_changed = Signal(int, int, int)  # (pct, downloaded_bytes, total_bytes)
    download_finished = Signal(str)          # фактический путь сохранённого .exe
    download_failed = Signal(str)            # error message

    def __init__(
        self,
        db: StudyDatabase,
        dest_path: Path,
        remote_version: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.dest_path = Path(dest_path)
        self.remote_version = str(remote_version or "").strip()

    def run(self) -> None:
        try:
            def _on_progress(downloaded: int, total: int) -> None:
                pct = int((downloaded / total) * 100) if total > 0 else 0
                self.progress_changed.emit(min(100, pct), downloaded, total)

            _clear_stale_update_file(self.dest_path)
            fallback_dest = build_fallback_update_path(self.dest_path.parent, self.remote_version)
            _clear_stale_update_file(fallback_dest)

            try:
                saved = self.db.download_client_update(
                    self.dest_path,
                    progress_callback=_on_progress,
                    fallback_path=fallback_dest,
                )
            except TypeError:
                saved = self.db.download_client_update(self.dest_path, progress_callback=_on_progress)
            self.download_finished.emit(str(saved))
        except Exception as exc:
            self.download_failed.emit(str(exc))


class UpdateDialog(QDialog):
    """Окно предложения и установки обновления StudyDiary7.exe."""

    def __init__(
        self,
        db: StudyDatabase,
        remote_version: str,
        changelog: str = "",
        on_before_exit: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.db = db
        self.remote_version = remote_version
        self.changelog = changelog
        self._on_before_exit = on_before_exit
        self._dl_worker: Optional[UpdateDownloadWorker] = None

        self.setWindowTitle("Доступно обновление дневника")
        self.setModal(True)
        self.setFixedWidth(480)
        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 20)
        lay.setSpacing(14)

        banner = QFrame()
        banner.setProperty("accentcard", "true")
        b_lay = QVBoxLayout(banner)
        b_lay.setContentsMargins(16, 14, 16, 14)
        b_lay.setSpacing(4)

        title = QLabel(f"🚀  Доступна новая версия {self.remote_version}")
        title.setStyleSheet("font-size: 16px; font-weight: 800; color: #3B0764;")
        sub = QLabel(f"Текущая версия: {APP_VERSION}  →  Новая версия: {self.remote_version}")
        sub.setStyleSheet("font-size: 12.5px; font-weight: 600; color: #475569;")
        b_lay.addWidget(title)
        b_lay.addWidget(sub)
        lay.addWidget(banner)

        if self.changelog:
            ch_lbl = QLabel("Что нового:")
            ch_lbl.setStyleSheet("font-weight: 700; font-size: 13px; color: #161926;")
            lay.addWidget(ch_lbl)

            ch_box = QTextEdit()
            ch_box.setReadOnly(True)
            ch_box.setPlainText(self.changelog)
            ch_box.setMaximumHeight(130)
            lay.addWidget(ch_box)

        note = QLabel(
            "Ваши настройки (.env) и локальный кэш (local_data) останутся без изменений.\n"
            "После загрузки программа автоматически перезапустится."
        )
        note.setWordWrap(True)
        note.setProperty("role", "muted")
        lay.addWidget(note)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #6229EE;")
        self.status_lbl.hide()
        lay.addWidget(self.status_lbl)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.hide()
        lay.addWidget(self.progress_bar)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self.later_btn = QPushButton("Позже")
        self.later_btn.setProperty("btn", "secondary")
        self.later_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.later_btn.clicked.connect(self.reject)

        self.update_btn = QPushButton("⬇  Обновить сейчас")
        self.update_btn.setProperty("btn", "primary")
        self.update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_btn.clicked.connect(self._start_download)

        btn_row.addWidget(self.later_btn)
        btn_row.addWidget(self.update_btn)
        lay.addLayout(btn_row)

    def _start_download(self) -> None:
        if not getattr(sys, "frozen", False):
            QMessageBox.information(
                self,
                "Режим разработки",
                "Автообновление .exe выполняется только в собранной версии StudyDiary7.exe.",
            )
            return

        exe_dir = Path(sys.executable).resolve().parent
        dest = exe_dir / "StudyDiary7_new.exe"

        self.update_btn.setEnabled(False)
        self.later_btn.setEnabled(False)
        self.status_lbl.setText("Скачивание обновления с сервера...")
        self.status_lbl.show()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.show()

        self._dl_worker = UpdateDownloadWorker(
            self.db,
            dest,
            remote_version=self.remote_version,
            parent=self,
        )
        self._dl_worker.progress_changed.connect(self._on_progress)
        self._dl_worker.download_finished.connect(self._on_finished)
        self._dl_worker.download_failed.connect(self._on_failed)
        self._dl_worker.start()

    def _on_progress(self, pct: int, downloaded: int, total: int) -> None:
        dl_mb = downloaded / (1024 * 1024)
        if total > 0:
            if self.progress_bar.maximum() == 0:
                self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(pct)
            tot_mb = total / (1024 * 1024)
            self.status_lbl.setText(f"Загрузка: {dl_mb:.1f} / {tot_mb:.1f} МБ ({pct}%)")
        else:
            self.status_lbl.setText(f"Загрузка: {dl_mb:.1f} МБ...")

    def _on_finished(self, path_str: str) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.status_lbl.setText("Обновление загружено! Перезапуск приложения...")
        QApplication.processEvents()
        try:
            def _cleanup_before_exit() -> None:
                if self._on_before_exit is not None:
                    self._on_before_exit()
                else:
                    win = self.parentWidget()
                    if win is not None and getattr(win, "_tray", None) is not None:
                        win._tray.hide()
                self.hide()

            launch_update_script_and_exit(Path(path_str), on_before_exit=_cleanup_before_exit)
        except Exception as exc:
            self._on_failed(str(exc))

    def _on_failed(self, error_msg: str) -> None:
        self.progress_bar.hide()
        self.status_lbl.setText("")
        self.status_lbl.hide()
        self.update_btn.setEnabled(True)
        self.later_btn.setEnabled(True)
        QMessageBox.warning(
            self,
            "Ошибка обновления",
            f"Не удалось установить обновление:\n{error_msg}",
        )
