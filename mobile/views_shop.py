# -*- coding: utf-8 -*-
"""Вкладка «Магазин»: баланс монет, каталог наград, покупка учеником и история покупок."""

from __future__ import annotations

from typing import Any, Callable, Optional

import flet as ft

from api_client import ApiError, DiaryApiClient
from theme import COLORS, is_parent_role


class ShopTab:
    """Экран магазина наград и истории покупок."""

    def __init__(
        self,
        page: ft.Page,
        get_client: Callable[[], Optional[DiaryApiClient]],
        get_role: Callable[[], str],
        on_balance_changed: Callable[[int], None],
        notify: Callable[[str, str], None],
    ) -> None:
        self.page = page
        self._get_client = get_client
        self._get_role = get_role
        self._on_balance_changed = on_balance_changed
        self._notify = notify

        self._balance: int = 0
        self._category: Optional[str] = None
        self._catalog: list[dict[str, Any]] = []
        self._purchases: list[dict[str, Any]] = []

        self.balance_text = ft.Text("🪙 0 монет", size=22, weight=ft.FontWeight.BOLD, color="#FFFFFF")
        self.filter_row = ft.Row(spacing=8)
        self.content_col = ft.Column(spacing=10, scroll=ft.ScrollMode.AUTO, expand=True)

        self.root = ft.Column(
            expand=True,
            spacing=10,
            controls=[
                ft.Container(
                    gradient=ft.LinearGradient(colors=["#3B0764", "#6229EE", "#0284C7"]),
                    border_radius=16,
                    padding=16,
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Column(
                                spacing=2,
                                controls=[
                                    ft.Text("Баланс монет", size=12, color="#E0E7FF"),
                                    self.balance_text,
                                ],
                            ),
                            ft.Icon(ft.Icons.SHOPPING_BAG_ROUNDED, size=34, color="#FFFFFF"),
                        ],
                    ),
                ),
                self.filter_row,
                self.content_col,
            ],
        )

    def _render_filters(self) -> None:
        options = [(None, "Все"), ("wb", "🛍 Wildberries"), ("genshin", "✦ Genshin")]
        self.filter_row.controls = [
            ft.ElevatedButton(
                label,
                bgcolor=COLORS["purple"] if self._category == cat else COLORS["card"],
                color="#FFFFFF" if self._category == cat else COLORS["text"],
                on_click=lambda e, c=cat: self._select_category(c),
            )
            for cat, label in options
        ]

    def _select_category(self, category: Optional[str]) -> None:
        self._category = category
        self._render_filters()
        self._render_content()
        self.page.update()

    async def refresh(self) -> None:
        client = self._get_client()
        if client is None:
            return
        try:
            self._balance = await client.get_coin_balance()
            self._on_balance_changed(self._balance)
            self._catalog = await client.get_shop_catalog()
            self._purchases = await client.get_shop_purchases()
            self.balance_text.value = f"🪙 {self._balance} монет"
            self._render_filters()
            self._render_content()
        except ApiError as exc:
            self._notify(str(exc), COLORS["red_fg"])
        self.page.update()

    def _render_content(self) -> None:
        parent_mode = is_parent_role(self._get_role())
        items = [it for it in self._catalog if not self._category or it.get("category") == self._category]
        controls: list[ft.Control] = [
            ft.Text("Каталог наград", size=15, weight=ft.FontWeight.BOLD, color=COLORS["text"])
        ]

        for it in items:
            price = int(it.get("price") or 0)
            can_buy = (not parent_mode) and self._balance >= price
            item_id = str(it.get("id") or "")
            accent = str(it.get("accent") or COLORS["purple"])
            buy_ctrl: ft.Control = (
                ft.Text(f"🪙 {price}", size=13, weight=ft.FontWeight.BOLD, color=COLORS["gold_fg"])
                if parent_mode
                else ft.ElevatedButton(
                    f"🪙 {price}",
                    disabled=not can_buy,
                    bgcolor=COLORS["purple"] if can_buy else "#E2E8F0",
                    color="#FFFFFF" if can_buy else "#94A3B8",
                    on_click=lambda e, iid=item_id, t=str(it.get("title")), pr=price: self._confirm_buy(iid, t, pr),
                )
            )
            controls.append(
                ft.Container(
                    bgcolor=COLORS["card"],
                    border=ft.border.all(1, COLORS["border"]),
                    border_radius=14,
                    padding=12,
                    content=ft.Row(
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                width=42,
                                height=42,
                                border_radius=12,
                                bgcolor=accent,
                                alignment=ft.alignment.center,
                                content=ft.Text(str(it.get("icon") or "🎁"), size=18, color="#FFFFFF"),
                            ),
                            ft.Column(
                                expand=True,
                                spacing=2,
                                controls=[
                                    ft.Text(str(it.get("title") or ""), size=13.5, weight=ft.FontWeight.BOLD, color=COLORS["text"]),
                                    ft.Text(str(it.get("desc") or ""), size=11.5, color=COLORS["muted"]),
                                ],
                            ),
                            buy_ctrl,
                        ],
                    ),
                )
            )

        controls.append(ft.Divider(height=16, color=COLORS["border"]))
        controls.append(ft.Text("История покупок", size=15, weight=ft.FontWeight.BOLD, color=COLORS["text"]))
        if not self._purchases:
            controls.append(ft.Text("Покупок пока нет.", size=12.5, color=COLORS["muted"]))
        else:
            for p in self._purchases[:30]:
                controls.append(self._build_purchase_row(p, parent_mode))
        self.content_col.controls = controls

    def _build_purchase_row(self, p: dict[str, Any], parent_mode: bool) -> ft.Control:
        pid = int(p.get("id") or 0)
        is_issued = str(p.get("status") or "pending") == "issued"
        badge = ft.Container(
            bgcolor=COLORS["green_bg"] if is_issued else COLORS["yellow_bg"],
            border_radius=8,
            padding=ft.padding.symmetric(horizontal=8, vertical=3),
            content=ft.Text(
                "Выдано ✅" if is_issued else "Ожидает",
                size=11,
                weight=ft.FontWeight.BOLD,
                color=COLORS["green_fg"] if is_issued else COLORS["yellow_fg"],
            ),
        )
        right: list[ft.Control] = [badge]
        if parent_mode and not is_issued:
            right.append(ft.TextButton("Выдать", on_click=lambda e, x=pid: self.page.run_task(self._mark_issued, x)))
        return ft.Container(
            bgcolor=COLORS["card"],
            border=ft.border.all(1, COLORS["border"]),
            border_radius=12,
            padding=10,
            content=ft.Row(
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Column(
                        expand=True,
                        spacing=2,
                        controls=[
                            ft.Text(str(p.get("item_title") or p.get("title") or "Награда"), size=13, weight=ft.FontWeight.BOLD),
                            ft.Text(f"Код: {p.get('cert_code') or '—'} • 🪙 {p.get('price') or 0}", size=11.5, color=COLORS["muted"]),
                        ],
                    ),
                    ft.Column(horizontal_alignment=ft.CrossAxisAlignment.END, spacing=2, controls=right),
                ],
            ),
        )

    def _confirm_buy(self, item_id: str, title: str, price: int) -> None:
        async def _do_buy(_e=None) -> None:
            client = self._get_client()
            if client is None:
                return
            try:
                await client.buy_shop_item(item_id)
                self.page.close(dlg)
                self._notify(f"Куплено: {title}! 🎉", COLORS["green_fg"])
                await self.refresh()
            except ApiError as exc:
                self._notify(str(exc), COLORS["red_fg"])

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Покупка награды", weight=ft.FontWeight.BOLD),
            content=ft.Text(f"Купить «{title}» за 🪙 {price} монет?"),
            actions=[
                ft.TextButton("Отмена", on_click=lambda e: (self.page.close(dlg), self.page.update())),
                ft.ElevatedButton("Купить", bgcolor=COLORS["purple"], color="#FFFFFF", on_click=lambda e: self.page.run_task(_do_buy, e)),
            ],
        )
        self.page.open(dlg)
        self.page.update()

    async def _mark_issued(self, purchase_id: int) -> None:
        client = self._get_client()
        if client is None:
            return
        try:
            await client.set_purchase_status(purchase_id, "issued")
            self._notify("Статус обновлён: Выдано ✅", COLORS["green_fg"])
            await self.refresh()
        except ApiError as exc:
            self._notify(str(exc), COLORS["red_fg"])
