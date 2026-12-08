# 정책 비교(Policy Compare) 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 같은 장비의 정책 A 1개와 B 1개 이상(대기 중 신규·수정 포함)을 필드별로 비교해 A에만 / 공통 / B에만을 이름·실제 범위 두 기준으로 보여준다.

**Architecture:** 비교 대상은 편집모드 그리드와 같은 `build_full_order` 결과(대기 변경 반영)에서 id로 고른다(양수=기존 정책, 음수=대기 신규). 각 정책의 출발지·목적지·서비스 텍스트를 편집모드가 쓰는 `resolve_virtual_policies`(색인과 같은 resolver, 대기 신규 객체 포함)로 범위로 풀고, 순수 함수 모듈 `policy_compare.py`가 집합·범위 차이를 계산한다. 프론트는 그리드 다중 선택 → 비교 다이얼로그.

**Tech Stack:** FastAPI, SQLAlchemy async, pytest(aiosqlite in-memory), React 19, TanStack Query, Tailwind.

**Spec:** `docs/superpowers/specs/2026-12-09-policy-compare-design.md`

## Global Constraints

- 판정·경고·요약 점수 없음. 빨강/초록 등 좋고 나쁨으로 읽히는 색 금지(A/B 구분 색만).
- 같은 장비의 정책끼리만 비교. A 1개, B 1개 이상, B 최대 50개.
- 출발지×목적지 조합은 따지지 않고 필드별 비교(화면에 한 줄 안내).
- 백엔드 임포트는 `app.` 절대 경로. 프론트 쿼리키는 `queryKeys.ts` 팩토리만.
- 코드 파일 1000줄 이하.

## Review Focus

- `any`가 한쪽에만 있을 때: 범위는 A=전체, B=일부 → B 범위는 모두 공통, A에만 = 나머지 전체.
- 범위로 못 푸는 항목(FQDN·IPv6·미해석 그룹): 범위 비교에서 빠지고 `unresolved`로 따로 표시, 이름 비교에는 그대로 포함.
- 대기 수정(modify) 정책: 수정 내용이 반영된 값으로 비교되어야 함.
- B 여러 개에서 같은 차이가 여러 정책에서 오면 출처가 모두 나와야 함.
- 서비스 프로토콜: tcp 80과 udp 80은 다른 범위.

---

### Task 1: 순수 비교 함수

**Files:**
- Create: `backend/app/services/policy_compare.py`
- Test: `backend/tests/test_policy_compare.py`

**Interfaces:**
- Produces:
  - `split_values(text: str | None) -> list[str]` — 콤마 분리·trim·빈값 제거, 순서 유지·중복 제거
  - `diff_values(a: list[str], b_by_policy: dict[int, list[str]]) -> dict` →
    `{"only_a": [str], "common": [{"value", "sources": [int]}], "only_b": [{"value", "sources": [int]}]}`
  - `diff_ranges(a: list[tuple[int,int]], b_by_policy: dict[int, list[tuple[int,int]]]) -> dict` →
    `{"only_a": [(s,e)], "common": [{"range": (s,e), "sources": [int]}], "only_b": [{"range": (s,e), "sources": [int]}]}`
    (구간 경계로 쪼개 각 조각의 출처 집합을 구한 뒤, 출처가 같은 인접 조각을 합친다)
  - `format_ip_range(s: int, e: int) -> str` — 단일 IP / 정렬된 CIDR / `a-b`, 전체 범위는 `any`
  - `format_port_range(proto: str, s: int, e: int) -> str` — `tcp/443`, `udp/1000-2000`, 전체 포트는 `tcp/any`

- [ ] **Step 1: 실패 테스트**

```python
def test_split_values(): assert split_values(" a, b ,a,,") == ["a", "b"]
def test_diff_values():
    r = diff_values(["h1", "h2"], {10: ["h2", "h3"], 11: ["h3"]})
    assert r["only_a"] == ["h1"]
    assert r["common"] == [{"value": "h2", "sources": [10]}]
    assert r["only_b"] == [{"value": "h3", "sources": [10, 11]}]
def test_diff_ranges_any_vs_part():
    r = diff_ranges([(0, 4294967295)], {10: [(167837952, 167838207)]})   # any vs 10.1.1.0/24
    assert r["common"] == [{"range": (167837952, 167838207), "sources": [10]}]
    assert r["only_a"] == [(0, 167837951), (167838208, 4294967295)] and r["only_b"] == []
def test_diff_ranges_sources_split():
    r = diff_ranges([(10, 20)], {1: [(15, 30)], 2: [(25, 40)]})
    assert r["common"] == [{"range": (15, 20), "sources": [1]}]
    assert r["only_b"] == [{"range": (21, 24), "sources": [1]}, {"range": (25, 30), "sources": [1, 2]}, {"range": (31, 40), "sources": [2]}]
    assert r["only_a"] == [(10, 14)]
def test_format_ip_range():
    assert format_ip_range(167837957, 167837957) == "10.1.1.5"
    assert format_ip_range(167837952, 167838207) == "10.1.1.0/24"
    assert format_ip_range(167837957, 167837960) == "10.1.1.5-10.1.1.8"
    assert format_ip_range(0, 4294967295) == "any"
def test_format_port_range():
    assert format_port_range("tcp", 443, 443) == "tcp/443"
    assert format_port_range("udp", 0, 65535) == "udp/any"
```

