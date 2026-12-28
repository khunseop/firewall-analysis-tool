# 데이터베이스 스키마 정의서 (Database Schema Documentation)

본 문서는 Firewall Analysis Tool에서 사용하는 모든 데이터베이스 테이블의 상세 명세와 관계를 정의합니다.

---

## 1. 장비 및 이력 관리

### `devices` Table (방화벽 장비)
관리 대상인 방화벽 장비 정보를 저장합니다.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, `NOT NULL` | 고유 식별자 |
| `name` | `VARCHAR` | `NOT NULL`, `UNIQUE` | 장비 명칭 |
| `ip_address` | `VARCHAR` | `NOT NULL`, `UNIQUE` | 장비 IP 주소 |
| `vendor` | `VARCHAR` | `NOT NULL` | 제조사 (paloalto, secui, ngf 등) |
| `username` | `VARCHAR` | `NOT NULL` | 접속 ID (NGF의 경우 클라이언트 ID) |
| `password` | `VARCHAR` | `NOT NULL` | Fernet 암호화된 비밀번호 |
| `description` | `VARCHAR` | `NULLABLE` | 장비 설명 |
| `ha_peer_ip` | `VARCHAR` | `NULLABLE` | HA 구성을 위한 상대 장비 IP (Palo Alto) |
| `use_ssh_for_last_hit_date` | `BOOLEAN` | `DEFAULT False` | 히트 수집 시 SSH 사용 여부 |
| `ssh_hit_command_mode` | `VARCHAR` | `NULLABLE` | SSH 히트 수집 명령 버전 (`vsys_all`, `vsys_name`). NULL이면 OS 버전으로 자동 판단 (동기화·미사용 NG 분석에 적용) |
| `ssh_hit_timeout` | `INTEGER` | `NULLABLE` | SSH 히트 수집 명령 응답 대기 시간(초, 30~21600). NULL이면 기본 3600초 (동기화에만 적용) |
| `collect_last_hit_date` | `BOOLEAN` | `DEFAULT False` | Last Hit Date 수집 활성화 여부 |
| `collect_nat_rules` | `BOOLEAN` | `DEFAULT False` | NAT 정책 수집 여부 (켠 장비만 동기화 때 `nat_rules` 갱신) |
| `group` | `VARCHAR` | `NULLABLE` | 장비 그룹 (예: 서울DC, 부산DR) |
| `model` | `VARCHAR` | `NULLABLE` | 장비 모델명 |
| `last_sync_at` | `DATETIME` | `NULLABLE` | 마지막 동기화 완료 시간 |
| `last_sync_status` | `VARCHAR` | `NULLABLE` | 동기화 상태 (in_progress, success, failure) |
| `last_sync_step` | `VARCHAR` | `NULLABLE` | 현재 진행 중인 동기화 단계 메시지 |
| `sync_requested_by_user_id` | `INTEGER` | `NULLABLE` | 현재/마지막 동기화를 요청한 사용자 ID (FK 제약 없는 스냅샷) |
| `sync_requested_by_username` | `VARCHAR` | `NULLABLE` | 위 사용자의 username 스냅샷 (표시용) |
| `cached_policies` | `INTEGER` | `DEFAULT 0` | 전체 정책 수 캐시 |
| `cached_active_policies` | `INTEGER` | `DEFAULT 0` | 활성 정책 수 캐시 |
| `cached_disabled_policies` | `INTEGER` | `DEFAULT 0` | 비활성 정책 수 캐시 |
| `cached_network_objects` | `INTEGER` | `DEFAULT 0` | 네트워크 객체 수 캐시 |
| `cached_network_groups` | `INTEGER` | `DEFAULT 0` | 네트워크 그룹 수 캐시 |
| `cached_services` | `INTEGER` | `DEFAULT 0` | 서비스 객체 수 캐시 |
| `cached_service_groups` | `INTEGER` | `DEFAULT 0` | 서비스 그룹 수 캐시 |
| `serial_number` | `VARCHAR` | `NULLABLE` | 시리얼 번호 |
| `os_name` | `VARCHAR` | `NULLABLE` | OS명 |
| `os_version` | `VARCHAR` | `NULLABLE` | OS버전 |
| `install_date` | `DATE` | `NULLABLE` | 도입일 |
| `location_region` | `VARCHAR` | `NULLABLE` | 설치 지역 |
| `location_building` | `VARCHAR` | `NULLABLE` | 설치동 |
| `location_floor` | `VARCHAR` | `NULLABLE` | 설치 층 (B1, 3F 등 혼합 표기 대응) |
| `location_room` | `VARCHAR` | `NULLABLE` | 설치 Room |
| `location_x` | `VARCHAR` | `NULLABLE` | 랙 좌표 X (혼합 표기 대응) |
| `location_y` | `VARCHAR` | `NULLABLE` | 랙 좌표 Y |
| `location_z` | `VARCHAR` | `NULLABLE` | 랙 좌표 Z |
| `policy_threshold` | `INTEGER` | `NULLABLE` | 정책 수 임계치 (수기 입력, `cached_policies`와 비교) |
| `network_object_threshold` | `INTEGER` | `NULLABLE` | 네트워크 객체 수 임계치 (수기 입력, `cached_network_objects + cached_network_groups`와 비교) |
| `service_threshold` | `INTEGER` | `NULLABLE` | 서비스 객체 수 임계치 (수기 입력, `cached_services + cached_service_groups`와 비교) |

