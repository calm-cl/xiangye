"""清单管理：习惯、场景模板、储蓄目标、灵感、标签的归档与恢复。"""

import time

from PyQt5.QtWidgets import (
    QDialog,
    QInputDialog,
    QMessageBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..data.db import Database
from ..data.repositories.habits import (
    list_habits,
    list_savings_goals,
    list_templates,
    rename_goal,
    rename_habit,
    rename_template,
    restore_goal,
    restore_template,
    set_habit_archived,
    soft_delete_goal,
    soft_delete_template,
)
from ..data.repositories.inspiration import list_saved, restore_saved, soft_delete_saved
from .widgets import Card, DangerButton, GhostButton, H2, Muted, PrimaryButton, Row, Tiny


class ManageDialog(QDialog):
    def __init__(self, db: Database, now_fn, parent=None):
        super().__init__(parent)
        self.db = db
        self.now_fn = now_fn
        self.setWindowTitle("清单管理")
        self.resize(720, 680)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(10)
        outer.addWidget(H2("清单管理"))
        outer.addWidget(
            Muted("删除一律是归档：不再出现在选择器里，历史记录保留，可随时恢复。")
        )

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        container.setObjectName("root")
        self.content = QVBoxLayout(container)
        self.content.setContentsMargins(0, 0, 0, 0)
        self.content.setSpacing(12)
        scroll.setWidget(container)
        outer.addWidget(scroll, 1)

        close_row = Row()
        close_row.add(1)
        close = PrimaryButton("关闭")
        close.clicked.connect(self.accept)
        close_row.add(close)
        outer.addWidget(close_row)

        self._rebuild()

    def _rebuild(self) -> None:
        while self.content.count():
            item = self.content.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        try:
            self._build_habits()
            self._build_templates()
            self._build_goals()
            self._build_inspiration()
            self._build_tags()
        except Exception as exc:  # noqa: BLE001 - 管理页不拖垮主流程
            self.content.addWidget(Muted(f"读取清单失败：{exc}"))

    def _card(self, title: str, hint: str):
        card = Card()
        card.body.addWidget(H2(title))
        card.body.addWidget(Muted(hint))
        box = QVBoxLayout()
        box.setSpacing(8)
        card.body.addLayout(box)
        self.content.addWidget(card)
        return box

    def _row(self, box, name: str, hint: str, actions) -> None:
        row = Row(spacing=8)
        text = QVBoxLayout()
        from PyQt5.QtWidgets import QLabel

        label = QLabel(name)
        label.setStyleSheet("font-size: 13px; font-weight: 600;")
        text.addWidget(label)
        text.addWidget(Tiny(hint))
        row.add_layout(text)
        row.add(1)
        for label_text, handler, danger in actions:
            button = DangerButton(label_text) if danger else GhostButton(label_text)
            button.setFixedWidth(64)
            button.clicked.connect(handler)
            row.add(button)
        box.addWidget(row)

    def _confirm(self, title: str, text: str, ok_text: str) -> bool:
        dialog = QMessageBox(self)
        dialog.setWindowTitle(title)
        dialog.setText(text)
        dialog.setInformativeText("归档后不再出现在选择器里，历史记录保留，可恢复。")
        dialog.setStandardButtons(QMessageBox.Cancel | QMessageBox.Yes)
        dialog.button(QMessageBox.Yes).setText(ok_text)
        dialog.setDefaultButton(QMessageBox.Cancel)
        return dialog.exec_() == QMessageBox.Yes

    def _rename(self, current: str, title: str):
        name, ok = QInputDialog.getText(self, title, "新名称", text=current)
        return name.strip() if ok and name.strip() else None

    # ---------- 习惯 ----------
    def _build_habits(self) -> None:
        box = self._card("习惯", "归档后不再出现在今日与专注选择器；打卡历史保留。")
        habits = list_habits(self.db, include_archived=True)
        active = [h for h in habits if not h.archived_at]
        archived = [h for h in habits if h.archived_at]
        for habit in active:
            self._row(
                box,
                habit.name,
                "每周 %d 次" % habit.target_per_week,
                [
                    ("重命名", lambda _c=False, h=habit: self._do_rename_habit(h), False),
                    ("归档", lambda _c=False, h=habit: self._archive_habit(h), True),
                ],
            )
        for habit in archived:
            self._row(
                box,
                habit.name,
                "已归档 · 打卡历史保留",
                [("恢复", lambda _c=False, h=habit: self._restore_habit(h), False)],
            )
        if not habits:
            box.addWidget(Muted("还没有习惯。"))

    def _do_rename_habit(self, habit) -> None:
        name = self._rename(habit.name, "重命名习惯")
        if name:
            rename_habit(self.db, habit.id, name, self.now_fn())
            self._rebuild()

    def _archive_habit(self, habit) -> None:
        if self._confirm("归档习惯", f"归档「{habit.name}」？", "归档"):
            set_habit_archived(self.db, habit.id, True, self.now_fn())
            self._rebuild()

    def _restore_habit(self, habit) -> None:
        set_habit_archived(self.db, habit.id, False, self.now_fn())
        self._rebuild()

    # ---------- 场景模板 ----------
    def _build_templates(self) -> None:
        box = self._card("场景模板", "删除为软删；历史专注与会话仍能回看模板名。")
        templates = list_templates(self.db, include_deleted=True)
        active = [t for t in templates if not t.deleted_at]
        archived = [t for t in templates if t.deleted_at]
        for template in active:
            self._row(
                box,
                template.name,
                "预设专注 %d 分钟" % (template.focus_preset_ms // 60_000),
                [
                    ("重命名", lambda _c=False, t=template: self._rename_template(t), False),
                    ("删除", lambda _c=False, t=template: self._delete_template(t), True),
                ],
            )
        for template in archived:
            self._row(
                box,
                template.name,
                "已归档 · 可恢复",
                [("恢复", lambda _c=False, t=template: self._restore_template(t), False)],
            )
        if not templates:
            box.addWidget(Muted("还没有场景模板。"))

    def _rename_template(self, template) -> None:
        name = self._rename(template.name, "重命名模板")
        if name:
            rename_template(self.db, template.id, name, self.now_fn())
            self._rebuild()

    def _delete_template(self, template) -> None:
        if self._confirm("归档模板", f"归档「{template.name}」？", "归档"):
            soft_delete_template(self.db, template.id, self.now_fn())
            self._rebuild()

    def _restore_template(self, template) -> None:
        restore_template(self.db, template.id, self.now_fn())
        self._rebuild()

    # ---------- 储蓄目标 ----------
    def _build_goals(self) -> None:
        box = self._card("储蓄目标", "归档后规则里不能再选这个目标；已产生的流水保留。")
        goals = list_savings_goals(self.db, include_deleted=True)
        active = [g for g in goals if not g.deleted_at]
        archived = [g for g in goals if g.deleted_at]
        for goal in active:
            self._row(
                box,
                goal.name,
                "目标 %d 元" % (goal.target_cents // 100),
                [
                    ("重命名", lambda _c=False, g=goal: self._rename_goal(g), False),
                    ("删除", lambda _c=False, g=goal: self._delete_goal(g), True),
                ],
            )
        for goal in archived:
            self._row(
                box,
                goal.name,
                "已归档 · 可恢复",
                [("恢复", lambda _c=False, g=goal: self._restore_goal(g), False)],
            )
        if not goals:
            box.addWidget(Muted("还没有储蓄目标。"))

    def _rename_goal(self, goal) -> None:
        name = self._rename(goal.name, "重命名储蓄目标")
        if name:
            rename_goal(self.db, goal.id, name, self.now_fn())
            self._rebuild()

    def _delete_goal(self, goal) -> None:
        if self._confirm("归档储蓄目标", f"归档「{goal.name}」？", "归档"):
            soft_delete_goal(self.db, goal.id, self.now_fn())
            self._rebuild()

    def _restore_goal(self, goal) -> None:
        restore_goal(self.db, goal.id, self.now_fn())
        self._rebuild()

    # ---------- 灵感 ----------
    def _build_inspiration(self) -> None:
        box = self._card("灵感", "删除为软删；已转成的任务不受影响。")
        saved = list_saved(self.db, include_deleted=True)
        active = [s for s in saved if not s.deleted_at]
        archived = [s for s in saved if s.deleted_at]
        for item in active:
            self._row(
                box,
                item.title,
                "保存于 "
                + time.strftime("%Y-%m-%d %H:%M", time.localtime(item.created_at / 1000)),
                [("删除", lambda _c=False, s=item: self._delete_saved(s), True)],
            )
        for item in archived:
            self._row(
                box,
                item.title,
                "已归档 · 可恢复",
                [("恢复", lambda _c=False, s=item: self._restore_saved(s), False)],
            )
        if not saved:
            box.addWidget(Muted("还没有保存的灵感。"))

    def _delete_saved(self, item) -> None:
        if self._confirm("删除灵感", f"删除「{item.title}」？", "删除"):
            soft_delete_saved(self.db, item.id, self.now_fn())
            self._rebuild()

    def _restore_saved(self, item) -> None:
        restore_saved(self.db, item.id, self.now_fn())
        self._rebuild()

    # ---------- 标签 ----------
    def _build_tags(self) -> None:
        box = self._card(
            "标签",
            "内置词表，目前没有用户创建入口，也没有可分配的界面；暂不提供删除，避免历史记录引用悬空。",
        )
        rows = self.db.all("SELECT name, kind FROM tag ORDER BY kind, name")
        if rows:
            box.addWidget(
                Muted(" · ".join(f"{row['name']}（{row['kind']}）" for row in rows))
            )
        else:
            box.addWidget(Muted("还没有标签。"))
