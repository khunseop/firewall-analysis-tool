import logging

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import delete, update, func, or_, and_, case, union, false, true
from sqlalchemy.sql import exists
from sqlalchemy.sql.elements import ClauseElement

from app.models.policy import Policy
from app.schemas.policy import PolicyCreate, FilterLeafNode, FilterGroupNode, FilterExprNode
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import List, Union, Optional

from app import models, schemas
from app.services.normalize import parse_ipv4_numeric, parse_port_numeric

logger = logging.getLogger(__name__)

def _escape_like(value: str) -> str:
    """ILIKE 패턴에서 %, _, \\ 를 리터럴로 취급하도록 이스케이프 (SQLite에서 _ 는 단일문자 와일드카드)."""
    return value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


# 콤마 값을 OR로 한 줄로 이으면 SQLite 식 깊이 상한(1000)에 걸려 값 약 1,000개부터 검색이 실패한다.
# 한 줄 OR은 이 개수 이하로 끊는다. 한 줄 OR이 가장 빠르므로(인덱스 최적화·단락 평가) 상한에 여유만 두고 크게 잡는다
# (WHERE의 다른 AND/OR 조건도 깊이를 쓴다).
_OR_CHUNK = 800
IPV4_MAX = 2 ** 32 - 1
# 하위 쿼리 안의 OR 묶음 크기 — 바깥 쿼리 깊이까지 더해져 800이면 SQLite 식 깊이 한도(1000)를 넘었다
_SUBQ_OR_CHUNK = 400


def _chunks(items: list, size: int = _OR_CHUNK) -> list:
    return [items[i:i + size] for i in range(0, len(items), size)]


def _or_all(clauses) -> ClauseElement:
    """조건들을 OR로 묶는다. _OR_CHUNK개 이하는 한 줄 OR 그대로, 넘으면
    CASE WHEN (묶음1 OR) THEN 1 WHEN (묶음2 OR) THEN 1 … ELSE 0 END 로 만든다.

    SQLAlchemy는 or_ 안의 or_(괄호 포함)를 한 줄로 펴 버리므로 중첩을 유지할 다른 경계가 필요하다.
    CASE는 맞는 묶음을 만나면 나머지를 평가하지 않아 한 줄 OR처럼 빠르다(coalesce로 감싸면 3배 느려졌다).
    """
    clauses = list(clauses)
    if len(clauses) <= _OR_CHUNK:
        return or_(*clauses)
    return case(*[(or_(*c), True) for c in _chunks(clauses)], else_=False)


def _name_list_exact_clause(col, values: List[str]) -> ClauseElement:
    """콤마 구분 객체 목록 컬럼(source/destination/service)에서 개별 객체가 values 중 하나와
    정확히 일치하는(대소문자 무시) 행을 매칭. 구분자는 ',' 와 ', ' 모두 허용.
    """
    wrapped = ',' + func.replace(func.lower(col), ', ', ',') + ','
    clauses = [wrapped.like(f'%,{_escape_like(v.lower())},%', escape='\\') for v in values]
    return _or_all(clauses) if len(clauses) > 1 else clauses[0]


async def get_policy(db: AsyncSession, policy_id: int):
    result = await db.execute(select(Policy).filter(Policy.id == policy_id))
    return result.scalars().first()

async def get_policies_by_device(db: AsyncSession, device_id: int, skip: int = 0, limit: int | None = None):
    stmt = select(Policy).filter(Policy.device_id == device_id, Policy.is_active == True).offset(skip)
    if limit:
        stmt = stmt.limit(limit)
    result = await db.execute(stmt)
    return result.scalars().all()

async def get_all_active_policies_by_device(db: AsyncSession, device_id: int):
    result = await db.execute(select(Policy).filter(Policy.device_id == device_id, Policy.is_active == True))
    return result.scalars().all()

async def create_policies(db: AsyncSession, policies: list[PolicyCreate]):
    db_policies = [Policy(**policy.model_dump()) for policy in policies]
    db.add_all(db_policies)
    return db_policies

