# -*- coding: utf-8 -*-
"""
Асинхронный HTTP-клиент (httpx) для мобильного Flet-приложения «Дневник».
Поддерживает заголовок X-API-Key, таймауты, кэширование медиафайлов чата
и обработку сетевых и HTTP-ошибок.
"""

from __future__ import annotations

import base64
import os
import secrets
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import httpx

from version import DEFAULT_SERVER_URL


class ApiError(RuntimeError):
    """Понятная ошибка сетевого взаимодействия с сервером дневника."""

    def __init__(self, message: str, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def extract_safe_filename(raw: Optional[str]) -> str:
    if not raw:
        return ""
    cleaned = str(raw).strip().replace("\\", "/")
    name = cleaned.rsplit("/", 1)[-1].strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        return ""
    return name


class DiaryApiClient:
    """Асинхронный клиент REST API сервера Study Diary."""

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_SERVER_URL,
        timeout: float = 15.0,
    ) -> None:
        self.base_url = (base_url or DEFAULT_SERVER_URL).strip().rstrip("/")
        self.api_key = (api_key or "").strip()
        self.timeout = max(5.0, float(timeout))
        self._client: Optional[httpx.AsyncClient] = None
        self._media_cache_dir = Path(tempfile.gettempdir()) / "study_diary_mobile_media"
        self._media_cache_dir.mkdir(parents=True, exist_ok=True)
        self._b64_cache: dict[str, str] = {}
        self._missing_media: set[str] = set()

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            headers = {"Accept": "application/json"}
            if self.api_key:
                headers["X-API-Key"] = self.api_key
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers=headers,
                timeout=httpx.Timeout(self.timeout, connect=10.0),
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
        files: Optional[dict[str, Any]] = None,
        expect_json: bool = True,
        allow_404: bool = False,
        timeout: Optional[float] = None,
    ) -> Any:
        client = self._ensure_client()
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        req_kwargs: dict[str, Any] = {}
        if clean_params:
            req_kwargs["params"] = clean_params
        if json_body is not None:
            req_kwargs["json"] = json_body
        if files is not None:
            req_kwargs["files"] = files
        if timeout is not None:
            req_kwargs["timeout"] = timeout

        try:
            resp = await client.request(method, path, **req_kwargs)
        except httpx.TimeoutException as exc:
            raise ApiError("Сервер не отвечает (таймаут). Проверьте интернет.") from exc
        except httpx.ConnectError as exc:
            raise ApiError("Не удалось подключиться к серверу. Проверьте сеть.") from exc
        except httpx.HTTPError as exc:
            raise ApiError(f"Ошибка сети: {exc}") from exc

        if allow_404 and resp.status_code == 404:
            return None
        if resp.status_code == 401:
            raise ApiError("Неверный ключ доступа (DIARY_API_KEY).", status_code=401)
        if resp.status_code == 503:
            raise ApiError("Сервер временно недоступен (503).", status_code=503)

        if resp.status_code >= 400:
            detail = ""
            try:
                err_data = resp.json()
                if isinstance(err_data, dict):
                    detail = str(err_data.get("detail") or "").strip()
            except Exception:
                detail = resp.text[:200].strip()
            raise ApiError(detail or f"Ошибка сервера ({resp.status_code})", status_code=resp.status_code)

        if not expect_json:
            return resp.content
        if not resp.content:
            return None
        return resp.json()

    # ------------------------------------------------------------------
    # Авторизация, профиль, статистика, достижения
    # ------------------------------------------------------------------

    async def health(self) -> dict[str, Any]:
        return dict(await self._request("GET", "/api/health") or {})

    async def get_profile(self) -> dict[str, Any]:
        return dict(await self._request("GET", "/api/profile") or {})

    async def get_overall_stats(self, min_pass_score: int = 3) -> dict[str, Any]:
        return dict(
            await self._request("GET", "/api/stats/overall", params={"min_pass_score": min_pass_score}) or {}
        )

    async def get_achievements(self) -> list[dict[str, Any]]:
        return list(await self._request("GET", "/api/achievements") or [])

    async def get_coin_balance(self) -> int:
        data = await self._request("GET", "/api/coins/balance")
        return int((data or {}).get("balance") or 0)

    # ------------------------------------------------------------------
    # План на дату, подзадачи и оценки
    # ------------------------------------------------------------------

    async def ensure_daily_schedule(
        self,
        target_date: date,
        include_admin_comment: bool = False,
    ) -> list[dict[str, Any]]:
        return list(
            await self._request(
                "POST",
                f"/api/schedule/day/{target_date.isoformat()}/ensure",
                params={"include_admin_comment": "true" if include_admin_comment else "false"},
            )
            or []
        )

    async def get_daily_plan_subtasks(self, plan_id: int) -> list[dict[str, Any]]:
        return list(await self._request("GET", f"/api/schedule/plan/{int(plan_id)}/subtasks") or [])

    async def toggle_subtask(self, subtask_id: int, is_done: bool) -> dict[str, Any]:
        return dict(
            await self._request(
                "PATCH",
                f"/api/subtasks/{int(subtask_id)}",
                json_body={"is_done": bool(is_done)},
            )
            or {}
        )

    async def can_rate_plan(self, plan_id: int) -> dict[str, Any]:
        return dict(await self._request("GET", f"/api/schedule/plan/{int(plan_id)}/can-rate") or {})

    async def record_topic_score(
        self,
        topic_id: str,
        score: int,
        notes: str = "",
        plan_id: Optional[int] = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "score": int(score),
            "notes": notes,
            "plan_id": int(plan_id) if plan_id is not None else None,
        }
        return dict(
            await self._request("POST", f"/api/topics/{quote(topic_id, safe='')}/score", json_body=payload) or {}
        )

    async def set_topic_admin_review(
        self,
        topic_id: str,
        admin_grade: Optional[int],
        admin_comment: str = "",
    ) -> dict[str, Any]:
        payload = {
            "admin_grade": int(admin_grade) if admin_grade is not None else None,
            "admin_comment": admin_comment,
        }
        return dict(
            await self._request("PUT", f"/api/topics/{quote(topic_id, safe='')}/admin-review", json_body=payload)
            or {}
        )

    # ------------------------------------------------------------------
    # Семейный чат и медиафайлы
    # ------------------------------------------------------------------

    async def get_chat_messages(self, role: str = "student", limit: int = 80) -> dict[str, Any]:
        return dict(
            await self._request(
                "GET",
                "/api/chat/messages",
                params={"role": role, "limit": int(limit)},
            )
            or {}
        )

    async def send_chat_message(
        self,
        sender_role: str,
        sender_name: str = "",
        text: str = "",
        image_filename: str = "",
    ) -> dict[str, Any]:
        return dict(
            await self._request(
                "POST",
                "/api/chat/messages",
                json_body={
                    "sender_role": sender_role,
                    "sender_name": sender_name,
                    "text": text,
                    "image_filename": image_filename,
                },
            )
            or {}
        )

    async def upload_chat_media(self, filename: str, content: bytes) -> str:
        if not content:
            raise ApiError("Файл изображения пуст.")
        safe_orig = extract_safe_filename(filename) or "photo.jpg"
        data = await self._request(
            "POST",
            "/api/chat/upload",
            files={"file": (safe_orig, content, "application/octet-stream")},
            timeout=60.0,
        )
        remote_name = str((data or {}).get("filename") or "")
        if remote_name:
            self._missing_media.discard(remote_name)
            self._write_media_cache(remote_name, content)
            self._b64_cache[remote_name] = base64.b64encode(content).decode("ascii")
        return remote_name

    def _write_media_cache(self, filename: str, raw: bytes) -> Path:
        dest = self._media_cache_dir / filename
        tmp = self._media_cache_dir / f".{filename}.{secrets.token_hex(4)}.tmp"
        try:
            tmp.write_bytes(raw)
            os.replace(tmp, dest)
        except OSError:
            pass
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        return dest

    async def download_chat_media(self, filename: str) -> Optional[bytes]:
        safe_name = extract_safe_filename(filename)
        if not safe_name or safe_name in self._missing_media:
            return None
        cached_path = self._media_cache_dir / safe_name
        if cached_path.is_file() and cached_path.stat().st_size > 0:
            try:
                return cached_path.read_bytes()
            except OSError:
                pass
        raw = await self._request(
            "GET",
            f"/api/chat/media/{quote(safe_name, safe='')}",
            expect_json=False,
            allow_404=True,
            timeout=30.0,
        )
        if raw is None:
            self._missing_media.add(safe_name)
            return None
        self._write_media_cache(safe_name, raw)
        return raw

    async def get_cached_media_b64(self, filename: str) -> Optional[str]:
        safe_name = extract_safe_filename(filename)
        if not safe_name or safe_name in self._missing_media:
            return None
        if safe_name in self._b64_cache:
            return self._b64_cache[safe_name]
        raw = await self.download_chat_media(safe_name)
        if not raw:
            return None
        encoded = base64.b64encode(raw).decode("ascii")
        if len(self._b64_cache) >= 60:
            oldest_key = next(iter(self._b64_cache))
            self._b64_cache.pop(oldest_key, None)
        self._b64_cache[safe_name] = encoded
        return encoded

    async def mark_chat_read(self, role: str, up_to_id: Optional[int] = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"role": role}
        if up_to_id is not None:
            payload["up_to_id"] = int(up_to_id)
        return dict(await self._request("POST", "/api/chat/read", json_body=payload) or {})

    # ------------------------------------------------------------------
    # Магазин наград и покупки
    # ------------------------------------------------------------------

    async def get_shop_catalog(self, category: Optional[str] = None) -> list[dict[str, Any]]:
        return list(await self._request("GET", "/api/shop/catalog", params={"category": category}) or [])

    async def buy_shop_item(self, item_id: str) -> dict[str, Any]:
        return dict(await self._request("POST", "/api/shop/buy", json_body={"item_id": item_id}) or {})

    async def get_shop_purchases(self) -> list[dict[str, Any]]:
        return list(await self._request("GET", "/api/shop/purchases") or [])

    async def set_purchase_status(self, purchase_id: int, status_val: str) -> dict[str, Any]:
        return dict(
            await self._request(
                "PATCH",
                f"/api/shop/purchases/{int(purchase_id)}",
                json_body={"status": status_val},
            )
            or {}
        )
