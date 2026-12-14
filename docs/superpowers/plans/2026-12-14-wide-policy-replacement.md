# 광대역 정책 대체 분석정책 생성 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 스플렁크 로그 CSV를 받아, 광대역 정책 하나를 대체할 서비스별 분석정책 목록을 편집모드 붙여넣기 양식으로 만들어 주는 프로젝트형 분석 모듈.

**Architecture:** `app/services/wide_policy/` 아래에 순수 함수 단계(CSV 읽기 → 범위 판정 → 묶음 → 축약 → 후보 생성 → 검증 → 내보내기)를 두고, `tasks.py`가 백그라운드에서 `CPU_EXECUTOR`로 실행한다. 프로젝트/파일 저장은 기존 `analysis_projects`/`analysis_project_files`를 그대로 쓴다(스키마 변경 없음). 프론트는 프로젝트형 모듈로 등록하고 전용 단계 화면을 만든다.

**Tech Stack:** FastAPI, async SQLAlchemy, openpyxl(이미 사용 중), React 19 + TS + React Query.

**Spec:** `docs/superpowers/specs/2026-12-14-wide-policy-replacement-design.md`

## Global Constraints

- module_type 값: `wide_policy_replacement`. AnalysisTaskType: `WIDE_POLICY_REPLACEMENT = "wide_policy_replacement"`
- DB 스키마 변경 없음(Alembic 마이그레이션 만들지 않음). 실제 `backend/fat.db`는 건드리지 않는다 — 테스트는 메모리 SQLite(`sqlite+aiosqlite://`)
- 백그라운드 태스크는 자체 `SessionLocal()`, 계산은 `CPU_EXECUTOR`
- 결과 정책 양식 헤더(순서 고정): `정책명 액션 비활성화 출발지존 출발지 사용자 목적지존 목적지 서비스 애플리케이션 설명 log_end log_setting`
- 주소 리터럴: `a.b.c.d`, `a.b.c.d/nn`, `a.b.c.d-e.f.g.h` / 서비스 리터럴: `tcp/443`, `udp/53`, `tcp/1024-65535`, 또는 `application-default`
- 엑셀로 나가는 문자열은 `app.core.excel_safe.excel_safe` 통과
- IPv4만 다룬다. IPv6·파싱 실패 줄은 "읽지 못한 줄"로 집계(최대 200건 예시 보관)
- 프론트 크기 기준(CLAUDE.md): 버튼 28/32px, 탭 36px, 글자 13/12/11. 쿼리키는 `queryKeys.ts`만
- 커밋 메시지: 한국어 conventional, 끝에 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. push 하지 않음
- 백엔드 테스트: `cd backend && ../.venv/bin/python -m pytest -q --no-header -p no:cacheprovider -W ignore`

## Review Focus

1. **한 정책에 IP가 수천 개** — 엑셀 셀 한도(32,767자)를 넘으면 안 된다. 토큰 500개마다 정책명이 빈 "이어쓰기 행"으로 나눈다(편집모드 붙여넣기가 빈 정책명 행을 이전 정책 연속으로 읽음). → Task 6 테스트
2. **CP949·UTF-16·BOM CSV, 따옴표 안 쉼표** — 스플렁크/엑셀 저장 방식에 따라 다르다. `csv` 모듈 + `read_mis_csv`와 같은 인코딩 판정. → Task 1 테스트
3. **프로토콜 표기가 숫자(6/17)나 대문자** — `6`/`TCP`→tcp, `17`/`UDP`→udp, 그 외는 수동 확인 목록. → Task 1 테스트
4. **원 정책이 any 또는 서비스 application-default** — 범위 제한 없음/포트 대신 애플리케이션 묶음. → Task 2·3 테스트
5. **/24를 원 정책 범위로 잘랐더니 로그 IP가 없는 조각** — 버린다(객체만 늘림). → Task 4 테스트

---

## 파일 구조

```
backend/app/services/wide_policy/
  __init__.py
  types.py        # Flow, ColumnMapping, DedupResult, PolicyScope, GroupOption, Candidate, VerifyResult
  ipnum.py        # ip_to_int, int_to_ip, range_to_literal, literal_to_ranges, merge_ranges, clip
  csv_reader.py   # 인코딩 판정, 헤더/미리보기, 열 추정, 중복 제거
  scope.py        # 원 정책 범위 로드(async) + 통신 범위 판정(순수)
  grouping.py     # 기본 묶음표, 설정 로드, 통신→묶음 이름
  aggregate.py    # A(/24) 축약, B(단계적 확대), 포트 범위
  builder.py      # 묶음·존 조합별 후보 정책 생성
  verify.py       # 누락·과허용 검증
  export.py       # 붙여넣기 텍스트, 엑셀 4시트
  pipeline.py     # 순수 전체 실행 run_pipeline
  tasks.py        # 백그라운드 실행 + 파일 저장
backend/app/api/api_v1/endpoints/wide_policy.py
backend/tests/test_wide_policy_*.py
frontend/src/api/widePolicy.ts
frontend/src/components/pages/analysis-modules/widePolicyReplacement.ts
frontend/src/components/pages/WidePolicyDetailPage.tsx
frontend/src/components/pages/wide-policy/{TargetStep,CsvStep,GroupReview,ResultStep,ServiceGroupsDialog}.tsx
frontend/src/docs/07b-wide-policy.md
```

프로젝트 파일 저장 규칙(`analysis_project_files`, task_id / slot):
- `0 / config` — JSON: `{"policy_id": int, "mapping": {...}, "log_period": str, "group_options": {"<묶음키>": {"widen": bool, "target": int|null}}}`
- `1 / input_csv` — 업로드 원본
- `2 / dedup_cache` — gzip JSON: `{"csv_sha1": str, "mapping": {...}, "result": DedupResult}` (CSV·열 짝짓기가 같으면 재사용)
- `3 / result_json` — 화면용 결과 JSON
- `3 / result_xlsx` — 다운로드용 엑셀

