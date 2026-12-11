from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class NatRule(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    device_id: int
    vsys: Optional[str] = None
    seq: Optional[int] = None
    rule_name: str
    enable: bool
    nat_type: Optional[str] = None
    from_zone: Optional[str] = None
    to_zone: Optional[str] = None
    to_interface: Optional[str] = None
    source: Optional[str] = None
    destination: Optional[str] = None
    service: Optional[str] = None
    src_translation_type: Optional[str] = None
    src_translated: Optional[str] = None
    bidirectional: bool = False
    dst_translated_address: Optional[str] = None
    dst_translated_port: Optional[str] = None
    description: Optional[str] = None
    collected_at: datetime
