# -*- coding: utf-8 -*-
"""Вкладка «План»: расписание на выбранную дату, подзадачи с чекбоксами и оценки."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Awaitable, Callable, Optional

import flet as ft

from api_client import ApiError, DiaryApiClient
from theme import COLORS, format_date_ru, is_parent_role, score_palette


class PlanTab:
    """Экран учебного плана на выбранную дату."""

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

        self.selected_date: date = date.today()
        self._lessons: list[dict[str, Any]] = []
        self._expanded_ids: set[int] = set()

        self.date_label = ft.Text(
            format_date_ru(self.selected_date),
            size=15,
            weight=ft.FontWeight.BOLD,
            color=COLORS["text"],
        )
        self.date_sub = ft.Text(self.selected_date.isoformat(), size=11.5, color=COLORS["muted"])
        self.loader = ft.ProgressRing(visible=False, width=22, height=22, stroke_width=2.5, color=COLORS["purple"])
        self.lessons_list = ft.Column(spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)

        self.root = ft.Column(
            expand=True,
            spacing=10,
            controls=[
                ft.Container(
                    bgcolor=COLORS["card"],
                    border=ft.border.all(1, COLORS["border"]),
                    border_radius=16,
                    padding=ft.padding.symmetric(horizontal=10, vertical=8),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.IconButton(
                                icon=ft.Icons.CHEVRON_LEFT,
                                icon_color=COLORS["purple"],
                                tooltip="Предыдущий день",
                                on_click=lambda e: self.page.run_task(self._shift_day, -1),
                            ),
                            ft.Column(
                                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                                spacing=1,
                                controls=[self.date_label, self.date_sub],
                            ),
                            ft.Row(
                                spacing=0,
                                controls=[
                                    ft.TextButton(
                                        "Сегодня",
                                        style=ft.ButtonStyle(color=COLORS["purple"]),
                                        on_click=lambda e: self.page.run_task(self._go_today),
                                    ),
                                    ft.IconButton(
                                        icon=ft.Icons.CHEVRON_RIGHT,
                                        icon_color=COLORS["purple"],
                                        tooltip="Следующий день",
                                        on_click=lambda e: self.page.run_task(self._shift_day, 1),
                                    ),
                                ],
                            ),
                        ],
                    ),
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.CENTER,
                    controls=[self.loader],
                ),
                self.lessons_list,
            ],
        )

    async def _shift_day(self, delta: int) -> None:
        self.selected_date = self.selected_date + timedelta(days=delta)
        await self.refresh()

    async def _go_today(self) -> None:
        self.selected_date = date.today()
        await self.refresh()

    async def refresh(self) -> None:
        client = self._get_client()
        if client is None:
            return
        self.date_label.value = format_date_ru(self.selected_date)
        self.date_sub.value = self.selected_date.isoformat()
        self.loader.visible = True
        self.page.update()

        parent_mode = is_parent_role(self._get_role())
        try:
            lessons = await client.ensure_daily_schedule(
                self.selected_date,
                include_admin_comment=parent_mode,
            )
            self._lessons = lessons
            self._render_lessons()
        except ApiError as exc:
            self.lessons_list.controls = [
                ft.Container(
                    bgcolor=COLORS["red_bg"],
                    border_radius=14,
                    padding=16,
                    content=ft.Text(f"Не удалось загрузить план: {exc}", color=COLORS["red_fg"]),
                )
            ]
        finally:
            self.loader.visible = False
            self.page.update()

    def _render_lessons(self) -> None:
        if not self._lessons:
            self.lessons_list.controls = [
                ft.Container(
                    bgcolor=COLORS["card"],
                    border=ft.border.all(1, COLORS["border"]),
                    border_radius=16,
                    padding=24,
                    alignment=ft.alignment.center,
                    content=ft.Column(
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=6,
                        controls=[
                            ft.Text("📅", size=34),
                            ft.Text("На эту дату занятий нет", size=15, weight=ft.FontWeight.BOLD, color=COLORS["text"]),
                            ft.Text("Выходной, праздник или день вне учебного периода.", size=12.5, color=COLORS["muted"]),
                        ],
                    ),
                )
            ]
            return
        parent_mode = is_parent_role(self._get_role())
        self.lessons_list.controls = [self._build_lesson_card(lsn, parent_mode) for lsn in self._lessons]

    def _build_lesson_badges(self, lesson: dict[str, Any], done_cnt: int, tot_cnt: int) -> list[ft.Control]:
        sc_bg, sc_fg, sc_txt = score_palette(lesson.get("last_score"))
        badges: list[ft.Control] = [
            ft.Container(
                bgcolor=sc_bg,
                border_radius=8,
                padding=ft.padding.symmetric(horizontal=8, vertical=3),
                content=ft.Text(sc_txt, size=11, weight=ft.FontWeight.BOLD, color=sc_fg),
            )
        ]
        admin_grade = lesson.get("admin_grade")
        if admin_grade is not None:
            ag_bg, ag_fg, _ = score_palette(int(admin_grade))
            badges.append(
                ft.Container(
                    bgcolor=ag_bg,
                    border=ft.border.all(1, ag_fg),
                    border_radius=8,
                    padding=ft.padding.symmetric(horizontal=8, vertical=3),
                    content=ft.Text(f"Родитель: {admin_grade}", size=11, weight=ft.FontWeight.BOLD, color=ag_fg),
                )
            )
        if tot_cnt > 0:
            badges.append(
                ft.Container(
                    bgcolor=COLORS["purple_soft"],
                    border_radius=8,
                    padding=ft.padding.symmetric(horizontal=8, vertical=3),
                    content=ft.Text(f"Задания: {done_cnt}/{tot_cnt}", size=11, weight=ft.FontWeight.W_600, color=COLORS["purple"]),
                )
            )
        return badges

    def _build_lesson_card(self, lesson: dict[str, Any], parent_mode: bool) -> ft.Control:
        plan_id = int(lesson.get("id") or 0)
        subj_name = str(lesson.get("subject_name") or "Предмет")
        subj_icon = str(lesson.get("subject_icon") or "📘")
        subj_color = str(lesson.get("subject_color") or COLORS["purple"])
        topic_id = str(lesson.get("topic_id") or "")
        topic_title = str(lesson.get("topic_title") or "Тема не назначена")
        paragraphs = str(lesson.get("topic_paragraphs") or "")
        task_text = str(lesson.get("task_text") or "").strip()
        admin_comment = str(lesson.get("admin_comment") or "").strip()
        subtasks = list(lesson.get("subtasks") or [])
        done_cnt = sum(1 for st in subtasks if st.get("is_done"))
        badges = self._build_lesson_badges(lesson, done_cnt, len(subtasks))

        body_controls: list[ft.Control] = []
        if task_text:
            body_controls.append(
                ft.Container(
                    bgcolor=COLORS["subcard"],
                    border_radius=10,
                    padding=10,
                    content=ft.Text(f"📝 {task_text}", size=12.5, color=COLORS["text"]),
                )
            )
        if subtasks:
            for st in subtasks:
                st_id = int(st["id"])
                body_controls.append(
                    ft.Checkbox(
                        label=str(st.get("title") or "Задание"),
                        value=bool(st.get("is_done")),
                        active_color=COLORS["purple"],
                        on_change=lambda e, sid=st_id: self.page.run_task(self._toggle_subtask, sid, bool(e.control.value)),
                    )
                )
        else:
            body_controls.append(ft.Text("Подзадач для этого урока нет.", size=12, color=COLORS["muted"]))

        if parent_mode and admin_comment:
            body_controls.append(
                ft.Container(
                    bgcolor="#EEF2FF",
                    border_radius=10,
                    padding=8,
                    content=ft.Text(f"💬 Комментарий: {admin_comment}", size=12, color="#3730A3"),
                )
            )
        if topic_id:
            btn = ft.ElevatedButton(
                "Проверить / Оценка" if parent_mode else "Оценить тему",
                icon=ft.Icons.VERIFIED_OUTLINED if parent_mode else ft.Icons.STAR_OUTLINE,
                bgcolor=COLORS["purple"],
                color="#FFFFFF",
                on_click=(
                    (lambda e, lsn=lesson: self._open_admin_review_dialog(lsn))
                    if parent_mode
                    else (lambda e, lsn=lesson: self._open_student_score_dialog(lsn))
                ),
            )
            body_controls.append(ft.Row(alignment=ft.MainAxisAlignment.END, controls=[btn]))

        return ft.Container(
            bgcolor=COLORS["card"],
            border=ft.border.all(1, COLORS["border"]),
            border_radius=16,
            padding=ft.padding.symmetric(horizontal=4, vertical=2),
            content=ft.ExpansionTile(
                initially_expanded=(plan_id in self._expanded_ids),
                on_change=lambda e, pid=plan_id: self._on_expand_change(pid, e.data == "true"),
                leading=ft.Container(
                    width=38,
                    height=38,
                    border_radius=10,
                    bgcolor=subj_color,
                    alignment=ft.alignment.center,
                    content=ft.Text(subj_icon, size=16, color="#FFFFFF", weight=ft.FontWeight.BOLD),
                ),
                title=ft.Text(subj_name, size=14.5, weight=ft.FontWeight.BOLD, color=COLORS["text"]),
                subtitle=ft.Column(
                    spacing=4,
                    tight=True,
                    controls=[
                        ft.Text(topic_title + (f" ({paragraphs})" if paragraphs else ""), size=12.5, color=COLORS["muted"]),
                        ft.Row(wrap=True, spacing=6, run_spacing=4, controls=badges),
                    ],
                ),
                controls=[
                    ft.Container(
                        padding=ft.padding.only(left=14, right=14, bottom=12, top=4),
                        content=ft.Column(spacing=6, controls=body_controls),
                    )
                ],
            ),
        )

    def _on_expand_change(self, plan_id: int, expanded: bool) -> None:
        if expanded:
            self._expanded_ids.add(plan_id)
        else:
            self._expanded_ids.discard(plan_id)

    async def _toggle_subtask(self, subtask_id: int, is_done: bool) -> None:
        client = self._get_client()
        if client is None:
            return
        try:
            res = await client.toggle_subtask(subtask_id, is_done)
            balance = res.get("balance")
            if balance is not None:
                self._on_balance_changed(int(balance))
            coins_awarded = int(res.get("coins_awarded") or 0)
            if coins_awarded > 0:
                self._notify(f"+{coins_awarded} 🪙 за выполненное задание!", COLORS["green_fg"])
            await self.refresh()
        except ApiError as exc:
            self._notify(str(exc), COLORS["red_fg"])
            await self.refresh()

    def _open_student_score_dialog(self, lesson: dict[str, Any]) -> None:
        topic_id = str(lesson.get("topic_id") or "")
        plan_id = lesson.get("id")
        topic_title = str(lesson.get("topic_title") or "Тема")
        selected = {"val": int(lesson.get("last_score") or 5)}
        notes_field = ft.TextField(label="Заметка (необязательно)", multiline=True, min_lines=2, max_lines=3)
        score_row = ft.Row(alignment=ft.MainAxisAlignment.SPACE_AROUND)

        def _render_btns() -> None:
            score_row.controls = [
                ft.ElevatedButton(
                    str(s),
                    width=46,
                    bgcolor=COLORS["purple"] if selected["val"] == s else "#F1F5F9",
                    color="#FFFFFF" if selected["val"] == s else COLORS["text"],
                    on_click=lambda e, v=s: _pick(v),
                )
                for s in range(1, 6)
            ]

        def _pick(val: int) -> None:
            selected["val"] = val
            _render_btns()
            self.page.update()

        _render_btns()

        async def _submit(_e=None) -> None:
            client = self._get_client()
            if client is None:
                return
            try:
                if plan_id is not None:
                    can = await client.can_rate_plan(int(plan_id))
                    if not can.get("allowed", True):
                        self._notify("Сначала отметьте галочкой хотя бы одно задание урока.", "#B45309")
                        return
                await client.record_topic_score(
                    topic_id=topic_id,
                    score=selected["val"],
                    notes=(notes_field.value or "").strip(),
                    plan_id=int(plan_id) if plan_id is not None else None,
                )
                self.page.close(dlg)
                self._notify(f"Оценка {selected['val']} сохранена!", COLORS["green_fg"])
                await self.refresh()
            except ApiError as exc:
                self._notify(str(exc), COLORS["red_fg"])

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Оценить тему", weight=ft.FontWeight.BOLD),
            content=ft.Column(
                tight=True,
                spacing=12,
                controls=[ft.Text(topic_title, size=13, color=COLORS["muted"]), score_row, notes_field],
            ),
            actions=[
                ft.TextButton("Отмена", on_click=lambda e: (self.page.close(dlg), self.page.update())),
                ft.ElevatedButton("Сохранить", bgcolor=COLORS["purple"], color="#FFFFFF", on_click=lambda e: self.page.run_task(_submit, e)),
            ],
        )
        self.page.open(dlg)
        self.page.update()

    def _open_admin_review_dialog(self, lesson: dict[str, Any]) -> None:
        topic_id = str(lesson.get("topic_id") or "")
        topic_title = str(lesson.get("topic_title") or "Тема")
        cur_grade = lesson.get("admin_grade")
        selected: dict[str, Optional[int]] = {"val": int(cur_grade) if cur_grade is not None else 5}
        comment_field = ft.TextField(
            label="Комментарий родителя",
            value=str(lesson.get("admin_comment") or ""),
            multiline=True,
            min_lines=2,
            max_lines=4,
        )
        grade_row = ft.Row(alignment=ft.MainAxisAlignment.SPACE_AROUND)

        def _render_btns() -> None:
            grade_row.controls = [
                ft.ElevatedButton(
                    str(s),
                    width=46,
                    bgcolor=COLORS["purple"] if selected["val"] == s else "#F1F5F9",
                    color="#FFFFFF" if selected["val"] == s else COLORS["text"],
                    on_click=lambda e, v=s: _pick(v),
                )
                for s in range(1, 6)
            ]

        def _pick(val: Optional[int]) -> None:
            selected["val"] = val
            _render_btns()
            self.page.update()

        _render_btns()

        async def _submit(clear_grade: bool = False) -> None:
            client = self._get_client()
            if client is None:
                return
            try:
                await client.set_topic_admin_review(
                    topic_id=topic_id,
                    admin_grade=None if clear_grade else selected["val"],
                    admin_comment=(comment_field.value or "").strip(),
                )
                self.page.close(dlg)
                self._notify("Проверка родителя сохранена!", COLORS["green_fg"])
                await self.refresh()
            except ApiError as exc:
                self._notify(str(exc), COLORS["red_fg"])

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Проверка темы родителем", weight=ft.FontWeight.BOLD),
            content=ft.Column(
                tight=True,
                spacing=12,
                controls=[ft.Text(topic_title, size=13, color=COLORS["muted"]), grade_row, comment_field],
            ),
            actions=[
                ft.TextButton("Сбросить", on_click=lambda e: self.page.run_task(_submit, True)),
                ft.TextButton("Отмена", on_click=lambda e: (self.page.close(dlg), self.page.update())),
                ft.ElevatedButton("Сохранить", bgcolor=COLORS["purple"], color="#FFFFFF", on_click=lambda e: self.page.run_task(_submit, False)),
            ],
        )
        self.page.open(dlg)
        self.page.update()