---

### Task 1: 공용 타입·IP 유틸·CSV 읽기와 중복 제거

**Files:**
- Create: `backend/app/services/wide_policy/__init__.py`, `types.py`, `ipnum.py`, `csv_reader.py`
- Test: `backend/tests/test_wide_policy_csv.py`, `backend/tests/test_wide_policy_ipnum.py`

**Interfaces:**
- Produces (`types.py`, 모두 dataclass/NamedTuple, JSON 직렬화용 `to_dict`/`from_dict` 포함):
  - `Flow(NamedTuple)`: `src_zone: str, dst_zone: str, src_ip: int, dst_ip: int, protocol: str, dst_port: int, application: str` (없으면 `""`, icmp 등은 `dst_port=0`)
  - `ColumnMapping`: `src_ip, dst_ip, protocol, dst_port: str; src_zone, dst_zone, application, time: Optional[str] = None`
  - `DedupResult`: `flows: list[Flow]; other_protocol: list[Flow]; total_rows: int; bad_rows: int; bad_examples: list[tuple[int, str]]; time_min: Optional[str]; time_max: Optional[str]`
- Produces (`ipnum.py`): `ip_to_int(s) -> int` (ValueError), `int_to_ip(n) -> str`, `merge_ranges(list[tuple[int,int]]) -> list[tuple[int,int]]`, `clip(r: tuple[int,int], allowed: list[tuple[int,int]]) -> list[tuple[int,int]]`, `range_to_literal(start, end) -> str` (단일 IP / 정렬된 CIDR / `a-b`), `literal_to_ranges(token) -> list[tuple[int,int]]`
- Produces (`csv_reader.py`): `decode_csv(raw: bytes) -> str`, `preview(raw: bytes, n=5) -> tuple[list[str], list[list[str]]]`, `guess_mapping(header: list[str]) -> dict[str, Optional[str]]`, `dedup_flows(raw: bytes, mapping: ColumnMapping, use_zones: bool) -> DedupResult`

- [ ] **Step 1: 실패하는 테스트 작성**

```python
# test_wide_policy_ipnum.py
def test_range_to_literal_forms():
    assert range_to_literal(ip_to_int("10.1.1.7"), ip_to_int("10.1.1.7")) == "10.1.1.7"
    assert range_to_literal(ip_to_int("10.1.1.0"), ip_to_int("10.1.1.255")) == "10.1.1.0/24"
    assert range_to_literal(ip_to_int("10.1.1.10"), ip_to_int("10.1.1.50")) == "10.1.1.10-10.1.1.50"

def test_clip_returns_intersections_only():
    allowed = [(ip_to_int("10.1.1.10"), ip_to_int("10.1.1.50"))]
    assert clip((ip_to_int("10.1.1.0"), ip_to_int("10.1.1.255")), allowed) == allowed

def test_literal_roundtrip():
    assert literal_to_ranges("10.1.1.0/24") == [(ip_to_int("10.1.1.0"), ip_to_int("10.1.1.255"))]

# test_wide_policy_csv.py
CSV = 'src,dst,proto,dport,from,to\n10.1.1.1,10.2.2.2,6,443,trust,untrust\n10.1.1.1,10.2.2.2,TCP,443,trust,untrust\n10.1.1.1,10.2.2.2,17,53,trust,untrust\n10.1.1.1,10.2.2.2,1,0,trust,untrust\nfe80::1,10.2.2.2,tcp,22,trust,untrust\n'
M = ColumnMapping(src_ip="src", dst_ip="dst", protocol="proto", dst_port="dport", src_zone="from", dst_zone="to")

def test_dedup_normalizes_protocol_and_removes_duplicates():
    r = dedup_flows(CSV.encode(), M, use_zones=True)
    assert r.total_rows == 5
    assert sorted((f.protocol, f.dst_port) for f in r.flows) == [("tcp", 443), ("udp", 53)]
    assert len(r.other_protocol) == 1 and r.bad_rows == 1

def test_zones_ignored_when_use_zones_false():
    r = dedup_flows(CSV.encode(), M, use_zones=False)
    assert all(f.src_zone == "" and f.dst_zone == "" for f in r.flows)

def test_cp949_and_utf16_and_quoted_comma():
    text = 'src,dst,proto,dport,메모\n10.1.1.1,10.2.2.2,tcp,80,"가,나"\n'
    m = ColumnMapping(src_ip="src", dst_ip="dst", protocol="proto", dst_port="dport")
    for enc in ("cp949", "utf-16", "utf-8-sig"):
        assert len(dedup_flows(text.encode(enc), m, use_zones=False).flows) == 1

def test_guess_mapping_splunk_names():
    g = guess_mapping(["src_ip", "dest_ip", "transport", "dest_port", "src_zone", "dest_zone", "app", "_time"])
    assert g == {"src_ip": "src_ip", "dst_ip": "dest_ip", "protocol": "transport", "dst_port": "dest_port",
                 "src_zone": "src_zone", "dst_zone": "dest_zone", "application": "app", "time": "_time"}

def test_time_min_max_collected():
    text = 'src,dst,proto,dport,_time\n10.1.1.1,10.2.2.2,tcp,80,2026-11-01 00:00\n10.1.1.2,10.2.2.2,tcp,80,2026-11-30 23:00\n'
    m = ColumnMapping(src_ip="src", dst_ip="dst", protocol="proto", dst_port="dport", time="_time")
    r = dedup_flows(text.encode(), m, use_zones=False)
    assert (r.time_min, r.time_max) == ("2026-11-01 00:00", "2026-11-30 23:00")
```

