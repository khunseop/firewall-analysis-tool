# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 프로젝트 개요

**FAT(Firewall Analysis Tool)** — 멀티 벤더 방화벽 정책 통합 관리 웹 도구.

- **백엔드**: FastAPI + SQLAlchemy + SQLite (`backend/fat.db`) + Alembic
- **프론트엔드**: React 19 + TypeScript + Vite + Tailwind CSS + Ag-Grid
- **지원 벤더**: Palo Alto (XML API + SSH, HA 지원), SECUI MF2 (SSH), SECUI NGF (REST API), Mock

---

## 명령어

### 백엔드

```bash
# 의존성 설치
pip install -r backend/requirements.txt

# DB 마이그레이션 (프로젝트 루트에서 실행)
python backend/migrate.py

# 서버 실행 — 반드시 프로젝트 루트에서 실행
uvicorn app.main:app --reload --app-dir backend

# 특정 마이그레이션 확인
python backend/migrate.py current
python backend/migrate.py history base:head
```

### 프론트엔드

```bash
cd frontend

npm install
npm run dev       # 개발 서버 (Vite)
npm run build     # 프로덕션 빌드 (tsc + vite build)
npm run lint      # ESLint
npm run preview   # 빌드 결과물 미리보기
```

### 프로덕션 통합 실행

프론트엔드를 `npm run build`로 빌드하면 `frontend/dist/`가 생성되고, FastAPI가 이를 직접 서빙합니다. 개발 중에는 Vite dev 서버(`localhost:5173`)와 백엔드(`localhost:8000`)를 별도로 실행하며, Vite의 프록시 설정으로 `/api/v1`을 백엔드로 라우팅합니다.

---

## 아키텍처

### 전체 구조

```
API Endpoints  (backend/app/api/api_v1/endpoints/)
      ↓
Services       (backend/app/services/)
      ↓
CRUD / DAO     (backend/app/crud/)
      ↓
ORM Models     (backend/app/models/)  ──►  SQLite fat.db (via Alembic)
```

### 백엔드 핵심 서브시스템

