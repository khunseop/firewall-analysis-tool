# 문서 캡처 목록

앱 화면이 바뀌면 아래 목록대로 다시 찍어 같은 파일명으로 덮어쓴다.

## 촬영 원칙

- **Mock 데이터만** 쓴다. 실제 장비 IP·정책명·장비명이 보이면 찍지 않는다.
- 준비: 로컬에서 백엔드·프론트를 띄우고, 벤더 `Mock` 장비를 몇 대 등록해 동기화한다.
  (최초 캡처는 Mock이 생성한 더미 데이터만 든 로컬 `fat.db`로 찍었다. `PaloAlto-FW-01`도 이름만 Palo Alto인 Mock 더미 데이터)
- 브라우저 창 1440×900, 배율 1(css), PNG.
- 사내 전용 화면은 `../site/images/`에 둔다.

## 목록

| 파일 | 화면 | 준비 상태 |
|---|---|---|
| dashboard.png | `/` | 장비 5대 동기화 완료(1대 실패 상태여도 됨) |
| devices.png | `/devices` | 첫 장비 선택, **더 보기** 메뉴 열림 |
| device-form.png | `/devices` → 장비 등록 → 직접 입력 | 빈 양식 |
| policy-search.png | `/policies` | 장비 전체 선택, 상세 검색 열고 목적지 IP `겹침` `172.16.79.110` 검색 |
| policy-detail.png | `/policies` | 위 검색 결과 첫 행 클릭(상세 패널 열림) |
| objects.png | `/objects` | 장비 전체 선택, 네트워크 객체 탭, 로딩 완료 후 |
| edit-mode.png | `/policies` 편집모드 | `PaloAlto-FW-01`만 선택·검색 → 편집모드 → 2번째 행 비활성화를 변경 계획에 추가. **촬영 후 전체 취소** |
| edit-mode-plan.png | 위 상태에서 **CLI 생성** | 생성된 CLI 모달 |
| analysis.png | `/analysis` | "마지막 실행 현황" 표만 요소 캡처(사내 전용 버튼이 안 보이게) |