- [ ] **Step 2: 실행해 실패 확인** — `pytest tests/test_wide_policy_csv.py tests/test_wide_policy_ipnum.py` → ImportError
- [ ] **Step 3: 구현** — 인코딩 판정은 `read_mis_csv`와 같은 순서(BOM이면 utf-16, 아니면 utf-8-sig → cp949, 둘 다 실패하면 utf-8 `errors="replace"`). `csv.reader`로 한 줄씩 읽어 `set`에 넣는다(DataFrame 쓰지 않음). 시간 값은 문자열 비교로 최소/최대. `guess_mapping` 후보 이름표: src_ip←{src_ip, src, source, src_addr}, dst_ip←{dest_ip, dst_ip, dst, dest, destination}, protocol←{transport, protocol, proto}, dst_port←{dest_port, dst_port, dport}, src_zone←{src_zone, from_zone, from}, dst_zone←{dest_zone, dst_zone, to_zone, to}, application←{app, application}, time←{_time, time, receive_time}. 대소문자 무시
- [ ] **Step 4: 통과 확인**
- [ ] **Step 5: 커밋** — `feat(wide-policy): 로그 CSV 읽기와 중복 제거`

---

### Task 2: 원 정책 범위 로드와 통신 범위 판정

**Files:**
- Create: `backend/app/services/wide_policy/scope.py`
- Test: `backend/tests/test_wide_policy_scope.py`

**Interfaces:**
- Consumes: `Flow`, `merge_ranges` (Task 1)
- Produces:
  - `PolicyScope` (types.py에 추가): `src: list[tuple[int,int]]; dst: list[tuple[int,int]]; services: dict[str, list[tuple[int,int]]]; service_any: bool; app_default: bool; applications: Optional[set[str]]` (None = any) `; from_zones: Optional[set[str]]; to_zones: Optional[set[str]]` (None = any 또는 NGF) `; unknown_tokens: list[str]; rule_name: str; user: str; log_setting: str`
  - `async def load_policy_scope(db: AsyncSession, policy_id: int, vendor: str) -> PolicyScope` — `policy_address_members`(token_type `ipv4_range`만 범위로, `unknown`은 `unknown_tokens`에), `policy_service_members`(`any`면 service_any, `proto_port`만 범위). `Policy.service`에 `application-default`가 있으면 app_default. 존은 `Policy.from_zone`/`to_zone` 쉼표 분리, `any`·빈 값·vendor가 `ngf`면 None. 애플리케이션은 `Policy.application` 쉼표 분리, `any`·빈 값이면 None
  - `def out_of_scope_reason(flow: Flow, scope: PolicyScope) -> Optional[str]` — 범위 안이면 None. 사유 문자열 고정: `"출발지 범위 밖"`, `"목적지 범위 밖"`, `"서비스 범위 밖"`, `"존 범위 밖"`, `"애플리케이션 범위 밖(그룹·필터 소속인지 확인 필요)"`. app_default면 서비스 판정은 건너뜀

- [ ] **Step 1: 실패하는 테스트 작성** — 메모리 DB에 Device·Policy·PolicyAddressMember·PolicyServiceMember 행을 넣는 `_scope(...)` 헬퍼(`test_duplicate_objects.py` 방식).

```python
def test_unknown_address_token_not_counted_as_allowed():
    s = _scope(src=[("10.0.0.0/8", "ipv4_range"), ("corp.example.com", "unknown")], dst=[("any", ...)], svc=[("tcp/1-65535",)])
    assert s.unknown_tokens == ["corp.example.com"]
    assert out_of_scope_reason(_flow(src="192.168.1.1"), s) == "출발지 범위 밖"

def test_any_policy_allows_everything():
    s = _scope_any()
    assert out_of_scope_reason(_flow(src="1.2.3.4", dst="5.6.7.8", proto="udp", port=9999), s) is None

def test_application_not_in_list_is_out_of_scope():
    s = _scope_any(application="ssl,web-browsing")
    assert out_of_scope_reason(_flow(app="ssh"), s).startswith("애플리케이션 범위 밖")
    assert out_of_scope_reason(_flow(app="ssl"), s) is None

def test_app_default_skips_port_check():
    s = _scope_any(service="application-default", application="ssl")
    assert s.app_default and out_of_scope_reason(_flow(app="ssl", port=8443), s) is None

def test_ngf_zones_are_ignored():
    s = _scope_any(vendor="ngf", from_zone="Z1", to_zone="Z2")
    assert s.from_zones is None and out_of_scope_reason(_flow(src_zone="X"), s) is None

def test_zone_mismatch_on_paloalto():
    s = _scope_any(from_zone="trust", to_zone="untrust")
    assert out_of_scope_reason(_flow(src_zone="dmz", dst_zone="untrust"), s) == "존 범위 밖"
    assert out_of_scope_reason(_flow(src_zone="", dst_zone=""), s) is None  # CSV에 존 열 없음
```

- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — 위 Interfaces대로. 범위 판정은 `bisect`로 병합된 범위 검색
- [ ] **Step 4: 통과 확인**
- [ ] **Step 5: 커밋** — `feat(wide-policy): 원 정책 허용 범위 판정`

---

### Task 3: 서비스 묶음

**Files:**
- Create: `backend/app/services/wide_policy/grouping.py`
- Test: `backend/tests/test_wide_policy_grouping.py`

