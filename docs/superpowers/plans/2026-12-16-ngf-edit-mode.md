# NGF 편집모드 + 기존 객체 재활용 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** NGF 편집모드(새 정책 → 배치파일, 나머지 → 작업 목록)와 배치파일의 기존 객체 재활용.

**Architecture:** 동기화가 NGF 객체 존을 `network_objects.zone`에 저장. `wide_policy/ngf_objects.py`가 장비 객체 색인(`ObjectIndex`)을 DB에서 읽고, `ngf_batch`는 출발지·목적지를 "행 항목(Entry)" 목록으로 바꿔(IP·기존 객체·기존 그룹·새 그룹 멤버) 재활용을 적용한다. `policy_builder/ngf_export.py`가 변경 계획을 후보·작업 목록으로 바꾼다.

**Spec:** `docs/superpowers/specs/2026-12-16-ngf-edit-mode-design.md`

## Global Constraints
- 객체 존이 저장돼 있고 정책 쪽 존과 같을 때만 재활용(존 없는 객체는 재활용 안 함 — 다른 존 객체 오용 방지)
- 서비스 재활용: 같은 프로토콜·포트 시작·끝
- 60개 초과 쪽의 IP·기존 객체는 새 그룹 `<정책명>_SRC/_DST`(기존 그룹 이름과 겹치면 `_2`…)
- 브랜치 없이 main, 태스크마다 커밋·push

## Review Focus
- 존 없는 기존 객체 → 재활용 안 함 (Task 2 테스트)
- 같은 값 객체 여럿 → 이름순 첫 번째 (Task 2)
- 새 이름이 기존 이름과 같고 값이 다름 → 경고 (Task 2)
- 장비에 없는 객체 이름 → 오류, 배치파일 거부 (Task 3)
- NGF에서 `plan`/`verify` 호출 → 400 유지, 변경 계획 저장은 허용 (Task 3)

---

### Task 1: 객체 존 수집
- `models/network_object.py`·`schemas/network_object.py`: `zone: Optional[str]`; Alembic 마이그레이션
- `ngf.py export_network_objects`: host·network 응답의 `zone` → `ZONE_NAMES` 이름으로 `Zone` 열
- Test `test_ngf_zone.py`: `object_zone_name(1)=="INT"`, None → None; export에서 Zone 열

### Task 2: 객체 색인 + Entry 기반 배치 + 재활용
- `wide_policy/ngf_objects.py`: `ObjectIndex`(addr by (start,end,zone) → 이름순 첫 이름, addr_names: name→(literal,type,zone), groups:set, services by (proto,start,end), service_names, service_groups), `async load_object_index(db, device_id)`
- `ngf_batch`: `plan(cands, index=None)`; Entry(group, new_group, type, name, ip); 기존 버튼(그룹 배치·정책·그룹 포함) 모두 Entry로; `ngf_warnings(cands, index) -> list[str]`; `ngf_summary`에 `warnings`
- 광대역 다운로드 엔드포인트가 색인을 읽어 전달
- Test: 재활용·존 불일치·여러 후보·이름 충돌 경고·그룹 이름 번호·서비스 재활용·기존 그룹/객체 이름 토큰

### Task 3: 편집모드 백엔드
- `policy_builder.py`: pending-changes*·pending-summary·preview-order는 `paloalto|ngf`, 나머지 Palo Alto
- `policy_builder/ngf_export.py`: `create_candidates(create_changes) -> (cands, errors)`(존·없는 이름), `worklist_rows(changes, policies_by_id, create_names)`, `build_worklist_xlsx(rows)`
- 엔드포인트: `GET /{id}/ngf-batch/check?only_mine`, `GET /{id}/ngf-batch/policies?comment&only_mine`, `GET /{id}/ngf-batch/worklist?only_mine`
- Test `test_ngf_edit_export.py`

### Task 4: 화면·문서
- `PoliciesPage`: canEdit에 ngf, NGF면 위험 요약·장비 비교 끔, 생성 버튼 → NGF 배치 대화상자(Comment·오류·경고·두 버튼)
- 새 정책 양식·붙여넣기에 NGF 안내
- 문서: 06-policy-edit-mode(NGF 절), 07-wide-policy(재활용), site/01-secui, CLAUDE.md
- `npm run build`·`lint`, 전체 pytest
