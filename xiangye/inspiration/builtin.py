"""内置源清单：全部是官方 API 或站点 RSS，不做 HTML 爬取。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class BuiltinSource:
    id: str
    name: str
    kind: str          # json / rss
    parser: str        # v2ex / hn_top / rss
    url: str
    default_enabled: bool
    description: str


BUILTINS = (
    BuiltinSource(
        "v2ex-hot",
        "V2EX 热门",
        "json",
        "v2ex",
        "https://www.v2ex.com/api/topics/hot.json",
        False,
        "官方公开 API，无需登录；只取标题与链接。",
    ),
    BuiltinSource(
        "sspai-feed",
        "少数派",
        "rss",
        "rss",
        "https://sspai.com/feed",
        True,
        "站点 RSS；只取标题与链接，不抓正文与图片。",
    ),
    BuiltinSource(
        "hn-top",
        "Hacker News",
        "json",
        "hn_top",
        "https://hacker-news.firebaseio.com/v0/topstories.json",
        False,
        "官方 Firebase API；逐条取详情，请求次数较多。",
    ),
    BuiltinSource(
        "solidot-feed",
        "Solidot",
        "rss",
        "rss",
        "https://www.solidot.org/index.rss",
        True,
        "站点 RSS；只取标题与链接。",
    ),
)

_BUILTIN_BY_ID = {item.id: item for item in BUILTINS}


def source_by_id(source_id: str):
    return _BUILTIN_BY_ID.get(source_id)
