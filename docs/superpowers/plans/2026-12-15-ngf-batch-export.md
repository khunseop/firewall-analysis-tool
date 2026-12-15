# NGF 배치파일 내보내기 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 광대역 정책 대체 결과를 NGF 그룹 배치파일·정책 배치파일(엑셀)로 받는다.

**Architecture:** NGF 수집기가 정책 멤버의 존을 `from_zone`/`to_zone`에 이름(INT/EXT/DMZ/ANY)으로 저장하고, 광대역 분석정책은 NGF일 때 기준정책 존을 쓴다. 새 순수 모듈 `wide_policy/ngf_batch.py`가 결과 JSON의 후보 목록으로 두 엑셀을 만들고, 다운로드 엔드포인트 2개가 요청 때 생성한다(새 파일 슬롯 없음).

**Tech Stack:** FastAPI, openpyxl, React + TS

**Spec:** `docs/superpowers/specs/2026-12-15-ngf-batch-export-design.md`

## Global Constraints
- 존 숫자: INT 1, EXT 2, DMZ 3, ANY 5
- 그룹 사용 기준: 한쪽 객체 61개 이상이면 그룹(`GROUP_THRESHOLD = 60`), 그룹 이름 최대 48자, 그룹 설명 최대 128자
- 정책 고정값: Rule Group `default`, Enable `1`, Action `ALLOW`, Bidirection `0`, Log `1`, TCP Flag `0`, Rule Number 1부터
- 문자열 셀은 `excel_safe` + 문자열 셀(기존 `export._cell` 방식)
- 브랜치 없이 main에 태스크마다 커밋·push

## Review Focus
- 그룹 이름 48자 자르기 후 이름 충돌 → 번호로 구분 (Task 2 테스트)
- 기준정책 존이 비어 있음(재동기화 전) → 다운로드 409, 화면 안내 (Task 2·3 테스트)
- 객체가 정확히 60개 → 그룹 없이 IP 직접 (Task 2 테스트)
- 서비스 범위 리터럴(`tcp/1024-65535`) → Protocol `TCP`, Port `1024-65535` (Task 2 테스트)
- 이전 결과 JSON(설명 없음) → 다운로드 시 설명 빈칸으로 동작 (Task 3)

---

### Task 1: NGF 존 수집 + 분석정책 존

**Files:**
- Modify: `backend/app/services/firewall/vendors/ngf.py` (정책 info dict)
- Modify: `backend/app/services/wide_policy/types.py` (`PolicyScope.from_zone/to_zone: str = ""`, dict 왕복은 `.get`)
- Modify: `backend/app/services/wide_policy/scope.py` (원 정책 `from_zone`/`to_zone` 문자열 저장)
- Modify: `backend/app/services/wide_policy/builder.py` (`_zone`: NGF면 scope 문자열)
- Test: `backend/tests/test_ngf_zone.py`, `backend/tests/test_wide_policy_builder.py`

**Produces:** `ngf.zone_names(members: list) -> str` (모듈 함수): 멤버 `zone` 숫자를 이름으로, 중복 없이 처음 나온 순서로 `,` 연결. 1/2/3/5 → INT/EXT/DMZ/ANY, 그 밖은 `str(값)`, zone 없는 멤버는 무시. NGF 후보의 `from_zone`/`to_zone` = 기준정책 값.

- [ ] 테스트: `zone_names([{"name":"a","zone":1},{"name":"b","zone":1}]) == "INT"`, `[{"zone":2},{"zone":9}] -> "EXT,9"`, `[] -> ""`; NGF `build_candidates`에 `scope.from_zone="INT", to_zone="EXT"` → 후보 존 `INT`/`EXT`
- [ ] 실패 확인 → 구현 → `pytest backend/tests/test_ngf_zone.py backend/tests/test_wide_policy_builder.py backend/tests/test_wide_policy_types.py -q` 통과
- [ ] 커밋·push

### Task 2: `ngf_batch.py` — 두 엑셀 생성

