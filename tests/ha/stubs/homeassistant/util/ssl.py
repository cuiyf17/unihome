from __future__ import annotations

import ssl
from functools import lru_cache


@lru_cache(maxsize=1)
def get_default_context() -> ssl.SSLContext:
    return ssl.create_default_context()
