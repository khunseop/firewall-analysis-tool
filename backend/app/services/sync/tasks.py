import asyncio
import logging
import json
from datetime import datetime
from typing import Any, List, Iterable, Dict, Optional, Tuple
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete, update, func
from sqlalchemy.exc import OperationalError
from sqlalchemy.future import select

from app import crud, models, schemas
from app.core.executors import IO_EXECUTOR
from app.db.session import SessionLocal
from app.models.policy_members import PolicyAddressMember, PolicyServiceMember
from app.models.analysis import RedundancyPolicySet
from app.services.sync.transform import (
    dataframe_to_pydantic,
    get_key_attribute,
    get_singular_name,
    normalize_value,
)
from app.services.sync.collector import create_collector_from_device
from app.services.firewall.interface import FirewallInterface
from app.services.policy_indexer import rebuild_policy_indices
from app.services.audit_log import log_activity

# 동적 세마포어를 위한 전역 변수
_device_sync_semaphore: asyncio.Semaphore | None = None

# SQLite 바인딩 변수 한도를 넘지 않도록 대량 삭제 시 IN절을 청킹 (policy_indexer.py와 동일 기준)
_SQLITE_IN_CHUNK = 800
# SSH 히트 수집 명령 응답 대기 기본값(초). 장비별 ssh_hit_timeout이 없을 때 사용
DEFAULT_SSH_HIT_TIMEOUT = 3600


def _chunked(items: list, size: int):
    """items를 size 단위 리스트로 잘라서 순서대로 내놓는다."""
    for i in range(0, len(items), size):
        yield items[i:i + size]


async def get_sync_semaphore() -> asyncio.Semaphore:
    """
    데이터베이스 설정값(sync_parallel_limit)을 읽어 동기화 병렬 처리를 위한 세마포어를 생성하거나 반환합니다.
    
    이 세마포어는 여러 장비의 동기화가 동시에 실행되어 시스템 자원(CPU, Memory, DB Connection)이 
    고갈되는 것을 방지하는 역할을 합니다.
    
    Returns:
        asyncio.Semaphore: 설정된 limit 값을 가진 세마포어 객체
    """
    global _device_sync_semaphore
    
    # 이미 생성된 세마포어가 있으면 재사용 (싱글톤 패턴과 유사)
    if _device_sync_semaphore is not None:
        return _device_sync_semaphore
    
    # DB에서 설정값 읽기 (설정이 없으면 기본값 4 사용)
    async with SessionLocal() as db:
        setting = await crud.settings.get_setting(db, key="sync_parallel_limit")
        if setting:
            limit = int(setting.value)
        else:
            # 기본 병렬 처리 제한값
            limit = 4
    
    # 세마포어 초기화: 지정된 limit 개수만큼의 비동기 작업만 동시 실행 허용
    _device_sync_semaphore = asyncio.Semaphore(limit)
    logging.info(f"[sync] 동기화 병렬 처리 개수 설정: {limit}")
    return _device_sync_semaphore


async def reset_sync_semaphore():
    """
    전역 세마포어 객체를 초기화합니다. 
    
    설정값이 변경된 경우 이 함수를 호출하여 다음 동기화 작업 시 
    DB에서 새로운 설정값을 읽어 세마포어를 재생성하도록 합니다.
    """
    global _device_sync_semaphore
    _device_sync_semaphore = None


async def _run_with_retry(coro_func, *args, retries: int = 3, base_delay: float = 1.0, **kwargs):
    """
    SQLite DB 락(database is locked) 경합으로 실패하는 작업을 지수 백오프로 재시도합니다.
    락 이외의 예외이거나 마지막 시도인 경우 즉시 재발생시킵니다.
    """
    for attempt in range(retries):
        try:
            return await coro_func(*args, **kwargs)
        except OperationalError as e:
            if 'locked' not in str(e).lower() or attempt == retries - 1:
                raise
            delay = base_delay * (2 ** attempt)
            logging.warning(f"[sync] DB 락으로 재시도 {attempt + 1}/{retries} ({delay}s 대기): {e}")
            await asyncio.sleep(delay)


# 사용이력 수집(_merge_hit_dates)이 채우는 정책 필드
_HIT_FIELDS = ('last_hit_date', 'hit_count', 'first_hit_date', 'unused_days', 'rule_create_date')


