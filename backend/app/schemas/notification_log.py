from typing import Optional
from datetime import datetime
from pydantic import BaseModel, ConfigDict

class NotificationLogBase(BaseModel):
    title: str
    message: str
    type: str  # 'info', 'success', 'warning', 'error'
    category: Optional[str] = None  # 'sync', 'analysis', 'system'
    device_id: Optional[int] = None
    device_name: Optional[str] = None
    user_id: Optional[int] = None
    username: Optional[str] = None

class NotificationLogCreate(NotificationLogBase):
    pass

class NotificationLog(NotificationLogBase):
    id: int
    timestamp: datetime

    model_config = ConfigDict(from_attributes=True)

class NotificationLogListResponse(BaseModel):
    items: list[NotificationLog]
    total: int