- [ ] **Step 2:** `cd backend && ../.venv/bin/python -m pytest tests/test_policy_compare.py -q` → Expected: ImportError
- [ ] **Step 3:** 구현 (외부 의존 없음, 표준 `ipaddress` 사용 가능)
- [ ] **Step 4:** 같은 명령 → Expected: 6 passed
- [ ] **Step 5:** 커밋 `feat: 정책 비교 순수 함수(값·범위 차이)`

### Task 2: 비교 서비스 + 엔드포인트

**Files:**
- Modify: `backend/app/services/policy_compare.py` (비동기 진입점 추가)
- Create: `backend/app/schemas/policy_compare.py`, 그리고 `app/schemas/__init__.py`에 export
- Modify: `backend/app/api/api_v1/endpoints/policy_builder.py` (라우트 추가 — Palo Alto 제한 **없이** 장비 존재만 확인)
- Test: `backend/tests/test_policy_compare_service.py`

**Interfaces:**
- Consumes: Task 1 함수, `insertion_analyzer.build_full_order`, `virtual_policy.resolve_virtual_policies`, `schemas.NewPolicyRow`, `schemas.NewObjectSpec`(대기 `object` 변경 payload — `endpoints/policy_builder.py:226` 방식)
- Produces:
  - `async def compare_policies(db, device_id: int, a_id: int, b_ids: list[int]) -> dict`
    - 없는 id → `ValueError("정책을 찾을 수 없습니다: {id}")`, A가 B에 포함 → `ValueError`
    - 반환: `{"a": PolicyRef, "b": [PolicyRef], "fields": [FieldDiff]}`
    - `PolicyRef = {"id", "rule_name", "seq", "pending_status"}`
    - `FieldDiff = {"field", "label", "same": bool, "names": diff_values결과, "ranges": None | {"only_a": [str], "common": [{"value", "sources"}], "only_b": [{"value", "sources"}], "unresolved_a": [str], "unresolved_b": [{"value", "sources"}]}}`
    - 필드 순서/라벨: source 출발지, destination 목적지, service 서비스, application 애플리케이션, user 사용자, from_zone 출발 존, to_zone 목적 존, action 액션. ranges는 source/destination/service만.
    - 서비스 범위는 프로토콜별로 `diff_ranges`를 따로 돌린다. 서비스 `any`(protocol any)는 tcp·udp 전체 범위로 펼친다.
    - `same` = names와 ranges 모두 only_a·only_b가 비어 있음
  - `POST /policy-builder/{device_id}/compare` body `{"a_id": int, "b_ids": [int]}` → 위 dict. ValueError → 400, B 0개/50개 초과 → 422.

- [ ] **Step 1: 실패 테스트** — in-memory DB(기존 `test_policy_search_operators.py`의 `_search` 패턴)에 장비 1, 주소 객체 `h1=10.1.1.5`, `h2=10.1.1.6`, 그룹 `g=[h1,h2]`, 정책 A(source=`g`, destination=`any`, service=`tcp-443`(서비스 객체 tcp/443), application=`any`), 기존 정책 B1(source=`h1`), 대기 create B2(source=`h3`, `h3`은 대기 object 변경 `10.9.9.9`)를 넣고:

```python
r = await compare_policies(db, 1, a_id=A, b_ids=[B1, -B2_change_id])
src = next(f for f in r["fields"] if f["field"] == "source")
assert src["names"]["only_a"] == ["g"]
assert {x["value"] for x in src["names"]["only_b"]} == {"h1", "h3"}
assert src["ranges"]["common"] == [{"value": "10.1.1.5", "sources": [B1]}]
assert src["ranges"]["only_a"] == ["10.1.1.6"]
assert src["ranges"]["only_b"] == [{"value": "10.9.9.9", "sources": [-B2_change_id]}]
assert next(f for f in r["fields"] if f["field"] == "destination")["same"] is False  # B 쪽 destination 비어 있음
```
  추가 테스트: 대기 modify(source에 `h2` 추가)한 B1 → `10.1.1.6`이 common으로 이동 / 없는 id → ValueError / FQDN 객체는 `unresolved_*`로.