### `change_logs` Table (변경 이력)
동기화 과정에서 탐지된 객체 및 정책의 변경 이력을 저장합니다.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, `NOT NULL` | 고유 식별자 |
| `timestamp` | `DATETIME` | `NOT NULL` | 로그 생성 시간 |
| `device_id` | `INTEGER` | `FOREIGN KEY (devices.id)` | 관련 장비 ID |
| `data_type` | `VARCHAR` | `NOT NULL` | 데이터 타입 (policies, network_objects 등) |
| `object_name` | `VARCHAR` | `NOT NULL` | 변경된 객체의 이름 |
| `action` | `VARCHAR` | `NOT NULL` | 동작 (created, updated, deleted) |
| `details` | `JSON` | `NULLABLE` | 변경 전/후 상세 데이터 |

---

## 1.1. 사용자 관리

### `users` Table (시스템 사용자)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, `NOT NULL` | 고유 식별자 |
| `username` | `VARCHAR` | `NOT NULL`, `UNIQUE` | 사용자명 |
| `email` | `VARCHAR` | `NOT NULL`, `UNIQUE` | 이메일 |
| `password_hash` | `VARCHAR` | `NOT NULL` | bcrypt 해시된 비밀번호 |
| `is_active` | `BOOLEAN` | `DEFAULT True` | 활성 사용자 여부 |
| `created_at` | `DATETIME` | `NOT NULL` | 계정 생성 시간 |
| `last_login_at` | `DATETIME` | `NULLABLE` | 마지막 로그인 시간 |

---

## 2. 정책 및 객체 테이블

### `network_objects` Table (네트워크 객체)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `device_id` | `INTEGER` | `FOREIGN KEY` | 장비 참조 |
| `name` | `VARCHAR` | `NOT NULL` | 객체명 |
| `ip_address` | `VARCHAR` | `NOT NULL` | 원시 주소 문자열 |
| `type` | `VARCHAR` | `NULLABLE` | 타입 (ip-netmask, ip-range, fqdn) |
| `ip_version` | `INTEGER` | `NULLABLE` | 4 (IPv4) 또는 6 (IPv6) |
| `ip_start` | `BIGINT` | `NULLABLE` | 숫자형 시작 IP |
| `ip_end` | `BIGINT` | `NULLABLE` | 숫자형 종료 IP |
| `description` | `VARCHAR` | `NULLABLE` | 객체 설명 |
| `zone` | `VARCHAR` | `NULLABLE` | SECUI NGF 객체 존(INT/EXT/DMZ/ANY). 다른 벤더는 NULL |
| `is_active` | `BOOLEAN` | `NOT NULL` | 현재 활성 상태 여부 |
| `last_seen_at` | `DATETIME` | `NOT NULL` | 마지막 확인 시간 |

### `network_groups` Table (네트워크 그룹)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `device_id` | `INTEGER` | `FOREIGN KEY` | 장비 참조 |
| `name` | `VARCHAR` | `NOT NULL` | 그룹명 |
| `members` | `VARCHAR` | `NULLABLE` | 멤버 리스트 (쉼표 구분) |
| `description` | `VARCHAR` | `NULLABLE` | 그룹 설명 |
| `is_active` | `BOOLEAN` | `NOT NULL` | 활성 상태 |
| `last_seen_at` | `DATETIME` | `NOT NULL` | 마지막 확인 시간 |

