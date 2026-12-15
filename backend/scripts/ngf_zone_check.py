"""
임시 스크립트: NGF 정책 조회 API(/api/po/fw/4/rules)의 src/dst 멤버에 zone 값이 있는지 확인한다.

NGF는 존이 정책이 아니라 객체 속성이라 FAT가 존을 수집하지 않는다. 배치파일(From_Zone/To_Zone,
그룹 Zone) 생성에 쓸 수 있는지 보려고, 멤버별 키 목록과 zone 값 분포, 한 정책 안에서 존이 섞인
경우를 출력한다. 예상 값: 1=INT, 2=EXT, 3=DMZ, 5=ANY.

실행 (프로젝트 루트에서):
    # 등록된 NGF 장비 목록 보기
    python backend/scripts/ngf_zone_check.py --list
    # 등록된 장비로 (DB의 접속 정보 사용, 장비 이름·IP·ID 중 아무거나)
    python backend/scripts/ngf_zone_check.py --device <장비이름|IP|ID>
    # 직접 지정 (secret은 생략하면 입력 프롬프트)
    python backend/scripts/ngf_zone_check.py --host 10.0.0.1 --client-id myid
    # 옵션: --rule <fw_rule_id> 한 정책만 / --dump 3 원본 JSON 앞 3개 출력 / --json out.json 전체 응답 저장
"""
import argparse
import asyncio
import getpass
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from app.services.firewall.vendors.ngf import NGFClient

ZONE_NAMES = {1: "INT", 2: "EXT", 3: "DMZ", 5: "ANY"}


async def _ngf_devices() -> list:
    from sqlalchemy import func, select
    from app.db.session import SessionLocal
    from app.models import Device

    async with SessionLocal() as db:
        rows = await db.execute(select(Device).where(func.lower(Device.vendor) == "ngf").order_by(Device.name))
        return list(rows.scalars())


def _device_credentials(key: str) -> tuple[str, str, str]:
    from app.core.security import decrypt

    devices = asyncio.run(_ngf_devices())
    hit = [d for d in devices if key in (str(d.id), d.name, d.ip_address)]
    if not hit:
        sys.exit(f"NGF 장비 '{key}' 없음. --list 로 목록 확인")
    d = hit[0]
    print(f"장비: {d.name} ({d.ip_address})")
    return d.ip_address, d.username, decrypt(d.password)


def _zone_label(v) -> str:
    try:
        return f"{v}({ZONE_NAMES.get(int(v), '?')})"
    except (TypeError, ValueError):
        return f"{v!r}(?)"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--list", action="store_true", help="등록된 NGF 장비 목록")
    p.add_argument("--device", help="등록된 NGF 장비의 이름·IP·ID")
    p.add_argument("--host")
    p.add_argument("--client-id")
    p.add_argument("--secret", help="생략하면 NGF_SECRET 환경변수 또는 입력 프롬프트")
    p.add_argument("--rule", help="이 fw_rule_id 정책만 출력")
    p.add_argument("--dump", type=int, default=0, help="원본 정책 JSON 앞 N개 출력")
    p.add_argument("--json", help="전체 응답 JSON 저장 경로")
    a = p.parse_args()

    if a.list:
        for d in asyncio.run(_ngf_devices()):
            print(f"{d.id}\t{d.name}\t{d.ip_address}")
        return
    if a.device:
        host, cid, secret = _device_credentials(a.device)
    elif a.host and a.client_id:
        host, cid = a.host, a.client_id
        secret = a.secret or os.environ.get("NGF_SECRET") or getpass.getpass("API Client Secret: ")
    else:
        p.error("--list, --device 또는 --host/--client-id 필요")

    client = NGFClient(host, cid, secret)
    with client.session():
        if not client.token:
            sys.exit("로그인 실패")
        data = client.get_fw4_rules()
    if not data:
        sys.exit("정책 조회 실패")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"전체 응답 저장: {a.json}")

    rules = [r for r in data.get("result", []) if r.get("name") != "default"]
    if a.rule:
        rules = [r for r in rules if str(r.get("fw_rule_id")) == a.rule]
    for r in rules[:a.dump]:
        print(json.dumps(r, ensure_ascii=False, indent=2))

    stats = {side: {"members": 0, "with_zone": 0, "keys": Counter(), "zones": Counter()} for side in ("src", "dst")}
    mixed: list[tuple] = []
    no_zone_examples: list[tuple] = []
    for r in rules:
        rid = r.get("fw_rule_id")
        per_rule = {}
        for side in ("src", "dst"):
            s = stats[side]
            zones = set()
            for m in r.get(side) or []:
                s["members"] += 1
                s["keys"].update(m.keys() if isinstance(m, dict) else ["<dict 아님>"])
                if isinstance(m, dict) and "zone" in m:
                    s["with_zone"] += 1
                    s["zones"][_zone_label(m["zone"])] += 1
                    zones.add(m["zone"])
                elif len(no_zone_examples) < 10:
                    no_zone_examples.append((rid, side, m))
            per_rule[side] = zones
            if len(zones) > 1:
                mixed.append((rid, side, sorted(map(_zone_label, zones))))
        if a.rule:
            print(f"[{rid}] src 존={sorted(map(_zone_label, per_rule['src']))} "
                  f"dst 존={sorted(map(_zone_label, per_rule['dst']))}")
            for side in ("src", "dst"):
                for m in r.get(side) or []:
                    z = m.get("zone") if isinstance(m, dict) else None
                    print(f"  {side} {m.get('name') if isinstance(m, dict) else m}  zone={_zone_label(z)}")

    print(f"\n정책 {len(rules)}개 (default 제외)")
    for side, s in stats.items():
        print(f"\n== {side} ==")
        print(f"멤버 {s['members']}개 중 zone 키 있음 {s['with_zone']}개")
        print("멤버 키 빈도:", dict(s["keys"].most_common()))
        print("zone 값 분포:", dict(s["zones"].most_common()))
    print(f"\n한 정책의 같은 방향 안에서 존이 섞인 경우: {len(mixed)}건")
    for rid, side, zones in mixed[:20]:
        print(f"  {rid} {side}: {zones}")
    if no_zone_examples:
        print("\nzone 키 없는 멤버 예시:")
        for rid, side, m in no_zone_examples:
            print(f"  {rid} {side}: {m}")


if __name__ == "__main__":
    main()