**Interfaces:**
- Produces:
  - `SETTING_KEY = "wide_policy_service_groups"`
  - `DEFAULT_SERVICE_GROUPS: list[dict]` — 각 `{"name": str, "services": list[str], "applications": list[str]}`. 사용자 요청으로 넉넉히 준비한다(20개). 표기 `tcp/80,443`은 같은 프로토콜 여러 포트 약식 — 실제 데이터는 `["tcp/80","tcp/443"]`처럼 하나씩:

    | 묶음 | 서비스 | 애플리케이션 |
    |---|---|---|
    | 웹 | tcp/80,443,8000,8080,8443,8888,3000 | web-browsing, ssl |
    | 프록시 | tcp/3128,8081 | http-proxy |
    | WAS | tcp/7001,7002,8009,9043,9060,9443,4848 | |
    | DB | tcp/1433,1434,1521,1522,3306,5432,50000,27017,6379,9042 | mssql-db, oracle, mysql, postgres, mongodb, redis |
    | 원격접속 | tcp/22,23,3389,5900,5938 | ssh, telnet, ms-rdp, vnc, teamviewer |
    | 파일공유 | tcp/139,445,2049,111 · udp/137,138,2049,111 | ms-ds-smb, netbios-ss, netbios-ns, nfs |
    | 파일전송 | tcp/20,21,989,990 · udp/69 | ftp, tftp |
    | DNS | tcp/53 · udp/53 | dns |
    | 메일 | tcp/25,110,143,465,587,993,995 | smtp, pop3, imap |
    | 시간동기화 | udp/123 | ntp |
    | 모니터링 | tcp/161,10050,10051 · udp/161,162 | snmp, zabbix |
    | 로그수집 | tcp/514,6514,9997,8088 · udp/514 | syslog, splunk |
    | 인증·디렉터리 | tcp/49,88,389,464,636,3268,3269 · udp/88,464,1812,1813 | ldap, kerberos, radius, tacacs-plus |
    | 윈도우관리 | tcp/135,5985,5986 | msrpc, winrm |
    | DHCP | udp/67,68 | dhcp |
    | 메시지큐 | tcp/1883,5671,5672,8883,9092,61616 | amqp, kafka, mqtt |
    | 검색·캐시 | tcp/9200,9300,11211 | elasticsearch, memcached |
    | VPN | tcp/1194,1723 · udp/500,1194,4500 | ike, ipsec-esp-udp, openvpn, pptp |
    | 프린터 | tcp/515,631,9100 | lpd, ipp, jetdirect |
    | 음성·영상 | tcp/554,1935,5060,5061 · udp/5060 | sip, rtsp, rtmp |
    | 백업·스토리지 | tcp/1556,3260,10000,13724 | ndmp, netbackup, iscsi |
  - `OTHER_WELL_KNOWN = "기타 잘 알려진 포트"`, `RANDOM_PORTS = "랜덤 포트"`, `OTHER_APPS = "기타 애플리케이션"`
  - `def validate_groups(groups: list[dict]) -> list[dict]` — 이름 중복·빈 이름·잘못된 서비스 리터럴이면 ValueError(한국어 메시지), 같은 포트가 두 묶음에 있으면 ValueError
  - `async def load_groups(db) -> list[dict]` — 설정 없거나 깨졌으면 기본값
  - `def group_of(flow: Flow, groups: list[dict], by_application: bool) -> str`

- [ ] **Step 1: 실패하는 테스트**

```python
def test_known_port_goes_to_its_group():
    assert group_of(_flow(proto="tcp", port=443), DEFAULT_SERVICE_GROUPS, False) == "웹"
def test_unlisted_low_port_is_other_well_known():
    assert group_of(_flow(proto="tcp", port=873), DEFAULT_SERVICE_GROUPS, False) == "기타 잘 알려진 포트"
def test_high_unlisted_port_is_random():
    assert group_of(_flow(proto="tcp", port=40000), DEFAULT_SERVICE_GROUPS, False) == "랜덤 포트"
def test_listed_high_port_stays_in_group():
    assert group_of(_flow(proto="tcp", port=8443), DEFAULT_SERVICE_GROUPS, False) == "웹"
def test_by_application():
    assert group_of(_flow(app="ssl", port=9999), DEFAULT_SERVICE_GROUPS, True) == "웹"
    assert group_of(_flow(app="custom-app"), DEFAULT_SERVICE_GROUPS, True) == "기타 애플리케이션"
def test_validate_rejects_port_in_two_groups():
    with pytest.raises(ValueError):
        validate_groups([{"name": "A", "services": ["tcp/80"], "applications": []},
                         {"name": "B", "services": ["tcp/80"], "applications": []}])
def test_default_groups_are_valid():
    validate_groups(DEFAULT_SERVICE_GROUPS)
    assert len(DEFAULT_SERVICE_GROUPS) >= 20
```

- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — 경계: 1024 **이하**는 기타 잘 알려진 포트, 1024 **초과**는 랜덤 포트(스펙 5.4)
- [ ] **Step 4: 통과 확인**
- [ ] **Step 5: 커밋** — `feat(wide-policy): 서비스 묶음 분류`

---

### Task 4: 주소·포트 축약 (A 기본, B 선택)

**Files:**
- Create: `backend/app/services/wide_policy/aggregate.py`
- Test: `backend/tests/test_wide_policy_aggregate.py`

**Interfaces:**
- Consumes: `clip`, `merge_ranges`, `range_to_literal` (Task 1)
- Produces:
  - `def aggregate(ips: set[int], allowed: list[tuple[int,int]], prefix: int) -> list[tuple[int,int]]` — IP마다 `prefix` 블록을 만들고 `allowed`로 자른 뒤, **로그 IP가 하나도 없는 조각은 버리고** 병합. prefix=24이고 그 /24 안 IP가 1개면 그 IP 단일 범위로 둔다(스펙 5.6 A)
  - `def widen(src_ips, dst_ips, src_allowed, dst_allowed, target: Optional[int]) -> tuple[list, list]` — /24 결과에서 시작해 prefix를 23→16으로 하나씩 내리며, 매 단계 출발지·목적지 중 객체가 더 많은 쪽부터 넓힌다. `target`이 있으면 `len(src)+len(dst) <= target`이 되는 즉시 멈추고, 없으면 /16까지. allowed가 /0(any)이 아니면 각 단계도 `aggregate`(잘라내기 포함)를 쓴다
  - `def port_ranges(ports: set[int], allowed: list[tuple[int,int]], as_range: bool) -> list[tuple[int,int]]` — as_range=False면 포트별 단일, True(랜덤 포트 묶음)면 `(min, max)`를 allowed로 자르고 포트 없는 조각 버림. allowed가 빈 목록이면(서비스 any) `[(min, max)]`

- [ ] **Step 1: 실패하는 테스트**