### `services` Table (서비스 객체)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `device_id` | `INTEGER` | `FOREIGN KEY` | 장비 참조 |
| `name` | `VARCHAR` | `NOT NULL` | 서비스명 |
| `protocol` | `VARCHAR` | `NULLABLE` | 프로토콜 (tcp, udp, icmp) |
| `port` | `VARCHAR` | `NULLABLE` | 원시 포트 정의 |
| `port_start` | `INTEGER` | `NULLABLE` | 시작 포트 (any=0) |
| `port_end` | `INTEGER` | `NULLABLE` | 종료 포트 (any=65535) |
| `description` | `VARCHAR` | `NULLABLE` | 서비스 설명 |
| `is_active` | `BOOLEAN` | `NOT NULL` | 활성 상태 |

### `service_groups` Table (서비스 그룹)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `device_id` | `INTEGER` | `FOREIGN KEY` | 장비 참조 |
| `name` | `VARCHAR` | `NOT NULL` | 그룹명 |
| `members` | `VARCHAR` | `NULLABLE` | 멤버 리스트 (쉼표 구분) |
| `description` | `VARCHAR` | `NULLABLE` | 그룹 설명 |
| `is_active` | `BOOLEAN` | `NOT NULL` | 활성 상태 |
| `last_seen_at` | `DATETIME` | `NOT NULL` | 마지막 확인 시간 |

### `policies` Table (보안 정책)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `device_id` | `INTEGER` | `FOREIGN KEY` | 장비 참조 |
| `vsys` | `VARCHAR` | `NULLABLE` | 가상 시스템명 |
| `seq` | `INTEGER` | `NULLABLE` | 정책 순번 |
| `rule_name` | `VARCHAR` | `NOT NULL` | 정책 이름 |
| `rule_id` | `VARCHAR` | `NULLABLE` | 장비의 정책 고유 ID (현재 NGF `fw_rule_id`만). 값이 있으면 동기화가 정책명 대신 이 값으로 정책을 짝짓는다 |
| `enable` | `BOOLEAN` | `NULLABLE` | 활성 여부 |
| `action` | `VARCHAR` | `NOT NULL` | 액션 (allow, deny) |
| `source` | `VARCHAR` | `NOT NULL` | 출발지 (정규화 문자열) |
| `destination` | `VARCHAR` | `NOT NULL` | 목적지 (정규화 문자열) |
| `service` | `VARCHAR` | `NOT NULL` | 서비스 (정규화 문자열) |
| `from_zone` | `VARCHAR` | `NULLABLE` | 출발지 존 (Palo Alto만 수집, 다른 벤더는 NULL) |
| `to_zone` | `VARCHAR` | `NULLABLE` | 목적지 존 (Palo Alto만 수집, 다른 벤더는 NULL) |
| `log_setting` | `VARCHAR` | `NULLABLE` | 로그 포워딩 프로파일 (Palo Alto만 수집, 다른 벤더는 NULL) |
| `last_hit_date` | `DATETIME` | `NULLABLE` | 최근 히트 일시 |
| `is_indexed` | `BOOLEAN` | `DEFAULT False` | 인덱싱 완료 여부 |

**Indexes**: `ix_policies_device_active (device_id, is_active)` — 정책 조회의 기본 필터 조합

---

