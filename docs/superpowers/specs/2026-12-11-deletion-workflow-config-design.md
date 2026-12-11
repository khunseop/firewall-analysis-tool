# 삭제 워크플로우 설정 관리 개편 설계

날짜: 2026-12-11 · 상태: 승인됨

## 배경

- 설정 화면의 표 편집은 **예외 목록**과 **분석 기준(일수)** 두 가지만 다룬다. 신청 정보 인식 정규식, 벤더별 판정 기준, 신청 정보 집계 컬럼, 공지 파일 컬럼, 파일 이름 규칙, 엑셀 색상은 **고급(YAML)** 으로만 고칠 수 있다. 일반 사용자가 YAML 들여쓰기·정규식 이스케이프를 다루기 어렵다.
- 설정이 DB(`settings.deletion_workflow_config`)와 `fpat/fpat.yaml` 두 곳에 저장되고, 읽을 때 DB → yaml → 기본값 순으로 **조용히** 대체된다. DB 값이 손상되면 예외 목록이 빠진 기본값으로 삭제 후보가 산출될 수 있다(`config_bridge.load_config_dict`).
- 코드는 읽지만 기본값·화면에 없는 키가 있다: `policy_processing.default_email_domain`, `file_management.max_request_types`, `columns.all/no_history/date_columns`, `translated_columns`. 정책명 정규식 예외(`exceptions.policy_rules`)도 화면에 없다.
- 기본값만으로는 파이프라인이 동작하지 않는다: 정규식이 비어 신청번호를 못 찾고, `aggregation.final_columns`가 비어 신청 정보 집계 결과가 빈다.
- `backend/config/deletion_workflow_config.example.json`은 지금 코드가 읽지 않는 예전 구조(`parsing_patterns`, `application_info_column_mapping`, `except_list`)라, 이걸로 복구하면 신청번호를 하나도 인식하지 못한다.

## 목표

1. 설정 원천은 DB 하나. `fpat.yaml`은 최초 1회 가져오기에만 쓴다.
2. 코드가 읽는 모든 설정을 화면 입력으로 고친다. YAML 편집기는 없앤다.
3. 잘못된 값은 **저장 단계에서** 막는다.
4. 저장할 때마다 이전 버전을 남기고, 무엇이 바뀌었는지 보고 되돌릴 수 있다.
5. 설정을 읽을 수 없으면 실행을 멈추고 이유와 복구 방법을 보여 준다.
6. 정규식은 샘플을 넣어 실제 파서로 시험해 볼 수 있다.

비목표: 설정 키 구조 변경(처리 단계 코드는 지금 키를 그대로 읽는다), DB 스키마 변경, 벤더별·장비별 설정 분리.

## 저장과 로드 (백엔드)

새 모듈 `app/services/deletion_workflow/config_store.py`가 설정 입출력을 전담하고, `endpoints/settings.py`의 삭제 워크플로우 헬퍼와 `config_bridge.load_config_dict`는 이 모듈을 쓴다.