async def update_policy(db: AsyncSession, db_obj: Policy, obj_in: PolicyCreate):
    # Exclude None to avoid overwriting existing values with nulls
    obj_data = obj_in.model_dump(exclude_unset=True, exclude_none=True)
    for field in obj_data:
        setattr(db_obj, field, obj_data[field])
    db.add(db_obj)
    return db_obj

async def delete_policy(db: AsyncSession, policy: Policy):
    await db.delete(policy)
    return policy


async def count_policies_by_device(db: AsyncSession, device_id: int) -> dict:
    """장비별 정책 수량을 카운트합니다. (총 정책 수, 비활성화 정책 수)"""
    total_count = await db.execute(
        select(func.count(Policy.id)).where(
            Policy.device_id == device_id,
            Policy.is_active == True
        )
    )
    total = total_count.scalar() or 0
    
    disabled_count = await db.execute(
        select(func.count(Policy.id)).where(
            Policy.device_id == device_id,
            Policy.is_active == True,
            Policy.enable == False
        )
    )
    disabled = disabled_count.scalar() or 0
    
    return {"total": total, "disabled": disabled}


# SQLite 기본 바인딩 변수 한도(999)를 넘지 않도록 IN 절을 청킹 (policy_indexer와 동일 기준)
_SQLITE_IN_CHUNK = 800


def _id_in_clause(ids: set) -> ClauseElement:
    """Policy.id IN (...) 절. ID가 많으면 청크별 IN을 OR로 결합."""
    id_list = list(ids)
    if len(id_list) <= _SQLITE_IN_CHUNK:
        return Policy.id.in_(id_list)
    chunks = [id_list[i:i + _SQLITE_IN_CHUNK] for i in range(0, len(id_list), _SQLITE_IN_CHUNK)]
    return _or_all([Policy.id.in_(c) for c in chunks])


def _id_notin_clause(ids: set) -> ClauseElement:
    """Policy.id NOT IN (...) 절. ID가 많으면 청크별 NOT IN을 AND로 결합."""
    id_list = list(ids)
    if len(id_list) <= _SQLITE_IN_CHUNK:
        return Policy.id.notin_(id_list)
    chunks = [id_list[i:i + _SQLITE_IN_CHUNK] for i in range(0, len(id_list), _SQLITE_IN_CHUNK)]
    return and_(*[Policy.id.notin_(c) for c in chunks])


async def _addr_policy_ids(
    db: AsyncSession, device_ids: List[int], direction: str, ip_list: list, exact: bool = False,
    mode: Optional[str] = None,
) -> set:
    """IP 토큰 목록과 겹치는(exact=True면 정확 일치하는) 정책 ID 집합.

    토큰별 범위 조건을 OR로 묶어 단일 쿼리로 조회한다 (토큰 수만큼 쿼리 반복 방지).
    파싱 가능한 토큰이 하나도 없으면 빈 집합을 반환한다.
    """
    conds = []
    for ip_str in ip_list:
        _, start, end = parse_ipv4_numeric(ip_str)
        if start is None or end is None:
            continue
        conds.append(_range_cond(
            models.PolicyAddressMember.ip_start, models.PolicyAddressMember.ip_end,
            start, end, mode or ('equals' if exact else 'overlaps'),
        ))
    # 값이 많으면 묶음마다 따로 조회해 합친다 — 묶음 안은 한 줄 OR이라 인덱스 최적화가 유지된다
    ids: set = set()
    for chunk in _chunks(conds):
        q = select(models.PolicyAddressMember.policy_id).where(
            models.PolicyAddressMember.device_id.in_(device_ids),
            models.PolicyAddressMember.direction == direction,
            or_(*chunk),
        ).distinct()
        ids |= set((await db.execute(q)).scalars().all())
    return ids