### `nat_rules` Table (NAT 정책)
장비에서 수집한 NAT 정책입니다. 동기화 때마다 장비 단위로 통째로 바꾸며 변경 이력은 남기지 않습니다. 현재 Palo Alto(와 Mock)만 수집합니다. 장비 삭제 시 함께 삭제됩니다.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY`, `NOT NULL` | 고유 식별자 |
| `device_id` | `INTEGER` | `FOREIGN KEY (devices.id)`, `NOT NULL`, `INDEX` | 장비 ID |
| `vsys` | `VARCHAR` | `NULLABLE` | VSYS |
| `seq` | `INTEGER` | `NULLABLE` | VSYS 안 순서(1부터) |
| `rule_name` | `VARCHAR` | `NOT NULL` | 정책명 |
| `enable` | `BOOLEAN` | `NOT NULL` | 활성 여부 |
| `nat_type` | `VARCHAR` | `NULLABLE` | ipv4 / nat64 / nptv6 |
| `from_zone`, `to_zone` | `VARCHAR` | `NULLABLE` | 출발·도착 존(쉼표 구분) |
| `to_interface` | `VARCHAR` | `NULLABLE` | 나가는 인터페이스 |
| `source`, `destination` | `TEXT` | `NULLABLE` | 원래 출발지·목적지(쉼표 구분) |
| `service` | `VARCHAR` | `NULLABLE` | 서비스 |
| `src_translation_type` | `VARCHAR` | `NULLABLE` | 출발지 변환 방식(dynamic-ip-and-port / dynamic-ip / static-ip) |
| `src_translated` | `TEXT` | `NULLABLE` | 변환 주소 또는 `인터페이스 (IP)` |
| `bidirectional` | `BOOLEAN` | `NOT NULL` | 고정 IP 양방향 |
| `dst_translated_address`, `dst_translated_port` | `VARCHAR` | `NULLABLE` | 목적지 변환 주소·포트 |
| `description` | `TEXT` | `NULLABLE` | 설명 |
| `collected_at` | `DATETIME` | `NOT NULL` | 수집 시각 |

## 3. 고속 검색 인덱스 테이블

### `policy_address_members` Table (주소 인덱스)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `policy_id` | `INTEGER` | `FOREIGN KEY` | 정책 참조 |
| `direction` | `VARCHAR` | `NOT NULL` | 'source' 또는 'destination' |
| `token` | `VARCHAR` | `NULLABLE` | 원본 토큰 (빈 그룹용) |
| `token_type` | `VARCHAR` | `NULLABLE` | 'ipv4_range' 또는 'unknown' |
| `ip_start` | `BIGINT` | `NULLABLE` | 숫자형 시작 IP |
| `ip_end` | `BIGINT` | `NULLABLE` | 숫자형 종료 IP |

### `policy_service_members` Table (서비스 인덱스)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `policy_id` | `INTEGER` | `FOREIGN KEY` | 정책 참조 |
| `token` | `VARCHAR` | `NOT NULL` | 원본 토큰 |
| `protocol` | `VARCHAR` | `NULLABLE` | 프로토콜 |
| `port_start` | `INTEGER` | `NULLABLE` | 시작 포트 |
| `port_end` | `INTEGER` | `NULLABLE` | 종료 포트 |

---

## 4. 분석 및 시스템 로그

### `analysistasks` Table (분석 작업)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `device_id` | `INTEGER` | `FOREIGN KEY` | 장비 참조 |
| `task_type` | `ENUM` | `NOT NULL` | 분석 유형 (redundancy, unused, impact, unreferenced_objects, risky_ports, over_permissive, deletion_workflow, wide_policy_replacement 등 — 전체 목록은 `models/analysis.py`의 `AnalysisTaskType`) |
| `task_status` | `ENUM` | `NOT NULL` | 상태 (pending, in_progress, success, failure) |
| `created_at` | `DATETIME` | `NOT NULL` | 생성 시간 |
| `started_at` | `DATETIME` | `NULLABLE` | 분석 시작 시간 |
| `completed_at` | `DATETIME` | `NULLABLE` | 분석 완료 시간 |
| `error_message` | `VARCHAR` | `NULLABLE` | 실패 시 오류 메시지 |
| `requested_by_user_id` | `INTEGER` | `NULLABLE` | 이 분석을 요청한 사용자 ID (FK 제약 없는 스냅샷) |
| `requested_by_username` | `VARCHAR` | `NULLABLE` | 위 사용자의 username 스냅샷 (표시용) |
| `params` | `JSON` | `NULLABLE` | 실행 시점 파라미터 스냅샷 (예: `{"days": 90}`). 컬럼 추가 이전 실행분은 NULL("기록 없음") |
| `result_count` | `INTEGER` | `NULLABLE` | 결과 건수 (중복 정책은 세트 수, 영향도 분석은 이동 대상 수, 그 외는 결과 행 수). 성공했지만 결과가 저장되지 않은 실행은 0. 컬럼 추가 이전 실행분은 연결된 결과가 있는 것만 채우고 나머지는 NULL |
| `pipeline_task_id` | `INTEGER` | `NULLABLE` | 프로젝트형 분석 모듈 전용: 파이프라인 단계 번호(0~19). 그 외 타입은 항상 NULL |
| `analysis_project_id` | `INTEGER` | `FOREIGN KEY (analysis_projects.id), NULLABLE` | 프로젝트형 분석 모듈 전용: 소속 프로젝트 참조 (CASCADE). 그 외 타입은 항상 NULL |

### `analysis_results` Table (분석 결과)
- 실행(`analysistasks`)마다 새 행이 쌓여 이력으로 보존된다 (device_id+analysis_type 기준으로 덮어쓰지 않음).

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `device_id` | `INTEGER` | `FOREIGN KEY` | 장비 참조 |
| `analysis_type` | `VARCHAR` | `NOT NULL` | 분석 유형 |
| `task_id` | `INTEGER` | `FOREIGN KEY (analysistasks.id), NULLABLE` | 이 결과를 생성한 분석 실행 참조 (CASCADE, 컬럼 추가 이전 데이터 호환을 위해 nullable) |
| `result_data` | `JSON` | `NOT NULL` | 상세 결과 데이터 (JSON) |

### `redundancypolicysets` Table (중복 정책 분석 결과)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `task_id` | `INTEGER` | `FOREIGN KEY (analysistasks.id)` | 분석 작업 참조 (CASCADE) |
| `set_number` | `INTEGER` | `NOT NULL` | 중복 세트 번호 (같은 번호끼리 한 세트) |
| `type` | `ENUM` | `NOT NULL` | 정책 역할 (UPPER: 가리는 정책, LOWER: 가려지는 정책) |
| `policy_id` | `INTEGER` | `FOREIGN KEY (policies.id)` | 정책 참조 (CASCADE) |

### `notification_logs` Table (시스템 알림)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `timestamp` | `DATETIME` | `NOT NULL` | 발생 시간 |
| `title` | `VARCHAR` | `NOT NULL` | 제목 |
| `message` | `TEXT` | `NOT NULL` | 내용 |
| `type` | `VARCHAR` | `NOT NULL` | 타입 (info, error 등) |
| `category` | `VARCHAR` | `NULLABLE` | 카테고리 (sync, analysis) |

### `sync_histories` Table (동기화 이력)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `device_id` | `INTEGER` | `FOREIGN KEY (devices.id)` | 장비 참조 |
| `sync_at` | `DATETIME` | `NOT NULL` | 동기화 실행 시간 |
| `total_policies` | `INTEGER` | `NULLABLE` | 동기화 후 전체 정책 수 |
| `created_count` | `INTEGER` | `DEFAULT 0` | 신규 생성된 항목 수 |
| `updated_count` | `INTEGER` | `DEFAULT 0` | 수정된 항목 수 |
| `deleted_count` | `INTEGER` | `DEFAULT 0` | 삭제된 항목 수 |

### `export_tasks` Table (Devices 직접 추출 백그라운드 작업)
- Devices 페이지 "직접 추출"(단건/다건, 병합 포함) 요청을 백그라운드로 처리하기 위한 작업 상태 테이블. 진행 상태는 WebSocket(`export_task_status`)으로 브로드캐스트된다.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `device_ids` | `JSON` | `NOT NULL` | 대상 장비 ID 목록 (`list[int]`) |
| `export_type` | `VARCHAR` | `NOT NULL` | 추출 종류 (`policies`, `objects`, `hit_dates`) |
| `source` | `VARCHAR` | `NOT NULL, DEFAULT 'live'` | 데이터 출처 (`live`: 실시간 접속, `db`: 동기화된 DB 데이터) |
| `merge` | `BOOLEAN` | `NOT NULL, DEFAULT false` | 여러 장비 결과를 하나의 엑셀로 합칠지 여부 |
| `use_ssh` | `BOOLEAN` | `NOT NULL, DEFAULT false` | hit_dates 수집 시 SSH 사용 여부 |
| `ssh_command_mode` | `VARCHAR` | `NULLABLE` | hit_dates SSH 수집 시 Palo Alto 명령 버전 (`vsys_all`, `vsys_name`). NULL이면 OS 버전으로 자동 판단 |
| `timeout_seconds` | `INTEGER` | `NOT NULL, DEFAULT 600` | 장비당 수집 타임아웃 (최대 21600) |
| `status` | `VARCHAR` | `NOT NULL, DEFAULT 'pending'` | 상태 (`pending`, `in_progress`, `success`, `failure`) |
| `step` | `VARCHAR` | `NULLABLE` | 세부 진행 단계 텍스트 |
| `progress_current` | `INTEGER` | `NOT NULL, DEFAULT 0` | 처리 완료된 장비 수 |
| `progress_total` | `INTEGER` | `NOT NULL, DEFAULT 0` | 전체 장비 수 |
| `error_message` | `VARCHAR` | `NULLABLE` | 실패 시 오류 메시지 |
| `result_file_path` | `VARCHAR` | `NULLABLE` | 완료된 결과 엑셀 파일의 디스크 경로 |
| `result_filename` | `VARCHAR` | `NULLABLE` | 다운로드 시 사용할 파일명 |
| `requested_by_user_id` | `INTEGER` | `NULLABLE` | 요청자 ID (FK 제약 없는 스냅샷) |
| `requested_by_username` | `VARCHAR` | `NULLABLE` | 요청자 username 스냅샷 |
| `created_at` | `DATETIME` | `NOT NULL` | 생성 시간 |
| `started_at` | `DATETIME` | `NULLABLE` | 작업 시작 시간 |
| `completed_at` | `DATETIME` | `NULLABLE` | 작업 완료 시간 |

### `pending_policy_changes` Table (Policies 편집모드 대기중 변경사항)
- Policies 페이지 편집모드에서 만든 생성/수정/삭제/이동 작업을 영속 저장한다. **실제 장비나 `policies` 테이블에는 전혀 반영되지 않으며**, CLI 텍스트 생성(`/policy-builder/{device_id}/plan`)의 입력으로만 쓰인다.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `device_id` | `INTEGER` | `FOREIGN KEY (devices.id), NOT NULL` | 장비 참조 |
| `change_type` | `VARCHAR` | `NOT NULL` | 종류 (`create`, `new_object`, `modify`, `delete`, `move`) |
| `target_policy_id` | `INTEGER` | `FOREIGN KEY (policies.id), NULLABLE` | modify/delete/move 대상 기존 정책 (create/new_object는 NULL) |
| `client_key` | `VARCHAR` | `NOT NULL` | 프론트가 생성한 임시 식별자 |
| `payload` | `JSON` | `NOT NULL` | 종류별 상세 내용 (create=신규 정책 필드+배치 위치, modify=필드별 added/removed 토큰, move=목표 위치, delete/new_object=해당 스펙) |
| `created_by_user_id` | `INTEGER` | `FOREIGN KEY (users.id), NULLABLE` | 작성자 |
| `created_at` | `DATETIME` | `NOT NULL` | 생성 시간 |

---

## 5. 설정 및 스케줄

### `settings` Table (애플리케이션 설정)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `key` | `VARCHAR` | `PRIMARY KEY` | 설정 키 (예: sync_parallel_limit, notification_log_retention_days, risky_ports, policy_builder_defaults, change_summary_enabled/time, ip_acl_enabled, wide_policy_service_groups) |
| `value` | `VARCHAR` | `NOT NULL` | 설정 값 |

`ip_acl_enabled`는 일반 설정 API(`PUT /settings/{key}`)로 바꿀 수 없고, 잠김 방지 검사가 있는 `PUT /access-control`(관리자)로만 바꾼다.

`wide_policy_service_groups`는 광대역 정책 대체 모듈의 서비스 묶음표(JSON 배열). 값이 없으면 코드에 내장된 기본 묶음표를 쓴다.

### `ip_access_rules` Table (접속 IP 허용 목록)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `cidr` | `VARCHAR` | `NOT NULL, UNIQUE` | 정규화된 대역 (예: `10.1.2.3/32`, `10.1.0.0/16`, `2001:db8::/32`) |
| `description` | `VARCHAR` | | 설명 |
| `created_by` | `VARCHAR` | | 처음 등록한 계정 |
| `created_at` | `DATETIME` | `NOT NULL` | 처음 등록한 시각 (KST) |

`settings.ip_acl_enabled`가 `true`일 때만 적용. 저장할 때 목록 전체를 바꾸며, 그대로 남는 줄은 `created_by`/`created_at`을 유지한다.

### `sync_schedules` Table (동기화 스케줄)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `name` | `VARCHAR` | `NOT NULL` | 스케줄 이름 |
| `enabled` | `BOOLEAN` | `DEFAULT True` | 활성 여부 |
| `days_of_week` | `JSON` | `NOT NULL` | 실행 요일 [0-6] (0=월요일, APScheduler 규약) |
| `time` | `VARCHAR` | `NOT NULL` | 실행 시간 (HH:MM) |
| `device_ids` | `JSON` | `NOT NULL` | 대상 장비 ID 리스트 |
| `last_run_at` | `DATETIME` | | 마지막 실행 완료 시각 |
| `last_run_status` | `VARCHAR` | | `success` / `partial`(일부 장비 실패) / `failure` |
| `last_run_detail` | `JSON` | | 마지막 실행의 장비별 결과 `[{device_id, device_name, status, error}]` |

---

## 6. 프로젝트형 분석 모듈 (deletion_workflow 등)

> `analysis_projects`/`analysis_project_files`는 "프로젝트형" 분석 모듈(장비별로 프로젝트를
> 만들고 여러 단계를 순차 실행하는 방식 — 현재는 deletion_workflow, wide_policy_replacement)이 공유하는
> 데이터 계층이다. `module_type` 컬럼으로 어느 모듈의 프로젝트인지 구분한다. 파이프라인
> 실행 로직 자체(어떤 단계가 있고 각 단계가 무엇을 하는지)는 모듈마다 독립적이며 이
> 테이블에는 담기지 않는다 — 실행 상태 추적은 `analysistasks`(`AnalysisTask`,
> `task_type`=모듈 값, `pipeline_task_id`=단계 번호, `analysis_project_id`=소속
> 프로젝트)를 통해 이루어진다.

### `analysis_projects` Table
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `module_type` | `VARCHAR` | `NOT NULL, INDEX` | 소속 모듈 (`deletion_workflow`, `wide_policy_replacement`) |
| `device_id` | `INTEGER` | `FOREIGN KEY (devices.id)` | 장비 참조 |
| `name` | `VARCHAR` | `NOT NULL` | 프로젝트 이름 |
| `status` | `VARCHAR` | `DEFAULT 'draft'` | 상태 (draft, running, completed) |
| `memo` | `VARCHAR` | `NULLABLE` | 메모 |
| `reference_date` | `DATE` | `NULLABLE` | 기준일 |
| `created_at` | `DATETIME` | `NOT NULL` | 생성 시간 |
| `updated_at` | `DATETIME` | `NOT NULL` | 마지막 수정 시간 |

### `analysis_project_files` Table
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY` | 식별자 |
| `project_id` | `INTEGER` | `FOREIGN KEY (analysis_projects.id)` | 프로젝트 참조 (CASCADE) |
| `task_id` | `INTEGER` | `NOT NULL` | 모듈 내부 단계 번호 (모듈마다 의미가 다름) |
| `slot` | `VARCHAR` | `NOT NULL` | 파일 슬롯 (output_0, output_1, external_1, external_2) |
| `filename` | `VARCHAR` | `NOT NULL` | 파일명 |
| `file_data` | `BLOB` | `NOT NULL` | 파일 바이너리 데이터 |
| `created_at` | `DATETIME` | `NOT NULL` | 생성 시간 |
| `analysis_task_id` | `INTEGER` | `FOREIGN KEY (analysistasks.id), NULLABLE` | 이 파일을 생성한 실행(AnalysisTask) 참조 (SET NULL) |

> `(project_id, task_id, slot)` 조합이 UNIQUE 제약.
>
> `wide_policy_replacement`의 슬롯 규칙(`task_id`/`slot`): `0/config`(대상 정책·열 짝짓기·로그 기간·묶음 옵션 JSON), `1/input_csv`(올린 로그 CSV 원본), `2/dedup_cache`(중복 제거 결과 gzip JSON — CSV 해시·열 짝짓기가 같으면 다시 계산 때 재사용), `3/result_json`·`3/result_xlsx`(결과). 실행 단계는 하나라 `analysistasks.pipeline_task_id`는 쓰지 않는다. 스키마 변경 없음.
