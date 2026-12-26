# -*- coding: utf-8 -*-
"""
Оригинальный голосовой звук уведомления ICQ «Uh-oh!» для ПК-версии (Windows).

Байты оригинального 16-bit PCM WAV-сэмпла (assets/icq_uhoh.wav, 22050 Гц, моно, ~0.45 с)
встроены в сжатом виде (zlib + base64) прямо в модуль, чтобы однофайловый StudyDiary7.exe
работал без внешних файлов и без изменений в .spec.
При первом воспроизведении файл распаковывается в %TEMP%/study_diary_icq_uhoh_original.wav
и проигрывается асинхронно через winsound.PlaySound(..., SND_FILENAME | SND_ASYNC).
"""

from __future__ import annotations

import base64
import os
import secrets
import sys
import tempfile
import threading
import zlib
from pathlib import Path
from typing import Optional

_WAV_CACHE_FILENAME = "study_diary_icq_uhoh_original.wav"
_CACHED_ICQ_WAV: Optional[bytes] = None
_CACHED_WAV_PATH: Optional[Path] = None
_PLAY_LOCK = threading.Lock()

# Сжатый (zlib + base64) оригинальный голосовой сэмпл ICQ "Uh-oh!" (assets/icq_uhoh.wav)
_ICQ_UHOH_WAV_ZLIB_B64 = (
    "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"
    "6ZB1H2PEL7NPOOX5Z9ltFC0="
)


def get_icq_uhoh_wav_bytes() -> bytes:
    """Распаковывает и кеширует в памяти байты оригинального WAV ICQ «Uh-oh!»."""
    global _CACHED_ICQ_WAV
    if _CACHED_ICQ_WAV is None:
        _CACHED_ICQ_WAV = zlib.decompress(base64.b64decode(_ICQ_UHOH_WAV_ZLIB_B64))
    return _CACHED_ICQ_WAV


def get_icq_uhoh_wav_path() -> Optional[Path]:
    """Распаковывает WAV один раз в %TEMP%/study_diary_icq_uhoh_original.wav."""
    global _CACHED_WAV_PATH
    wav_bytes = get_icq_uhoh_wav_bytes()
    if _CACHED_WAV_PATH is not None and _CACHED_WAV_PATH.is_file():
        try:
            if _CACHED_WAV_PATH.stat().st_size == len(wav_bytes):
                return _CACHED_WAV_PATH
        except OSError:
            pass

    target = Path(tempfile.gettempdir()) / _WAV_CACHE_FILENAME
    try:
        if not target.is_file() or target.stat().st_size != len(wav_bytes):
            tmp = target.parent / f".{_WAV_CACHE_FILENAME}.{secrets.token_hex(4)}.tmp"
            try:
                tmp.write_bytes(wav_bytes)
                os.replace(tmp, target)
            finally:
                if tmp.exists():
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
        _CACHED_WAV_PATH = target
        return target
    except OSError:
        return None


def _play_winsound_memory_sync(wav_bytes: bytes) -> None:
    """Резервное воспроизведение из памяти в фоновом потоке, если %TEMP% недоступен."""
    if not _PLAY_LOCK.acquire(blocking=False):
        return
    try:
        import winsound

        winsound.PlaySound(wav_bytes, winsound.SND_MEMORY)
    except Exception:
        pass
    finally:
        _PLAY_LOCK.release()


def play_icq_message_sound() -> bool:
    """
    Асинхронно воспроизводит оригинальный голосовой звук ICQ «Uh-oh!» без блокировки UI.
    На Windows распаковывает WAV в %TEMP%/study_diary_icq_uhoh_original.wav и вызывает
    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC).
    """
    if sys.platform == "win32":
        try:
            import winsound

            wav_path = get_icq_uhoh_wav_path()
            if wav_path is not None and wav_path.is_file():
                winsound.PlaySound(None, winsound.SND_PURGE)
                winsound.PlaySound(str(wav_path), winsound.SND_FILENAME | winsound.SND_ASYNC)
                return True

            wav_bytes = get_icq_uhoh_wav_bytes()
            threading.Thread(
                target=_play_winsound_memory_sync,
                args=(wav_bytes,),
                name="ChatNotificationSound",
                daemon=True,
            ).start()
            return True
        except Exception:
            return False

    try:
        from PySide6.QtWidgets import QApplication

        if QApplication.instance() is not None:
            QApplication.beep()
            return True
    except Exception:
        pass
    return False


play_icq_uhoh_sound = play_icq_message_sound
play_chat_notification_sound = play_icq_message_sound