async def sync_data_task(
    device_id: int,
    data_type: str,
    items_to_sync: List[Any],
    preserve_hit_fields: bool = False,
) -> None:
    """
    특정 장비의 데이터(정책, 객체 등)를 데이터베이스와 대량(Bulk) 동기화합니다.
    
    기존 데이터와 새로 수집된 데이터를 비교하여:
    1. 신규 데이터: 생성(Insert)
    2. 변경 데이터: 수정(Update)
    3. 사라진 데이터: 삭제(Delete)
    
    모든 데이터 변경 내역은 ChangeLog 테이블에 기록됩니다.
    데이터 무결성을 위해 전체 프로세스는 단일 데이터베이스 트랜잭션 블록 내에서 실행됩니다.
    
    Args:
        device_id (int): 대상 방화벽 장비 ID
        data_type (str): 동기화할 데이터 유형 (policies, network_objects 등)
        items_to_sync (List[Any]): 수집되어 Pydantic 모델로 변환된 데이터 리스트
        preserve_hit_fields (bool): 이번 동기화에서 사용이력 수집이 실패한 경우 True.
            기존 정책의 사용이력 필드(_HIT_FIELDS)를 건드리지 않고 그대로 둔다.
    """
    logging.info(f"Starting sync for device_id: {device_id}, data_type: {data_type}")

    # 데이터 유형별 모델 매핑
    model_map = {
        "policies": models.Policy,
        "network_objects": models.NetworkObject,
        "network_groups": models.NetworkGroup,
        "services": models.Service,
        "service_groups": models.ServiceGroup,
    }
    model = model_map[data_type]
    key_attribute = get_key_attribute(data_type)

    def _make_key(obj: Any) -> Tuple:
        """
        데이터 비교를 위한 고유 키를 생성합니다.
        정책(policies)은 (vsys, rule_name) 조합을 사용하며, 다른 객체는 name 속성을 사용합니다.
        """
        if data_type == "policies":
            vsys = str(getattr(obj, "vsys", "") or "").strip().lower()
            # 장비 고유 ID(NGF fw_rule_id)가 있으면 그것으로 짝짓는다 — 정책명이 바뀌거나 겹쳐도 같은 정책으로 본다
            rule_id = getattr(obj, "rule_id", None)
            if rule_id:
                return (vsys if vsys else None, "rule_id", rule_id)
            return (vsys if vsys else None, getattr(obj, "rule_name"))
        return (getattr(obj, key_attribute),)

    def _object_name(key: Tuple, obj: Any) -> str:
        """변경 이력에 남길 이름. 정책은 ID로 짝지었어도 정책명으로 남긴다."""
        return getattr(obj, "rule_name") if data_type == "policies" else key[-1]

    # 새로 수집된 데이터를 키 기반 Map으로 변환
    items_to_sync_map = {_make_key(item): item for item in items_to_sync}

    async with SessionLocal() as db:
        try:
            # 1단계: 기존 DB 데이터를 한 번에 가져와서 Map으로 구성 (메모리 상에서 비교 준비)
            existing_items_query = await db.execute(select(model).where(model.device_id == device_id))
            existing_items = existing_items_query.scalars().all()
            existing_items_map = {_make_key(item): item for item in existing_items}

            # 정책 ID를 처음 받는 동기화: 예전 NGF 파싱은 rule_name에 정책 ID(fw_rule_id)를 넣었다.
            # 그런 기존 행을 ID 키로 옮겨 삭제+생성이 아닌 수정으로 처리한다(DB id·분석 결과·대기 변경 유지).
            if data_type == "policies":
                for key in items_to_sync_map:
                    if len(key) == 3 and key not in existing_items_map:
                        legacy = existing_items_map.get((key[0], key[2]))
                        if legacy is not None and not legacy.rule_id:
                            existing_items_map[key] = existing_items_map.pop((key[0], key[2]))

            # 변경 사항 저장을 위한 리스트 초기화
            items_to_create, items_to_update, ids_to_delete = [], [], []
            change_logs_to_create = []

            # 2단계: 신규/수정 데이터 분류
            for key, new_item in items_to_sync_map.items():
                existing_item = existing_items_map.get(key)
                if not existing_item:
                    # --- 신규 데이터 생성 ---
                    items_to_create.append(new_item.model_dump())
                    change_logs_to_create.append(schemas.ChangeLogCreate(
                        device_id=device_id, data_type=data_type, object_name=_object_name(key, new_item), action="created",
                        details=json.dumps(new_item.model_dump(), default=str)
                    ))
                else:
                    # --- 기존 데이터 업데이트 확인 ---
                    update_data = new_item.model_dump(exclude_unset=True)

                    # 2-1. 정책 데이터의 경우 '마지막 히트 일시(last_hit_date)' 변경 별도 체크
                    is_hit_date_changed = False
                    if data_type == "policies" and preserve_hit_fields:
                        # 수집 실패로 값이 비어 들어온 것이지 실제로 사용이력이 사라진 것이 아니다.
                        for field in _HIT_FIELDS:
                            update_data.pop(field, None)
                    elif data_type == "policies":
                        old_hit_date = getattr(existing_item, 'last_hit_date', None)
                        # exclude_unset=True로 누락될 수 있으므로 직접 접근
                        new_hit_date = getattr(new_item, 'last_hit_date', None)
                        
                        def _to_datetime(val):
                            """다양한 형식의 날짜 값을 Python naive datetime 객체로 변환합니다."""
                            if val is None:
                                return None
                            # 이미 datetime 객체인 경우
                            if isinstance(val, datetime):
                                if val.tzinfo is not None:
                                    return val.replace(tzinfo=None)
                                return val
                            # pandas Timestamp인 경우
                            if hasattr(val, 'to_pydatetime'):
                                try:
                                    dt = val.to_pydatetime()
                                    if dt.tzinfo is not None:
                                        return dt.replace(tzinfo=None)
                                    return dt
                                except Exception:
                                    pass
                            # 문자열인 경우 파싱 시도
                            if isinstance(val, str):
                                try:
                                    dt = datetime.strptime(val, "%Y-%m-%d %H:%M:%S")
                                    return dt
                                except (ValueError, TypeError):
                                    try:
                                        dt = pd.to_datetime(val).to_pydatetime()
                                        if dt.tzinfo is not None:
                                            return dt.replace(tzinfo=None)
                                        return dt
                                    except Exception:
                                        return None
                            return None

                        old_dt = _to_datetime(old_hit_date)
                        new_dt = _to_datetime(new_hit_date)

                        # 최신 수집된 값이 있으면 업데이트, 없으면 None으로 초기화 (Palo Alto 전용)
                        if new_dt is not None:
                            update_data['last_hit_date'] = new_dt
                            is_hit_date_changed = (old_dt != new_dt)
                        else:
                            update_data['last_hit_date'] = None
                            is_hit_date_changed = (old_dt is not None)

                    # 2-2. 실제 주요 필드들의 변경 여부(is_dirty) 확인
                    fields_to_compare = set(update_data.keys())
                    if data_type == "policies":
                        # 순서/히트 정보는 매 동기화마다 갱신되는 스냅샷 값이라 주요 변경 비교에서 제외
                        fields_to_compare -= {
                            'seq', 'last_hit_date', 'hit_count',
                            'first_hit_date', 'unused_days', 'rule_create_date',
                        }

                    is_dirty = any(
                        normalize_value(update_data.get(k)) != normalize_value(getattr(existing_item, k))
                        for k in fields_to_compare
                    )

                    # 2-3. 최종 업데이트 대상 결정
                    # 주요 필드가 바뀌었거나, 정책의 경우 히트 일시가 바뀌었을 때 업데이트 실행
                    needs_update = is_dirty or (data_type == "policies" and 'last_hit_date' in update_data)

                    if needs_update:
                        update_data["id"] = existing_item.id
                        if data_type == "policies" and is_dirty:
                            # 주요 정보(Source, Dest 등)가 바뀌면 분석을 위해 인덱싱 필요 표시
                            update_data["is_indexed"] = False
                            
                        items_to_update.append(update_data)

                        # 로깅 로직: 실제 변경이 있을 때만 로그 생성
                        if is_dirty:
                            change_logs_to_create.append(schemas.ChangeLogCreate(
                                device_id=device_id, data_type=data_type, object_name=_object_name(key, new_item), action="updated",
                                details=json.dumps({"before": {k: getattr(existing_item, k) for k in update_data if k != 'id'}, "after": update_data}, default=str)
                            ))
                        elif is_hit_date_changed: # 히트 일시만 바뀐 경우 전용 로그
                            change_logs_to_create.append(schemas.ChangeLogCreate(
                                device_id=device_id, data_type=data_type, object_name=_object_name(key, new_item), action="hit_date_updated",
                                details=json.dumps({"before": {"last_hit_date": old_hit_date}, "after": {"last_hit_date": new_hit_date}}, default=str)
                            ))

            # 3단계: 삭제 대상 분류 (수집 목록에 없는 기존 데이터)
            for key, existing_item in existing_items_map.items():
                if key not in items_to_sync_map:
                    ids_to_delete.append(existing_item.id)
                    # 삭제 시 before 스냅샷 저장 (핵심 필드만)
                    try:
                        before_data = {
                            c.name: getattr(existing_item, c.name)
                            for c in existing_item.__table__.columns
                            if c.name not in ('id', 'device_id')
                        }
                    except Exception:
                        before_data = None
                    change_logs_to_create.append(schemas.ChangeLogCreate(
                        device_id=device_id, data_type=data_type, object_name=_object_name(key, existing_item), action="deleted",
                        details=json.dumps({"before": before_data}, default=str) if before_data else None,
                    ))

            # 4단계: 실제 DB 반영 (단일 트랜잭션 블록)
            # 4-1. 삭제 처리 (정책 삭제 시 연관된 멤버 정보부터 삭제)
            if ids_to_delete:
                if data_type == "policies":
                    for chunk in _chunked(ids_to_delete, _SQLITE_IN_CHUNK):
                        await db.execute(delete(PolicyAddressMember).where(PolicyAddressMember.policy_id.in_(chunk)))
                        await db.execute(delete(PolicyServiceMember).where(PolicyServiceMember.policy_id.in_(chunk)))
                    # SQLite는 PRAGMA foreign_keys=ON이 아니라서 ondelete="CASCADE"가 실제로
                    # 동작하지 않는다. 명시적으로 지우지 않으면 중복분석 결과가 삭제된
                    # policy_id를 참조하는 고아 행으로 남아 이후 export에서 조용히 누락된다.
                    # 단, policy_id만 지우면 같은 set_number의 짝(상위/하위 정책)이 남아
                    # 파트너 없는 singleton 세트가 되어 "항상 유지"로 오분류되므로,
                    # 삭제된 정책이 속한 세트(task_id, set_number) 전체를 함께 지운다.
                    orphan_set_keys = []
                    for chunk in _chunked(ids_to_delete, _SQLITE_IN_CHUNK):
                        orphan_set_keys.extend((await db.execute(
                            select(RedundancyPolicySet.task_id, RedundancyPolicySet.set_number)
                            .where(RedundancyPolicySet.policy_id.in_(chunk))
                            .distinct()
                        )).all())
                    if orphan_set_keys:
                        sets_by_task: Dict[int, set] = {}
                        for task_id_, set_number_ in orphan_set_keys:
                            sets_by_task.setdefault(task_id_, set()).add(set_number_)
                        for task_id_, set_numbers in sets_by_task.items():
                            await db.execute(
                                delete(RedundancyPolicySet).where(
                                    RedundancyPolicySet.task_id == task_id_,
                                    RedundancyPolicySet.set_number.in_(set_numbers),
                                )
                            )
                for chunk in _chunked(ids_to_delete, _SQLITE_IN_CHUNK):
                    await db.execute(delete(model).where(model.id.in_(chunk)))

            # 4-2. 대량 생성 (Bulk Insert)
            if items_to_create:
                await db.run_sync(lambda sync_session: sync_session.bulk_insert_mappings(model, items_to_create))

            # 4-3. 대량 수정 (Bulk Update)
            if items_to_update:
                await db.run_sync(lambda sync_session: sync_session.bulk_update_mappings(model, items_to_update))

            # 4-4. 변경 로그 일괄 생성
            if change_logs_to_create:
                await crud.change_log.create_change_logs(db, change_logs=change_logs_to_create)

            # 5단계: 최종 커밋 - 모든 작업이 성공해야만 DB에 반영됨
            await db.commit()

            logging.info(f"Sync for {data_type} completed. "
                         f"Created: {len(items_to_create)}, Updated: {len(items_to_update)}, Deleted: {len(ids_to_delete)}")

        except Exception as e:
            # 오류 발생 시 모든 변경 사항 롤백
            await db.rollback()
            logging.error(f"Failed to sync {data_type} for device_id {device_id}: {e}", exc_info=True)
            raise