| 항목 | 내용 |
|---|---|
| 현재 설정 | `settings` 키 `deletion_workflow_config` (JSON). 기존과 같음 |
| 이력 | `settings` 키 `deletion_workflow_config_history` — `[{version, saved_at, saved_by, summary, config}]`, 최신순 최대 20개. 테이블 추가 없음 |
| 기본값 | `default_config()` — 코드가 읽는 **모든** 키 포함(숨은 키 포함). 값은 처리 단계 코드의 기본값과 같게 |
| 로드 | `load_config(db)` → `{status, config, error}`. `status`: `ok` / `missing`(저장된 값 없음 → 기본값) / `corrupt`(JSON 해석 실패 또는 dict 아님). 저장값은 기본값 위에 deep-merge, **모르는 키는 보존** |
| 실행용 로드 | `load_config_dict(db)`(기존 이름 유지)는 `corrupt`면 `DeletionWorkflowConfigError`를 던진다. 파이프라인·미사용 NG 분석은 이 오류를 태스크 실패 사유로 남긴다 |
| 저장 | `save_config(db, config, user)` — 검증 → 실패 시 `ConfigValidationError(errors)` → 성공 시 현재값을 이력에 넣고 새 값 저장. `summary`는 바뀐 섹션 이름 목록 |
| 되돌리기 | `restore_version(db, version, user)` — 그 버전의 config로 `save_config` (되돌리기도 새 버전이 됨) |
| fpat.yaml | 앱 시작 시 DB에 값이 없고 `fpat/fpat.yaml`이 있으면 한 번 가져와 저장(`saved_by="fpat.yaml 가져오기"`). 이후 읽기·쓰기 없음. `_write_fpat_yaml`, 설정 YAML 엔드포인트(`GET/PUT config/yaml`) 삭제. `POST parse-yaml`은 중복정책 예외 표의 Task 15 YAML 붙여넣기용이라 유지 |

## 검증 (저장 시, 차단)

오류는 `{path, message}` 목록으로 422 반환. `path`는 `policy_processing.request_parsing.gsams_3_pattern` 같은 점 경로로, 화면이 해당 입력 옆에 표시한다.

- 정규식: 컴파일 가능해야 함. `gsams_3_pattern`은 캡처 그룹 6개 이상(파서가 1~6번 그룹 사용), `gsams_1_rulename/user/desc_pattern`은 1개 이상. `exceptions.policy_rules[].pattern`, `aggregation.title_bracket_pattern`도 컴파일 검사
- 일수(`unused_threshold_days`, `recent_policy_days`): 1~3650 정수
- `max_request_types`: 1~20 정수
- 색상: 6자리 16진수(`#` 없이)
- 확장자: `.`으로 시작
- `policy_version_format`: `{version}` 포함
- 예외 항목: 키(id/name/pattern) 비어 있으면 안 됨, `start`/`until`은 `YYYY-MM-DD` 또는 빈 값, `start ≤ until`

## 점검 (경고, 저장 허용)

`GET config` 응답의 `warnings`로 내려 화면 상단에 표시. 파이프라인이 기대대로 동작하지 않을 설정을 알려 준다.

- 신청 정보 인식 정규식이 모두 비어 있음 → 신청번호를 찾지 못함
- `final_columns`에 `REQUEST_ID`·`REQUEST_STATUS`가 없음 → Task 7 실패(운영 매뉴얼 기재)
- Palo Alto 표준 거부 정책명 / SECUI 거부 키워드가 비어 있음
- 코드가 읽지 않는 예전 구조 키가 있음(`parsing_patterns` 등) — 보존되지만 쓰이지 않음

## 정규식 시험

`POST /settings/deletion-workflow/test-parsing` `{request_parsing: {...}, rule_name, description}` → 저장하지 않은 입력값으로 `RequestParser.parse_request_info`를 실행해 결과(신청 유형, 신청번호, Ruleset ID, MIS ID, 신청자, 시작일, 종료일)와 정규식 오류를 반환. 화면은 "신청 정보 인식" 섹션에 샘플 입력 칸과 결과 표를 둔다.

## API

| 메서드 | 경로 | 변경 |
|---|---|---|
| GET | `/settings/deletion-workflow/config` | 응답을 `{config, status, error, warnings}`로 변경 |
| PUT | `/settings/deletion-workflow/config` | 검증 추가, 422 `{errors:[{path,message}]}` |
| GET | `/settings/deletion-workflow/config/history` | 신규 — `[{version, saved_at, saved_by, summary}]` |
| GET | `/settings/deletion-workflow/config/history/{version}` | 신규 — 그 버전 config와 현재 대비 바뀐 경로 |
| POST | `/settings/deletion-workflow/config/history/{version}/restore` | 신규 |
| POST | `/settings/deletion-workflow/test-parsing` | 신규 |
| GET/POST | `config/export`, `config/import` | 유지. import도 검증·이력 경유 |
| GET/PUT | `config/yaml` | **삭제** (`parse-yaml`은 중복정책 YAML 붙여넣기용으로 유지) |

