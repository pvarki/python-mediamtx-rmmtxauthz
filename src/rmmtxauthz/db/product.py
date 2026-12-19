"""products that have been added to interop"""

from __future__ import annotations
from typing import Self
import logging
import functools

from sqlmodel import Field

from .base import ORMBaseModel
from .user import generate_code

LOGGER = logging.getLogger(__name__)


class Product(ORMBaseModel, table=True):
    """Products"""

    __tablename__ = "products"

    certcn: str = Field(index=True, unique=True, description="")
    mtxpassword: str = Field(
        description="Plaintext password we give to product for using MediaMTX",
        default_factory=generate_code,
    )
    stream_ro_password: str = Field(
        description="Plaintext password user can pass along for read/playback of any stream",
        default_factory=functools.partial(generate_code, 8, "RO_"),
    )

    @classmethod
    async def by_cn(cls, certcn: str, allow_deleted: bool = False) -> Self:
        """Get by certcn"""
        return await cls._lookup(allow_deleted, certcn=certcn)
