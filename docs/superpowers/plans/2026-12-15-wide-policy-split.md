# 광대역 정책 대체 2차 — 객체 수 자동 조정·분할·영어 정책명 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 묶음마다 단일 IP → 분할(최대 5) → /24 → 자동 넓히기 순으로 객체 한도(500)에 맞추고, 정책명을 영어(`Analysis_<rule>_<Code>[_i]`)로 만든다.

**Architecture:** 기존 `app/services/wide_policy/` 파이프라인 유지. 묶음별 수동 B 옵션(`GroupOption`)을 프로젝트 단위 `Limits`로 바꾸고, 새 `split.py`가 묶음 하나를 1~k개 분할 정책으로 나눈다. 묶음표에 영어 `code`를 더한다.

**Tech Stack:** FastAPI, Python 3.13, pytest / React 19 + TS + Tailwind.

**Spec:** `docs/superpowers/specs/2026-12-14-wide-policy-replacement-design.md` — 9장(2차 변경)이 이번 범위. 5.6의 A/B 수동 선택, 5.7의 한글 정책명은 9장으로 대체됨.

## Global Constraints

- 결과 주소·서비스·존·앱은 원 정책 범위를 절대 넘지 않는다(기존 `clip`/`verify` 유지). 모든 범위 안 통신은 정확히 하나 이상의 결과 정책에 걸린다(누락 0)
- 객체 수 = 정책 1개의 `len(sources) + len(destinations)` (리터럴 개수, 이어진 IP는 범위 하나)
- 기본값: `max_objects=500`(2 이상, 100000 이하), `max_split=5`(1~20), `auto_widen=True`
- 단계 순서: prefix 32(단일 IP) → 24 → (auto_widen이면) 23, 22, …, 16. 각 단계에서 분할 수 1부터 `max_split`까지
- 정책명: `Analysis_<sanitized rule>_<code>`, 분할(k>1)이면 `_<i>`(1부터). 최대 63자, 중복 시 기존 `_n` 규칙
- 기준정책명 정리: 공백 → `_`, `[A-Za-z0-9_.-]` 밖 글자 → `-`
- code 형식 `^[A-Za-z0-9_-]{1,30}$`, 대소문자 무시 중복 금지. 예약 코드 `OtherWellKnown`, `RandomPorts`, `OtherApps`
- 기본 21개 묶음 코드(순서대로): 웹 `Web`, 프록시 `Proxy`, WAS `WAS`, DB `DB`, 원격접속 `RemoteAccess`, 파일공유 `FileShare`, 파일전송 `FileTransfer`, DNS `DNS`, 메일 `Mail`, 시간동기화 `NTP`, 모니터링 `Monitoring`, 로그수집 `LogCollection`, 인증·디렉터리 `Auth`, 윈도우관리 `WindowsMgmt`, DHCP `DHCP`, 메시지큐 `MessageQueue`, 검색·캐시 `SearchCache`, VPN `VPN`, 프린터 `Printer`, 음성·영상 `VoiceVideo`, 백업·스토리지 `Backup`
- 설명은 한글 유지, 분할이면 ` / 분할 i/k`를 통신 수 앞에 넣는다
- CLAUDE.md 규칙: `app.` 절대 임포트, 스키마 변경 없음, CPU 연산은 기존처럼 `CPU_EXECUTOR`(tasks.py가 이미 처리), 크기 기준(버튼 sm 28px·Input 32px·text-13/xs/11)

## Review Focus

1. 한 출발지 /24 덩어리가 혼자서 한도를 넘는 묶음 → 그 단계 실패 후 다음 단계로, 끝까지 안 되면 over_limit 표시(예외·무한루프 없음) — Task 2 테스트
2. 분할된 정책들 사이에 같은 통신이 빠지거나 다른 정책의 목적지가 섞이는 경우 — Task 2 성질 테스트(누락 0, 과허용 0, 각 정책 목적지 ⊆ 그 출발지들 통신의 목적지 축약)
3. 한도가 아주 작을 때(2)와 아주 클 때 — Task 2
4. 큰 묶음 성능(2만 통신·출발지 /24 2,000개) — Task 2 시간 테스트 10초 이내
5. code 없는 예전 저장 묶음표 → 읽을 때 채워짐, 저장(PUT)할 때는 code 필수 — Task 1

---

### Task 1: 묶음 영어 코드와 영어 정책명

**Files:**
- Modify: `backend/app/services/wide_policy/grouping.py`, `backend/app/services/wide_policy/builder.py` (이름 부분만), `backend/app/api/api_v1/endpoints/wide_policy.py` (service-groups 응답·검증에 code 포함)
- Modify: `frontend/src/components/pages/wide-policy/ServiceGroupsDialog.tsx`, `frontend/src/api/widePolicy.ts` (묶음 타입에 `code`)
- Test: `backend/tests/test_wide_policy_grouping.py`, `test_wide_policy_builder.py`, `test_wide_policy_api.py` (기존 한글 이름 단언 갱신)

