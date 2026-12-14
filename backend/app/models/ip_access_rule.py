from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import Column, DateTime, Integer, String

from app.db.session import Base


class IpAccessRule(Base):
    """접속 IP 허용 목록 한 줄. 켜짐 여부는 settings 표의 'ip_acl_enabled' 키에 둔다."""
    __tablename__ = "ip_access_rules"

    id = Column(Integer, primary_key=True)
    cidr = Column(String, nullable=False, unique=True)  # 정규화된 대역 (예: 10.1.2.3/32, 10.1.0.0/16)
    description = Column(String, nullable=True)
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime, nullable=False,
                        default=lambda: datetime.now(ZoneInfo("Asia/Seoul")).replace(tzinfo=None))