```python
ANY = [(0, 2**32 - 1)]
def ip(s): return ip_to_int(s)

def test_a_merges_to_24_when_inside_any():
    assert aggregate({ip("10.1.1.1"), ip("10.1.1.9")}, ANY, 24) == [(ip("10.1.1.0"), ip("10.1.1.255"))]
def test_a_keeps_single_ip_alone():
    assert aggregate({ip("10.1.1.1")}, ANY, 24) == [(ip("10.1.1.1"), ip("10.1.1.1"))]
def test_a_clips_to_original_range():
    allowed = [(ip("10.1.1.10"), ip("10.1.1.50"))]
    assert aggregate({ip("10.1.1.11"), ip("10.1.1.20")}, allowed, 24) == allowed
def test_a_drops_clipped_piece_without_logged_ip():
    allowed = [(ip("10.1.1.0"), ip("10.1.1.9")), (ip("10.1.1.100"), ip("10.1.1.120"))]
    assert aggregate({ip("10.1.1.1"), ip("10.1.1.5")}, allowed, 24) == [(ip("10.1.1.0"), ip("10.1.1.9"))]
def test_b_stops_at_target():
    src = {ip(f"10.1.{i}.1") for i in range(8)} | {ip(f"10.1.{i}.2") for i in range(8)}
    s, d = widen(src, {ip("10.9.9.9")}, ANY, ANY, target=3)
    assert len(s) + len(d) <= 3
def test_b_never_exceeds_allowed():
    allowed = [(ip("10.1.0.0"), ip("10.1.3.255"))]
    s, _ = widen({ip("10.1.0.1"), ip("10.1.0.2"), ip("10.1.3.1"), ip("10.1.3.2")}, {ip("1.1.1.1")}, allowed, ANY, target=None)
    assert all(allowed[0][0] <= a and b <= allowed[0][1] for a, b in s)
def test_random_port_range_clipped():
    assert port_ranges({40000, 50000}, [(1024, 45000), (49000, 65535)], True) == [(40000, 45000), (49000, 50000)]
```

- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인**
- [ ] **Step 5: 커밋** — `feat(wide-policy): 주소·포트 축약(A /24, B 단계 확대)`

---

### Task 5: 후보 정책 생성과 검증

**Files:**
- Create: `backend/app/services/wide_policy/builder.py`, `verify.py`
- Test: `backend/tests/test_wide_policy_builder.py`

**Interfaces:**
- Consumes: Task 1~4 전부
- Produces:
  - `GroupOption` (types.py): `widen: bool = False; target: Optional[int] = None`
  - `Candidate` (types.py): `name: str; group: str; from_zone: str; to_zone: str; sources: list[str]; destinations: list[str]; services: list[str]; applications: list[str]; flow_count: int; src_before: int; dst_before: int; widened: bool; base_policy: str`
  - `def group_key(group: str, from_zone: str, to_zone: str) -> str` — `"웹|trust|untrust"` 형식, `group_options`의 키
  - `def build_candidates(flows: list[Flow], scope: PolicyScope, groups: list[dict], options: dict[str, GroupOption]) -> list[Candidate]`
    - 묶음 = `(group_of(...), 존 조합)`. 존: 통신의 존이 있으면 그 값, 없으면 원 정책 존(쉼표로 이은 문자열, None이면 `"any"`). NGF(from_zones None이고 통신 존 빈 값)는 빈 문자열
    - 주소: options의 widen이 False면 `aggregate(..., 24)`, True면 `widen(...)`
    - 서비스: `scope.app_default`면 `["application-default"]`. 아니면 프로토콜별 `port_ranges`(랜덤 포트 묶음만 as_range=True) → `tcp/443`, `tcp/1024-65535` 리터럴
    - 애플리케이션: `scope.applications`가 None이면 `["any"]`, 아니면 실제 찍힌 값 정렬
    - 분석정책명: `f"분석_{scope.rule_name}_{group}"`, 같은 이름이 둘 이상이면 `_1`, `_2`… (존 조합 순서). 공백·`·`은 `_`로 (예: `분석_Wide_Rule_A_인증_디렉터리`)
    - `Candidate`에 `base_policy: str`(= scope.rule_name)도 채운다
    - 순서: 묶음표 순서 → 기타 잘 알려진 포트 → 기타 애플리케이션 → 랜덤 포트, 같은 묶음 안은 존 이름순
  - `VerifyResult` (types.py): `missing: list[Flow]; over: list[tuple[str, str]]` (정책명, 사유)
  - `def verify(candidates: list[Candidate], flows: list[Flow], scope: PolicyScope) -> VerifyResult` — 리터럴을 `literal_to_ranges`로 되돌려 각 통신이 어느 후보에든 걸리는지, 각 후보의 주소·포트 범위가 scope 안인지, 존 문자열의 각 값이 scope 존 안인지(None이면 생략) 확인

- [ ] **Step 1: 실패하는 테스트**

```python
def test_one_candidate_per_group_and_zone_pair(): ...
    # 웹 2건(trust→untrust), DB 1건(trust→untrust), 웹 1건(dmz→untrust) → 후보 3개, 이름 "분석_Wide_Rule_A_웹_1", "분석_Wide_Rule_A_웹_2", "분석_Wide_Rule_A_DB", 모두 base_policy == "Wide_Rule_A"
def test_candidates_cover_all_flows_and_stay_in_scope():
    c = build_candidates(FLOWS, SCOPE, DEFAULT_SERVICE_GROUPS, {})
    v = verify(c, FLOWS, SCOPE)
    assert v.missing == [] and v.over == []
def test_verify_detects_over_permission():
    c = build_candidates(FLOWS, SCOPE, DEFAULT_SERVICE_GROUPS, {})
    c[0].sources = ["0.0.0.0/0"]
    assert verify(c, FLOWS, NARROW_SCOPE).over
def test_widen_option_applies_only_to_its_group():
    opts = {group_key("웹", "trust", "untrust"): GroupOption(widen=True, target=2)}
    c = build_candidates(MANY_WEB_FLOWS, SCOPE_ANY, DEFAULT_SERVICE_GROUPS, opts)
    web = next(x for x in c if x.group == "웹")
    assert web.widened and len(web.sources) + len(web.destinations) <= 2
def test_app_default_policy_uses_application_default_service():
    c = build_candidates([_flow(app="ssl", port=443)], SCOPE_APPDEFAULT_SSL, DEFAULT_SERVICE_GROUPS, {})
    assert c[0].services == ["application-default"] and c[0].applications == ["ssl"]
def test_ngf_candidate_has_empty_zones():
    c = build_candidates([_flow()], SCOPE_NGF, DEFAULT_SERVICE_GROUPS, {})
    assert (c[0].from_zone, c[0].to_zone) == ("", "")
```

- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인**
- [ ] **Step 5: 커밋** — `feat(wide-policy): 후보 정책 생성과 누락·과허용 검증`

---

### Task 6: 내보내기 (붙여넣기 텍스트, 엑셀)

**Files:**
- Create: `backend/app/services/wide_policy/export.py`
- Test: `backend/tests/test_wide_policy_export.py`

**Interfaces:**
- Consumes: `Candidate`, `VerifyResult`, `DedupResult`, `PolicyScope`
- Produces:
  - `PASTE_HEADER = ["정책명","액션","비활성화","출발지존","출발지","사용자","목적지존","목적지","서비스","애플리케이션","설명","log_end","log_setting"]`
  - `CHUNK = 500`
  - `def paste_rows(candidates, scope, log_period: str) -> list[list[str]]` — 정책당 첫 행: 정책명, `allow`, `""`, 존, 출발지(쉼표), scope.user, 존, 목적지, 서비스, 애플리케이션, 설명, `yes`, scope.log_setting. 설명 = `f"분석정책 / 기준정책: {base_policy} / 서비스: {group} / 로그 {log_period} / 통신 {flow_count}건"`(log_period가 비면 `로그 …` 부분 생략). 출발지·목적지·서비스 중 하나라도 CHUNK 초과면 초과분을 **정책명 빈 행**으로 이어서(그 행엔 다중값 열만 채움)
  - `def paste_text(rows) -> str` — 헤더 포함 탭 구분, 줄바꿈 `\n` (편집모드 열만)
  - 엑셀 `분석정책` 시트는 `PASTE_HEADER` 뒤에 `기준정책`, `서비스구분` 두 열을 더 붙인다(이어쓰기 행은 빈 값). 편집모드는 모르는 열을 무시하므로 시트를 통째로 복사해도 동작한다
  - `def build_excel(rows, candidates, flows, assignments: list[str], out_of_scope: list[tuple[Flow, str]], other_protocol: list[Flow], verify: VerifyResult) -> bytes` — 시트 4개: `분석정책`, `묶음 요약`(분석정책명·기준정책·묶음·존·통신 수·출발지 전→후·목적지 전→후·넓힘 여부), `통신-정책 대응`(출발지·목적지·프로토콜·포트·애플리케이션·정책명), `범위 밖·수동 확인`(통신 + 사유; 기타 프로토콜은 사유 "tcp/udp 외 프로토콜"; 검증 실패 항목도 여기). 행이 1,048,000을 넘는 시트는 잘라내고 마지막 행에 "이하 N건 생략" 표시

- [ ] **Step 1: 실패하는 테스트**

```python
def test_header_matches_edit_mode_parser():
    assert paste_text(paste_rows([C1], SCOPE, "")).split("\n")[0].split("\t") == PASTE_HEADER
def test_long_source_list_split_into_continuation_rows():
    c = replace(C1, sources=[f"10.0.{i // 256}.{i % 256}" for i in range(1200)])
    rows = paste_rows([c], SCOPE, "")
    assert [r[0] for r in rows] == [c.name, "", ""]
    assert all(len(r[4]) < 32767 for r in rows)
    assert sum(len(r[4].split(",")) for r in rows) == 1200
def test_description_includes_base_policy_service_period_count():
    d = paste_rows([C1], SCOPE, "2026-11-01~2026-11-30")[0][10]
    assert d == f"분석정책 / 기준정책: Wide_Rule_A / 서비스: 웹 / 로그 2026-11-01~2026-11-30 / 통신 {C1.flow_count}건"
def test_excel_policy_sheet_has_base_policy_and_group_columns():
    ws = openpyxl.load_workbook(io.BytesIO(build_excel(...)))["분석정책"]
    assert [c.value for c in ws[1]][-2:] == ["기준정책", "서비스구분"]
def test_excel_has_four_sheets():
    wb = openpyxl.load_workbook(io.BytesIO(build_excel(...)))
    assert wb.sheetnames == ["분석정책", "묶음 요약", "통신-정책 대응", "범위 밖·수동 확인"]
```

편집모드 파서와 실제로 맞는지는 Task 10 브라우저 확인에서 붙여넣어 본다.

- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — openpyxl write-only 워크북, 모든 셀 `excel_safe`
- [ ] **Step 4: 통과 확인**
- [ ] **Step 5: 커밋** — `feat(wide-policy): 편집모드 붙여넣기 양식·엑셀 내보내기`

---

### Task 7: 전체 실행과 백그라운드 태스크

**Files:**
- Create: `backend/app/services/wide_policy/pipeline.py`, `tasks.py`
- Modify: `backend/app/models/analysis.py` (AnalysisTaskType에 `WIDE_POLICY_REPLACEMENT = "wide_policy_replacement"`), `backend/app/crud/crud_analysis.py:126` (`PROJECT_MODULE_TASK_TYPES = {"deletion_workflow", "wide_policy_replacement"}`)
- Test: `backend/tests/test_wide_policy_pipeline.py`