async def _collect_last_hit_date_parallel(
    collector,
    device: models.Device,
    vsys_list: List[str] | None,
    loop: asyncio.AbstractEventLoop,
    failures: list | None = None,
) -> pd.DataFrame | None:
    """
    메인 장비와 HA Peer 장비로부터 정책 히트 정보(last_hit_date)를 병렬로 수집하여 통합합니다.
    
    HA 환경에서는 트래픽이 양쪽 장비로 분산될 수 있으므로, 양쪽의 데이터를 모두 수집한 뒤 
    각 정책별로 더 최신의 히트 시간을 선택하여 병합합니다.
    
    Args:
        collector: 메인 장비용 Collector 객체
        device: 데이터베이스에 저장된 장비 정보 모델
        vsys_list: 수집 대상 가상 시스템(VSYS) 리스트
        loop: 비동기 실행을 위한 이벤트 루프
        failures: 주면 메인/HA Peer 중 수집에 실패한 쪽의 설명을 담는다 — 한쪽만 실패하면 나머지
            반쪽 데이터로 저장되므로 호출부가 사용자에게 알릴 수 있게 한다.
        
    Returns:
        pd.DataFrame | None: 정책별 최신 히트 정보가 포함된 DataFrame 또는 수집 실패 시 None
    """
    async def _collect_main_device() -> pd.DataFrame | None:
        """메인 장비로부터 히트 정보 수집"""
        try:
            if device.use_ssh_for_last_hit_date:
                logging.info("[orchestrator] Collecting main device last_hit_date via SSH.")
                return await loop.run_in_executor(
                    IO_EXECUTOR,
                    lambda: collector.export_last_hit_date_ssh(vsys=vsys_list, os_version=device.os_version, command_mode=device.ssh_hit_command_mode, timeout=device.ssh_hit_timeout or DEFAULT_SSH_HIT_TIMEOUT)
                )
            else:
                logging.info("[orchestrator] Collecting main device last_hit_date via API.")
                return await loop.run_in_executor(
                    IO_EXECUTOR,
                    lambda: collector.export_last_hit_date(vsys=vsys_list)
                )
        except Exception as e:
            logging.warning(f"[orchestrator] Failed to collect last_hit_date from main device {device.name} (ssh_timeout={device.ssh_hit_timeout or DEFAULT_SSH_HIT_TIMEOUT}s): {e}")
            if failures is not None:
                failures.append(f"메인 장비: {str(e)[:150]}")
            return None
    
    async def _collect_ha_peer() -> pd.DataFrame | None:
        """HA Peer 장비로부터 히트 정보 수집 (설정된 경우에만 실행)"""
        if not device.ha_peer_ip:
            return None
            
        ha_collector = None
        try:
            logging.info(f"[orchestrator] Collecting HA peer ({device.ha_peer_ip}) last_hit_date.")
            # HA Peer용 임시 Collector 생성
            ha_collector = create_collector_from_device(device, use_ha_ip=True)
            
            # 연결 수립 (동기 함수이므로 run_in_executor 사용)
            await loop.run_in_executor(IO_EXECUTOR, ha_collector.connect)
            
            # 히트 정보 수집
            if device.use_ssh_for_last_hit_date:
                hit_date_df = await loop.run_in_executor(
                    IO_EXECUTOR,
                    lambda: ha_collector.export_last_hit_date_ssh(vsys=vsys_list, os_version=device.os_version, command_mode=device.ssh_hit_command_mode, timeout=device.ssh_hit_timeout or DEFAULT_SSH_HIT_TIMEOUT)
                )
            else:
                hit_date_df = await loop.run_in_executor(
                    IO_EXECUTOR,
                    lambda: ha_collector.export_last_hit_date(vsys=vsys_list)
                )
            
            return hit_date_df
        except Exception as e:
            logging.warning(f"[orchestrator] Failed to collect last_hit_date from HA peer {device.ha_peer_ip} (ssh_timeout={device.ssh_hit_timeout or DEFAULT_SSH_HIT_TIMEOUT}s): {e}")
            if failures is not None:
                failures.append(f"HA 피어({device.ha_peer_ip}): {str(e)[:150]}")
            return None
        finally:
            # HA Peer 연결 종료
            if ha_collector:
                try:
                    await loop.run_in_executor(IO_EXECUTOR, ha_collector.disconnect)
                except Exception:
                    pass
    
    # 1. 병렬 처리: asyncio.gather를 사용하여 메인과 HA Peer 정보를 동시에 수집 (속도 최적화)
    main_result, ha_result = await asyncio.gather(
        _collect_main_device(),
        _collect_ha_peer(),
        return_exceptions=False
    )
    
    # 2. 결과 병합 로직: (vsys, rule_name) 조합을 기준으로 최신 날짜 선택
    
    # 케이스 A: 양쪽 모두 데이터가 없는 경우
    if (main_result is None or main_result.empty) and (ha_result is None or ha_result.empty):
        logging.info("[orchestrator] No last_hit_date records collected from either device.")
        return None

    # 케이스 B: 메인 장비 데이터만 없는 경우 (HA Peer 데이터 사용)
    if main_result is None or main_result.empty:
        hit_date_df = ha_result.copy()
        hit_date_df['last_hit_date'] = pd.to_datetime(hit_date_df['last_hit_date'], errors='coerce')
        # 중복 제거 (최신 날짜 우선)
        hit_date_df = hit_date_df.sort_values('last_hit_date', ascending=False, na_position='last')
        subset = ['vsys', 'rule_name'] if 'vsys' in hit_date_df.columns else ['rule_name']
        # last_hit_date가 없어도 hit_count(예: 0회)는 유효한 정보이므로 rule_name 기준으로만 필터링
        return hit_date_df[hit_date_df['rule_name'].notna()].drop_duplicates(subset=subset, keep='first')

    # 케이스 C: HA Peer 데이터만 없는 경우 (메인 장비 데이터 사용)
    if ha_result is None or ha_result.empty:
        hit_date_df = main_result.copy()
        hit_date_df['last_hit_date'] = pd.to_datetime(hit_date_df['last_hit_date'], errors='coerce')
        # 중복 제거 (최신 날짜 우선)
        hit_date_df = hit_date_df.sort_values('last_hit_date', ascending=False, na_position='last')
        subset = ['vsys', 'rule_name'] if 'vsys' in hit_date_df.columns else ['rule_name']
        # last_hit_date가 없어도 hit_count(예: 0회)는 유효한 정보이므로 rule_name 기준으로만 필터링
        return hit_date_df[hit_date_df['rule_name'].notna()].drop_duplicates(subset=subset, keep='first')

    # 케이스 D: 둘 다 있는 경우 - 데이터 병합 및 최신 시간 추출
    main_df = main_result.copy()
    main_df['last_hit_date'] = pd.to_datetime(main_df['last_hit_date'], errors='coerce')

    ha_df = ha_result.copy()
    ha_df['last_hit_date'] = pd.to_datetime(ha_df['last_hit_date'], errors='coerce')

    # 두 장비의 데이터를 하나로 합침
    combined_df = pd.concat([main_df, ha_df], ignore_index=True)

    # 정렬: 최신 날짜 순, 빈 값은 뒤로
    combined_df_sorted = combined_df.sort_values('last_hit_date', ascending=False, na_position='last')

    # 중복 제거: 같은 정책(vsys + rule_name)에 대해 가장 먼저 나오는(즉, 가장 최신인) 레코드만 유지
    subset = ['vsys', 'rule_name'] if 'vsys' in combined_df.columns else ['rule_name']
    hit_date_df = combined_df_sorted.drop_duplicates(subset=subset, keep='first')

    # last_hit_date가 없어도 hit_count(예: 0회)는 유효한 정보이므로 rule_name 기준으로만 필터링
    return hit_date_df[hit_date_df['rule_name'].notna()].copy()