- [ ] **Step 2:** 실행 → Expected: ImportError
- [ ] **Step 3:** 구현. 정책 dict(item) → `NewPolicyRow(row_index=i, rule_name, source, destination, service)` 로 `resolve_virtual_policies`에 한 번에 넣어 멤버를 얻는다(A·B 모두 같은 경로 — 기존 정책도 텍스트로부터 재계산해 modify 반영). `token_type`이 범위가 아니거나 ip_start가 None인 멤버의 token은 unresolved.
- [ ] **Step 4:** 실행 → Expected: 전부 통과, 전체 스위트 통과
- [ ] **Step 5:** 커밋 `feat: 정책 비교 API`

### Task 3: 화면 — 선택과 비교 다이얼로그

**Files:**
- Modify: `frontend/src/api/policyBuilder.ts` (`comparePolicies(deviceId, aId, bIds)` + 타입 `PolicyCompareResult`)
- Modify: `frontend/src/api/queryKeys.ts` (`policyCompare: (deviceId, aId, bIds) => ['policy-compare', deviceId, aId, bIds] as const`)
- Create: `frontend/src/components/pages/policies/PolicyCompareDialog.tsx`
- Modify: `frontend/src/components/pages/PoliciesPage.tsx`

**Interfaces:**
- Consumes: Task 2 응답 형식
- Produces: `<PolicyCompareDialog deviceId rows={선택 행 [{id, rule_name, seq, _pendingStatus?}]} onClose />`

- [ ] **Step 1:** 일반 모드에도 그리드 다중 선택(체크박스) 활성화 — `rowSelection`을 두 모드 공통으로, `onSelectionChanged`는 선택 행 전체를 state(`selectedRows`)로 보관(편집모드 기존 `selectedPolicyIds`는 여기서 파생).
- [ ] **Step 2:** 그리드 위 결과 툴바(일반 모드: "결과 내 검색" 줄 오른쪽, 편집모드: 같은 위치)에 **비교** 버튼. 선택 2개 이상이고 모두 같은 `device_id`일 때만 활성. 다르면 title로 "같은 장비의 정책만 비교할 수 있습니다". 삭제 예정 행은 제외.
- [ ] **Step 3:** 다이얼로그: 상단에 A 선택(드롭다운, 기본 = 처음 선택한 행)과 B 목록, A↔B 바꾸기는 A 드롭다운으로. 안내 한 줄: "필드별로 비교합니다. 출발지와 목적지의 조합은 따지지 않습니다." useQuery(키: `queryKeys.policyCompare`)로 조회.
- [ ] **Step 4:** 필드별 카드: 제목 + (`same`이면 "같음" 배지로 접힘, 펼치면 공통). 3열(A에만 | 공통 | B에만), 각 열에 "이름" 목록과 "범위" 목록. B 항목 옆에 출처 정책명 칩(B가 2개 이상일 때만). `unresolved`는 범위 열 아래 "범위 계산 불가: …" 회색 문구. 색은 A열/B열 구분 틴트만.
- [ ] **Step 5:** `cd frontend && npx tsc -b && npm run lint` → Expected: 오류 없음
- [ ] **Step 6:** Playwright로 Mock 장비에서 정책 2~3개 선택 → 비교 → 표가 뜨는지, 편집모드에서 신규 정책 하나 만들고 기존 정책과 비교되는지 확인
- [ ] **Step 7:** 커밋 `feat: 정책 화면에서 정책 비교`

### Task 4: 가이드

**Files:**
- Modify: `frontend/src/docs/03-policies.md` ("정책 비교" 절), `frontend/src/docs/06-policy-edit-mode.md` (대기 정책도 비교 가능 한 줄 + 링크)

- [ ] **Step 1:** 절 작성 — 고르는 법, A/B, 결과 읽는 법(이름·범위 두 층, 출처 칩, 범위 계산 불가), 필드별 비교라는 점, 예시(광대역 정책을 대체하려고 만든 신규 정책들과 비교). 판정 표현 없이.
- [ ] **Step 2:** 커밋·푸시 `docs: 정책 비교 가이드`
