from sqlalchemy import Column, Integer, String, DateTime, Boolean, Date
from app.db.session import Base

class Device(Base):
    """
    방화벽 장비 정보를 저장하는 모델입니다.
    
    Attributes:
        id (int): 기본 키
        name (str): 장비 식별 이름 (Unique)
        ip_address (str): 장비 IP 주소 (Unique)
        vendor (str): 제조사 (e.g., Palo Alto, Fortinet)
        username (str): 접속 계정
        password (str): 암호화된 접속 비밀번호
        description (str): 장비 설명
        ha_peer_ip (str): HA 구성 시 상대 피어 IP
        use_ssh_for_last_hit_date (str): Last Hit Date 수집 시 SSH 사용 여부
        collect_last_hit_date (bool): Last Hit Date 수집 활성화 여부
        model (str): 장비 상세 모델명
        last_sync_at (datetime): 마지막 동기화 완료 시간
        last_sync_status (str): 마지막 동기화 상태 (in_progress, success, failure)
        last_sync_step (str): 마지막 동기화 진행 단계
    """
    __tablename__ = "devices"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, index=True, nullable=False, unique=True)
    ip_address = Column(String, nullable=False, unique=True)
    vendor = Column(String, nullable=False)
    username = Column(String, nullable=False)
    password = Column(String, nullable=False)
    description = Column(String, nullable=True)
    ha_peer_ip = Column(String, nullable=True)
    use_ssh_for_last_hit_date = Column(Boolean, nullable=True, default=False)
    ssh_hit_command_mode = Column(String, nullable=True)  # vsys_all | vsys_name | NULL(OS 버전으로 자동 판단)
    ssh_hit_timeout = Column(Integer, nullable=True)  # SSH 히트 수집 명령 응답 대기 시간(초). NULL이면 기본 3600초
    collect_last_hit_date = Column(Boolean, nullable=True, default=True)
    collect_nat_rules = Column(Boolean, nullable=True, default=False)  # NAT 정책 수집 여부 (지원 벤더만 의미 있음)
    model = Column(String, nullable=True)
    
    group = Column(String, nullable=True)  # 장비 그룹 (예: 서울DC, 부산DR)

    # 동기화 관련 상태 필드
    # SyncTask 또는 Collector에서 실시간으로 업데이트합니다.
    last_sync_at = Column(DateTime, nullable=True)
    last_sync_status = Column(String, nullable=True)  # e.g., in_progress, success, failure
    last_sync_step = Column(String, nullable=True)   # e.g., collecting policies, indexing, etc.
    sync_requested_by_user_id = Column(Integer, nullable=True)   # 현재/마지막 동기화를 요청한 사용자 ID
    sync_requested_by_username = Column(String, nullable=True)  # 위 사용자의 username 스냅샷 (표시용)

    # 대시보드 통계 캐시 — 동기화 완료 시 업데이트됩니다.
    cached_policies = Column(Integer, nullable=True, default=0)
    cached_active_policies = Column(Integer, nullable=True, default=0)
    cached_disabled_policies = Column(Integer, nullable=True, default=0)
    cached_network_objects = Column(Integer, nullable=True, default=0)
    cached_network_groups = Column(Integer, nullable=True, default=0)
    cached_services = Column(Integer, nullable=True, default=0)
    cached_service_groups = Column(Integer, nullable=True, default=0)

    # 상세 정보 — manual=True면 수기 입력값 유지, False(기본값)면 동기화 시 자동 수집값으로 갱신 (Palo Alto: show system info)
    hostname = Column(String, nullable=True)
    hostname_manual = Column(Boolean, nullable=False, default=False)
    uptime = Column(String, nullable=True)  # 예: "52 days, 0:10:38" — 매 동기화마다 항상 최신값으로 갱신
    multi_vsys = Column(String, nullable=True)  # "on" / "off"
    multi_vsys_manual = Column(Boolean, nullable=False, default=False)
    model_manual = Column(Boolean, nullable=False, default=False)
    serial_number = Column(String, nullable=True)
    serial_number_manual = Column(Boolean, nullable=False, default=False)
    os_name = Column(String, nullable=True)
    os_version = Column(String, nullable=True)
    os_version_manual = Column(Boolean, nullable=False, default=False)
    install_date = Column(Date, nullable=True)

    # 설치 위치
    location_region = Column(String, nullable=True)
    location_building = Column(String, nullable=True)
    location_floor = Column(String, nullable=True)
    location_room = Column(String, nullable=True)
    location_x = Column(String, nullable=True)
    location_y = Column(String, nullable=True)
    location_z = Column(String, nullable=True)

    # 객체 수 임계치 — manual=True면 수기 입력값 유지, False(기본값)면 동기화 시 자동 수집값으로 갱신 (Palo Alto)
    policy_threshold = Column(Integer, nullable=True)                  # cached_policies와 비교
    policy_threshold_manual = Column(Boolean, nullable=False, default=False)
    network_object_threshold = Column(Integer, nullable=True)          # cached_network_objects와 비교
    network_object_threshold_manual = Column(Boolean, nullable=False, default=False)
    network_group_threshold = Column(Integer, nullable=True)           # cached_network_groups와 비교
    network_group_threshold_manual = Column(Boolean, nullable=False, default=False)
    service_threshold = Column(Integer, nullable=True)                 # cached_services와 비교
    service_threshold_manual = Column(Boolean, nullable=False, default=False)
    service_group_threshold = Column(Integer, nullable=True)           # cached_service_groups와 비교
    service_group_threshold_manual = Column(Boolean, nullable=False, default=False)
