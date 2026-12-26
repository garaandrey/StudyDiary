# -*- coding: utf-8 -*-
"""
REST API сервер для «Дневника самообучающегося» (7 класс) на базе FastAPI + uvicorn.

Оборачивает все операции с SQLite из server_db.py в REST-эндпоинты,
обеспечивает обязательную проверку заголовка X-API-Key и синхронизацию
медиафайлов (local_data/avatars и local_data/backgrounds) между клиентами.

Запуск на VPS (Ubuntu 20.04):
    uvicorn server:app --host 0.0.0.0 --port 8000
или:
    python3 server.py
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import mimetypes
import os
import re
import secrets
import threading
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

mimetypes.add_type("image/jpeg", ".jfif")


def _load_env_file(env_path: Path) -> None:
    """Загружает переменные из .env (через python-dotenv или встроенный парсер)."""
    if not env_path.is_file():
        return
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(dotenv_path=str(env_path), override=False)
        return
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
            if key and key not in os.environ:
                os.environ[key] = val
    except Exception:
        pass


_BASE_DIR = Path(__file__).resolve().parent
_load_env_file(_BASE_DIR / ".env")

import server_db  # noqa: E402
from version import APP_VERSION  # noqa: E402

logger = logging.getLogger("study_diary.server")

ALLOWED_MEDIA_KINDS = {"avatars", "backgrounds"}
ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif", ".bmp"}
_IMAGE_MEDIA_TYPES: Dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jfif": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}
_SAFE_STEM_RE = re.compile(r"[^0-9A-Za-zА-Яа-яЁё_-]+")
_CHAT_MEDIA_CLEANUP_LOCK = threading.Lock()
_DEFAULT_CHAT_MEDIA_MAX_GB = 10.0
_CHAT_MEDIA_TARGET_RATIO = 0.95
_DEFAULT_CHAT_MEDIA_CLEANUP_INTERVAL_SEC = 1800


# -----------------------------------------------------------------------------
# Pydantic-схемы запросов
# -----------------------------------------------------------------------------


class SettingValuePayload(BaseModel):
    value: str = ""


class PasswordVerifyPayload(BaseModel):
    password: str


class PasswordChangePayload(BaseModel):
    new_password: str


class OnboardingPayload(BaseModel):
    nickname: str
    avatar_path: str = ""
    password: str = "1234"
    start_iso: str = ""


class ProfileUpdatePayload(BaseModel):
    nickname: Optional[str] = None
    avatar_path: Optional[str] = None
    avatar_color: Optional[str] = None
    onboarding_done: Optional[int] = None


class BackgroundUpdatePayload(BaseModel):
    path: Optional[str] = None
    overlay: Optional[int] = None


class SubjectUpsertPayload(BaseModel):
    name: str
    short_name: str
    priority: str
    lessons_per_week: int
    color: str
    icon: str
    sort_order: int = 50


class TextbookUpsertPayload(BaseModel):
    subject_id: str
    title: str
    authors: str
    publisher: str
    year_info: str
    fpu_status: str


class TopicUpsertPayload(BaseModel):
    subject_id: str
    textbook_id: Optional[str] = None
    order_index: int
    title: str
    paragraphs: str
    month_plan: str
    status: Optional[str] = None
    last_score: Optional[int] = None
    admin_grade: Optional[int] = None
    admin_comment: Optional[str] = None
    update_admin_fields: bool = False


class TopicScorePayload(BaseModel):
    score: int
    notes: str = ""
    plan_id: Optional[int] = None


class TopicAdminReviewPayload(BaseModel):
    admin_grade: Optional[int] = None
    admin_comment: str = ""


class SubtasksPayload(BaseModel):
    items: List[Any] = Field(default_factory=list)


class HistoryUpdatePayload(BaseModel):
    score: int
    notes: str = ""


class WeeklySlotPayload(BaseModel):
    subject_id: str
    task_text: Optional[str] = None


class DailyPlanSlotPayload(BaseModel):
    subject_id: str
    topic_id: Optional[str] = None
    is_review: int = 0
    task_text: str = ""


class SubtaskTogglePayload(BaseModel):
    is_done: bool


class ShopBuyPayload(BaseModel):
    item_id: str


class CoinsAdjustPayload(BaseModel):
    delta: int
    reason: str = ""


class PurchaseStatusPayload(BaseModel):
    status: str


class ChatMessageCreatePayload(BaseModel):
    sender_role: str = "student"
    sender_name: str = ""
    text: str = ""
    image_filename: str = ""


class ChatReadPayload(BaseModel):
    role: str = "student"
    up_to_id: Optional[int] = None


# -----------------------------------------------------------------------------
# Вспомогательные функции
# -----------------------------------------------------------------------------


def _parse_iso_date(raw: str) -> date:
    try:
        return date.fromisoformat(raw.strip()[:10])
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Некорректный формат даты (ожидается YYYY-MM-DD): {raw}",
        ) from exc


def _resolve_media_dir(kind: str) -> Path:
    if kind not in ALLOWED_MEDIA_KINDS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Недопустимый тип файлов '{kind}'. Разрешены: avatars, backgrounds.",
        )
    return server_db.get_avatars_dir() if kind == "avatars" else server_db.get_backgrounds_dir()


def _max_upload_bytes() -> int:
    try:
        mb = int(os.environ.get("DIARY_MAX_UPLOAD_MB", "15") or "15")
    except ValueError:
        mb = 15
    return max(1, min(100, mb)) * 1024 * 1024


def _build_safe_media_filename(original_name: str, digest_prefix: str) -> str:
    clean_orig = server_db.extract_media_filename(original_name)
    orig_path = Path(clean_orig) if clean_orig else Path("image.png")
    ext = orig_path.suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Недопустимое расширение файла '{ext or '(нет)'}'. "
                f"Разрешены: {', '.join(sorted(ALLOWED_IMAGE_EXTENSIONS))}."
            ),
        )
    raw_stem = _SAFE_STEM_RE.sub("_", orig_path.stem).strip("._-")
    if not raw_stem:
        raw_stem = "media"
    if len(raw_stem) > 64:
        raw_stem = raw_stem[:64].rstrip("._-") or "media"
    suffix_tag = f"_{digest_prefix}"
    if raw_stem.endswith(suffix_tag):
        return f"{raw_stem}{ext}"
    return f"{raw_stem}{suffix_tag}{ext}"


def _resolve_updates_dir() -> Path:
    explicit = os.environ.get("DIARY_UPDATES_DIR", "").strip()
    if explicit:
        upd = Path(explicit).expanduser().resolve()
        upd.mkdir(parents=True, exist_ok=True)
        return upd
    env_data = os.environ.get("DIARY_DATA_DIR", "").strip()
    if env_data:
        upd = Path(env_data).expanduser().resolve() / "updates"
        upd.mkdir(parents=True, exist_ok=True)
        return upd
    upd = _BASE_DIR / "updates"
    upd.mkdir(parents=True, exist_ok=True)
    return upd


def _find_update_file(filename: str) -> Optional[Path]:
    safe_name = server_db.extract_media_filename(filename)
    if not safe_name or safe_name != filename:
        return None
    candidates = [
        _resolve_updates_dir() / safe_name,
        server_db.get_local_data_dir() / "updates" / safe_name,
        _BASE_DIR / "updates" / safe_name,
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def _guess_image_media_type(file_path: Path) -> Optional[str]:
    ext = file_path.suffix.lower()
    if ext in _IMAGE_MEDIA_TYPES:
        return _IMAGE_MEDIA_TYPES[ext]
    guessed, _ = mimetypes.guess_type(str(file_path))
    return guessed


def _chat_media_max_bytes() -> int:
    raw = os.environ.get("DIARY_CHAT_MEDIA_MAX_GB", "").strip()
    try:
        gb = float(raw) if raw else _DEFAULT_CHAT_MEDIA_MAX_GB
    except ValueError:
        gb = _DEFAULT_CHAT_MEDIA_MAX_GB
    if gb <= 0:
        gb = _DEFAULT_CHAT_MEDIA_MAX_GB
    return max(1024, int(gb * 1024 * 1024 * 1024))


def _chat_media_cleanup_interval_sec() -> int:
    raw = os.environ.get("DIARY_CHAT_MEDIA_CLEANUP_INTERVAL_SEC", "").strip()
    try:
        sec = int(raw) if raw else _DEFAULT_CHAT_MEDIA_CLEANUP_INTERVAL_SEC
    except ValueError:
        sec = _DEFAULT_CHAT_MEDIA_CLEANUP_INTERVAL_SEC
    return max(60, sec)


def cleanup_chat_media_if_needed(
    db: Optional[server_db.StudyDatabase] = None,
    max_bytes: Optional[int] = None,
    target_bytes: Optional[int] = None,
    protected_filenames: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """
    Проверяет суммарный размер local_data/chat_media и при превышении лимита (по умолчанию 10 ГБ)
    удаляет самые старые файлы по st_mtime до опускания ниже целевого порога (~95% лимита),
    одновременно очищая image_filename у соответствующих записей chat_messages в БД.
    """
    limit_bytes = int(max_bytes) if max_bytes is not None else _chat_media_max_bytes()
    if limit_bytes <= 0:
        return {"checked": False, "cleaned": False, "total_bytes": 0, "deleted_files": [], "db_updated": 0}

    if target_bytes is None:
        target_limit = max(0, int(limit_bytes * _CHAT_MEDIA_TARGET_RATIO))
    else:
        target_limit = max(0, min(limit_bytes, int(target_bytes)))
    protected = {server_db.extract_media_filename(n) for n in (protected_filenames or set()) if n}

    with _CHAT_MEDIA_CLEANUP_LOCK:
        target_dir = server_db.get_chat_media_dir()
        entries: List[tuple[float, str, int, Path]] = []
        total_size = 0
        try:
            for entry in target_dir.iterdir():
                if entry.name.startswith("."):
                    continue
                try:
                    if not entry.is_file():
                        continue
                    st = entry.stat()
                except OSError:
                    continue
                total_size += st.st_size
                entries.append((st.st_mtime, entry.name, st.st_size, entry))
        except OSError as exc:
            logger.warning("Не удалось просканировать папку chat_media (%s): %s", target_dir, exc)
            return {
                "checked": False,
                "cleaned": False,
                "total_bytes": total_size,
                "deleted_files": [],
                "db_updated": 0,
            }

        if total_size <= limit_bytes:
            return {
                "checked": True,
                "cleaned": False,
                "total_bytes": total_size,
                "deleted_files": [],
                "db_updated": 0,
            }

        # Самые старые по времени изменения — в начале списка
        entries.sort(key=lambda item: (item[0], item[1]))
        deleted_files: List[str] = []
        freed_bytes = 0

        for _mtime, fname, fsize, fpath in entries:
            if total_size <= target_limit:
                break
            if fname in protected:
                continue
            try:
                fpath.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("Не удалось удалить старый файл чата %s: %s", fpath, exc)
                continue
            total_size = max(0, total_size - fsize)
            freed_bytes += fsize
            deleted_files.append(fname)

        db_updated = 0
        if deleted_files and db is not None:
            try:
                db_updated = db.clear_chat_image_filenames(deleted_files)
            except Exception:
                logger.exception("Ошибка очистки image_filename в БД после ротации chat_media.")

        if deleted_files:
            logger.info(
                "Ротация chat_media: удалено файлов=%d, освобождено=%.2f МБ, осталось=%.2f МБ (лимит=%.2f ГБ), "
                "обновлено записей БД=%d",
                len(deleted_files),
                freed_bytes / (1024 * 1024),
                total_size / (1024 * 1024),
                limit_bytes / (1024 * 1024 * 1024),
                db_updated,
            )

        return {
            "checked": True,
            "cleaned": bool(deleted_files),
            "total_bytes": total_size,
            "freed_bytes": freed_bytes,
            "deleted_files": deleted_files,
            "db_updated": db_updated,
        }


async def _save_uploaded_image(target_dir: Path, file: UploadFile, default_name: str = "image.png") -> Dict[str, Any]:
    max_bytes = _max_upload_bytes()
    chunks: List[bytes] = []
    total_size = 0
    while True:
        chunk = await file.read(1024 * 256)
        if not chunk:
            break
        total_size += len(chunk)
        if total_size > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Файл слишком большой (максимум {max_bytes // (1024 * 1024)} МБ).",
            )
        chunks.append(chunk)

    if total_size == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Загружаемый файл пуст.",
        )

    content = b"".join(chunks)
    digest = hashlib.sha256(content).hexdigest()
    final_name = _build_safe_media_filename(file.filename or default_name, digest[:10])
    dest_path = (target_dir / final_name).resolve()
    if dest_path.parent != target_dir.resolve():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Недопустимое имя файла.",
        )

    if not dest_path.exists():
        tmp_path = target_dir / f".{final_name}.{secrets.token_hex(4)}.tmp"
        try:
            tmp_path.write_bytes(content)
            os.replace(tmp_path, dest_path)
        finally:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
    else:
        try:
            os.utime(dest_path, None)
        except OSError:
            pass

    return {
        "ok": True,
        "filename": final_name,
        "size": total_size,
        "sha256": digest,
    }


# -----------------------------------------------------------------------------
# Фабрика приложения FastAPI
# -----------------------------------------------------------------------------


def create_app(
    db_path: Optional[Path] = None,
    api_key: Optional[str] = None,
) -> FastAPI:
    """Создаёт настроенный экземпляр FastAPI (удобно и для продакшена, и для тестов)."""

    state: Dict[str, Any] = {
        "db": None,
        "db_path": Path(db_path) if db_path else None,
        "explicit_api_key": api_key,
    }

    def get_db() -> server_db.StudyDatabase:
        if state["db"] is None:
            env_db_path = os.environ.get("DIARY_DB_PATH", "").strip()
            target_path = state["db_path"] or (Path(env_db_path) if env_db_path else None)
            state["db"] = server_db.StudyDatabase(db_path=target_path)
        return state["db"]

    api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

    def verify_api_key(x_api_key: Optional[str] = Depends(api_key_header)) -> str:
        expected = state["explicit_api_key"]
        if expected is None:
            expected = os.environ.get("DIARY_API_KEY", "").strip()
        if not expected:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Сервер не настроен: не задана переменная окружения DIARY_API_KEY.",
            )
        if not x_api_key or not secrets.compare_digest(x_api_key.strip(), expected):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Неверный или отсутствующий заголовок X-API-Key.",
            )
        return x_api_key

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        expected = (
            state["explicit_api_key"]
            if state["explicit_api_key"] is not None
            else os.environ.get("DIARY_API_KEY", "").strip()
        )
        if not expected:
            logger.warning("DIARY_API_KEY не задан! Все запросы к /api/* будут отклонены с кодом 503.")
        db_instance = get_db()

        async def _chat_media_cleanup_loop() -> None:
            interval = _chat_media_cleanup_interval_sec()
            while True:
                try:
                    await asyncio.to_thread(cleanup_chat_media_if_needed, db_instance)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("Ошибка фоновой проверки размера папки chat_media.")
                await asyncio.sleep(interval)

        cleanup_task = asyncio.create_task(_chat_media_cleanup_loop())
        try:
            yield
        finally:
            cleanup_task.cancel()
            try:
                await cleanup_task
            except asyncio.CancelledError:
                pass
            if state["db"] is not None:
                state["db"].close()
                state["db"] = None

    app = FastAPI(
        title="Study Diary Sync API",
        version="1.0.0",
        description="Удалённый REST API для синхронизации базы данных «Дневник самообучающегося» (7 класс).",
        lifespan=lifespan,
    )

    @app.exception_handler(ValueError)
    async def value_error_handler(_request, exc: ValueError):
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": str(exc), "error_type": "ValueError"},
        )

    router = APIRouter(prefix="/api", dependencies=[Depends(verify_api_key)])

    # ------------------------------------------------------------------
    # 1. Служебные, настройки, авторизация и время
    # ------------------------------------------------------------------

    @router.get("/health")
    def health(db: server_db.StudyDatabase = Depends(get_db)) -> Dict[str, Any]:
        return {
            "status": "ok",
            "server_time": db.get_now().isoformat(),
            "db_path": str(db.db_path.name),
        }

    @router.get("/settings-meta/review-threshold")
    def get_review_threshold(db: server_db.StudyDatabase = Depends(get_db)) -> Dict[str, int]:
        return {"review_threshold": db.get_review_threshold()}

    @router.get("/settings/{key}")
    def get_setting(
        key: str,
        default: str = Query(default=""),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, str]:
        return {"key": key, "value": db.get_setting(key, default)}

    @router.put("/settings/{key}")
    def set_setting(
        key: str,
        payload: SettingValuePayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.set_setting(key, payload.value)
        return {"ok": True}

    @router.post("/auth/verify")
    def verify_admin_password(
        payload: PasswordVerifyPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        return {"valid": db.check_admin_password(payload.password)}

    @router.put("/auth/password")
    def change_admin_password(
        payload: PasswordChangePayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.set_admin_password(payload.new_password)
        return {"ok": True}

    @router.post("/auth/verify-dev")
    def verify_dev_password(
        payload: PasswordVerifyPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        return {"valid": db.check_dev_password(payload.password)}

    @router.put("/auth/dev-password")
    def change_dev_password(
        payload: PasswordChangePayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.set_dev_password(payload.new_password)
        return {"ok": True}

    @router.post("/onboarding/complete")
    def complete_onboarding(
        payload: OnboardingPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.complete_onboarding(
            nickname=payload.nickname,
            avatar_path=payload.avatar_path,
            password=payload.password,
            start_iso=payload.start_iso,
        )
        return {"ok": True}

    @router.get("/time/now")
    def get_time_now(db: server_db.StudyDatabase = Depends(get_db)) -> Dict[str, str]:
        now = db.get_now()
        return {"now": now.isoformat(), "today": now.date().isoformat()}
    # ------------------------------------------------------------------
    # 2. Профиль, фон и синхронизация медиафайлов
    # ------------------------------------------------------------------

    @router.get("/profile")
    def get_profile(db: server_db.StudyDatabase = Depends(get_db)) -> Dict[str, Any]:
        return db.get_profile()

    @router.patch("/profile")
    def update_profile(
        payload: ProfileUpdatePayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.update_profile(
            nickname=payload.nickname,
            avatar_path=payload.avatar_path,
            avatar_color=payload.avatar_color,
            onboarding_done=payload.onboarding_done,
        )
        return {"ok": True}

    @router.get("/background")
    def get_custom_background(db: server_db.StudyDatabase = Depends(get_db)) -> Dict[str, Any]:
        return db.get_custom_background()

    @router.put("/background")
    def set_custom_background(
        payload: BackgroundUpdatePayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.set_custom_background(path=payload.path, overlay=payload.overlay)
        return {"ok": True}

    @router.get("/files/{kind}")
    def list_media_files(kind: str) -> Dict[str, Any]:
        target_dir = _resolve_media_dir(kind)
        files: List[Dict[str, Any]] = []
        for entry in sorted(target_dir.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_file():
                st = entry.stat()
                files.append(
                    {
                        "filename": entry.name,
                        "size": st.st_size,
                        "mtime": int(st.st_mtime),
                    }
                )
        return {"kind": kind, "files": files}

    @router.post("/files/{kind}")
    async def upload_media_file(
        kind: str,
        file: UploadFile = File(...),
    ) -> Dict[str, Any]:
        target_dir = _resolve_media_dir(kind)
        max_bytes = _max_upload_bytes()

        chunks: List[bytes] = []
        total_size = 0
        while True:
            chunk = await file.read(1024 * 256)
            if not chunk:
                break
            total_size += len(chunk)
            if total_size > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"Файл слишком большой (максимум {max_bytes // (1024 * 1024)} МБ).",
                )
            chunks.append(chunk)

        if total_size == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Загружаемый файл пуст.",
            )

        content = b"".join(chunks)
        digest = hashlib.sha256(content).hexdigest()
        final_name = _build_safe_media_filename(file.filename or "image.png", digest[:10])
        dest_path = (target_dir / final_name).resolve()
        if dest_path.parent != target_dir.resolve():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Недопустимое имя файла.",
            )

        if not dest_path.exists():
            tmp_path = target_dir / f".{final_name}.{secrets.token_hex(4)}.tmp"
            try:
                tmp_path.write_bytes(content)
                os.replace(tmp_path, dest_path)
            finally:
                if tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass

        return {
            "ok": True,
            "kind": kind,
            "filename": final_name,
            "size": total_size,
            "sha256": digest,
        }

    @router.get("/files/{kind}/{filename}")
    def download_media_file(kind: str, filename: str) -> FileResponse:
        target_dir = _resolve_media_dir(kind).resolve()
        safe_name = server_db.extract_media_filename(filename)
        if not safe_name or safe_name != filename:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Недопустимое имя файла.",
            )
        file_path = (target_dir / safe_name).resolve()
        if file_path.parent != target_dir or not file_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Файл '{safe_name}' не найден.",
            )
        return FileResponse(
            path=str(file_path),
            filename=safe_name,
            media_type=_guess_image_media_type(file_path),
            headers={"Cache-Control": "public, max-age=86400"},
        )
    # ------------------------------------------------------------------
    # 3. Справочники: предметы, учебники, темы, история
    # ------------------------------------------------------------------

    @router.get("/subjects")
    def get_subjects(db: server_db.StudyDatabase = Depends(get_db)) -> List[Dict[str, Any]]:
        return db.get_subjects()

    @router.get("/subjects/{subject_id}")
    def get_subject_by_id(
        subject_id: str,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Optional[Dict[str, Any]]:
        return db.get_subject_by_id(subject_id)

    @router.put("/subjects/{subject_id}")
    def upsert_subject(
        subject_id: str,
        payload: SubjectUpsertPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.upsert_subject(
            subject_id=subject_id,
            name=payload.name,
            short_name=payload.short_name,
            priority=payload.priority,
            lessons_per_week=payload.lessons_per_week,
            color=payload.color,
            icon=payload.icon,
            sort_order=payload.sort_order,
        )
        return {"ok": True}

    @router.delete("/subjects/{subject_id}")
    def delete_subject(
        subject_id: str,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.delete_subject(subject_id)
        return {"ok": True}

    @router.get("/textbooks")
    def get_textbooks(db: server_db.StudyDatabase = Depends(get_db)) -> List[Dict[str, Any]]:
        return db.get_textbooks()

    @router.put("/textbooks/{book_id}")
    def upsert_textbook(
        book_id: str,
        payload: TextbookUpsertPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.upsert_textbook(
            book_id=book_id,
            subject_id=payload.subject_id,
            title=payload.title,
            authors=payload.authors,
            publisher=payload.publisher,
            year_info=payload.year_info,
            fpu_status=payload.fpu_status,
        )
        return {"ok": True}

    @router.delete("/textbooks/{book_id}")
    def delete_textbook(
        book_id: str,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.delete_textbook(book_id)
        return {"ok": True}

    @router.get("/topics")
    def get_topics(
        subject_id: Optional[str] = Query(default=None),
        status_filter: Optional[str] = Query(default=None, alias="status"),
        search: str = Query(default=""),
        include_admin_comment: bool = Query(default=False),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> List[Dict[str, Any]]:
        return db.get_topics(
            subject_id=subject_id,
            status=status_filter,
            search=search,
            include_admin_comment=include_admin_comment,
        )

    @router.get("/topics/review")
    def get_review_topics(
        subject_id: Optional[str] = Query(default=None),
        include_admin_comment: bool = Query(default=False),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> List[Dict[str, Any]]:
        return db.get_review_topics(
            subject_id=subject_id,
            include_admin_comment=include_admin_comment,
        )

    @router.get("/topics/completed")
    def get_completed_topics(
        subject_id: Optional[str] = Query(default=None),
        min_score: int = Query(default=1),
        days_filter: Optional[int] = Query(default=None),
        include_admin_comment: bool = Query(default=False),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> List[Dict[str, Any]]:
        return db.get_completed_topics(
            subject_id=subject_id,
            min_score=min_score,
            days_filter=days_filter,
            include_admin_comment=include_admin_comment,
        )

    @router.get("/topics/{topic_id}")
    def get_topic_by_id(
        topic_id: str,
        include_admin_comment: bool = Query(default=False),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Optional[Dict[str, Any]]:
        return db.get_topic_by_id(topic_id, include_admin_comment=include_admin_comment)

    @router.put("/topics/{topic_id}")
    def upsert_topic(
        topic_id: str,
        payload: TopicUpsertPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.upsert_topic(
            topic_id=topic_id,
            subject_id=payload.subject_id,
            textbook_id=payload.textbook_id,
            order_index=payload.order_index,
            title=payload.title,
            paragraphs=payload.paragraphs,
            month_plan=payload.month_plan,
            status=payload.status,
            last_score=payload.last_score,
            admin_grade=payload.admin_grade,
            admin_comment=payload.admin_comment,
            update_admin_fields=payload.update_admin_fields,
        )
        return {"ok": True}

    @router.delete("/topics/{topic_id}")
    def delete_topic(
        topic_id: str,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.delete_topic(topic_id)
        return {"ok": True}

    @router.post("/topics/{topic_id}/score")
    def record_topic_score(
        topic_id: str,
        payload: TopicScorePayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, Any]:
        return db.record_topic_score(
            topic_id=topic_id,
            score=payload.score,
            notes=payload.notes,
            plan_id=payload.plan_id,
        )

    @router.put("/topics/{topic_id}/admin-review")
    def set_topic_admin_review(
        topic_id: str,
        payload: TopicAdminReviewPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, Any]:
        return db.set_topic_admin_review(
            topic_id=topic_id,
            admin_grade=payload.admin_grade,
            admin_comment=payload.admin_comment,
        )

    @router.get("/topics/{topic_id}/subtasks")
    def get_topic_subtasks(
        topic_id: str,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> List[Dict[str, Any]]:
        return db.get_topic_subtasks(topic_id)

    @router.put("/topics/{topic_id}/subtasks")
    def set_topic_subtasks(
        topic_id: str,
        payload: SubtasksPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.set_topic_subtasks(topic_id, payload.items)
        return {"ok": True}

    @router.get("/history")
    def get_completed_history(
        limit: int = Query(default=500),
        include_admin_comment: bool = Query(default=False),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> List[Dict[str, Any]]:
        return db.get_completed_history(limit=limit, include_admin_comment=include_admin_comment)

    @router.patch("/history/{history_id}")
    def update_history_entry(
        history_id: int,
        payload: HistoryUpdatePayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.update_history_entry(history_id=history_id, score=payload.score, notes=payload.notes)
        return {"ok": True}

    @router.delete("/history/{history_id}")
    def delete_history_entry(
        history_id: int,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.delete_history_entry(history_id)
        return {"ok": True}
    # ------------------------------------------------------------------
    # 4. Расписание и подзадачи
    # ------------------------------------------------------------------

    @router.get("/weekly-template")
    def get_weekly_template(db: server_db.StudyDatabase = Depends(get_db)) -> List[Dict[str, Any]]:
        return db.get_weekly_template()

    @router.put("/weekly-template/{weekday}/{slot_number}")
    def set_weekly_slot(
        weekday: int,
        slot_number: int,
        payload: WeeklySlotPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.set_weekly_slot(
            weekday=weekday,
            slot_number=slot_number,
            subject_id=payload.subject_id,
            task_text=payload.task_text,
        )
        return {"ok": True}

    @router.get("/weekly-template/{weekday}/{slot_number}/subtasks")
    def get_weekly_template_subtasks(
        weekday: int,
        slot_number: int,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> List[Dict[str, Any]]:
        return db.get_weekly_template_subtasks(weekday, slot_number)

    @router.put("/weekly-template/{weekday}/{slot_number}/subtasks")
    def set_weekly_template_subtasks(
        weekday: int,
        slot_number: int,
        payload: SubtasksPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.set_weekly_template_subtasks(weekday, slot_number, payload.items)
        return {"ok": True}

    @router.post("/schedule/day/{target_date}/ensure")
    def ensure_daily_schedule(
        target_date: str,
        include_admin_comment: bool = Query(default=False),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> List[Dict[str, Any]]:
        return db.ensure_daily_schedule(
            _parse_iso_date(target_date),
            include_admin_comment=include_admin_comment,
        )

    @router.get("/schedule/day/{target_date}")
    def get_daily_plan(
        target_date: str,
        include_admin_comment: bool = Query(default=False),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> List[Dict[str, Any]]:
        return db.get_daily_plan(
            _parse_iso_date(target_date),
            include_admin_comment=include_admin_comment,
        )

    @router.put("/schedule/day/{plan_date}/slot/{slot_number}")
    def update_daily_plan_slot(
        plan_date: str,
        slot_number: int,
        payload: DailyPlanSlotPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, int]:
        plan_id = db.update_daily_plan_slot(
            plan_date=_parse_iso_date(plan_date),
            slot_number=slot_number,
            subject_id=payload.subject_id,
            topic_id=payload.topic_id,
            is_review=payload.is_review,
            task_text=payload.task_text,
        )
        return {"plan_id": int(plan_id)}

    @router.delete("/schedule/future")
    def clear_future_uncompleted_plans(
        from_date: Optional[str] = Query(default=None),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        parsed = _parse_iso_date(from_date) if from_date else None
        db.clear_future_uncompleted_plans(from_date=parsed)
        return {"ok": True}

    @router.get("/schedule/week/{any_date}")
    def get_week_schedule(
        any_date: str,
        include_admin_comment: bool = Query(default=False),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, List[Dict[str, Any]]]:
        raw = db.get_week_schedule(
            _parse_iso_date(any_date),
            include_admin_comment=include_admin_comment,
        )
        return {d.isoformat(): lessons for d, lessons in raw.items()}

    @router.get("/schedule/plan/{plan_id}")
    def get_daily_plan_by_id(
        plan_id: int,
        include_admin_comment: bool = Query(default=False),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Optional[Dict[str, Any]]:
        return db.get_daily_plan_by_id(plan_id, include_admin_comment=include_admin_comment)

    @router.get("/schedule/plan/{plan_id}/subtasks")
    def get_daily_plan_subtasks(
        plan_id: int,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> List[Dict[str, Any]]:
        return db.get_daily_plan_subtasks(plan_id)

    @router.put("/schedule/plan/{plan_id}/subtasks")
    def set_daily_plan_subtasks(
        plan_id: int,
        payload: SubtasksPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.set_daily_plan_subtasks(plan_id, payload.items)
        return {"ok": True}

    @router.get("/schedule/plan/{plan_id}/can-rate")
    def can_rate_plan(
        plan_id: int,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, Any]:
        allowed, done_cnt, total_cnt = db.can_rate_plan(plan_id)
        return {"allowed": bool(allowed), "done": int(done_cnt), "total": int(total_cnt)}

    @router.get("/subtasks/today-stats")
    def get_today_subtask_stats(db: server_db.StudyDatabase = Depends(get_db)) -> Dict[str, Any]:
        return db.get_today_subtask_stats()

    @router.patch("/subtasks/{subtask_id}")
    def toggle_daily_plan_subtask(
        subtask_id: int,
        payload: SubtaskTogglePayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, Any]:
        return db.toggle_daily_plan_subtask(subtask_id, payload.is_done)
    # ------------------------------------------------------------------
    # 5. Статистика и геймификация
    # ------------------------------------------------------------------

    @router.get("/stats/overall")
    def get_overall_stats(
        min_pass_score: int = Query(default=3),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, Any]:
        return db.get_overall_stats(min_pass_score=min_pass_score)

    @router.get("/stats/subjects")
    def get_subject_stats(
        min_pass_score: int = Query(default=3),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> List[Dict[str, Any]]:
        return db.get_subject_stats(min_pass_score=min_pass_score)

    @router.get("/coins/balance")
    def get_coin_balance(db: server_db.StudyDatabase = Depends(get_db)) -> Dict[str, int]:
        return {"balance": db.get_coin_balance()}

    @router.post("/coins/adjust")
    def adjust_coin_balance(
        payload: CoinsAdjustPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, Any]:
        return db.adjust_coin_balance(delta=payload.delta, reason=payload.reason)

    @router.get("/coins/transactions")
    def get_coin_transactions(
        limit: int = Query(default=80),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> List[Dict[str, Any]]:
        return db.get_coin_transactions(limit=limit)

    @router.get("/shop/catalog")
    def get_shop_catalog(
        category: Optional[str] = Query(default=None),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> List[Dict[str, Any]]:
        return db.get_shop_catalog(category=category)

    @router.post("/shop/buy")
    def buy_shop_item(
        payload: ShopBuyPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, Any]:
        return db.buy_shop_item(payload.item_id)

    @router.get("/shop/purchases")
    def get_shop_purchases(db: server_db.StudyDatabase = Depends(get_db)) -> List[Dict[str, Any]]:
        return db.get_shop_purchases()

    @router.patch("/shop/purchases/{purchase_id}")
    def set_purchase_status(
        purchase_id: int,
        payload: PurchaseStatusPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, bool]:
        db.set_purchase_status(purchase_id, payload.status)
        return {"ok": True}

    @router.post("/achievements/evaluate")
    def evaluate_achievements(db: server_db.StudyDatabase = Depends(get_db)) -> List[Dict[str, Any]]:
        return db.evaluate_achievements()

    @router.get("/achievements")
    def get_achievements_status(db: server_db.StudyDatabase = Depends(get_db)) -> List[Dict[str, Any]]:
        return db.get_achievements_status()

    # ------------------------------------------------------------------
    # 6. Семейный чат со скриншотами (/api/chat/*)
    # ------------------------------------------------------------------

    @router.get("/chat/messages")
    def get_chat_messages(
        role: str = Query(default="student"),
        limit: int = Query(default=100, ge=1, le=500),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, Any]:
        return db.get_chat_messages(role=role, limit=limit)

    @router.post("/chat/messages")
    def create_chat_message(
        payload: ChatMessageCreatePayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, Any]:
        return db.add_chat_message(
            sender_role=payload.sender_role,
            sender_name=payload.sender_name,
            text=payload.text,
            image_filename=payload.image_filename,
        )

    @router.post("/chat/upload")
    async def upload_chat_media(
        background_tasks: BackgroundTasks,
        file: UploadFile = File(...),
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, Any]:
        target_dir = server_db.get_chat_media_dir()
        result = await _save_uploaded_image(target_dir, file, default_name="screenshot.png")
        background_tasks.add_task(
            cleanup_chat_media_if_needed,
            db=db,
            protected_filenames={str(result["filename"])},
        )
        return result

    @router.get("/chat/media/{filename}")
    def download_chat_media(filename: str) -> FileResponse:
        target_dir = server_db.get_chat_media_dir().resolve()
        safe_name = server_db.extract_media_filename(filename)
        if not safe_name or safe_name != filename:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Недопустимое имя файла.",
            )
        file_path = (target_dir / safe_name).resolve()
        if file_path.parent != target_dir or not file_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Файл чата '{safe_name}' не найден.",
            )
        return FileResponse(
            path=str(file_path),
            filename=safe_name,
            media_type=_guess_image_media_type(file_path),
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @router.post("/chat/read")
    def mark_chat_read(
        payload: ChatReadPayload,
        db: server_db.StudyDatabase = Depends(get_db),
    ) -> Dict[str, Any]:
        return db.mark_chat_read(role=payload.role, up_to_id=payload.up_to_id)

    # ------------------------------------------------------------------
    # 7. Автообновление клиентского .exe (/api/client/*)
    # ------------------------------------------------------------------

    @router.get("/client/version")
    def get_client_version() -> Dict[str, Any]:
        version_file = _find_update_file("version.json")
        exe_file = _find_update_file("StudyDiary7.exe")
        if version_file is None:
            return {
                "version": APP_VERSION,
                "changelog": "",
                "download_available": exe_file is not None,
            }
        try:
            raw = json.loads(version_file.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raw = {}
        except Exception as exc:
            logger.warning("Ошибка чтения %s: %s", version_file, exc)
            return {
                "version": APP_VERSION,
                "changelog": "",
                "download_available": exe_file is not None,
            }
        return {
            "version": str(raw.get("version") or APP_VERSION).strip() or APP_VERSION,
            "changelog": str(raw.get("changelog") or "").strip(),
            "download_available": exe_file is not None,
        }

    @router.get("/client/download")
    def download_client_exe() -> FileResponse:
        exe_file = _find_update_file("StudyDiary7.exe")
        if exe_file is None or not exe_file.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Файл обновления StudyDiary7.exe не найден на сервере.",
            )
        return FileResponse(
            path=str(exe_file),
            media_type="application/octet-stream",
            filename="StudyDiary7.exe",
        )

    def _read_mobile_version_payload() -> Dict[str, Any]:
        version_file = _find_update_file("mobile_version.json")
        apk_file = _find_update_file("StudyDiary.apk")
        default_payload: Dict[str, Any] = {
            "version": "1.0.0",
            "changelog": "",
            "download_url": "/updates/StudyDiary.apk",
            "download_available": apk_file is not None,
        }
        if version_file is None:
            return default_payload
        try:
            raw = json.loads(version_file.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raw = {}
        except Exception as exc:
            logger.warning("Ошибка чтения %s: %s", version_file, exc)
            return default_payload
        return {
            "version": str(raw.get("version") or "1.0.0").strip() or "1.0.0",
            "changelog": str(raw.get("changelog") or "").strip(),
            "download_url": str(raw.get("download_url") or "/updates/StudyDiary.apk").strip()
            or "/updates/StudyDiary.apk",
            "download_available": apk_file is not None,
        }

    def _build_mobile_apk_response() -> FileResponse:
        apk_file = _find_update_file("StudyDiary.apk")
        if apk_file is None or not apk_file.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Файл обновления StudyDiary.apk не найден на сервере.",
            )
        return FileResponse(
            path=str(apk_file),
            media_type="application/vnd.android.package-archive",
            filename="StudyDiary.apk",
        )

    @router.get("/mobile/version")
    def get_mobile_version() -> Dict[str, Any]:
        return _read_mobile_version_payload()

    @router.get("/mobile/download")
    def download_mobile_apk() -> FileResponse:
        return _build_mobile_apk_response()

    @app.get("/updates/mobile_version.json")
    def public_mobile_version_json() -> Dict[str, Any]:
        return _read_mobile_version_payload()

    @app.get("/updates/StudyDiary.apk")
    def public_mobile_apk() -> FileResponse:
        return _build_mobile_apk_response()

    app.include_router(router)
    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("DIARY_HOST", "0.0.0.0")
    port = int(os.environ.get("DIARY_PORT", "8000"))
    uvicorn.run("server:app", host=host, port=port, reload=False)