**Interfaces:**
- Consumes: Task 1~6
- Produces:
  - `def run_pipeline(dedup: DedupResult, scope: PolicyScope, groups: list[dict], options: dict[str, GroupOption], log_period: str) -> dict` — 반환 JSON(화면용):
    ```
    {"summary": {"total_rows", "unique_flows", "in_scope", "out_of_scope", "other_protocol", "bad_rows", "time_min", "time_max", "policy_count", "object_count_before", "object_count_after"},
     "scope": {"rule_name", "unknown_tokens", "app_default", "applications", "zones_checked": bool},
     "candidates": [Candidate.to_dict() + {"key": group_key(...)}],
     "verify": {"missing_count", "over": [[name, reason]], "missing_examples": [... 최대 50]},
     "out_of_scope_examples": [[flow_dict, reason] 최대 200],
     "paste_text": str}
    ```
    그리고 엑셀 bytes를 함께 돌려주기 위해 실제 반환은 `tuple[dict, bytes]`
  - `async def run_wide_policy_task(analysis_task_id: int, project_id: int) -> None` — 자체 `SessionLocal()`. 순서: 상태 in_progress → config(0/config)·CSV(1/input_csv) 읽기(없으면 failure + 한국어 메시지) → `dedup_cache`의 csv_sha1·mapping이 같으면 재사용, 아니면 `CPU_EXECUTOR`에서 `dedup_flows` 후 캐시 저장 → `load_policy_scope` → `load_groups` → `CPU_EXECUTOR`에서 `run_pipeline` → `3/result_json`, `3/result_xlsx` 저장(analysis_task_id 기록) → 프로젝트 상태 `completed` → 태스크 success. 예외 시 failure와 메시지. 프로젝트별 `asyncio.Lock`(deletion_workflow/tasks.py 패턴). 진행률은 단계별 10/40/60/90/100

- [ ] **Step 1: 실패하는 테스트**

```python
def test_pipeline_end_to_end_numbers():
    result, xlsx = run_pipeline(DEDUP_FIXTURE, SCOPE_FIXTURE, DEFAULT_SERVICE_GROUPS, {}, "")
    assert result["summary"]["unique_flows"] == 6 and result["summary"]["out_of_scope"] == 1
    assert result["verify"]["missing_count"] == 0 and result["verify"]["over"] == []
    assert result["paste_text"].startswith("정책명\t")
    assert xlsx[:2] == b"PK"

def test_task_runs_against_memory_db(monkeypatch):
    # 메모리 DB에 Device/Policy/멤버/AnalysisProject/파일(config, input_csv)/AnalysisTask 생성
    # app.services.wide_policy.tasks.SessionLocal 을 테스트 세션메이커로 바꾸고 run_wide_policy_task 실행
    # → result_json, result_xlsx 파일 존재, AnalysisTask.task_status == "success", project.status == "completed"
def test_task_reuses_dedup_cache(monkeypatch):
    # 같은 CSV로 두 번 실행 시 dedup_flows 호출 1회 (monkeypatch 카운터)
def test_task_fails_cleanly_without_csv():
    # input_csv 없으면 task_status == "failure", 메시지 "로그 CSV를 먼저 올려 주세요."
```

- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인 + 전체 백엔드 테스트 실행(기존 445+α 모두 통과)**
- [ ] **Step 5: 커밋** — `feat(wide-policy): 분석 파이프라인과 백그라운드 실행`

---

### Task 8: API

**Files:**
- Create: `backend/app/api/api_v1/endpoints/wide_policy.py`
- Modify: `backend/app/api/api_v1/api.py` (`include_router(wide_policy.router, prefix="/wide-policy", tags=["wide-policy"], dependencies=_auth)`)
- Test: `backend/tests/test_wide_policy_api.py` (httpx `AsyncClient` + `ASGITransport`, `get_db` 오버라이드 — 기존 API 테스트 방식이 있으면 그대로)

**Interfaces (모두 `/api/v1/wide-policy` 아래, 프로젝트 module_type이 다르면 400):**
- `GET /projects/{id}` → `{"config": {...}, "csv": {"filename", "size"} | null, "header": [...] | null, "has_result": bool, "running_task_id": int | null}`
- `GET /projects/{id}/policies?q=` → 해당 장비 정책 검색(이름 부분일치, 최대 50) `[{"id","rule_name","seq","source","destination","service","application"}]`
- `PUT /projects/{id}/target` body `{"policy_id": int}` → 정책이 프로젝트 장비 소속인지 확인, config 저장, `{"rule_name", "unknown_tokens", "app_default", "applications", "zones_checked"}` 반환
- `POST /projects/{id}/csv` (multipart `file`) → 200MB 넘으면 413 "200MB 이하 파일만 올릴 수 있습니다." / 저장 후 `{"header", "rows"(5줄), "guess"}`; 기존 dedup_cache 삭제
- `PUT /projects/{id}/options` body `{"mapping": {...}, "log_period": str, "group_options": {...}}` → 필수 열(src_ip, dst_ip, protocol, dst_port)이 비었거나 헤더에 없으면 422. 원 정책에 애플리케이션이 지정돼 있는데 application 열이 없으면 422 "원 정책에 애플리케이션이 지정돼 있어 애플리케이션 열이 필요합니다."
- `POST /projects/{id}/run` → AnalysisTask(PENDING, task_type WIDE_POLICY_REPLACEMENT) 생성 후 `BackgroundTasks`로 `run_wide_policy_task`, `{"analysis_task_id"}`. 실행 중이면 409
- `GET /projects/{id}/result` → result_json 그대로(없으면 404)
- `GET /projects/{id}/download` → xlsx (`<프로젝트명>_분석정책.xlsx`, 기존 다운로드 헤더 방식 재사용)
- `GET /service-groups` / `PUT /service-groups` body `list[dict]` → `validate_groups` 실패 시 422(메시지 그대로), 저장 시 활동 로그 기록(`log_activity`, 기존 설정 변경과 같은 방식)

