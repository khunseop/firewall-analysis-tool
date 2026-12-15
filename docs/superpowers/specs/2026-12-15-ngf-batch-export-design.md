# 광대역 정책 대체 — NGF 배치파일 내보내기 설계

작성일: 2026-12-15
상태: 검토 대기

## 1. 왜

NGF는 장비 UI에 "배치파일"(엑셀)을 올려 정책·객체를 만든다. 지금 광대역 정책 대체 결과는 Palo Alto 편집모드
붙여넣기 양식뿐이라 NGF는 사람이 손으로 옮긴다. 결과를 NGF 배치파일로 바로 받게 한다.
NGF 정책은 한 칸에 객체를 최대 60개까지만 넣을 수 있어, 많은 쪽은 그룹객체로 묶어 넣는다.

이후(B): Policies 페이지 편집모드를 NGF에서도 쓰게 확장 — 이번 범위 아님.

## 2. 목표 / 비목표

목표
- NGF 프로젝트 결과 화면에서 **그룹 배치파일**·**정책 배치파일** 두 엑셀을 받는다
- 존을 장비 값(1 INT, 2 EXT, 3 DMZ, 5 ANY)으로 채운다

비목표
- 장비에 직접 올리지 않는다(업로드는 사람이 장비 UI에서)
- 서비스 그룹객체는 만들지 않는다(양식 모름)
- 원본 빈 배치파일 양식 업로드 기능 없음

## 3. 검토한 방법

| 방법 | 장단점 |
|---|---|
| **① FAT가 양식을 직접 생성 (선택)** | 빠름. 장비와 양식이 다르면 칸 정의 한 곳만 고치면 됨 |
| ② 원본 빈 양식을 올려 채우기 | 호환성 확실하지만 양식 저장 화면이 더 필요 |

사용자가 ①을 골랐다. 원본 빈 양식은 받을 수 없음 — 다르면 사용자가 실제 배치파일에 붙여넣고 틀린 부분을 알려 줌.

## 4. 정해진 동작

### 4.1 존 수집 (NGF 동기화)
- 확인 결과: NGF 정책 조회 API(`/api/po/fw/4/rules`)의 `src`/`dst` 멤버마다 `zone`(숫자)이 있다(`backend/scripts/ngf_zone_check.py`).
- NGF 수집기가 `from_zone`/`to_zone`에 멤버 존을 이름으로 저장: 1→`INT`, 2→`EXT`, 3→`DMZ`, 5→`ANY`, 그 밖의 값은 숫자 그대로. 여러 개면 중복 없이 `,`로 잇는다(사용자: 섞이지 않음).
- 기존 칸 사용이라 스키마 변경 없음. Policies 화면에도 NGF 존이 보이게 된다.
- 배포 후 첫 동기화에서 NGF 정책의 존 칸이 빈 값→값으로 바뀐다 *(내 판단: 변경 이력/알림에 한 번 잡힐 수 있음 — 구현 때 확인)*.

### 4.2 분석정책의 존
- NGF 분석정책의 출발지존·목적지존 = 광대역 정책의 `from_zone`/`to_zone` (지금은 빈 값).
- 로그 CSV의 존 열은 NGF에서 계속 받지 않는다(범위 검사도 지금처럼 존 제외).
- 광대역 정책 존이 비어 있으면(재동기화 전) NGF 배치파일 버튼을 막고 "장비를 다시 동기화하세요"를 보여 준다.

### 4.3 그룹을 쓸지
- 출발지·목적지를 따로 본다. 그 쪽 객체가 **60개 이하 → 정책에 IP 직접**, **61개 이상 → 그룹객체 하나**(사용자 결정).
- 그룹 이름: `<분석정책명>_SRC` / `<분석정책명>_DST`. 48자를 넘으면 앞부분을 줄이고 접미사는 유지, 겹치면 번호 *(내 판단)*.
- 서비스가 60개를 넘는 정책은 그대로 내보내되 결과 화면·엑셀에 "서비스 60개 초과" 경고 *(내 판단)*.