async def _addr_only_within_ids(
    db: AsyncSession, device_ids: List[int], direction: str, ip_list: list
) -> set:
    """모든 멤버가 주어진 범위 안에 있는 정책 ID 집합 (토큰별 결과의 합집합).

    토큰마다 '범위 내 멤버 보유' - '범위 밖(또는 미해석) 멤버 보유' 차집합이 필요하므로
    토큰 단위 쿼리를 유지한다.
    """
    ids: set = set()
    for ip_str in ip_list:
        _, range_start, range_end = parse_ipv4_numeric(ip_str)
        if range_start is None or range_end is None:
            continue
        q_has = select(models.PolicyAddressMember.policy_id).where(
            models.PolicyAddressMember.device_id.in_(device_ids),
            models.PolicyAddressMember.direction == direction,
            models.PolicyAddressMember.ip_start >= range_start,
            models.PolicyAddressMember.ip_end <= range_end,
        ).distinct()
        r_has = await db.execute(q_has)
        has_ids = set(r_has.scalars().all())
        q_out = select(models.PolicyAddressMember.policy_id).where(
            models.PolicyAddressMember.device_id.in_(device_ids),
            models.PolicyAddressMember.direction == direction,
            or_(
                models.PolicyAddressMember.ip_start.is_(None),
                models.PolicyAddressMember.ip_end.is_(None),
                models.PolicyAddressMember.ip_start < range_start,
                models.PolicyAddressMember.ip_end > range_end,
            )
        ).distinct()
        r_out = await db.execute(q_out)
        ids.update(has_ids - set(r_out.scalars().all()))
    return ids


async def _svc_policy_ids(db: AsyncSession, device_ids: List[int], token_list: list) -> Optional[set]:
    """서비스 토큰 목록과 겹치는 정책 ID 집합.

    포트로 파싱되는 토큰은 프로토콜/포트 범위 조건으로, 파싱 불가 토큰은 객체명 ILIKE로
    변환한 뒤 전부 OR로 묶어 단일 쿼리로 조회한다.
    유효 토큰이 없으면 None을 반환한다 (필터 미적용 의미 — 빈 set과 구분).
    """
    conds = []
    for token in token_list:
        token = token.strip()
        if not token:
            continue
        proto = None
        ports_str = token
        if '/' in token:
            p, ports_str = token.split('/', 1)
            proto = p.strip().lower()
            ports_str = ports_str.strip()
        pstart, pend = parse_port_numeric(ports_str)
        if pstart is not None and pend is not None:
            port_cond = and_(
                models.PolicyServiceMember.port_start <= pend,
                models.PolicyServiceMember.port_end >= pstart,
            )
            if proto and proto != 'any':
                # 서비스가 any인 정책도 그 프로토콜/포트를 허용하므로 겹침 비교에 포함한다
                conds.append(and_(port_cond, func.lower(models.PolicyServiceMember.protocol).in_([proto, 'any'])))
            else:
                conds.append(and_(port_cond, func.lower(models.PolicyServiceMember.protocol).in_(['tcp', 'udp', 'any'])))
        else:
            # 포트로 파싱 불가 → 서비스 객체명 ILIKE로 폴백
            conds.append(models.PolicyServiceMember.token.ilike(f'%{_escape_like(token)}%', escape='\\'))
    if not conds:
        return None
    q = select(models.PolicyServiceMember.policy_id).where(
        models.PolicyServiceMember.device_id.in_(device_ids),
        _or_all(conds),
    ).distinct()
    r = await db.execute(q)
    return set(r.scalars().all())


def _range_cond(lo_col, hi_col, start: int, end: int, mode: str) -> ClauseElement:
    """멤버 범위 [lo_col, hi_col]과 입력 범위 [start, end]의 관계 조건.

    equals: 정확히 같음 / within: 멤버가 입력 범위 안 / covers: 멤버가 입력 범위를 통째로 감쌈 /
    overlaps: 겹침(입력을 감싸는 넓은 범위 포함)
    """
    if mode == 'equals':
        return and_(lo_col == start, hi_col == end)
    if mode == 'within':
        return and_(lo_col >= start, hi_col <= end)
    if mode == 'covers':
        return and_(lo_col <= start, hi_col >= end)
    return and_(lo_col <= end, hi_col >= start)


