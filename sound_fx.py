# -*- coding: utf-8 -*-
"""
Синтезированные звуковые эффекты в памяти (без внешних .wav/.mp3 файлов).
Используется для фирменного уведомления семейного чата в стиле ICQ «О-Оу!».
"""

from __future__ import annotations

import io
import math
import struct
import sys
import threading
import wave
from typing import Optional

_SAMPLE_RATE = 44100
_CACHED_ICQ_WAV: Optional[bytes] = None
_PLAY_LOCK = threading.Lock()


def _envelope(t: float, duration: float, attack: float = 0.012, decay_power: float = 1.35) -> float:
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
    Генерирует в памяти WAV (PCM 16-bit mono) с классическим двухтоновым сигналом «О-Оу!»:
    - 1-й слог: ~420 Гц, ~110 мс (мягкая синусоида с плавным затуханием)
    - пауза: 40 мс
    - 2-й слог: нисходящее скольжение ~330 -> 260 Гц, ~180 мс
    """
    amplitude = 0.45 * 32767.0
    samples: list[int] = []

    # 1-й слог: «О» (~420 Гц, 110 мс)
    dur1 = 0.110
    n1 = int(sample_rate * dur1)
    phase = 0.0
    for i in range(n1):
        t = i / sample_rate
        # Лёгкая естественная интонация вверх в самом начале слога (410 -> 425 Гц)
        freq = 410.0 + 15.0 * (i / max(1, n1 - 1))
        phase += 2.0 * math.pi * freq / sample_rate
        env = _envelope(t, dur1, attack=0.012, decay_power=1.2)
        wave_val = 0.92 * math.sin(phase) + 0.08 * math.sin(2.0 * phase)
        val = int(max(-32767, min(32767, round(amplitude * env * wave_val))))
        samples.append(val)

    # Пауза между слогами: 40 мс
    n_pause = int(sample_rate * 0.040)
    samples.extend([0] * n_pause)

    # 2-й слог: «Оу!» (нисходящее скольжение 330 -> 260 Гц, 180 мс)
    dur2 = 0.180
    n2 = int(sample_rate * dur2)
    phase = 0.0
    for i in range(n2):
        t = i / sample_rate
        progress = i / max(1, n2 - 1)
        freq = 330.0 + (260.0 - 330.0) * (progress ** 0.9)
        phase += 2.0 * math.pi * freq / sample_rate
        env = _envelope(t, dur2, attack=0.012, decay_power=1.5)
        wave_val = 0.92 * math.sin(phase) + 0.08 * math.sin(2.0 * phase)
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
    """Возвращает кешированный WAV-буфер (безопасен для SND_MEMORY | SND_ASYNC)."""
    global _CACHED_ICQ_WAV
    if _CACHED_ICQ_WAV is None:
        _CACHED_ICQ_WAV = build_icq_uhoh_wav()
    return _CACHED_ICQ_WAV


def _play_winsound_memory_sync(wav_bytes: bytes) -> None:
    """Синхронно воспроизводит WAV из памяти внутри фонового потока Windows."""
    if not _PLAY_LOCK.acquire(blocking=False):
        return
    try:
        import winsound

        winsound.PlaySound(wav_bytes, winsound.SND_MEMORY)
    except Exception:
        pass
    finally:
        _PLAY_LOCK.release()


def play_icq_uhoh_sound() -> bool:
    """
    Асинхронно воспроизводит фирменный звук чата «О-Оу!».
    На Windows использует встроенный winsound.PlaySound(..., SND_MEMORY) в фоновом
    daemon-потоке (т.к. CPython запрещает SND_MEMORY | SND_ASYNC в одном вызове);
    на других платформах выполняет безопасный фолбэк без ошибок.
    """
    if sys.platform == "win32":
        try:
            import winsound  # noqa: F401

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


play_chat_notification_sound = play_icq_uhoh_sound