| 서브시스템 | 위치 | 역할 |
|---|---|---|
| 멀티 벤더 추상화 | `app/services/firewall/` | `FirewallInterface` → Factory → 벤더별 구현. 런타임에 올바른 벤더 결정 |
| 동기화 오케스트레이터 | `app/services/sync/tasks.py` → `run_sync_all_orchestrator` | connect → collect → transform → DB upsert → index → broadcast 파이프라인 |
| 정책 인덱서 | `app/services/policy_indexer.py` | DFS 기반 그룹 재귀 확장(Resolver), IP/포트를 숫자 범위로 변환, bulk 인덱싱 |
| 범위 기반 검색 | `app/crud/crud_policy.py` | `policy_address_members` / `policy_service_members` overlap SQL 쿼리 |
| 분석 엔진 | `app/services/analysis/` | 9개 비동기 엔진 (`redundancy`, `unused`, `impact`, `unreferenced_objects`, `risky_ports`, `over_permissive`, `unused_ng_policy`, `policy_expiry`, `duplicate_objects`). DB만 읽는 단순 엔진은 `tasks.py`의 `_run_db_analysis` 공통 흐름을 쓴다. 백그라운드 태스크는 자체 `SessionLocal()` 세션을 열고, CPU 비교 연산은 `CPU_EXECUTOR`에서 실행. `analysistasks` 테이블로 진행률 추적, 결과는 JSON 저장. `unused_ng_policy`만 예외적으로 사용이력 수집을 위해 장비에 라이브 접속(`IO_EXECUTOR`) — 나머지는 DB 조회만 함 |
| 삭제 워크플로우 | `app/services/deletion_workflow/` | Config 기반 프로세서 파이프라인. 프로젝트/파일 저장소는 `analysis_projects`/`analysis_project_files`(module_type='deletion_workflow')로 다른 프로젝트형 분석 모듈과 공유. 실행 오케스트레이션(`tasks.py`)은 analysis의 `AnalysisTask` 패턴 사용. UI는 Analysis 페이지에 통합됨(이력 표에 일반 분석과 함께 표시, 생성은 `분석 실행` 다이얼로그의 '여러 단계로 진행' 그룹, 상세는 `/analysis/projects/deletion_workflow/:id`). DB→Excel 변환은 `export_service.py`, 설정 연동은 `config_bridge.py`, 태스크 메타는 `task_meta.py` |
| 광대역 정책 대체 | `app/services/wide_policy/` | 광대역 정책의 로그 CSV로 서비스별 좁은 분석정책을 만드는 프로젝트형 모듈(module_type=`wide_policy_replacement`). `csv_reader`(한 줄씩 중복 제거) → `scope`(원 정책 범위 밖 분리) → `grouping`(서비스 묶음) → `split`(객체 한도에 맞춰 분할 먼저(기본 C클래스(/24) 단위·원 정책 범위로 자름, 끄면 로그 IP 그대로; 최대 분할 수까지), 안 맞으면 열리는 IP 대비 줄어드는 객체가 많은 덩어리(/24…/16 블록)부터 하나씩 넓혀 맞는 최소 넓힘 선택, 끝까지 안 맞으면 한도 초과 표시; 정책명은 영어 `<rule>_Analysis_<code>[_i]`) → `builder`(후보 정책) → `verify`(누락·과허용 검사) → `export`(편집모드 붙여넣기 양식·엑셀) · `ngf_batch`(NGF 그룹/정책 배치파일, 한쪽 60개 초과 시 그룹객체; 요청 때 result_json 후보로 생성). `incremental`(증분 분석: config `existing_policy_ids`로 고른 기존 분석정책 기준, 추가 로그를 이미 허용/서비스·목적지 같은 기존 정책에 출발지 추가 수정안/신규로 나눔; result_json `incremental`). 파일 슬롯 0/config·1/input_csv·2/dedup_cache·3/result_json·3/result_xlsx. 결과는 원 정책 범위(`policy_address_members`/`policy_service_members`)를 절대 넘지 않음. 장비·`pending_policy_changes`에 반영하지 않음. 묶음표는 Settings(`wide_policy_service_groups` key) |
| 정책 빌더 (PolicyBuilder) | `app/services/policy_builder/` | Policies 페이지 **편집모드**(별도 페이지 아님)의 생성/수정/삭제/이동을 CLI 텍스트로 변환. `object_gap.py`(부족 오브젝트 감지) → `cli_generator.py`(PAN-OS `set`/`delete`/`move` 텍스트 생성) → `virtual_policy.py`/`insertion_analyzer.py`(가상 정책 삽입·기존 정책 재배치 충돌 검증). 편집모드에서 만든 변경사항은 `pending_policy_changes` 테이블에 **영속 저장**되지만(새로고침 유지), 실제 `policies` 테이블이나 장비에는 **전혀 반영하지 않음** — 최종 CLI는 `/policy-builder/{device_id}/plan`이 대기중 변경사항을 모아 생성하고 사용자가 직접 실행. Palo Alto 전용. 오버랩 판정은 `app/services/analysis/policy_overlap.py`(impact 분석과 공유). 빈 필드 기본값은 Settings(`policy_builder_defaults` key). **SECUI NGF**: 변경 계획 저장·미리보기는 NGF도 허용(`_get_editable_device`), CLI·장비 비교·객체 갭은 Palo Alto만 — NGF는 `ngf_export.py`로 새 정책 → `wide_policy/ngf_batch` 배치파일(그룹 포함 형식, `ngf_objects.ObjectIndex`로 같은 값·같은 존 기존 객체 재활용), 그 밖의 변경 → 수동 작업 목록 엑셀(`/ngf-batch/*`) |
| 공용 CRUD | `app/crud/base.py` | 장비 스코프 객체(NetworkObject/Group, Service/Group) 4종의 공통 CRUD 제네릭. 각 `crud_*` 모듈은 얇은 래퍼 |
| 전용 스레드 풀 | `app/core/executors.py` | `IO_EXECUTOR`(수집 SSH/API, 8) / `CPU_EXECUTOR`(분석 연산, 2) — 기본 풀 공유로 인한 상호 굶김 방지 |
| 스케줄러 | `app/services/scheduler.py` | APScheduler. 스케줄은 `sync_schedules` 테이블에 영속 저장 |
| 접속 IP 제한 | `app/services/ip_access.py` | 가장 바깥 ASGI 미들웨어 `IpAccessMiddleware`가 http·websocket을 인증보다 먼저 검사. 허용 목록은 `ip_access_rules`, 켜짐은 settings `ip_acl_enabled`(기본 꺼짐), 판정은 메모리 `state`(저장 API가 즉시 갱신). `scope["client"]` IP만 보고 X-Forwarded-For는 무시 — Vite·리버스 프록시를 거치면 모두 127.0.0.1로 보여 무력함. 127.0.0.1/::1은 항상 허용. 설정은 관리자 전용 `/access-control`만(잠김 방지 422) |
| WebSocket 매니저 | `app/services/websocket_manager.py` | 동기화·분석 진행 상태를 모든 클라이언트에 브로드캐스트. 인증은 `access_token` 쿠키 (쿼리 토큰은 폴백) |