def _svc_token(token: str) -> Optional[tuple]:
    """'tcp/443', '443', '8000-8080', 'any' → (protocol|None, start, end). 포트로 해석 안 되면 None."""
    proto, ports = None, token.strip()
    if '/' in ports:
        p, ports = ports.split('/', 1)
        proto = p.strip().lower()
        if proto == 'any':
            proto = None
    start, end = parse_port_numeric(ports.strip())
    if start is None or end is None:
        return None
    if token.strip().lower() == 'any':
        return ('any', 0, 65535)
    return (proto, start, end)


def _svc_member_cond(proto: Optional[str], start: int, end: int, mode: str) -> ClauseElement:
    M = models.PolicyServiceMember
    mproto = func.lower(M.protocol)
    port = _range_cond(M.port_start, M.port_end, start, end, mode)
    if proto == 'any':                       # 'any' 서비스 자체를 찾음
        return and_(mproto == 'any', port) if mode == 'equals' else port
    if mode in ('overlaps', 'covers'):
        # 서비스가 any인 정책도 그 프로토콜/포트를 허용하므로 겹침·포함에 넣는다
        allowed = [proto, 'any'] if proto else ['tcp', 'udp', 'any']
    else:
        allowed = [proto] if proto else ['tcp', 'udp']
    return and_(port, mproto.in_(allowed))


# ─── 상세검색(필터 트리)용: 맞는 정책 ID를 '하위 쿼리'로 돌려준다 ─────────────────────────
# 예전에는 맞는 정책 ID를 먼저 모두 읽어 최종 쿼리에 값(?)으로 넣었다. 장비가 많고 조건이 넓으면
# (예: 125대에서 서비스 8080 — any 서비스·넓은 포트 범위가 모두 걸림) ID가 수만 개가 되어
# SQLite 바인딩 변수 한도(Windows 기본 32,766)를 넘겨 검색이 실패했다. 하위 쿼리는 값 개수와 무관하다.

def _union_ids(selects: list):
    """정책 ID select 목록의 합집합. 묶음마다 한 줄 OR이라 인덱스 최적화가 유지된다."""
    return selects[0] if len(selects) == 1 else union(*selects)


def _addr_ids_query(device_ids: List[int], direction: str, ip_list: list, mode: str):
    """IP 조건에 맞는 정책 ID 하위 쿼리. 해석되는 IP가 없으면 None."""
    M = models.PolicyAddressMember
    base = (M.device_id.in_(device_ids), M.direction == direction)
    ranges = [r for r in (parse_ipv4_numeric(v)[1:] for v in ip_list) if None not in r]
    if not ranges:
        return None
    if mode != 'only_within':
        conds = [_range_cond(M.ip_start, M.ip_end, start, end, mode) for start, end in ranges]
        return _union_ids([select(M.policy_id).where(*base, or_(*c)) for c in _chunks(conds, _SUBQ_OR_CHUNK)])
    # 모든 멤버가 범위 안: 토큰마다 '범위 안 멤버 보유' 이면서 '범위 밖(또는 미해석) 멤버 없음'
    selects = []
    for start, end in ranges:
        outside = or_(M.ip_start.is_(None), M.ip_end.is_(None), M.ip_start < start, M.ip_end > end)
        selects.append(select(M.policy_id).where(
            *base, M.ip_start >= start, M.ip_end <= end,
            M.policy_id.notin_(select(M.policy_id).where(*base, outside)),
        ))
    return _union_ids(selects)


