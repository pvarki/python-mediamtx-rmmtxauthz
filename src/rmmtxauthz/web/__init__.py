"""API routes"""

from collections.abc import Iterator
from contextlib import contextmanager

import aiohttp
from fastapi import HTTPException


@contextmanager
def mediamtx_errors() -> Iterator[None]:
    """Report a failed MediaMTX request or response read as a gateway error."""
    try:
        yield
    except (aiohttp.ClientError, TimeoutError, UnicodeDecodeError) as exc:
        raise HTTPException(502) from exc