### 4.4 그룹 배치파일
헤더 1행: `Zone | 그룹 이름 | 설명 | 객체 타입 | 객체 이름 | 도메인 이름 | IP | 객체 설명 | 사용 여부 | 구분`
- 멤버 1개 = 1행. Zone·그룹 이름·설명은 **모든 행에 반복** *(내 판단)*
- Zone: 그 쪽 존 숫자. 설명: `<분석정책명> 출발지`/`목적지` (128자 이내)
- 객체 타입: 단일 IP `H`, 대역(`/24` 등)·범위(`a-b`) `N`
- 객체 이름: 장비 자동 생성 규칙을 흉내 낸 `<IP>_<존 머리글자><타입>` (예: `10.1.1.7_IH`, `10.1.2.0/24_EN`; 존 머리글자 I/E/D/A) *(내 판단 — 첫 업로드에서 확인 필요)*
- 도메인 이름·객체 설명·사용 여부·구분: 빈칸

### 4.5 정책 배치파일
헤더 1·2행(1행 병합 = 상위 이름, 2행 = 세부). 칸 순서 *(사용자가 준 목록 + 목적지 대칭 구조로 가정)*:

`Rule Number | Rule Group | Rule Name | Enable | Action |`
`From: Zone | Group OBJ Name | Type(H/N/D) | Host, Network, Domain OBJ Name | IP, Domain | User Type | User, User Group |`
`To: Zone | Group OBJ Name | Type(H/N/D) | Host, Network, Domain OBJ Name | IP, Domain |`
`Service: Group OBJ Name | Service OBJ Name | Protocol | Service Port |`
`Time | Comment | Bidirection | Log | TCP Flag`

- 분석정책 1개 = 여러 행. **Rule Number는 모든 행**에, 1부터 차례로(사용자 결정)
- 첫 행만: Rule Group `default`, Rule Name = 분석정책명, Enable `1`, Action `ALLOW`, Comment = 지금 설명, Bidirection `0`, Log `1`, TCP Flag `0`. Time·User Type·User 빈칸
- 주소: 그룹이면 첫 행 `Group OBJ Name`에 그룹 이름. 아니면 IP를 한 행에 하나씩 `IP, Domain`에, `Type`은 H/N, `OBJ Name`은 비움(장비 자동 생성)
- Zone: 그 쪽에 값(그룹 또는 IP)이 있는 행마다 존 숫자 *(내 판단)*
- 서비스: 한 행에 하나, Protocol `TCP`/`UDP`, Service Port `443` 또는 `1024-65535` *(내 판단: 대소문자 미확인)*
- 행 순서 = 지금 분석정책 순서(광대역 정책 바로 위에 넣을 순서)
- 칸 정의(헤더·순서·고정값)는 한 상수에 모아, 양식이 다르면 거기만 고친다

### 4.6 화면
- 결과 단계: NGF 프로젝트면 "그룹 배치파일"·"정책 배치파일" 다운로드 버튼. 그룹이 필요 없으면 그룹 버튼 대신 "그룹 필요 없음" 표시
- 기존 엑셀·붙여넣기 텍스트는 그대로 둔다

## 5. 영향 받는 곳
- `services/firewall/vendors/ngf.py`(존 수집), `services/wide_policy/builder.py`(NGF 존), 새 `services/wide_policy/ngf_batch.py`, `endpoints/wide_policy.py`(다운로드 2개), 프론트 `wide-policy/ResultStep.tsx`·API
- 문서: `docs/07-wide-policy.md`, `docs/site/01-secui.md`(NGF 존 표시), CLAUDE.md 표

## 6. 빌더에게 맡기는 것
- 파일명, 엔드포인트 경로, 버튼 배치(크기 기준 준수)
- 엑셀 수식 주입 방지는 기존 `excel_safe` 사용