### 프론트엔드 구조

- **라우팅**: React Router v6. 페이지는 `App.tsx`에서 `React.lazy` + `Suspense`로 코드 스플리팅되며, 라우트 레벨 `ErrorBoundary`가 렌더 에러를 폴백 UI로 처리. `ProtectedRoute`가 인증 상태 검사
- **상태 관리**:
  - 서버 상태는 TanStack React Query가 단일 소스 (staleTime 30초). 쿼리키는 반드시 `src/api/queryKeys.ts` 팩토리 사용 — 문자열 하드코딩 금지
  - `useAuthStore` (Zustand + persist): JWT 토큰을 localStorage + cookie 이중 저장 (cookie는 백엔드 AuthMiddleware·WebSocket 인증용)
  - `useDeviceStore` (Zustand + persist): 선택된 장비 ID 목록
  - `usePolicySearchStore` (Zustand + persist): 정책 검색 **조건만** 저장 (결과는 React Query 캐시 — persist된 `searchRequest`로 새로고침 시 쿼리 자동 재실행)
  - 토스트+알림 기록: `src/lib/notify.ts`의 `notify()` 헬퍼
- **API 레이어**: `src/api/client.ts` — axios 인스턴스. 요청 인터셉터에서 Bearer 토큰 주입, 401 응답 시 자동 로그아웃 및 `/login` 리다이렉트. 파일 다운로드는 `saveBlob`/`downloadBlob`/`downloadBlobPost` 헬퍼로 일원화
- **실시간 통신**: `src/hooks/useWebSocket.ts` — `useSyncStatusWebSocket` 훅. 쿠키 기반 인증, 지수 백오프(1s→최대 30s) 재연결, `isConnected` 반환
- **UI 컴포넌트**: `src/components/ui/` (Radix UI 기반 shadcn 스타일), `src/components/shared/` (도메인 공유 — `ErrorBoundary`, `EmptyState`, `DeviceSelector` 등)
- **크기 기준 (모든 화면 공통)**: 컨트롤 높이는 칩 24px(`h-6`) · 작은 버튼 28px(`Button size="sm"`, 표·카드 안 동작) · 기본 32px(`Button` 기본값·`Input`·`SelectTrigger`, 도구 줄·제목 옆·대화상자) · 탭 36px(`h-9`). 같은 줄에 놓인 요소는 같은 높이. 글자는 본문 13px(`text-13`) · 보조 12px(`text-xs`) · 부가 정보 11px(`text-11`), 화면 제목만 20px(`PageHeader`). `Button`에 높이·여백·글자 크기를 className으로 덮어쓰지 말 것. 세부 화면의 '뒤로'는 `PageHeader`의 `back` 또는 `BackLink`로 제목 위에 둔다
- **페이지 하위 구조**: 대형 페이지는 디렉터리로 분해 — `pages/settings/`(탭별), `pages/devices/`(다이얼로그·그리드 셀), `pages/deletion-workflow/`(태스크 카드), `components/pages/guide/`(삭제 워크플로우 설명 페이지 `/guide/deletion-workflow` — 문구는 `guideContent.ts`에 분리, 파이프라인 로직이 바뀌면 함께 갱신)
- **사용자 가이드**: `src/docs/*.md`(번호 접두어 = 목차 순서, 파일명 = `/docs/<slug>`)를 `lib/docsRegistry.ts`가 빌드 시 수집해 `/docs` 페이지에 렌더. `src/docs/site/`는 **사내 전용**(slug `site-*`) — 공개 레포 정리 시 폴더째 삭제. 화면 동작이 바뀌면 해당 문서도 함께 갱신. 캡처 규칙은 `src/docs/images/README.md`
- **그리드**: Ag-Grid Community Edition (`AgGridWrapper.tsx`). `getRowId`는 렌더마다 새 함수가 생기지 않도록 모듈 레벨로 정의 (`lib/utils.ts`의 `rowIdFromId`)

