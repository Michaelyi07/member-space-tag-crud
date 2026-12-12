"""Pydantic schemas for the tag CRUD endpoints."""
from __future__ import annotations

import uuid
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class TagCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64, description="tag code, unique within its dictionary")
    name: str = Field(min_length=1, max_length=128)
    definition: Optional[str] = None
    aliases: Optional[list[str]] = None
    parent_id: Optional[uuid.UUID] = None
    sort_order: int = 0


class TagUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    definition: Optional[str] = None
    aliases: Optional[list[str]] = None
    parent_id: Optional[uuid.UUID] = None
    sort_order: Optional[int] = None


class TagOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    dict_id: uuid.UUID
    code: str
    name: str
    parent_id: Optional[uuid.UUID]
    path: str
    level: int
    aliases: list
    definition: Optional[str]
    status: str
    sort_order: int


class TagDeleted(BaseModel):
    id: uuid.UUID
    deleted: bool = True