**Interfaces:**
- Produces: 묶음 dict `{"name","code","services","applications"}`; 상수 `OTHER_WELL_KNOWN_CODE="OtherWellKnown"`, `RANDOM_PORTS_CODE="RandomPorts"`, `OTHER_APPS_CODE="OtherApps"`; `code_of(group_name: str, groups: list[dict]) -> str`; `sanitize_rule_name(name: str) -> str` (builder); `policy_base_name(rule_name: str, code: str) -> str` = `f"Analysis_{sanitize_rule_name(rule)}_{code}"`

- [ ] **Step 1: 실패 테스트**
  - `test_default_groups_have_codes`: 21개 code가 Global Constraints 목록과 같음
  - `test_validate_groups_requires_code` / `rejects_bad_code("웹")` / `rejects_duplicate_code_case_insensitive("web","Web")` / `rejects_reserved_code("RandomPorts")` → ValueError(한글 메시지)
  - `test_load_groups_fills_missing_code`: 저장값 `[{"name":"웹",...},{"name":"사내앱",...}]`(code 없음) → code `Web`, `Group2`
  - `test_candidate_name_english`: 기존 이름 테스트를 `Analysis_Wide_Rule_A_Web`, `Analysis_Wide_Rule_A_Auth`, `Analysis_Wide_Rule_A_OtherWellKnown` 등으로 갱신
  - `test_rule_name_sanitized`: rule `"광대역 정책#1"` → 이름이 `Analysis_` 로 시작하고 `[A-Za-z0-9_.-]`만 포함, 63자 이하
  - API: PUT service-groups에 code 없는 묶음 → 422, GET 기본 묶음 응답에 code 포함
- [ ] **Step 2: 실행해 실패 확인** — `cd backend && /Users/hoon/Code/firewall-analysis-tool/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_wide_policy_grouping.py tests/test_wide_policy_builder.py tests/test_wide_policy_api.py`
- [ ] **Step 3: 구현** — 위 Interfaces. `validate_groups`는 code 필수(PUT 경로); `load_groups`는 JSON을 읽은 뒤 code가 없는 항목만 기본 묶음 같은 이름의 code 또는 `Group<1부터 순번>`으로 채우고 검증. `_tail` 묶음(기타/랜덤/기타앱)의 code는 위 상수. 이름 길이·중복 규칙은 그대로.
- [ ] **Step 4: ServiceGroupsDialog** — 행마다 "영어 코드" 입력 칸(이름 다음), 안내 문구 "정책명에 쓰입니다 (영문·숫자·-·_)". 저장 시 code 전송.
- [ ] **Step 5: 전체 백엔드 테스트·`npx tsc -b --noEmit`·`npm run lint` 통과 확인 후 커밋**

### Task 2: 객체 한도에 맞춘 자동 축약·분할

**Files:**
- Create: `backend/app/services/wide_policy/split.py`
- Modify: `types.py` (`GroupOption` 삭제 → `Limits`; `Candidate`에 필드 추가), `aggregate.py` (`widen` 삭제), `builder.py`, `pipeline.py`, `tasks.py`, `export.py`, `endpoints/wide_policy.py` (`OptionsIn.group_options` → `limits`)
- Test: `backend/tests/test_wide_policy_split.py`(신규), 기존 `test_wide_policy_{aggregate,builder,pipeline,export,api}.py`의 widen/GroupOption 테스트를 새 동작으로 교체

**Interfaces:**
- Consumes: Task 1의 이름 함수
- Produces:
  - `Limits(max_objects: int = 500, max_split: int = 5, auto_widen: bool = True)` + `to_dict`/`from_dict`(없는 키는 기본값)
  - `Candidate` 끝에 기본값 있는 필드 추가: `prefix: int = 24`, `part: int = 1`, `parts: int = 1`, `over_limit: bool = False`. `widened = prefix < 24`
  - `split.plan_bucket(flows: list[Flow], scope: PolicyScope, limits: Limits) -> list[Part]`, `Part = NamedTuple(flows: list[Flow], sources: list[Range], destinations: list[Range], prefix: int, over_limit: bool)`
  - `build_candidates(flows, scope, groups, limits: Limits, vendor="paloalto")`
  - `run_pipeline(dedup, scope, groups, limits: Limits, log_period, vendor="paloalto")`
  - config 키 `limits` (기존 `group_options`는 읽지 않고 무시)
  - 결과 JSON 후보에 새 필드 포함(`to_dict`로 자동)

