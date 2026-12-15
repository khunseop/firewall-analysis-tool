from pydantic import BaseModel, ConfigDict
from typing import Optional
from datetime import datetime

# Base schema for network object attributes
class NetworkObjectBase(BaseModel):
    name: str
    ip_address: str
    type: Optional[str] = None
    description: Optional[str] = None
    ip_version: Optional[int] = None
    ip_start: Optional[int] = None
    ip_end: Optional[int] = None
    zone: Optional[str] = None

# Schema for creating a new network object
class NetworkObjectCreate(NetworkObjectBase):
    device_id: int

# Schema for reading network object data (from DB)
class NetworkObject(NetworkObjectBase):
    id: int
    device_id: int
    is_active: bool
    last_seen_at: datetime

    model_config = ConfigDict(from_attributes=True)
