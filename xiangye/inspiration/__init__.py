"""内置热点源与抓取器（P1）。

原则：
- 只用官方 API 或稳定 RSS，不做页面结构爬取。
- 只发 GET，不带 cookie / token / Authorization。
- 工作线程只做网络与解析，不碰 SQLite；写库在主线程完成。
"""

from .builtin import BUILTINS, BuiltinSource, source_by_id
from .fetch import (
    FetchedItem,
    FetchError,
    FetchReport,
    Source,
    SourceResult,
    fetch_sources,
)
from .sources import (
    SourceConfig,
    enabled_sources,
    ensure_builtin_sources,
    list_source_configs,
    load_interval,
    record_source_result,
    save_interval,
    set_source_enabled,
)

__all__ = [
    "BUILTINS",
    "BuiltinSource",
    "FetchedItem",
    "FetchError",
    "FetchReport",
    "Source",
    "SourceConfig",
    "SourceResult",
    "enabled_sources",
    "ensure_builtin_sources",
    "fetch_sources",
    "list_source_configs",
    "load_interval",
    "record_source_result",
    "save_interval",
    "set_source_enabled",
    "source_by_id",
]
