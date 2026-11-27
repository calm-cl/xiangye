"""收件箱：固定三档，条目是扫描出来的，不推送、不催促。"""

from PyQt5.QtWidgets import QLabel, QVBoxLayout

from ...core.reminders.sweep import group_by_severity
from ...data.repositories.ledger import list_reminders, mark_reminder
from ..widgets import Card, GhostButton, H2, Muted, Page, Row, Tiny, clear_layout

GROUP_TITLES = [
    ("actionable", "需要处理"),
    ("this_week", "本周内"),
    ("later", "稍后"),
]


class InboxPage(Page):
    def __init__(self, window, parent=None):
        super().__init__("收件箱", "同一处查看，按紧急度分组。没有未读催促。", parent)
        self.win = window
        self.boxes = {}
        for key, title in GROUP_TITLES:
            card = Card()
            card.body.addWidget(H2(title))
            box = QVBoxLayout()
            box.setSpacing(8)
            card.body.addLayout(box)
            self.boxes[key] = (card, box)
            self.add(card)

        self.empty_card = Card()
        self.empty_card.body.addWidget(Muted("收件箱是空的。这里只放需要你看一眼的事。"))
        self.add(self.empty_card)

        self.done_card = Card(variant="soft")
        self.done_card.body.addWidget(H2("已处理"))
        self.done_card.body.addWidget(Muted("处理完的提醒会留在这里，可恢复。"))
        self.done_box = QVBoxLayout()
        self.done_box.setSpacing(6)
        self.done_card.body.addLayout(self.done_box)
        self.add(self.done_card)
        self.add_stretch()

    def reload(self) -> None:
        all_items = [
            {
                "id": r.id,
                "kind": r.kind,
                "severity": r.severity,
                "title": r.title,
                "body": r.body,
                "state": r.state,
            }
            for r in list_reminders(self.win.db)
        ]
        reminders = [item for item in all_items if item["state"] != "done"]
        done_items = [item for item in all_items if item["state"] == "done"]
        groups = group_by_severity(reminders)
        self.empty_card.setVisible(not reminders)

        for key, _title in GROUP_TITLES:
            card, box = self.boxes[key]
            clear_layout(box)
            items = groups[key]
            card.setVisible(bool(items))
            for item in items:
                row = Row(spacing=10)
                text = QVBoxLayout()
                title = QLabel(item["title"])
                title.setStyleSheet("font-size: 13px; font-weight: 600;")
                text.addWidget(title)
                text.addWidget(Muted(item["body"]))
                row.add_layout(text)
                if item["state"] == "unread":
                    read = GhostButton("标为已读")
                    read.clicked.connect(lambda _c, i=item: self._mark(i["id"], "read"))
                    row.add(read)
                done = GhostButton("处理完")
                done.clicked.connect(lambda _c, i=item: self._mark(i["id"], "done"))
                row.add(done)
                box.addWidget(row)

        clear_layout(self.done_box)
        self.done_card.setVisible(bool(done_items))
        for item in done_items:
            row = Row(spacing=8)
            row.add(Tiny(item["title"]), 1)
            restore = GhostButton("恢复")
            restore.clicked.connect(lambda _c, i=item: self._mark(i["id"], "read"))
            row.add(restore)
            self.done_box.addWidget(row)

    def _mark(self, reminder_id: str, state: str) -> None:
        mark_reminder(self.win.db, reminder_id, state, self.win.now_ms())
        self.win.status("已更新收件箱状态。")
        self.win.refresh_all()