**Files:**
- Create: `backend/app/services/wide_policy/ngf_batch.py`
- Modify: `backend/app/services/wide_policy/pipeline.py` (NGF면 `result["ngf"] = ngf_summary(...)`, 후보 dict에 `description`)
- Test: `backend/tests/test_wide_policy_ngf_batch.py`

**Produces:**
- `ZONE_CODES = {"INT":1,"EXT":2,"DMZ":3,"ANY":5}`; `zone_code(name: str) -> Optional[int]` (숫자 문자열도 허용)
- `plan(cands: list[dict]) -> list[NgfRule]` — `NgfRule(number, name, description, src_zone, dst_zone, src_group, dst_group, sources, destinations, services)`; 그룹 이름 `<name>_SRC|_DST`, 48자 초과 시 이름 부분을 자르고 충돌하면 `_2` 등
- `ngf_summary(cands: list[dict]) -> dict` = `{"group_count": int, "zone_missing": bool, "service_over": [names]}`
- `build_group_xlsx(cands) -> bytes`, `build_policy_xlsx(cands) -> bytes`; 존 없으면 `ValueError`
- 그룹 행: `Zone | 그룹 이름 | 설명 | 객체 타입 | 객체 이름 | 도메인 이름 | IP | 객체 설명 | 사용 여부 | 구분`, 멤버당 1행, Zone·그룹 이름·설명 반복, 타입 H(단일)/N(`/`·`-` 포함), 객체 이름 `<IP>_<I|E|D|A><H|N>`
- 정책 헤더: 스펙 4.5 순서, 1행 상위 이름(가로 병합)·단독 칸은 1~2행 세로 병합, 2행 세부 이름. 행 수 = max(직접 출발지 수, 직접 목적지 수, 서비스 수, 1); 모든 행 Rule Number; 첫 행만 정책 정보·그룹 이름; 존은 그 쪽 값이 있는 행마다

- [ ] 테스트: 60개 출발지 → 그룹 없음, 61개 → `X_SRC` 그룹 61행; 48자 넘는 두 이름이 잘려 같아지면 서로 다른 그룹 이름; `tcp/1024-65535` → `TCP`,`1024-65535`; 정책 2개의 Rule Number 1,2가 모든 행에; 첫 행 고정값(default,1,ALLOW,0,1,0); 존 빈 후보 → `ValueError`, `ngf_summary.zone_missing` True; openpyxl로 다시 읽어 헤더 1·2행과 병합 범위 확인
- [ ] 실패 확인 → 구현 → `pytest backend/tests/test_wide_policy_ngf_batch.py backend/tests/test_wide_policy_pipeline.py -q` 통과
- [ ] 커밋·push

### Task 3: 다운로드 API + 화면 + 문서

**Files:**
- Modify: `backend/app/api/api_v1/endpoints/wide_policy.py` — `GET /projects/{id}/download/ngf-groups`, `GET /projects/{id}/download/ngf-policies`. 결과 없음 404, NGF 아님 400, 존 없음 409 "기준정책 존이 비어 있습니다. 장비를 다시 동기화한 뒤 분석을 다시 실행하세요.", 그룹 없음(ngf-groups) 409. 파일명 `<프로젝트>_NGF_그룹.xlsx` / `_NGF_정책.xlsx`
- Modify: `frontend/src/api/widePolicy.ts` (`ngf?` 타입, 다운로드 2개), `frontend/src/components/pages/wide-policy/ResultStep.tsx` (`result.ngf` 있으면 버튼 2개·안내)
- Modify: `frontend/src/docs/07-wide-policy.md`, `frontend/src/docs/site/01-secui.md`, `CLAUDE.md`
- Test: `backend/tests/test_wide_policy_api.py`

- [ ] 테스트: NGF 장비 프로젝트 결과 JSON 저장 후 두 다운로드 200·xlsx; Palo Alto 프로젝트 400; 존 빈 결과 409
- [ ] 구현 → `pytest backend/tests -q -k wide_policy` 통과, `cd frontend && npm run build && npm run lint` 통과
- [ ] 커밋·push
