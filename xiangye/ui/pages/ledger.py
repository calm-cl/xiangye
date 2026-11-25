"""记账页：一条 INSERT 落库，撤销是软删（导出里仍可见）。"""

import datetime

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QComboBox, QHeaderView, QTableWidget, QTableWidgetItem

from ...core.dates import add_days, local_date_of, week_end_of, week_start_of
from ...core.money import format_cents
from ...data.repositories.ledger import list_txns, soft_delete_txn
from ..dialogs import QuickEntryDialog
from ..widgets import Card, GhostButton, H2, Muted, Page, PrimaryButton, Row

TYPE_LABELS = {"expense": "支出", "income": "收入", "zero": "零支出", "savings": "储蓄"}


class LedgerPage(Page):
    def __init__(self, window, parent=None):
        super().__init__("记账", "三步完成，不打断手上的事。", parent)
        self.win = window
        self.txns = []

        toolbar = Row(spacing=10)
        self.range_combo = QComboBox()
        self.range_combo.addItem("本周", "week")
        self.range_combo.addItem("最近 30 天", "month")
        self.range_combo.addItem("全部", "all")
        self.range_combo.currentIndexChanged.connect(self.reload)
        toolbar.add(self.range_combo)
        toolbar.add(1)
        undo = GhostButton("撤销选中")
        undo.clicked.connect(self._undo_selected)
        quick = PrimaryButton("记一笔（Ctrl+N）")
        quick.clicked.connect(self.win.open_quick_entry)
        toolbar.add(undo)
        toolbar.add(quick)
        self.add(toolbar)

        table_card = Card()
        table_card.body.addWidget(H2("流水"))
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["时间", "类型", "分类", "金额", "来源", "备注"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.setMinimumHeight(380)
        table_card.body.addWidget(self.table)
        self.empty = Muted("这个区间还没有记录。")
        table_card.body.addWidget(self.empty)
        self.add(table_card)
        self.add_stretch()

    def reload(self) -> None:
        settings = self.win.settings
        now = self.win.now_ms()
        today = local_date_of(now, settings.tz_offset_minutes)
        mode = self.range_combo.currentData()
        if mode == "week":
            start, end = week_start_of(today), week_end_of(today)
        elif mode == "month":
            start, end = add_days(today, -29), today
        else:
            start, end = "0000-01-01", "9999-12-31"

        self.txns = list_txns(self.win.db, start, end)
        self.table.setRowCount(len(self.txns))
        self.empty.setVisible(not self.txns)
        for row, txn in enumerate(self.txns):
            stamp = datetime.datetime.fromtimestamp(txn.occurred_at / 1000).strftime("%m-%d %H:%M")
            values = [
                stamp,
                TYPE_LABELS.get(txn.type, txn.type),
                txn.category_name or ("储蓄" if txn.type == "savings" else ("零支出" if txn.type == "zero" else "—")),
                format_cents(txn.amount_cents),
                "规则" if txn.source == "rule" else "手动",
                txn.remark or "",
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 3:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if column == 0:
                    item.setData(Qt.UserRole, txn.id)
                self.table.setItem(row, column, item)

    def _undo_selected(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self.txns):
            self.win.status("先选中一行再撤销。")
            return
        txn = self.txns[row]
        soft_delete_txn(self.win.db, txn.id, self.win.now_ms())
        self.win.status("已撤销这一笔（软删，导出里仍能追溯）。")
        self.win.refresh_all()

    def open_dialog(self) -> None:
        dialog = QuickEntryDialog(
            self.win.db, self.win.settings.tz_offset_minutes, self
        )
        if dialog.exec_() and dialog.txn:
            self.win.status(f"已记 {format_cents(dialog.txn.amount_cents)}。")
            self.win.refresh_all()
