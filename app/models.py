"""
app/models.py
Pydantic models shared across the Store Intelligence API.
"""

from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field


class EventMetadata(BaseModel):
    queue_depth: Optional[int] = None
    sku_zone: Optional[str] = None
    session_seq: int = 0


class StoreEvent(BaseModel):
    event_id: str
    store_id: str
    camera_id: str
    visitor_id: str
    event_type: str
    timestamp: datetime
    zone_id: Optional[str] = None
    dwell_ms: int = 0
    is_staff: bool = False
    confidence: float
    metadata: EventMetadata = Field(default_factory=EventMetadata)


class IngestResponse(BaseModel):
    accepted: int
    rejected: int
    duplicate: int
    errors: List[str]


class AnomalyItem(BaseModel):
    type: str
    severity: str          # INFO | WARN | CRITICAL
    value: Optional[float] = None
    zone_id: Optional[str] = None
    suggested_action: str