async def _get_existing_hit_date_count(device_id: int) -> int:
    """DB에 이미 저장된, last_hit_date가 채워진 정책 건수를 조회합니다 (수집 실패 감지용 기준값)."""
    async with SessionLocal() as db:
        result = await db.execute(
            select(func.count()).select_from(models.Policy).where(
                models.Policy.device_id == device_id,
                models.Policy.last_hit_date.isnot(None),
            )
        )
        return result.scalar_one()


_DATA_TYPE_LABELS = {
    "network_objects": "네트워크 객체", "network_groups": "네트워크 그룹",
    "services": "서비스", "service_groups": "서비스 그룹", "policies": "정책",
}


def describe_sync_failure(last_step: Optional[str], error: BaseException) -> str:
    """실패 시 장비에 남길 단계 문구 — 어디까지 갔고 왜 실패했는지 (예: '정책 수집 중 실패: API 요청 시간 초과')."""
    reason = (str(error).strip().splitlines() or [""])[0][:150] or type(error).__name__
    return f"{last_step} 실패: {reason}" if last_step else f"실패: {reason}"


def should_collect_nat(device, collector) -> bool:
    """장비 설정에서 NAT 수집을 켰고, 벤더 수집기가 NAT 수집을 지원할 때만 True."""
    if not getattr(device, "collect_nat_rules", False):
        return False
    return type(collector).export_nat_rules is not FirewallInterface.export_nat_rules