def _svc_ids_query(device_ids: List[int], tokens: list, mode: str):
    """서비스 조건에 맞는 정책 ID 하위 쿼리. 포트로 해석되는 값이 없으면 None(조건 없음)."""
    M = models.PolicyServiceMember
    parsed = [t for t in (_svc_token(x) for x in tokens) if t]
    if not parsed:
        return None
    base = (M.device_id.in_(device_ids),)
    if mode != 'only_within':
        return _union_ids([
            select(M.policy_id).where(*base, or_(*[_svc_member_cond(*t, mode) for t in chunk]))
            for chunk in _chunks(parsed, _SUBQ_OR_CHUNK)
        ])
    selects = []
    for t in parsed:
        inside = _svc_member_cond(*t, 'within')
        selects.append(select(M.policy_id).where(
            *base, inside,
            M.policy_id.notin_(select(M.policy_id).where(*base, or_(M.port_start.is_(None), ~inside))),
        ))
    return _union_ids(selects)


# 이전 버전 화면이 보내던 부정 연산자 → (연산자, negate)
_LEGACY_NEGATIVE = {'not_equals': 'equals', 'not_contains': 'contains'}


async def _evaluate_leaf(
    db: AsyncSession,
    device_ids: List[int],
    node: FilterLeafNode,
) -> Optional[ClauseElement]:
    """LEAF 노드를 WHERE 절로 변환한다. 같은 연산자는 모든 필드에서 같은 뜻이고, '아님'은 negate로 표현한다.

    - 텍스트: equals(전체 일치, 대소문자 무시) / contains(글자 포함)
      목록 필드(객체명·애플리케이션·사용자)의 equals는 항목 하나가 정확히 같음
    - IP·서비스: equals / within / covers / overlaps / only_within (_range_cond 참고)
    - negate는 값이 비어 있는(NULL) 정책을 빼지 않는다
    """
    field, op, value = node.field, node.operator, node.value.strip()
    negate = bool(getattr(node, 'negate', False))
    if op in _LEGACY_NEGATIVE:
        op, negate = _LEGACY_NEGATIVE[op], True

    def _neg(clause):
        return ~clause if negate else clause

    # ─── 마지막 매칭 ─────────────────────────────────────────────────────────
    if field in ('last_hit', 'last_hit_from', 'last_hit_to'):
        if op == 'is_empty':
            return Policy.last_hit_date.is_(None)
        try:
            dt = datetime.strptime(value, '%Y-%m-%d')
        except ValueError:
            return None
        if field == 'last_hit_from' or op == 'gte':
            return Policy.last_hit_date >= dt
        return Policy.last_hit_date <= dt

    if not value:
        return None
    vals = [v.strip() for v in value.split(',') if v.strip()]
    if not vals:
        return None

    SINGLE_TEXT = {
        'rule_name': Policy.rule_name,
        'vsys': Policy.vsys,
        'description': Policy.description,
        'action': Policy.action,
    }
    LIST_TEXT = {
        'src_name': Policy.source,
        'dst_name': Policy.destination,
        'service_name': Policy.service,
        'user': Policy.user,
        'application': Policy.application,
    }

    if field in SINGLE_TEXT or field in LIST_TEXT:
        col = func.coalesce(SINGLE_TEXT.get(field, LIST_TEXT.get(field)), '')
        if op == 'equals' and field in SINGLE_TEXT:
            return _neg(func.lower(col).in_([v.lower() for v in vals]))

        if op == 'equals':
            clauses = [_name_list_exact_clause(col, [v]) for v in vals]
        else:
            clauses = [col.ilike(f'%{_escape_like(v)}%', escape='\\') for v in vals]
        return _neg(_or_all(clauses))

    if field == 'enable':
        return Policy.enable == (value.lower() == 'true')

    # ─── 인덱스 기반 필드 ─────────────────────────────────────────────────────
    mode = {'contains': 'overlaps'}.get(op, op)   # 이전 버전 IP '포함'은 겹침이었다
    if mode not in ('equals', 'within', 'overlaps', 'only_within', 'covers'):
        return None
    if field in ('src_ip', 'dst_ip'):
        ids_q = _addr_ids_query(device_ids, 'source' if field == 'src_ip' else 'destination', vals, mode)
        if ids_q is None:      # 해석되는 IP가 없으면 맞는 정책이 없다 — 부정이면 모두 맞음
            return true() if negate else false()
        # 주소 any는 인덱스에 행이 없다(인덱서 규칙) — 전체 범위(0.0.0.0/0)로 보고 판정한다.
        # 겹침·포함은 늘 해당(any는 모든 주소를 감쌈), =·안·안에만은 입력도 전체 범위일 때만 해당(안에만은 그 밖엔 제외).
        full = any(parse_ipv4_numeric(v)[1:] == (0, IPV4_MAX) for v in vals)
        clause = Policy.id.in_(ids_q)
        has_any = _name_list_exact_clause(
            func.coalesce(Policy.source if field == 'src_ip' else Policy.destination, ''), ['any'])
        if mode in ('overlaps', 'covers') or full:
            clause = or_(clause, has_any)
        elif mode == 'only_within':
            clause = and_(clause, ~has_any)   # any 항목은 범위 밖 — '안에만'에서 뺀다
        return ~clause if negate else clause
    elif field == 'service':
        ids_q = _svc_ids_query(device_ids, vals, mode)
        if ids_q is None:
            return None
    else:
        return None
    return Policy.id.notin_(ids_q) if negate else Policy.id.in_(ids_q)