## 화면 (설정 → 삭제 워크플로우)

섹션 내비게이션은 유지하고, 섹션을 다음으로 재구성한다. 모든 입력은 하나의 저장 바로 저장한다(표/YAML 두 경로 충돌 문제 해소).

1. **상태** — 설정 손상 시 빨간 배너(실행이 멈춘 이유 + "최근 정상 버전으로 되돌리기"), 점검 경고 목록
2. **예외** — 기존 3개 표 + **정책명 정규식 예외**(`policy_rules`, 사유·기간 포함) 표
3. **분석 기준** — 기존 두 일수
4. **신청 정보 인식** — 정규식 5개(각 설명·필요한 그룹 안내), 샘플 시험 패널
5. **장비별 판정 기준** — Palo Alto(표준 거부 정책명, 인프라 접두어 목록, 인프라 라벨, 특수 정책 라벨) / SECUI(거부 키워드, 인프라 라벨)
6. **신청 정보 집계** — 최종 컬럼(순서 있는 목록), 컬럼 이름 바꾸기(원래 이름 → 새 이름 표), 이메일 도메인 바꾸기(표), 기본 이메일 도메인, 제목 머리말 정규식
7. **공지 파일** — 포함 컬럼, 이력 없는 공지 컬럼, 날짜 컬럼, 컬럼 한글 이름(표)
8. **파일·엑셀** — 버전 표기, 최종 버전 접미사, 기본 확장자, CSV 확장자, 신청번호 접두어, 최대 신청 유형 수, 헤더/이력 색상(색 견본 + 16진수)
9. **변경 이력** — 최근 20개(시각·사용자·바뀐 섹션), 선택하면 바뀐 항목 목록과 "이 버전으로 되돌리기"
10. **백업/복구** — 기존 JSON 내려받기·올리기 유지

입력 부품: 문자열 목록은 줄 단위 입력(한 줄에 하나), 키-값 표는 기존 `ExceptionTable` 스타일의 2열 표. 서버 검증 오류는 해당 입력 아래 빨간 글씨로 표시하고 저장 바에 "N개 항목을 고쳐야 저장할 수 있습니다"를 띄운다.

## 정리 대상

- `backend/config/deletion_workflow_config.example.json` → `default_config()`로 다시 생성(현재 구조)
- 사용자 가이드 `10-settings.md`, 사내 문서 `site/02-deletion-workflow.md`의 "고급(YAML)" 안내 갱신
- 운영 매뉴얼의 "중복예외 YAML"은 Task 15/17 산출물(설정과 무관)이므로 그대로 둔다

## 테스트

- config_store: 로드 상태 3종, 모르는 키 보존, 검증 규칙별 실패/통과, 이력 20개 제한·순서, 되돌리기, fpat.yaml 1회 가져오기(이미 값 있으면 건너뜀)
- load_config_dict: 손상 시 예외 → 파이프라인 태스크가 실패 사유를 남김
- test-parsing: 샘플에서 각 필드 추출, 잘못된 정규식 오류 반환
- 프론트: `tsc`/lint, 실제 화면에서 저장·검증 오류·이력 되돌리기 확인(Playwright)

## 구현 중 추가 결정 (2026-12-11)

- 실제 DB 설정이 예전 FPAT 구조(`parsing_patterns`, `application_info_column_mapping`)로만 채워져 있어, 처리 코드가 읽는 새 키(`request_parsing`, `aggregation.final_columns`)가 비어 신청 정보 집계 단계가 실패하는 상태였다. `load_config`가 새 키가 비어 있을 때만 예전 값을 옮겨 채운다(`upgrade_legacy`). 예전 키는 보존하고, 다음 저장부터 새 구조로 남는다.
