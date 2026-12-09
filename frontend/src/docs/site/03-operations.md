# 서버 운영 (사내 전용)

사내 서버에서 FAT를 업데이트·재시작·백업하는 방법입니다. 사내 서버는 Windows이고, 저장소를 `git pull`해서 빌드합니다. 아래 명령은 **프로젝트 루트**(저장소를 받은 폴더)에서 실행합니다.

## 업데이트

동기화·분석·스케줄이 **돌고 있지 않을 때** 하세요. 실행 중에 서버를 내리면 그 작업은 중단되어 서버가 다시 뜰 때 실패로 정리되므로, 다시 실행해야 합니다.

1. **DB 백업**(아래 [백업](#백업))
2. 코드 받기: `git pull`
3. 백엔드 패키지: `.venv\Scripts\pip install -r backend\requirements.txt`
4. DB 스키마 반영: `.venv\Scripts\python backend\migrate.py`
5. 화면 빌드: `cd frontend` → `npm install` → `npm run build` → `cd ..`
6. 서버 재시작: 관리자 PowerShell에서 `Stop-ScheduledTask FAT-Server` → `Start-ScheduledTask FAT-Server`
7. 확인: 브라우저에서 강력 새로고침(Ctrl+Shift+R) 후 로그인, `http://<서버주소>:8000/api/v1/health` 응답 확인

`requirements.txt`·`package.json`이 바뀌지 않았다면 3번과 5번의 `npm install`은 건너뛰어도 됩니다. 4번은 매번 해도 안전합니다(바뀐 것이 없으면 아무 일도 하지 않음).

## 부팅 시 자동 시작

`scripts\setup_windows_autostart.ps1`이 Windows 작업 스케줄러에 `FAT-Server` 작업을 등록합니다. 처음 한 번만 하면 됩니다.

1. 스크립트 위쪽의 `$ProjectRoot`(프로젝트 루트)와 `$Port`(기본 8000)를 서버에 맞게 고칩니다.
2. 관리자 PowerShell에서: `powershell -ExecutionPolicy Bypass -File scripts\setup_windows_autostart.ps1`

등록되면 부팅 때 자동으로 뜨고, 죽으면 1분 뒤 다시 뜹니다. 포트 인바운드 방화벽 규칙도 함께 추가됩니다.

| 하고 싶은 것 | 명령(관리자 PowerShell) |
|---|---|
| 중지 / 시작 | `Stop-ScheduledTask FAT-Server` / `Start-ScheduledTask FAT-Server` |
| 상태 보기 | `Get-ScheduledTask FAT-Server` |
| 자동 시작 해제 | `Unregister-ScheduledTask FAT-Server -Confirm:$false` |

## 로그

| 파일 | 내용 |
|---|---|
| `logs\backend.log` | 앱 로그. 10MB마다 새 파일로 넘어가고 5개까지 보관합니다. 동기화 실패 원인의 상세 내용은 여기 있습니다. |
| `logs\server.log` | 자동 시작으로 띄운 서버의 콘솔 출력. 서버가 아예 안 뜰 때 먼저 봅니다. |

화면에서 보는 활동 기록은 [Notifications](/docs/settings#알림-notifications)입니다.

## 백업

모든 데이터는 `backend\fat.db` 파일 하나에 있습니다. 이 파일을 잃으면 장비 등록 정보·동기화 이력·분석 결과·변경 이력이 모두 사라집니다.

- 백업: `.venv\Scripts\python backend\scripts\backup_db.py`
  - 서버를 멈추지 않고 돌려도 됩니다.
  - 기본 저장 위치 `backups\fat-<날짜>-<시각>.db`, 최근 14개 보관. `--backup-dir <폴더> --keep 30`으로 바꿀 수 있습니다.
  - 정기 백업은 Windows 작업 스케줄러에 위 명령을 매일 등록하세요. 백업 폴더는 **다른 디스크나 공유 폴더**로 잡는 것이 좋습니다.
- 복구:
  1. 서버 중지
  2. 현재 `backend\fat.db`를 다른 이름으로 옮겨 둠(지우지 말 것)
  3. 고른 백업 파일을 `backend\fat.db`로 복사하고, 남아 있는 `fat.db-wal`·`fat.db-shm`을 지움
  4. 서버 시작 후 health 응답 확인

자세한 내용은 저장소의 `docs/BACKUP.md`를 보세요.

## 시스템 현황 가져오기

**Devices → 시스템 현황 가져오기**는 사내 시스템 현황 대시보드나 현황 엑셀 파일의 자산 정보를 읽어 FAT 장비 정보를 맞춥니다. 창 위쪽에서 읽어 올 곳을 고릅니다.

1. 읽어 오기
   - **대시보드에서 읽기**: 대시보드 주소(`http://<대시보드주소>:5012` 형식)를 넣고 **불러오기**. 읽기만 하며, 읽기에 성공한 주소는 다음부터 자동으로 채워집니다.
   - **엑셀 붙여넣기**: 대시보드에 접속할 수 없을 때 씁니다. 현황 파일(전체장비 시트)에서 **머리글 줄부터 A~AP 열을 통째로** 복사해 붙여넣고 **미리보기**.
     - 열 위치로 읽기 때문에 일부 열만 복사하면 값이 다른 칸으로 들어갑니다. 열 수나 머리글이 현황 파일과 다르면 미리보기의 경고에 표시됩니다.
     - 머리글 줄 위의 제목 줄이 같이 복사돼도 괜찮습니다(처음 10줄 안에서 머리글을 찾음).
2. 미리보기에서 바뀔 항목을 확인하고 골라서 **적용**합니다.
   - 대시보드 값으로 **덮어쓰는 것**: 호스트명, IP, HA 상대 장비 IP(호스트명 끝이 p/s 또는 1/2인 쌍으로 판정)
   - FAT에 **비어 있을 때만 채우는 것**: 모델, 시리얼, OS, 설치일, 위치 등
3. 적용 직후 같은 창에서 **되돌리기**할 수 있습니다. 창을 닫으면 되돌릴 수 없습니다(적용 내역은 Notifications에 남음).

- FAT에 **이미 등록된 장비만** 갱신합니다. 새 장비를 만들지 않습니다. 짝을 못 찾은 장비·자산은 목록으로 보여줍니다.
- IP나 벤더 같은 **연결 정보가 바뀐 장비**는 적용 후 연결 테스트를 하세요.
- 대시보드에서 폐기 상태인 장비는 경고로 표시됩니다.

## 사용자 PC 준비

- **SSH 링크**: 장비 목록의 SSH 아이콘으로 터미널을 열려면 PC마다 한 번 `http://<서버주소>:8000/ssh-handler.reg`를 받아 실행합니다. Windows 내장 OpenSSH를 `ssh://` 링크에 연결하며, 관리자 권한은 필요 없습니다.
