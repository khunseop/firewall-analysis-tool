from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text

from app.db.session import Base


class NatRule(Base):
    """
    장비에서 수집한 NAT 정책. 동기화 때마다 장비의 목록을 통째로 바꾼다(변경 이력은 남기지 않음).
    현재 Palo Alto만 수집한다.
    """
    __tablename__ = "nat_rules"

    id = Column(Integer, primary_key=True)
    device_id = Column(Integer, ForeignKey("devices.id"), nullable=False, index=True)
    vsys = Column(String, nullable=True)
    seq = Column(Integer, nullable=True)
    rule_name = Column(String, nullable=False)
    enable = Column(Boolean, nullable=False, default=True)
    nat_type = Column(String, nullable=True)
    from_zone = Column(String, nullable=True)
    to_zone = Column(String, nullable=True)
    to_interface = Column(String, nullable=True)
    source = Column(Text, nullable=True)
    destination = Column(Text, nullable=True)
    service = Column(String, nullable=True)
    # 출발지 변환: 방식(dynamic-ip-and-port / dynamic-ip / static-ip)과 변환 주소(또는 인터페이스)
    src_translation_type = Column(String, nullable=True)
    src_translated = Column(Text, nullable=True)
    bidirectional = Column(Boolean, nullable=False, default=False)
    # 목적지 변환
    dst_translated_address = Column(String, nullable=True)
    dst_translated_port = Column(String, nullable=True)
    description = Column(Text, nullable=True)
    collected_at = Column(DateTime, nullable=False,
                          default=lambda: datetime.now(ZoneInfo("Asia/Seoul")).replace(tzinfo=None))
