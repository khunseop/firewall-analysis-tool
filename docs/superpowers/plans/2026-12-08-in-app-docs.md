# 앱 내 사용자 가이드(Docs) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 앱 안 `/docs`에서 읽는 마크다운 사용자 가이드(공개 11편 + 사내 전용 3편)와 화면별 `?` 링크를 만든다.

**Architecture:** `frontend/src/docs/**/*.md`·`*.png`를 `import.meta.glob`으로 번들에 넣고, 순수 함수 모듈(`docsRegistry.ts`)이 목록·slug·소제목·검색을 계산한다. `DocsPage`가 `react-markdown`으로 렌더한다. `PageHeader`에 `docSlug` prop을 추가해 각 화면에서 문서로 연결한다.

**Tech Stack:** React 19 + TS + Vite, react-markdown, remark-gfm, Tailwind(`ds-*` 토큰), Playwright MCP(캡처·검증)

**Spec:** `docs/superpowers/specs/2026-12-08-in-app-docs-design.md`

## Global Constraints

- 폐쇄망: 외부 CDN·리소스 금지, 모든 자원은 번들 포함
- 문서 파일 300줄 이하, 코드 파일 1000줄 이하
- 사내 전용 문서·이미지는 `frontend/src/docs/site/` 아래에만
- 캡처·예시는 Mock 데이터만. 실제 사내 IP·정책명·장비명 금지
- 규칙·판정 기준은 해당 코드를 읽고 검증 후 작성. 동작 이상 발견 시 문서로 덮지 말고 사용자에게 보고
- 문서 형식: 한 줄 요약 → 할 수 있는 일 → 주의할 규칙 → (필요 시) 예시. 화면 문구 나열 금지
- 프론트 검증: `cd frontend && npx tsc -b && npm run lint` (프론트 테스트 러너 없음 — 순수 함수는 브라우저 검증으로 대체)

## Review Focus

- 한글 소제목 앵커: `/docs/policy-search#연산자-동작`처럼 한글 id로 직접 진입해도 해당 위치로 스크롤 → Task 1 Step 5에서 확인
- 존재하지 않는 slug(`/docs/nope`): 빈 화면·에러가 아니라 "문서를 찾을 수 없습니다" + 목록 → Task 1 Step 5
- 이미지 경로 오타: 깨진 이미지 대신 alt 텍스트 표시, 콘솔 에러 외 페이지는 정상 → Task 1 Step 5
- 검색어가 마크다운 문법(`|`, `#`)이나 대소문자 섞여도 정상 일치 → Task 1 Step 5
- 백엔드 404 폴백: `/docs/policy-search` 새로고침 시 SPA로 열림(빌드 후 uvicorn 서빙) → Task 7 Step 2

---

### Task 1: 문서 뷰어 인프라

**Files:**
- Modify: `frontend/package.json` (deps: `react-markdown`, `remark-gfm`)
- Create: `frontend/src/lib/docsRegistry.ts`
- Create: `frontend/src/components/pages/docs/DocsPage.tsx`, `DocsSidebar.tsx`, `MarkdownView.tsx`
- Create: `frontend/src/docs/01-getting-started.md` (임시 본문 — Task 3에서 완성), `frontend/src/docs/site/01-secui.md` (임시)
- Modify: `frontend/src/App.tsx` (lazy 라우트 `docs`, `docs/:slug`), `frontend/src/components/layout/Navbar.tsx` (`Guide` → `/docs`)

**Interfaces:**
- Produces (`docsRegistry.ts`):
  - `interface DocHeading { id: string; text: string }`
  - `interface DocEntry { slug: string; title: string; group: 'guide' | 'site'; path: string; body: string; headings: DocHeading[] }`
  - `const DOCS: DocEntry[]` — 파일 경로 정렬 순, guide 먼저
  - `function getDoc(slug: string): DocEntry | undefined`
  - `function headingId(text: string): string`
  - `function resolveDocImage(docPath: string, src: string): string | undefined`
  - `function searchDocs(query: string): { doc: DocEntry; heading?: DocHeading; snippet: string }[]`

