"""The Gino baseclass with db connection wrapping"""

from __future__ import annotations

import asyncio
from typing import Self, Union
import uuid
import logging
import datetime


from libadvian.binpackers import b64_to_uuid, ensure_utf8, ensure_str
from sqlmodel import Field, SQLModel, select
import sqlalchemy as sa

from .errors import NotFound, Deleted
from .engine import EngineWrapper

utcnow = sa.func.current_timestamp()

LOGGER = logging.getLogger(__name__)


class ORMBaseModel(SQLModel, table=False):
    """Baseclass with common fields"""

    __table_args__ = {"schema": "rmmtxauthz"}

    pk: uuid.UUID = Field(primary_key=True, default_factory=uuid.uuid4)
    created: datetime.datetime | None = Field(
        default=None, sa_column_kwargs={"default": utcnow}, nullable=False
    )
    updated: datetime.datetime | None = Field(
        default=None,
        sa_column_kwargs={"default": utcnow, "onupdate": utcnow},
        nullable=False,
    )
    deleted: datetime.datetime | None = Field(default=None, nullable=True)

    @classmethod
    async def by_pk(
        cls, pkin: Union[str, uuid.UUID], allow_deleted: bool = False
    ) -> Self:
        """Get by pk"""
        if isinstance(pkin, uuid.UUID):
            getpk = pkin
        else:
            try:
                getpk = b64_to_uuid(ensure_utf8(pkin))
            except ValueError:
                getpk = uuid.UUID(ensure_str(pkin))
        return await cls._lookup(allow_deleted, pk=getpk)

    @classmethod
    async def _lookup(cls, allow_deleted: bool, **filters: str | uuid.UUID) -> Self:
        """Create, query and close the synchronous session on the same worker."""

        return await asyncio.to_thread(cls._query, allow_deleted, filters)

    @classmethod
    def _query(cls, allow_deleted: bool, filters: dict[str, str | uuid.UUID]) -> Self:
        with EngineWrapper.get_session() as session:
            obj = session.exec(select(cls).filter_by(**filters)).first()
        if not obj:
            raise NotFound()
        if obj.deleted and not allow_deleted:
            raise Deleted()
        return obj

    async def delete(self) -> bool:
        """override delete method to set the deleted timestamp instead of removing the row"""
        with EngineWrapper.get_session() as session:
            self.deleted = datetime.datetime.now(datetime.UTC)
            session.add(self)
            session.commit()
            session.refresh(self)
        return True
