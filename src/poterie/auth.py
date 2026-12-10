"""Bearer トークンの確認。コアの API とコンテナ内のサーバが共に使う。"""

import secrets
from collections.abc import Callable

from fastapi import Header, HTTPException


def bearer_guard(token: str) -> Callable[..., None]:
    """トークンが合わない呼び出しを 401 で断る FastAPI の依存を作る。"""

    def check(authorization: str | None = Header(default=None)) -> None:
        expected = f"Bearer {token}".encode()
        if not secrets.compare_digest((authorization or "").encode(), expected):
            raise HTTPException(status_code=401, detail="トークンが違う。")

    return check