async def _update_status(device_id: int, step: str, status: str = "in_progress") -> models.Device | None:
    """장비 동기화 상태를 갱신하고 최신 device 객체를 반환합니다 (장비가 없으면 None)."""
    async with SessionLocal() as db:
        device = await crud.device.get_device(db=db, device_id=device_id)
        if device:
            await crud.device.update_sync_status(db, device=device, status=status, step=step)
            await db.commit()
        return device


def _merge_hit_dates(policies_df: pd.DataFrame, hit_date_df: pd.DataFrame) -> pd.DataFrame:
    """수집된 히트 정보(last_hit_date/hit_count/first_hit_date/unused_days/rule_create_date)를
    정책 DataFrame에 병합합니다 (순수 pandas 연산). hit_date_df에 없는 컬럼은 건드리지 않는다
    (예: API 경로는 rule_create_date가 없으므로 기존 policies_df 값을 그대로 유지)."""
    def normalize_rule_name(name):
        if pd.isna(name): return None
        s = str(name).strip()
        return s if s and s.lower() not in {"nan", "none", "-", ""} else None

    def normalize_vsys(vsys_val):
        if pd.isna(vsys_val): return None
        s = str(vsys_val).strip().lower()
        return s if s and s.lower() not in {"nan", "none", "-", ""} else None

    policies_df['rule_name_normalized'] = policies_df['rule_name'].apply(normalize_rule_name)
    hit_date_df['rule_name_normalized'] = hit_date_df['rule_name'].apply(normalize_rule_name)

    if 'vsys' in policies_df.columns:
        policies_df['vsys_normalized'] = policies_df['vsys'].apply(normalize_vsys)
    if 'vsys' in hit_date_df.columns:
        hit_date_df['vsys_normalized'] = hit_date_df['vsys'].apply(normalize_vsys)

    # 히트 정보가 있는 레코드만 필터링 후 병합
    hit_date_df = hit_date_df[hit_date_df['rule_name_normalized'].notna()].copy()

    hit_date_df['last_hit_date_new'] = pd.to_datetime(hit_date_df['last_hit_date'], errors='coerce')

    merge_keys = ['vsys_normalized', 'rule_name_normalized'] if 'vsys_normalized' in policies_df.columns and 'vsys_normalized' in hit_date_df.columns else ['rule_name_normalized']

    merge_cols = merge_keys + ['last_hit_date_new']

    has_hit_count = 'hit_count' in hit_date_df.columns
    if has_hit_count:
        hit_date_df = hit_date_df.rename(columns={'hit_count': 'hit_count_new'})
        merge_cols = merge_cols + ['hit_count_new']

    has_first_hit = 'first_hit_date' in hit_date_df.columns
    if has_first_hit:
        hit_date_df['first_hit_date_new'] = pd.to_datetime(hit_date_df['first_hit_date'], errors='coerce')
        merge_cols = merge_cols + ['first_hit_date_new']

    has_rule_create = 'rule_create_date' in hit_date_df.columns
    if has_rule_create:
        hit_date_df['rule_create_date_new'] = pd.to_datetime(hit_date_df['rule_create_date'], errors='coerce')
        merge_cols = merge_cols + ['rule_create_date_new']

    has_unused_days = 'unused_days' in hit_date_df.columns
    if has_unused_days:
        hit_date_df = hit_date_df.rename(columns={'unused_days': 'unused_days_new'})
        merge_cols = merge_cols + ['unused_days_new']

    merged_df = pd.merge(policies_df, hit_date_df[merge_cols], on=merge_keys, how="left")

    def choose_latest(row):
        new_val = row.get('last_hit_date_new')
        if pd.notna(new_val):
            return new_val.to_pydatetime() if hasattr(new_val, 'to_pydatetime') else new_val
        return None

    def to_pydatetime_or_none(v):
        if pd.isna(v):
            return None
        return v.to_pydatetime() if hasattr(v, 'to_pydatetime') else v

    merged_df['last_hit_date'] = merged_df.apply(choose_latest, axis=1)
    drop_cols = ['last_hit_date_new', 'rule_name_normalized', 'vsys_normalized']
    if has_hit_count:
        merged_df['hit_count'] = merged_df['hit_count_new'].apply(lambda v: int(v) if pd.notna(v) else None)
        drop_cols.append('hit_count_new')
    if has_first_hit:
        merged_df['first_hit_date'] = merged_df['first_hit_date_new'].apply(to_pydatetime_or_none)
        drop_cols.append('first_hit_date_new')
    if has_rule_create:
        merged_df['rule_create_date'] = merged_df['rule_create_date_new'].apply(to_pydatetime_or_none)
        drop_cols.append('rule_create_date_new')
    if has_unused_days:
        merged_df['unused_days'] = merged_df['unused_days_new'].apply(lambda v: int(v) if pd.notna(v) else None)
        drop_cols.append('unused_days_new')
    return merged_df.drop(columns=drop_cols, errors='ignore')


