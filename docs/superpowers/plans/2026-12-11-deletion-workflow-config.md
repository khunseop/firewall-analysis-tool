# 삭제 워크플로우 설정 관리 개편 — 구현 계획

설계: `docs/superpowers/specs/2026-12-11-deletion-workflow-config-design.md`

각 단계는 테스트 먼저(RED) → 구현(GREEN) → 전체 pytest/tsc/lint → 커밋·푸시.

1. **config_store 기반** — `default_config()`(숨은 키 포함), `load_config()` 3상태, 모르는 키 보존. 테스트: `tests/test_dw_config_store.py`
2. **검증** — `validate_config()` 규칙 전부. 테스트 같은 파일
3. **저장·이력·되돌리기** — `save_config`, `list_history`, `get_version`(바뀐 경로 포함), `restore_version`
4. **fpat.yaml 1회 가져오기** — 앱 시작 시. 이후 읽기·쓰기 제거
5. **실행 경로** — `load_config_dict`가 손상 시 `DeletionWorkflowConfigError`. 파이프라인·미사용 NG 분석이 실패 사유로 남김
6. **API** — GET 응답 형태 변경, PUT 검증 422, 이력 3개, test-parsing, import 검증 경유, YAML 엔드포인트 삭제. 테스트: `tests/test_dw_config_api.py`
7. **프론트 API·모델** — `api/settings.ts` 타입·함수, 경로 기반 오류 매핑
8. **프론트 화면** — 섹션 재구성(상태·예외(+정규식)·기준·신청 정보 인식+시험·장비별·집계·공지·파일/엑셀·이력·백업)
9. **정리** — 예시 JSON 재생성, 가이드 문서 2개 갱신
10. **실화면 검증** — 개발 서버 + Playwright: 저장, 검증 오류 표시, 정규식 시험, 되돌리기, 손상 배너