### FastAPI SPA 서빙 방식

`backend/app/main.py`의 `AuthMiddleware`가 쿠키의 `access_token`으로 인증을 검사하고 미인증 요청을 `/login`으로 리다이렉트합니다. 빌드된 React 정적 파일은 `/assets`, `/fonts` 경로로 마운트되며(Swagger는 `/api/docs` — `/docs`는 앱 내 가이드 SPA 경로이므로 백엔드 라우트로 쓰지 말 것), SPA 클라이언트 라우트는 개별 등록 없이 404 catch-all 핸들러가 `index.html`로 폴백합니다 (프론트 라우트 추가 시 백엔드 수정 불필요). 스케줄러 기동/종료는 `lifespan` 컨텍스트에서 처리합니다.

---

## 핵심 제약

- **DB 스키마 변경**: `fat.db` 직접 수정 금지. 반드시 Alembic 마이그레이션 사용 (`alembic revision --autogenerate`).
- **비밀번호 처리**: `app/core/security.py`의 `encrypt` / `decrypt`만 사용.
- **백엔드 임포트**: `app/` 루트 기준 절대 경로 사용.
  - ✅ `from app.services.sync.tasks import run_sync_all_orchestrator`
  - ❌ `from services.sync.tasks import ...`
- **uvicorn 실행 위치**: 반드시 프로젝트 루트에서 `--app-dir backend` 옵션으로 실행.
- **모든 I/O 작업**: `async/await`로 처리하여 이벤트 루프를 차단하지 않을 것. 동기 라이브러리 호출은 `run_in_executor`로 감싸되, 수집 I/O는 `IO_EXECUTOR`, CPU 연산은 `CPU_EXECUTOR`(`app/core/executors.py`) 사용.
- **벌크 연산**: 수만 건 이상은 `bulk_insert_mappings` 사용. SQLite IN 절 바인딩은 800개 단위 청킹.
- **BackgroundTasks**: 요청 스코프 세션(`Depends(get_db)`)을 전달하지 말 것 — 태스크 내부에서 자체 `SessionLocal()`을 열 것.
- **프론트 쿼리키**: React Query 쿼리키는 `src/api/queryKeys.ts` 팩토리만 사용.

## DB 스키마 변경 체크리스트

1. `app/models/`의 ORM 모델 수정
2. `app/schemas/`의 Pydantic 스키마 동기화
3. `alembic revision --autogenerate -m "변경 설명"` 실행 (프로젝트 루트에서)
4. 생성된 마이그레이션 파일 검토
5. `python backend/migrate.py` 적용
6. `DATABASE.md` 업데이트

## 확장 패턴