- [ ] **Step 1:** `npm install react-markdown remark-gfm` (frontend). package-lock 함께 커밋.
- [ ] **Step 2: `docsRegistry.ts` 구현.**
  - 로딩: `import.meta.glob('../docs/**/*.md', { query: '?raw', import: 'default', eager: true })`, 이미지 `import.meta.glob('../docs/**/*.png', { import: 'default', eager: true })`.
  - slug: 파일명에서 `^\d+-` 접두어와 `.md` 제거, `site/` 아래면 `site-` 접두. 예 `site/01-secui.md` → `site-secui`.
  - title: 본문 첫 `# ` 줄, 없으면 slug.
  - headings: `## ` 줄만(코드블록 ``` 내부 제외).
  - `headingId`: `text.trim().toLowerCase()` → 공백 `-` → `[^\p{L}\p{N}-]` 제거(u 플래그). TOC와 렌더 헤딩이 반드시 이 함수 하나를 공유.
  - `resolveDocImage`: md 파일 디렉터리 기준 상대경로 정규화 후 이미지 맵 조회.
  - `searchDocs`: 소문자 부분 문자열 일치, 일치 줄 직전 `##`를 heading으로, 일치 줄 앞뒤 40자 snippet. 문서당 최대 3건.
- [ ] **Step 3: 컴포넌트.**
  - `MarkdownView({ doc })`: `ReactMarkdown` + `remarkGfm`. `components`로 `h2`/`h3`에 `id={headingId(text)}`, `img` src를 `resolveDocImage`로 치환(실패 시 alt만 표시), `a`가 `/`로 시작하면 `react-router` `Link`. 표·코드·인용 스타일은 `ds-*` 토큰으로 직접 지정(typography 플러그인 추가 금지).
  - `DocsSidebar`: 검색 입력 + 그룹 "가이드"/"사내 운영" 문서 목록 + 현재 문서 headings. 검색어 있으면 목록 대신 `searchDocs` 결과(`/docs/{slug}#{heading.id}` 링크).
  - `DocsPage`: `useParams().slug` 없으면 `DOCS[0]`로 `Navigate replace`. 없는 slug면 "문서를 찾을 수 없습니다" + 사이드바. `location.hash` 변경 시 `decodeURIComponent` 후 `getElementById(...).scrollIntoView()`, slug 바뀌면 본문 스크롤 top.
- [ ] **Step 4:** 라우트·내비 수정. 기존 `guide/deletion-workflow` 라우트는 유지.
- [ ] **Step 5: 검증.** `npx tsc -b && npm run lint` 통과. dev 서버에서 Playwright로: `/docs` → getting-started로 이동, 사이드바 두 그룹 표시, 임시 문서에 넣은 `## 연산자 동작` 앵커 직접 진입 시 스크롤, `/docs/nope` 안내 표시, 검색 `연산자`·대문자 섞인 검색어 일치, 없는 이미지 alt 표시, 표 렌더.
- [ ] **Step 6: Commit** `feat: 앱 내 문서 뷰어(/docs) 추가`

### Task 2: 화면별 문서 링크

**Files:**
- Modify: `frontend/src/components/shared/PageHeader.tsx` — `docSlug?: string` (선택적 `#anchor` 포함 가능, 예 `'policy-search#연산자-동작'`)
- Modify: `DevicesPage`, `PoliciesPage`, `ObjectsPage`, `AnalysisListPage`, `PolicyDiffPage`, `SchedulesPage`, `SettingsPage`(각 `PageHeader`에 slug), `components/shared/QueryBuilder.tsx` 상단 또는 상세검색 패널 제목 옆에 `policy-search` 링크

**Interfaces:**
- Consumes: Task 1의 slug 규칙(`devices`, `policies`, `policy-search`, `objects`, `analysis`, `policy-diff`, `schedules`, `settings`)
- Produces: `PageHeader`의 `docSlug` prop — 제목 옆 `CircleHelp` 아이콘 `Link`(`aria-label="도움말"`, `title="이 화면 도움말"`)

- [ ] **Step 1:** `PageHeader`에 prop·아이콘 추가, 각 페이지에 slug 전달.
- [ ] **Step 2:** tsc/lint 통과, 브라우저에서 Policies 헤더 `?` → `/docs/policies`, 상세검색 `?` → `policy-search` 이동 확인. (대상 문서가 아직 없으면 "찾을 수 없습니다" 화면 — Task 3~6 후 해소)
- [ ] **Step 3: Commit** `feat: 주요 화면 헤더에 문서 도움말 링크 추가`

### Task 3: 캡처 환경 + 시작하기·장비·문제해결 문서

**Files:**
- Create/Replace: `frontend/src/docs/01-getting-started.md`, `02-devices.md`, `11-troubleshooting.md`, `frontend/src/docs/images/*.png`, `frontend/src/docs/images/README.md`

- [ ] **Step 1: 캡처 환경.** 로컬 백엔드+프론트 기동, Mock 장비 등록·동기화. 기존 `fat.db`에 사내 실데이터가 있으면 캡처 전용 DB 사본 사용 방법을 `images/README.md`에 기록(어떤 DB로 찍었는지, Mock 장비 등록 절차, 화면별 파일명·준비 상태 목록). 실데이터가 화면에 보이면 캡처 중단.
- [ ] **Step 2: 코드 확인 후 작성.**
  - getting-started: FAT가 하는 일, 메뉴 구성, 핵심 개념(동기화 → 인덱스 → 검색, 모든 조회·분석은 마지막 동기화 기준, 장비에 직접 반영하는 기능 없음), 로그인.
  - devices: 등록 입력값(Palo Alto/Mock), HA, 동기화 단계·상태 의미(`sync/tasks.py` 확인), 실패 시 확인 지점. SECUI는 `site-secui` 링크만.
  - troubleshooting: 동기화 실패, 검색 결과가 이상함(→ policy-search), 분석이 안 끝남, 화면이 갱신 안 됨(WebSocket), 로그 위치.
- [ ] **Step 3:** 캡처 삽입, 각 파일 300줄 이하 확인(`wc -l`), 브라우저 렌더 확인.
- [ ] **Step 4: Commit** `docs: 시작하기·장비·문제해결 가이드 작성`

### Task 4: 정책·상세검색·오브젝트 문서

**Files:** `03-policies.md`, `04-policy-search.md`, `05-objects.md`, 관련 캡처

- [ ] **Step 1:** policy-search는 `backend/app/crud/crud_policy.py::_evaluate_leaf`와 `frontend/src/components/shared/queryBuilderModel.ts`를 근거로 작성. 반드시 포함: 필드별 입력 형식(IP 단일/CIDR/범위/any, 서비스 `tcp/80`·`80-90`·객체명 폴백), 콤마 = OR, IP `포함` = 범위 겹침(any 정책도 걸림), IP `=` = 멤버 범위 정확 일치(다른 멤버 섞여도 매칭), `전용`, `=`+`전용` 조합, 객체명 `=`는 개별 객체 일치·`포함`은 부분 문자열(`Host_1`→`Host_15`), IPv6/FQDN은 IP 검색 불가, AND/OR·그룹 사용법, 시나리오 예시 4개 이상. `## 연산자 동작` 소제목 유지(링크 대상).
- [ ] **Step 2:** policies(그리드·컬럼·상세/이력 모달·내보내기), objects. 캡처 삽입.
- [ ] **Step 3:** 300줄·렌더 확인. 상세검색 `?` 링크가 앵커로 이동하는지 확인.
- [ ] **Step 4: Commit** `docs: 정책·상세검색·오브젝트 가이드 작성`

### Task 5: 편집모드·분석·Diff 문서

**Files:** `06-policy-edit-mode.md`, `07-analysis.md`(300줄 초과 시 `07-analysis.md` 개요 + `07a-…` 분할 대신 엔진 설명을 압축), `08-policy-diff.md`, 캡처

- [ ] **Step 1:** edit-mode: `services/policy_builder/` 근거. 변경은 `pending_policy_changes`에만 저장되고 장비·정책 테이블에 반영 안 됨, Plan CLI 생성 후 사람이 실행, 삽입 검증 결과 해석, Palo Alto 전용, 기본값은 Settings.
- [ ] **Step 2:** analysis: 공개 엔진 6종(`redundancy`, `unused`, `impact`, `unreferenced_objects`, `risky_ports`, `over_permissive`) 각각 목적·판정 기준(각 analyzer 코드 확인)·결과 해석·흔한 오해. 이력 중심 화면 구조. NGF 전용 `unused_ng_policy`와 삭제 워크플로우는 site 문서 링크만.
- [ ] **Step 3:** policy-diff. 캡처, 300줄·렌더 확인.
- [ ] **Step 4: Commit** `docs: 편집모드·분석·정책 Diff 가이드 작성`

### Task 6: 스케줄·설정 + 사내 전용 문서

**Files:** `09-schedules.md`, `10-settings.md`, `site/01-secui.md`, `site/02-deletion-workflow.md`, `site/03-site-operations.md`, `site/images/*.png`

- [ ] **Step 1:** schedules, settings(탭별, 알림 포함).
- [ ] **Step 2:** site-secui: MF2(SSH)/NGF(REST) 등록 입력값·수집 특이사항(`services/firewall/vendors/mf2.py`, `ngf.py`), NGF 미사용 정책 분석. site-deletion-workflow: 프로젝트 생성→실행→산출물 흐름 요약 + 기존 `/guide/deletion-workflow` 링크 + `docs/방화벽_정책_삭제_워크플로우_운영_매뉴얼.md` 위치 안내. site-operations: 업데이트(`git pull` → `npm run build` → 마이그레이션 → 재시작), 자동 시작 스크립트(최근 커밋 33a4475 참고), 백업(`docs/BACKUP.md` 근거), 로그 위치. 사내 서버 실제 경로·호스트명 중 확인 불가한 값은 지어내지 말고 사용자에게 질문.
- [ ] **Step 3:** 300줄·렌더 확인.
- [ ] **Step 4: Commit** `docs: 스케줄·설정·사내 운영 가이드 작성`

### Task 7: 마무리 검증

- [ ] **Step 1:** 모든 문서 간 링크(`/docs/...`)와 `docSlug` 대상이 실존 slug·앵커인지 브라우저로 순회 확인.
- [ ] **Step 2:** `npm run build` 후 uvicorn 단독 서빙으로 `/docs/policy-search` 새로고침 진입 확인, 캡처 이미지 로드 확인.
- [ ] **Step 3:** CLAUDE.md 프론트엔드 구조에 `src/docs/`(문서 위치, `site/`는 사내 전용) 한 줄 추가.
- [ ] **Step 4: Commit & push** `docs: 앱 내 가이드 마무리 및 CLAUDE.md 갱신`