- [ ] **Step 1: 실패하는 테스트** — target 저장(다른 장비 정책이면 404), CSV 업로드 후 guess 반환, 애플리케이션 열 누락 422, 묶음표 잘못된 값 422, run → 태스크 생성(백그라운드 함수는 monkeypatch로 기록만)
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인 + 전체 백엔드 테스트**
- [ ] **Step 5: 커밋** — `feat(wide-policy): API 추가`

---

### Task 9: 프론트 화면

**Files:**
- Create: `frontend/src/api/widePolicy.ts`, `frontend/src/components/pages/analysis-modules/widePolicyReplacement.ts`, `frontend/src/components/pages/WidePolicyDetailPage.tsx`, `frontend/src/components/pages/wide-policy/{TargetStep,CsvStep,GroupReview,ResultStep,ServiceGroupsDialog}.tsx`
- Modify: `frontend/src/components/pages/analysis-modules/index.ts`(레지스트리 등록), `frontend/src/App.tsx`(`analysis/projects/wide_policy_replacement/:id` 라우트, lazy), `frontend/src/api/queryKeys.ts`(`widePolicyProject(id)`, `widePolicyResult(id)`, `widePolicyServiceGroups`)

**Interfaces:**
- Consumes: Task 8 API, 기존 `getAnalysisTaskDetail(taskId)`(폴링, 2초), `downloadBlob`, `notify`
- 모듈 등록: `{kind: 'project', type: 'wide_policy_replacement', label: '광대역 정책 대체', icon: Split(lucide), description: '광대역 정책의 로그로 서비스별 분석정책을 만들어 광대역 정책을 미사용으로 만듭니다.'}`

화면(한 페이지, 위에서 아래로 단계 카드. 앞 단계가 끝나야 다음 카드가 열림):

```
← 분석 / 광대역 정책 대체
[프로젝트명]                                              [묶음표 편집]
① 대상 정책     [정책 검색 ▾ Wide_Rule_A]  출발지 any · 목적지 10.0.0.0/8 · 서비스 any
                ⚠ 확인 불가 값 2개(corp.example.com, EDL-x) — 이 값으로 들어온 통신은 '범위 밖'으로 분류됩니다
② 로그 CSV      [파일 선택] logs.csv (82MB)
                열 짝짓기: 출발지 IP [src_ip▾] 목적지 IP [dest_ip▾] 프로토콜 [transport▾] 목적지 포트 [dest_port▾]
                           출발지존 [—▾] 목적지존 [—▾] 애플리케이션 [—▾] 시간 [_time▾]   (NGF는 존 칸 숨김)
                로그 기간 [2026-11-01~2026-11-30]  (시간 열이 있으면 실행 후 자동 채움)
                                                                       [분석 실행]
③ 묶음 검토     요약: 원본 1,204,331줄 → 고유 통신 18,220 · 범위 밖 41 · 정책 9개 · 객체 3,410 → 612
                기준정책: Wide_Rule_A (rule 순번 N)
                표: 분석정책명 | 서비스구분 | 존 | 통신 수 | 출발지 전→후 | 목적지 전→후 | 더 넓게(B) [스위치] | 목표 객체 수 [입력]
                                                                       [다시 계산]
④ 결과          ✔ 누락 0건  ✔ 과허용 0건   (실패 시 빨간 경고 + 목록)
                [붙여넣기 텍스트 복사]  [엑셀 받기]
                안내: 편집모드에서 '새 정책 붙여넣기'에 넣고, 배치 위치를 Wide_Rule_A 바로 위로 지정하세요
```

- B 스위치·목표 수 변경은 options 저장 후 `다시 계산`(= run)으로 반영. 묶음 키는 결과의 `candidates[].key`
- 묶음표 편집 대화상자: 묶음별 이름·서비스(쉼표)·애플리케이션(쉼표) 입력 행 추가/삭제, 저장 시 422 메시지를 그대로 표시, "기본값으로 되돌리기"
- 실행 중이면 ③④ 대신 진행률 막대

- [ ] **Step 1: 구현** (프론트에는 테스트 러너가 없음 — 타입·린트·빌드로 검증)
- [ ] **Step 2: 확인** — `cd frontend && npx tsc -b --noEmit && npm run lint && npm run build` 모두 통과
- [ ] **Step 3: 커밋** — `feat(wide-policy): 광대역 정책 대체 화면`

---

### Task 10: 문서와 실제 동작 확인

**Files:**
- Create: `frontend/src/docs/07b-wide-policy.md` (사용 순서, 스플렁크 검색 예시 `index=pan_traffic rule="Wide_Rule_A" | stats count by src_ip dest_ip transport dest_port src_zone dest_zone app | fields - count`, 결과 해석, 한계: negate 미지원·애플리케이션 그룹 미해석·NGF 존 미사용)
- Modify: `CLAUDE.md` (서브시스템 표에 "광대역 정책 대체" 행), `docs/DATABASE.md` (settings 키 `wide_policy_service_groups`, analysis_project_files 슬롯 규칙)

- [ ] **Step 1: 문서 작성**
- [ ] **Step 2: 실제 동작 확인** — 이 PC의 `backend/fat.db`를 **스크래치 폴더에 복사**해 별도 포트(8766)로 워크트리 서버를 띄우고, Playwright로: 프로젝트 생성 → Palo Alto 시험 장비의 정책 선택 → 합성 CSV(만 줄, 존·애플리케이션 포함) 업로드 → 실행 → 결과 검증 0/0 → 붙여넣기 텍스트를 편집모드 "새 정책 붙여넣기"에 넣어 정책 수가 같은지 확인 → 묶음 하나 B 켜고 다시 계산 → 객체 수 감소 확인. 사용자의 8000번 서버·실제 DB는 건드리지 않는다
- [ ] **Step 3: 전체 확인** — 백엔드 전체 테스트, `tsc`, `lint`, `build` 통과
- [ ] **Step 4: 커밋** — `docs(wide-policy): 사용 안내와 구조 문서`