- **새 벤더 추가**: `app/services/firewall/` 내 `FirewallInterface`를 상속 구현 후 Factory에 등록.
- **새 분석 엔진 추가(quick형)**: `app/services/analysis/`에 Analyzer 클래스 추가 → `models/analysis.py`의 `AnalysisTaskType`에 항목 추가 → `analysis/tasks.py`에 run_xxx/_run_xxx 쌍 추가 → `endpoints/analysis.py`에 라우트 추가 → 프론트 `components/pages/analysis-modules/`에 모듈 파일 추가 후 `index.ts` 레지스트리에 등록(다른 파일 수정 불필요 — `AnalysisListPage`/`AnalysisDetailPage`가 레지스트리를 순회함).
- **새 분석 모듈 추가(프로젝트형, deletion_workflow 참고)**: `models/analysis.py`의 `AnalysisTaskType`에 항목 추가, `AnalysisProject.module_type`에 새 값 사용(테이블/스키마 변경 불필요 — `analysis_projects`/`analysis_project_files`를 그대로 공유) → 모듈 전용 서비스 패키지(`app/services/<module>/`)에 파이프라인 로직 + `tasks.py`(백그라운드 실행, `services/deletion_workflow/tasks.py` 패턴 복제) 작성 → 모듈 전용 실행 엔드포인트(`endpoints/<module>.py`) 추가(프로젝트 CRUD는 공용 `endpoints/analysis_projects.py` 재사용, 라우트 추가 불필요) → `crud/crud_analysis.py`의 `PROJECT_MODULE_TASK_TYPES` 집합에 새 `task_type` 값 추가(누락 시 파이프라인 단계 실행이 quick 분석 이력 목록에 섞여 노출됨) → 프론트 `analysis-modules/`에 `kind: 'project'` 모듈 파일 추가 후 레지스트리 등록 → `App.tsx`에 해당 모듈의 상세/위저드 라우트(`analysis/projects/<module_type>/:id`)를 직접 추가(별도 목록 화면은 없음 — 생성은 `StartAnalysisDialog`, 목록은 분석 이력 표가 레지스트리를 순회해 자동 처리. `analysis/projects/:moduleType`는 `/analysis?type=`로 리다이렉트만 함) → 위저드 UI는 모듈 전용 컴포넌트로 직접 작성(공통화되어 있지 않음).

## 블라스트 레이디어스 주의 (수정 파급 범위)

다음 파일들은 여러 곳에서 참조되는 공유/싱글턴 모듈이므로, 수정 시 참조하는 모든 곳을 확인할 것:

- `frontend/src/api/queryKeys.ts` — 거의 모든 페이지의 React Query 캐시 키가 여기서 파생됨. 키 구조 변경 시 캐시 무효화/재조회 동작이 전역적으로 바뀔 수 있음.
- `backend/app/core/executors.py` (`IO_EXECUTOR`/`CPU_EXECUTOR`) — 동기화·분석 전 엔진이 공유. 풀 크기나 사용 executor를 바꾸면 관련 없어 보이는 다른 파이프라인의 처리량에 영향.
- `backend/app/services/websocket_manager.py` — 동기화·분석 진행 상태 브로드캐스트를 전담. 메시지 포맷 변경 시 프론트 `useSyncStatusWebSocket` 소비 측도 함께 확인.
- `backend/app/services/sync/tasks.py`의 `run_sync_all_orchestrator` — 전체 동기화 파이프라인의 오케스트레이터. 여기 로직 변경은 모든 벤더의 동기화 흐름에 영향.
- `backend/app/services/analysis/policy_overlap.py` — 정책 간 조건 중첩 판정 순수 함수 모음. `analysis/impact.py`(기존 정책 이동 영향분석)와 `policy_builder/insertion_analyzer.py`(신규 정책 삽입 검증)가 공유. 판정 로직 변경 시 두 기능 모두 재검증할 것.
- `backend/app/services/policy_builder/member_resolver.py`의 `compute_policy_member_rows` — `policy_indexer.rebuild_policy_indices`(동기화 시 실제 인덱스 생성)와 `policy_builder`의 가상 정책 멤버 계산이 공유하는 순수 함수. 여기를 바꾸면 실제 DB 인덱싱 결과와 가상 정책 분석 결과가 동시에 달라짐.
- `backend/app/crud/crud_analysis.py`(`AnalysisTask`/`AnalysisResult` CRUD) — 분석 6종 엔진에 더해 `deletion_workflow`(파이프라인 실행)도 이 모듈에 의존. `AnalysisTask` 필드나 조회 함수 시그니처 변경 시 두 서브시스템 모두 확인할 것.

큰 이관/리팩토링 직후에는 diff를 다시 검토해 로직이 누락되지 않았는지 확인할 것(예: 과거 FPAT 이관 작업 중 예외처리·신청유형 제한 로직이 유실되었다가 나중에 복원된 사례 있음).
