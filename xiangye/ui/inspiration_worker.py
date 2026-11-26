"""把网络抓取放进线程池：工作线程不接触 SQLite。"""

from PyQt5.QtCore import QObject, QRunnable, pyqtSignal

from ..inspiration.fetch import FetchReport, Source, fetch_sources


class FetchSignals(QObject):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)


class FetchWorker(QRunnable):
    def __init__(self, sources):
        super().__init__()
        self.sources = list(sources)
        self.signals = FetchSignals()

    def run(self):  # noqa: D401 - QRunnable 接口
        try:
            report: FetchReport = fetch_sources(self.sources)
        except Exception:  # noqa: BLE001 - 线程内不抛到界面
            self.signals.failed.emit("fetch_failed")
            return
        self.signals.done.emit(report)


__all__ = ["FetchSignals", "FetchWorker", "Source"]
