# -*- coding: utf-8 -*-
"""
Синтезированные звуковые эффекты в памяти (без внешних .wav/.mp3 файлов).
Используется для фирменного уведомления семейного чата в стиле ICQ «О-Оу!».
"""

from __future__ import annotations

import io
import math
import os
import secrets
import struct
import sys
import tempfile
import threading
import wave
from pathlib import Path
from typing import Optional

_SAMPLE_RATE = 44100
_WAV_CACHE_FILENAME = "study_diary_icq_uhoh_v2.wav"
_CACHED_ICQ_WAV: Optional[bytes] = None
_CACHED_WAV_PATH: Optional[Path] = None
_PLAY_LOCK = threading.Lock()


def _envelope(t: float, duration: float, attack: float = 0.010, decay_power: float = 1.4) -> float:
    """Мягкая огибающая без щелчков: плавная атака и естественное затухание."""
    if duration <= 0.0 or t < 0.0 or t >= duration:
        return 0.0
    if attack > 0.0 and t < attack:
        att = 0.5 * (1.0 - math.cos(math.pi * (t / attack)))
    else:
        att = 1.0
    rel_pos = max(0.0, min(1.0, (t - attack) / max(1e-6, duration - attack)))
    tail = math.cos(0.5 * math.pi * rel_pos) ** decay_power
    return att * tail


def build_icq_uhoh_wav(sample_rate: int = _SAMPLE_RATE) -> bytes:
    """
    Генерирует в памяти WAV (PCM 16-bit mono) с узнаваемым двухтональным сигналом ICQ «О-оу»:
    - 1-й короткий слог «О»: ~110 мс на ~680–720 Гц с мягкой атакой и затуханием;
    - пауза: ~35 мс;
    - 2-й более длинный нисходящий слог «оу»: ~240 мс со скольжением от ~660 Гц вниз до ~470 Гц.
    """
    amplitude = 0.48 * 32767.0
    samples: list[int] = []

    # 1-й слог «О»: ~110 мс, 680 -> 720 Гц
    dur1 = 0.110
    n1 = int(sample_rate * dur1)
    phase = 0.0
    for i in range(n1):
        t = i / sample_rate
        progress = i / max(1, n1 - 1)
        freq = 680.0 + 40.0 * progress
        phase += 2.0 * math.pi * freq / sample_rate
        env = _envelope(t, dur1, attack=0.010, decay_power=1.25)
        wave_val = 0.84 * math.sin(phase) + 0.12 * math.sin(2.0 * phase) + 0.04 * math.sin(3.0 * phase)
        val = int(max(-32767, min(32767, round(amplitude * env * wave_val))))
        samples.append(val)

    # Пауза между слогами: ~35 мс
    samples.extend([0] * int(sample_rate * 0.035))

    # 2-й слог «оу»: ~240 мс, нисходящее скольжение 660 -> 470 Гц
    dur2 = 0.240
    n2 = int(sample_rate * dur2)
    phase = 0.0
    for i in range(n2):
        t = i / sample_rate
        progress = i / max(1, n2 - 1)
        freq = 660.0 + (470.0 - 660.0) * (progress ** 0.85)
        phase += 2.0 * math.pi * freq / sample_rate
        env = _envelope(t, dur2, attack=0.010, decay_power=1.55)
        wave_val = 0.84 * math.sin(phase) + 0.12 * math.sin(2.0 * phase) + 0.04 * math.sin(3.0 * phase)
        val = int(max(-32767, min(32767, round(amplitude * env * wave_val))))
        samples.append(val)

    # Короткая тишина в хвосте (20 мс), чтобы драйвер не обрезал конец сигнала
    samples.extend([0] * int(sample_rate * 0.020))

    pcm_bytes = struct.pack(f"<{len(samples)}h", *samples)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def get_icq_uhoh_wav_bytes() -> bytes:
    """Возвращает кешированный в памяти WAV-буфер."""
    global _CACHED_ICQ_WAV
    if _CACHED_ICQ_WAV is None:
        _CACHED_ICQ_WAV = build_icq_uhoh_wav()
    return _CACHED_ICQ_WAV


def get_icq_uhoh_wav_path() -> Optional[Path]:
    """Сохраняет WAV-сигнал один раз в кэш-файл во временной папке для SND_FILENAME | SND_ASYNC."""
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
    """Резервное воспроизведение из памяти в фоновом потоке, если кэш-файл недоступен."""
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
    Асинхронно воспроизводит фирменный звук ICQ «О-оу» без блокировки UI.
    На Windows использует кэшированный WAV и winsound.PlaySound(..., SND_FILENAME | SND_ASYNC).
    """
    if sys.platform == "win32":
        try:
            import winsound

            wav_path = get_icq_uhoh_wav_path()
            if wav_path is not None and wav_path.is_file():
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
