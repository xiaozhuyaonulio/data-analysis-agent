"""本地产物序列化，避免表格文本被 Excel 当作公式执行。"""

from __future__ import annotations

import pandas as pd


DANGEROUS_SPREADSHEET_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _escape_spreadsheet_text(value):
    if isinstance(value, str) and value.startswith(DANGEROUS_SPREADSHEET_PREFIXES):
        return "'" + value
    return value


def dataframe_to_safe_csv_bytes(frame: pd.DataFrame) -> bytes:
    safe = frame.copy(deep=True)
    for column in safe.columns:
        if pd.api.types.is_object_dtype(safe[column]) or pd.api.types.is_string_dtype(
            safe[column]
        ):
            safe[column] = safe[column].map(_escape_spreadsheet_text, na_action="ignore")
    return safe.to_csv(index=False).encode("utf-8-sig")