async def _index_and_finalize(device_id: int) -> None:
    """정책 재인덱싱, 성공 상태 반영, 동기화 이력 저장을 수행합니다."""
    async with SessionLocal() as db:
        device = await crud.device.get_device(db=db, device_id=device_id)
        if not device:
            return
        await crud.device.update_sync_status(db, device=device, status="in_progress", step="정책 인덱싱 중")
        await db.commit()

        # 변경되었거나 인덱싱되지 않은 정책들 재인덱싱 (Full-text search용)
        result = await db.execute(select(models.Policy).where(models.Policy.device_id == device_id, models.Policy.is_indexed == False))
        policies_to_index = result.scalars().all()
        if policies_to_index:
            await rebuild_policy_indices(db=db, device_id=device_id, policies=policies_to_index)
            for p in policies_to_index: p.is_indexed = True
            db.add_all(policies_to_index)
            await db.commit()

        # 최종 상태 업데이트: 성공
        device_to_update = await crud.device.get_device(db=db, device_id=device_id)
        if device_to_update:
            await crud.device.update_sync_status(db=db, device=device_to_update, status="success")
            await crud.device.update_device_stats_cache(db=db, device_id=device_id)

        # 동기화 이력 저장 (정책 diff 비교용)
        policy_count_result = await db.execute(
            select(func.count()).select_from(models.Policy).where(models.Policy.device_id == device_id)
        )
        total_policies = policy_count_result.scalar_one()

        network_object_count_result = await db.execute(
            select(func.count()).select_from(models.NetworkObject).where(models.NetworkObject.device_id == device_id)
        )
        network_group_count_result = await db.execute(
            select(func.count()).select_from(models.NetworkGroup).where(models.NetworkGroup.device_id == device_id)
        )
        total_network_objects = network_object_count_result.scalar_one() + network_group_count_result.scalar_one()

        service_count_result = await db.execute(
            select(func.count()).select_from(models.Service).where(models.Service.device_id == device_id)
        )
        service_group_count_result = await db.execute(
            select(func.count()).select_from(models.ServiceGroup).where(models.ServiceGroup.device_id == device_id)
        )
        total_services = service_count_result.scalar_one() + service_group_count_result.scalar_one()

        sync_at = datetime.now(ZoneInfo("Asia/Seoul")).replace(tzinfo=None)

        db.add(models.SyncHistory(
            device_id=device_id,
            sync_at=sync_at,
            total_policies=total_policies,
            total_network_objects=total_network_objects,
            total_services=total_services,
            created_count=0,
            updated_count=0,
            deleted_count=0,
        ))
        await db.commit()
        await log_activity(
            db,
            title="동기화 완료",
            message=f"'{device.name}' 동기화 완료 (정책 {total_policies}건)",
            type="success",
            category="sync",
            device_id=device_id,
            device_name=device.name,
        )


