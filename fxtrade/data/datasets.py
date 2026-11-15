"""検証UIから使えるヒストリカルCSVの置き場所。

UI/API から渡されるのは「ファイル名」だけで、決められたデータフォルダの中の
.csv しか開かない。任意のパスを受け付けると、サーバー上のファイルの有無を
外から調べられてしまうため。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import List


def data_dir() -> Path:
    """データフォルダ。環境変数 FXTRADE_DATA_DIR、無ければ実行場所の ./data。"""
    return Path(os.environ.get("FXTRADE_DATA_DIR") or (Path.cwd() / "data"))


def list_datasets() -> List[str]:
    d = data_dir()
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir() if p.is_file() and p.suffix.lower() == ".csv")


def resolve_dataset(name: str) -> Path:
    """データフォルダ内のCSV名を実パスにする。フォルダの外を指す名前は拒否する。"""
    name = str(name or "")
    if not name or name != os.path.basename(name) or name in (".", "..") or not name.lower().endswith(".csv"):
        raise ValueError("データ名が不正です。データフォルダ内のCSVファイル名を指定してください。")
    path = data_dir() / name
    if not path.is_file():
        raise ValueError(f"データ '{name}' が見つかりません。データフォルダにCSVを置いてください。")
    return path