async def _evaluate_expr_tree(
    db: AsyncSession,
    device_ids: List[int],
    node: FilterExprNode,
) -> Optional[ClauseElement]:
    """필터 표현식 트리를 재귀적으로 SQLAlchemy WHERE 절로 변환."""
    if node.type == 'LEAF':
        return await _evaluate_leaf(db, device_ids, node)

    # AND / OR 노드
    child_clauses = []
    for child in node.children:
        result = await _evaluate_expr_tree(db, device_ids, child)
        if result is not None:
            child_clauses.append(result)

    if not child_clauses:
        return None
    if len(child_clauses) == 1:
        return child_clauses[0]

    return and_(*child_clauses) if node.type == 'AND' else _or_all(child_clauses)


async def search_policies(db: AsyncSession, req: schemas.PolicySearchRequest) -> List[Policy]:
    if not req.device_ids:
        return []

    stmt = select(Policy).where(
        Policy.is_active == True,
        Policy.device_id.in_(req.device_ids),
    )

    # filter_expression 트리가 있으면 새 경로로 처리
    if req.filter_expression is not None:
        expr_clause = await _evaluate_expr_tree(db, req.device_ids, req.filter_expression)
        if expr_clause is not None:
            stmt = stmt.where(expr_clause)
        stmt = stmt.order_by(Policy.device_id.asc(), Policy.vsys.asc(), Policy.seq.asc(), Policy.rule_name.asc())
        if req.skip:
            stmt = stmt.offset(req.skip)
        if req.limit:
            stmt = stmt.limit(req.limit)
        result = await db.execute(stmt)
        return result.scalars().all()

    # Text filters (ILIKE contains, with optional negation)
    def _text_filter(col, val: str, negate: bool = False):
        cond = col.ilike(f"%{_escape_like(val.strip())}%", escape='\\')
        return ~cond if negate else cond

    if req.vsys:
        stmt = stmt.where(_text_filter(Policy.vsys, req.vsys, req.vsys_negate))
    if req.rule_name:
        names = [n.strip() for n in req.rule_name.split(',') if n.strip()]
        if names:
            if req.rule_name_negate:
                # NOT (A OR B) = NOT A AND NOT B
                stmt = stmt.where(and_(*[~Policy.rule_name.ilike(f'%{_escape_like(n)}%', escape='\\') for n in names]))
            else:
                stmt = stmt.where(_or_all([Policy.rule_name.ilike(f'%{_escape_like(n)}%', escape='\\') for n in names]))
    if req.user:
        stmt = stmt.where(_text_filter(Policy.user, req.user, req.user_negate))
    if req.application:
        stmt = stmt.where(_text_filter(Policy.application, req.application, req.application_negate))
    if req.security_profile:
        stmt = stmt.where(Policy.security_profile.ilike(f"%{_escape_like(req.security_profile.strip())}%", escape='\\'))
    if req.category:
        stmt = stmt.where(Policy.category.ilike(f"%{_escape_like(req.category.strip())}%", escape='\\'))
    if req.description:
        stmt = stmt.where(_text_filter(Policy.description, req.description, req.description_negate))

    # Exact-ish filters (with optional negation)
    if req.action:
        action_val = req.action.strip().lower()
        if req.action_negate:
            stmt = stmt.where(func.lower(Policy.action) != action_val)
        else:
            stmt = stmt.where(func.lower(Policy.action) == action_val)
    if req.enable is not None:
        stmt = stmt.where(Policy.enable == req.enable)

    # Date range (normalize to naive Asia/Seoul to match stored)
    def _naive_seoul(dt: datetime | None) -> datetime | None:
        if dt is None:
            return None
        if dt.tzinfo is not None:
            try:
                dt = dt.astimezone(ZoneInfo("Asia/Seoul"))
            except Exception:
                logger.exception(
                    "last_hit_date 필터: tzinfo 변환 실패 — 원본 tzinfo 그대로 naive 처리 (%r)", dt
                )
            dt = dt.replace(tzinfo=None)
        return dt
    frm = _naive_seoul(req.last_hit_date_from)
    to = _naive_seoul(req.last_hit_date_to)
    if frm is not None:
        stmt = stmt.where(Policy.last_hit_date >= frm)
    if to is not None:
        stmt = stmt.where(Policy.last_hit_date <= to)

    # --- Member-index 기반 복합 필터링 ---
    # 각 필터 유형(출발지 IP, 목적지 IP, 서비스/포트)별로 일치하는 정책 ID들을 수집합니다.
    # 동일 필터 내의 여러 값은 'OR(합집합)'으로 처리하며, 서로 다른 필터(IP vs 서비스) 간에는 'AND(교집합)'로 처리합니다.

    list_of_policy_id_sets = []

    # 출발지/목적지 IP 필터 — overlap(포함) / exact(일치): 토큰 조건을 OR로 묶은 단일 쿼리
    if req.src_ips:
        list_of_policy_id_sets.append(await _addr_policy_ids(db, req.device_ids, 'source', req.src_ips))
    if req.src_ips_exact:
        list_of_policy_id_sets.append(await _addr_policy_ids(db, req.device_ids, 'source', req.src_ips_exact, exact=True))
    if req.dst_ips:
        list_of_policy_id_sets.append(await _addr_policy_ids(db, req.device_ids, 'destination', req.dst_ips))
    if req.dst_ips_exact:
        list_of_policy_id_sets.append(await _addr_policy_ids(db, req.device_ids, 'destination', req.dst_ips_exact, exact=True))

    # 서비스 필터 (Service/Port Index 활용 + 이름 폴백)
    if req.services:
        svc_policy_ids = await _svc_policy_ids(db, req.device_ids, req.services)
        # 실제 검색이 수행된 경우에만 교집합에 추가 (빈 set이 모든 결과를 지우는 버그 방지)
        if svc_policy_ids is not None:
            list_of_policy_id_sets.append(svc_policy_ids)

    # 출발지/목적지 IP 필터 — only_within (모든 멤버가 범위 안에 있는 정책)
    # 주의: 과거에는 교집합 계산 이후에 수집되어 필터가 무시되는 버그가 있었음 — 교집합 이전으로 이동
    if req.src_ips_only_within:
        list_of_policy_id_sets.append(await _addr_only_within_ids(db, req.device_ids, 'source', req.src_ips_only_within))
    if req.dst_ips_only_within:
        list_of_policy_id_sets.append(await _addr_only_within_ids(db, req.device_ids, 'destination', req.dst_ips_only_within))

    # 출발지 객체명 필터 — Policy.source ILIKE (인덱서가 원본 객체명을 token으로 저장하지 않으므로)
    if req.src_names:
        valid_src_names = [n.strip() for n in req.src_names if n.strip()]
        if valid_src_names:
            stmt = stmt.where(_or_all([Policy.source.ilike(f'%{_escape_like(n)}%', escape='\\') for n in valid_src_names]))

    # 목적지 객체명 필터 — Policy.destination ILIKE
    if req.dst_names:
        valid_dst_names = [n.strip() for n in req.dst_names if n.strip()]
        if valid_dst_names:
            stmt = stmt.where(_or_all([Policy.destination.ilike(f'%{_escape_like(n)}%', escape='\\') for n in valid_dst_names]))

    # 서비스 객체명 필터 — Policy.service ILIKE (인덱서가 원본 서비스 객체명을 보존하지 않으므로)
    if req.service_names:
        valid_svc_names = [n.strip() for n in req.service_names if n.strip()]
        if valid_svc_names:
            stmt = stmt.where(_or_all([Policy.service.ilike(f'%{_escape_like(n)}%', escape='\\') for n in valid_svc_names]))

    # 모든 개별 인덱스 필터(IP, Service) 결과의 교집합(Intersection)을 최종 정책 ID 목록으로 확정
    if list_of_policy_id_sets:
        final_policy_ids = set.intersection(*list_of_policy_id_sets)

        if not final_policy_ids:
            return []

        stmt = stmt.where(_id_in_clause(final_policy_ids))

    # ─── 제외 필터 (NOT IN) ───────────────────────────────────────────────────

    if req.src_ips_exclude:
        excluded = await _addr_policy_ids(db, req.device_ids, 'source', req.src_ips_exclude)
        if excluded:
            stmt = stmt.where(_id_notin_clause(excluded))

    if req.src_ips_exact_exclude:
        excluded = await _addr_policy_ids(db, req.device_ids, 'source', req.src_ips_exact_exclude, exact=True)
        if excluded:
            stmt = stmt.where(_id_notin_clause(excluded))

    if req.dst_ips_exclude:
        excluded = await _addr_policy_ids(db, req.device_ids, 'destination', req.dst_ips_exclude)
        if excluded:
            stmt = stmt.where(_id_notin_clause(excluded))

    if req.dst_ips_exact_exclude:
        excluded = await _addr_policy_ids(db, req.device_ids, 'destination', req.dst_ips_exact_exclude, exact=True)
        if excluded:
            stmt = stmt.where(_id_notin_clause(excluded))

    if req.services_exclude:
        excluded = await _svc_policy_ids(db, req.device_ids, req.services_exclude) or set()
        if excluded:
            stmt = stmt.where(_id_notin_clause(excluded))

    if req.src_names_exclude:
        valid = [n.strip() for n in req.src_names_exclude if n.strip()]
        if valid:
            stmt = stmt.where(~_or_all([Policy.source.ilike(f'%{_escape_like(n)}%', escape='\\') for n in valid]))

    if req.dst_names_exclude:
        valid = [n.strip() for n in req.dst_names_exclude if n.strip()]
        if valid:
            stmt = stmt.where(~_or_all([Policy.destination.ilike(f'%{_escape_like(n)}%', escape='\\') for n in valid]))

    if req.service_names_exclude:
        valid = [n.strip() for n in req.service_names_exclude if n.strip()]
        if valid:
            stmt = stmt.where(~_or_all([Policy.service.ilike(f'%{_escape_like(n)}%', escape='\\') for n in valid]))

    # Ordering: device -> vsys -> seq -> rule_name
    stmt = stmt.order_by(Policy.device_id.asc(), Policy.vsys.asc(), Policy.seq.asc(), Policy.rule_name.asc())

    # Slice optionally
    if req.skip:
        stmt = stmt.offset(req.skip)
    if req.limit:
        stmt = stmt.limit(req.limit)

    result = await db.execute(stmt)
    return result.scalars().all()