async def run_sync_all_orchestrator(device_id: int) -> None:
    """
    특정 장비에 대한 전체 동기화 프로세스를 관리하는 오케스트레이터입니다.
    
    프로세스 순서:
    1. 병렬 처리 제한을 위한 세마포어 획득
    2. 장비 연결 및 상태 업데이트 (Connecting...)
    3. 데이터 수집 시퀀스 실행 (객체 -> 서비스 -> 정책)
    4. (Palo Alto 한정) 정책 히트 정보 수집 및 병합
    5. 데이터베이스 동기화 (sync_data_task 호출)
    6. 정책 전문 검색 인덱스 재구성 (Indexing...)
    7. 최종 상태 업데이트 (Success/Failure)
    
    Args:
        device_id (int): 동기화할 장비의 ID
    """
    # 1. 동기화 병렬 처리 제한 (Semaphore 적용)
    semaphore = await get_sync_semaphore()
    async with semaphore:
        logging.info(f"[orchestrator] Starting sync-all for device_id={device_id}")
        device = None
        
        # 2. 초기 상태 설정 및 장비 정보 로드
        async with SessionLocal() as db:
            device = await crud.device.get_device(db=db, device_id=device_id)
            if not device:
                logging.warning(f"[orchestrator] Device not found: id={device_id}")
                return
            # 상태 업데이트: 연결 중
            await crud.device.update_sync_status(db=db, device=device, status="in_progress", step="연결 중")
            await db.commit()
            await log_activity(
                db,
                title="동기화 시작",
                message=f"'{device.name}' ({device.ip_address}) 동기화 시작",
                type="info",
                category="sync",
                device_id=device.id,
                device_name=device.name,
            )

        collector = create_collector_from_device(device)
        loop = asyncio.get_running_loop()

        try:
            # 3. 장비 연결 (동기 함수이므로 run_in_executor 사용)
            await loop.run_in_executor(IO_EXECUTOR, getattr(collector, 'connect', lambda: None))
            
            # 연결 성공 후 상태 업데이트
            device = await _update_status(device_id, "연결됨")

            # 3-1. 리소스 한도(임계치) 자동 수집 (Palo Alto 전용, manual 플래그가 False인 항목만 갱신)
            if device.vendor == 'paloalto':
                device = await _update_status(device_id, "리소스 한도 수집 중")
                try:
                    limits = await loop.run_in_executor(IO_EXECUTOR, collector.export_resource_limits)
                    if limits:
                        async with SessionLocal() as db:
                            device_row = await crud.device.get_device(db, device_id)
                            if device_row:
                                await crud.device.update_collected_thresholds(db, device_row, limits)
                                await db.commit()
                except Exception as e:
                    logging.warning(f"Failed to collect resource limits for device {device_id}: {e}. Continuing sync...", exc_info=True)

                # 3-2. 시스템 기본 정보(hostname/uptime/model/serial/sw-version/multi-vsys) 자동 수집
                # (Palo Alto 전용, manual 플래그가 False인 항목만 갱신, uptime은 항상 갱신)
                device = await _update_status(device_id, "시스템 정보 수집 중")
                try:
                    info = await loop.run_in_executor(IO_EXECUTOR, collector.export_system_info)
                    if info:
                        async with SessionLocal() as db:
                            device_row = await crud.device.get_device(db, device_id)
                            if device_row:
                                await crud.device.update_collected_system_info(db, device_row, info)
                                await db.commit()
                except Exception as e:
                    logging.warning(f"Failed to collect system info for device {device_id}: {e}. Continuing sync...", exc_info=True)

            # 4. 데이터 수집 시퀀스 정의 (종속성 관계에 따라 순차 진행)
            collection_sequence = [
                ("network_objects", "네트워크 객체 수집 중", collector.export_network_objects, schemas.NetworkObjectCreate),
                ("network_groups", "네트워크 그룹 수집 중", collector.export_network_group_objects, schemas.NetworkGroupCreate),
                ("services", "서비스 수집 중", collector.export_service_objects, schemas.ServiceCreate),
                ("service_groups", "서비스 그룹 수집 중", collector.export_service_group_objects, schemas.ServiceGroupCreate),
                ("policies", "정책 수집 중", collector.export_security_rules, schemas.PolicyCreate),
            ]

            completed_msg_map = {
                "network_objects": "네트워크 객체 수집 완료",
                "network_groups": "네트워크 그룹 수집 완료",
                "services": "서비스 수집 완료",
                "service_groups": "서비스 그룹 수집 완료",
                "policies": "정책 수집 완료",
            }

            collected_dfs = {}
            for data_type, step_msg, export_func, schema_create in collection_sequence:
                # 상태 업데이트: 각 단계 시작
                device = await _update_status(device_id, step_msg)

                # 실제 데이터 수집 수행 (Network I/O가 발생하는 부분)
                logging.info(f"[orchestrator] Starting export for {data_type}")
                df = await loop.run_in_executor(IO_EXECUTOR, export_func)
                collected_dfs[data_type] = pd.DataFrame() if df is None else df
                logging.info(f"[orchestrator] Export completed for {data_type}, rows: {len(collected_dfs[data_type])}")

                # 상태 업데이트: 각 단계 완료
                device = await _update_status(device_id, completed_msg_map.get(data_type, f"{data_type} 수집 완료"))

            # 4-1. NAT 정책 수집 (장비 설정에서 켠 장비 + 지원 벤더만). 실패해도 동기화는 계속하고 기존 NAT 목록을 유지한다.
            nat_rules = None
            if should_collect_nat(device, collector):
                device = await _update_status(device_id, "NAT 정책 수집 중")
                try:
                    nat_rules = await loop.run_in_executor(IO_EXECUTOR, collector.export_nat_rules)
                except Exception as e:
                    logging.warning(f"Failed to collect NAT rules for device {device_id}: {e}. Continuing sync...", exc_info=True)
                    async with SessionLocal() as db:
                        await log_activity(
                            db,
                            title="NAT 정책 수집 실패",
                            message=f"'{device.name}' NAT 정책을 수집하지 못했습니다(기존 NAT 목록은 유지): {str(e)[:200]}",
                            type="warning",
                            category="sync",
                            device_id=device_id,
                            device_name=device.name,
                        )

            # 5. 후처리: 정책 히트(사용 이력) 정보 수집 (Palo Alto 전용)
            collect_hit_date = getattr(device, 'collect_last_hit_date', True) if device else True
            # 사용이력 수집이 실패하면 기존 최근 사용일을 지우지 않도록 DB 반영 단계에 알린다
            hit_collection_failed = False
            
            if device.vendor == 'paloalto' and collect_hit_date:
                logging.info(f"[orchestrator] Palo Alto device detected. Starting last_hit_date collection for device_id={device_id}")
                device = await _update_status(device_id, "사용이력 수집 중")
                # 수집 실패/이상 여부를 판단하기 위해 기존에 저장돼 있던 사용이력 건수를 먼저 확인
                previous_hit_date_count = await _get_existing_hit_date_count(device_id)
                try:
                    policies_df = collected_dfs["policies"]
                    vsys_list = policies_df["vsys"].unique().tolist() if "vsys" in policies_df.columns and not policies_df["vsys"].isnull().all() else None

                    # 메인과 HA Peer로부터 병렬 수집
                    hit_failures: list = []
                    hit_date_df = await _collect_last_hit_date_parallel(
                        collector=collector,
                        device=device,
                        vsys_list=vsys_list,
                        loop=loop,
                        failures=hit_failures,
                    )

                    if hit_date_df is not None and not hit_date_df.empty:
                        # 수집된 히트 정보와 정책 목록 병합 처리
                        collected_dfs["policies"] = _merge_hit_dates(policies_df, hit_date_df)
                        new_hit_date_count = int(collected_dfs["policies"]["last_hit_date"].notna().sum())

                        # 히트 정보 수집 완료 상태 업데이트
                        device = await _update_status(device_id, "사용이력 수집 완료")

                        # 이전에는 이력이 있었는데 이번 수집 결과가 전부 비어있다면(파싱 실패 등)
                        # 조용히 기존 값을 지우지 말고 경고를 남긴다.
                        if previous_hit_date_count > 0 and new_hit_date_count == 0:
                            hit_collection_failed = True
                            logging.warning(
                                f"[orchestrator] Usage history collected but all last_hit_date values are empty "
                                f"for device {device_id} (previously {previous_hit_date_count} populated)."
                            )
                            async with SessionLocal() as db:
                                await log_activity(
                                    db,
                                    title="사용이력 수집 이상 감지",
                                    message=f"'{device.name}' 사용이력 수집 결과가 모두 비어 있습니다 (이전 {previous_hit_date_count}건 보유). 기존 사용이력은 그대로 유지됩니다. 장비 연결/자격 증명을 확인하세요.",
                                    type="warning",
                                    category="sync",
                                    device_id=device_id,
                                    device_name=device.name,
                                )
                    elif previous_hit_date_count > 0:
                        # 수집 자체가 완전히 비어 반환된 경우 (예외는 아니지만 사실상 실패)
                        hit_collection_failed = True
                        logging.warning(
                            f"[orchestrator] No usage history collected for device {device_id}, "
                            f"but device previously had {previous_hit_date_count} populated records."
                        )
                        async with SessionLocal() as db:
                            await log_activity(
                                db,
                                title="사용이력 수집 실패",
                                message=f"'{device.name}' 사용이력을 수집하지 못했습니다 (이전 {previous_hit_date_count}건 보유). 기존 사용이력은 그대로 유지됩니다. 장비 연결/자격 증명을 확인하세요.",
                                type="warning",
                                category="sync",
                                device_id=device_id,
                                device_name=device.name,
                            )
                    # 한쪽(메인/HA 피어) 수집 실패는 예외 없이 반쪽 데이터로 이어진다. 반쪽으로 덮어쓰면
                    # 다른 쪽에서만 쓰인 정책이 미사용처럼 보여 삭제 대상이 될 수 있으므로 기존 값을
                    # 유지하고 알린다(위에서 이미 알렸으면 생략, 이전 이력이 없던 장비의 실패도 포함).
                    if hit_failures and not hit_collection_failed:
                        hit_collection_failed = True
                        partial = hit_date_df is not None and not hit_date_df.empty
                        async with SessionLocal() as db:
                            await log_activity(
                                db,
                                title="사용이력 일부 수집 실패" if partial else "사용이력 수집 실패",
                                message=(
                                    f"'{device.name}' 사용이력 수집 실패 — {'; '.join(hit_failures)}. "
                                    "이번 동기화에서는 사용이력을 갱신하지 않고 기존 값을 유지합니다."
                                ),
                                type="warning",
                                category="sync",
                                device_id=device_id,
                                device_name=device.name,
                            )
                except Exception as e:
                    hit_collection_failed = True
                    logging.warning(f"Failed to collect hit dates for device {device_id}: {e}. Continuing sync...", exc_info=True)
                    async with SessionLocal() as db:
                        await log_activity(
                            db,
                            title="사용이력 수집 실패",
                            message=f"'{device.name}' 사용이력 수집 중 오류가 발생했습니다(기존 사용이력은 유지): {str(e)[:200]}",
                            type="warning",
                            category="sync",
                            device_id=device_id,
                            device_name=device.name,
                        )

            # 6. DB 동기화 실행 (수집된 데이터를 DB에 반영)
            for data_type, _, _, schema_create in collection_sequence:
                device = await _update_status(device_id, f"{_DATA_TYPE_LABELS.get(data_type, data_type)} DB 반영 중")

                df = collected_dfs[data_type]
                df["device_id"] = device_id
                # DataFrame을 Pydantic 모델로 변환하여 동기화 작업 전달
                items_to_sync = dataframe_to_pydantic(df, schema_create)
                await _run_with_retry(
                    sync_data_task, device_id, data_type, items_to_sync,
                    preserve_hit_fields=(data_type == "policies" and hit_collection_failed),
                )

            if nat_rules is not None:
                device = await _update_status(device_id, "NAT 정책 DB 반영 중")
                try:
                    async with SessionLocal() as db:
                        await crud.nat_rule.replace_nat_rules(db, device_id, nat_rules)
                        await db.commit()
                except Exception as e:
                    # 예: DB 마이그레이션 전이라 nat_rules 표가 없음 — NAT 때문에 동기화 전체를 실패시키지 않는다
                    logging.warning(f"Failed to save NAT rules for device {device_id}: {e}. Continuing sync...", exc_info=True)
                    async with SessionLocal() as db:
                        await log_activity(
                            db,
                            title="NAT 정책 저장 실패",
                            message=f"'{device.name}' NAT 정책을 저장하지 못했습니다. DB 업데이트(python backend/migrate.py)가 필요할 수 있습니다: {str(e)[:200]}",
                            type="warning",
                            category="sync",
                            device_id=device_id,
                            device_name=device.name,
                        )

            # 7. 정책 인덱싱 및 마무리
            await _index_and_finalize(device_id)

            logging.info(f"[orchestrator] sync-all finished successfully for device_id={device_id}")

        except Exception as e:
            logging.error(f"[orchestrator] sync-all failed for device_id={device_id}: {e}", exc_info=True)
            async with SessionLocal() as db:
                device_to_update = await crud.device.get_device(db=db, device_id=device_id)
                if device_to_update:
                    await crud.device.update_sync_status(
                        db=db, device=device_to_update, status="failure",
                        step=describe_sync_failure(device_to_update.last_sync_step, e),
                    )
                    await db.commit()
                    await log_activity(
                        db,
                        title="동기화 실패",
                        message=f"'{device_to_update.name}' 동기화 실패: {str(e)[:200]}",
                        type="error",
                        category="sync",
                        device_id=device_id,
                        device_name=device_to_update.name,
                    )
        finally:
            # 장비 연결 해제
            await loop.run_in_executor(IO_EXECUTOR, getattr(collector, 'disconnect', lambda: None))