알고리즘(`plan_bucket`):
```
units = 출발지 IP의 /24 키로 묶은 통신 목록, 키 오름차순
levels = [32, 24] + ([23, 22, ..., 16] if auto_widen else [])
for prefix in levels:
    parts = greedy(units, prefix)      # 아래
    if parts is not None: return parts
return fallback(units, levels[-1])

greedy(units, prefix):
    cur = []; out = []
    for u in units:
        trial = cur + u
        if count(trial, prefix) <= max_objects: cur = trial; continue
        if not cur: return None              # 덩어리 하나가 혼자 초과
        out.append(cur); cur = u
        if count(cur, prefix) > max_objects: return None
        if len(out) >= max_split: return None
    out.append(cur)
    return [make_part(p, prefix, over=False) for p in out]

count(flows, prefix) = len(aggregate({src}, scope.src, prefix)) + len(aggregate({dst}, scope.dst, prefix))
fallback: units를 순서대로 max_split개(덩어리 수가 적으면 그 수) 거의 같은 덩어리 수로 나눔, over_limit = count > max_objects
```
`aggregate(ips, allowed, 32)`가 단일 IP(이어진 IP는 범위로 병합)를 돌려주는지 테스트로 확인하고 그대로 쓴다. 성능: 출발지/목적지 IP 집합을 누적 유지하고 `count`는 집합만 다시 축약한다.

- [ ] **Step 1: 실패 테스트** (`test_wide_policy_split.py`)
  - `test_small_bucket_stays_single_ips`: 통신 3건 → Part 1개, prefix 32, 출발지·목적지가 로그 IP 그대로
  - `test_splits_by_source_before_aggregating`: max_objects=4, 출발지 /24 3개 각 1 IP·목적지 각 1개 → prefix 32, Part 2개, 각 Part 목적지는 그 출발지 통신의 목적지만
  - `test_same_source_24_stays_in_one_part`: 같은 /24 출발지 2개가 다른 Part로 갈라지지 않음
  - `test_falls_back_to_24_when_split_exceeds_max`: max_split=1·단일 IP로 초과·/24면 맞는 입력 → prefix 24, Part 1개
  - `test_auto_widen_when_24_not_enough` / `test_no_widen_when_disabled`(auto_widen=False면 prefix 24에서 멈추고 over_limit)
  - `test_unit_alone_over_limit_moves_to_next_level`, `test_unreachable_marks_over_limit_and_caps_parts`(parts ≤ max_split, over_limit True, 예외 없음)
  - `test_property_split_no_missing_no_over`(random 시드 몇 개, 작은 max_objects): 모든 통신이 정확히 한 Part, 각 Part 주소 ⊆ scope, 로그 IP 포함
  - `test_large_bucket_performance`: 2만 통신·출발지 /24 2,000개, 10초 이내
  - builder: 분할 이름 `Analysis_R_Web_1`, `Analysis_R_Web_2`; 분할 없으면 접미사 없음; `part/parts/prefix/over_limit` 채워짐; `verify` 누락 0·과허용 0
  - export: 설명 `… / 분할 1/2 / 통신 N건`; 묶음 요약 시트 열 `축약 단계`(`단일 IP`·`/24`·`/20`)·`분할`(`1/2`)·`객체 한도 초과`(`예`/`아니오`) — `넓힘(B)` 열은 삭제
  - API: PUT options `limits` 검증(`max_objects` 1 → 422, `max_split` 0·21 → 422, 숫자 문자열 허용(isdecimal), `auto_widen` 비 bool → 422, 빠진 키 기본값)
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — 위 Interfaces와 알고리즘. 기존 widen 관련 테스트는 새 테스트로 교체(삭제 이유를 커밋 메시지에).
- [ ] **Step 4: 전체 백엔드 테스트 통과 확인 후 커밋**

### Task 3: 화면과 설명서

**Files:**
- Modify: `frontend/src/api/widePolicy.ts`(`GroupOption` → `Limits`, 후보 필드), `frontend/src/components/pages/WidePolicyDetailPage.tsx`(groupOptions 상태 → limits), `frontend/src/components/pages/wide-policy/GroupReview.tsx`, `frontend/src/docs/07-wide-policy.md`, `CLAUDE.md`(광대역 정책 대체 행의 "aggregate(주소 축약 A /24·B 단계 확대)" → 자동 축약·분할 설명)

**Interfaces:**
- Consumes: Task 2의 `limits` 옵션 키와 후보 필드

- [ ] **Step 1: GroupReview** — 표에서 "더 넓게(B)"·"목표 객체 수" 열 삭제, "축약"(`단일 IP`/`/24`/`/20 넓힘`)·"분할"(`1/2`, 분할 없으면 `-`) 열 추가, over_limit 행엔 `status-warn` 색 "객체 한도 초과" 표시. 표 위에 옵션 줄: "정책당 객체 한도" Input(number, 기본 500) · "최대 분할" Input(number, 1~20, 기본 5) · "필요하면 더 넓게" 스위치(기존 WidenSwitch 재사용). 다시 계산 흐름·dirty 판정은 기존과 같게 limits로.
- [ ] **Step 2: 설명서** — 07-wide-policy.md의 A/B 설명을 9장 순서(단일 IP → 분할 최대 5 → /24 → 더 넓게 → 초과 표시)와 영어 정책명·영어 코드로 교체. 기준정책보다 넓어지지 않는다는 문장 유지.
- [ ] **Step 3: `npx tsc -b --noEmit`, `npm run lint`, `npm run build` 통과 확인 후 커밋**
