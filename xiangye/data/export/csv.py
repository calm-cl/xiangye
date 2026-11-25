"""CSV 输出。带 BOM，Excel 直接打开不乱码；金额同时给整数分与两位小数。"""

import csv
import io
from typing import Iterable, List, Sequence


def to_csv(rows: Iterable[Sequence], header: Sequence[str]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(list(header))
    for row in rows:
        writer.writerow(["" if value is None else value for value in row])
    return buffer.getvalue()


def with_bom(text: str) -> str:
    return "\ufeff" + text


def generic_csv(header: Sequence[str], rows: Iterable[Sequence]) -> str:
    return to_csv(rows, header)
