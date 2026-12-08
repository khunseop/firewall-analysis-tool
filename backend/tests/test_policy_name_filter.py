"""객체명(src_name/dst_name/service_name) '=' 필터가 콤마 구분 목록의 개별 객체와 비교하는지 검증."""
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, insert, select

from app.crud.crud_policy import _name_list_exact_clause

ROWS = {
    1: 'Host_8',
    2: 'Host_8,Group_Network_1',       # 실제 벤더 형식
    3: 'Host_8, Group_Network_1',      # mock 형식
    4: 'Group_Network_1,host_8',       # 대소문자 차이
    5: 'Host_80',                      # 접두 일치 — 매칭되면 안 됨
    6: 'XHost_8,Other',                # 접미 일치 — 매칭되면 안 됨
    7: 'Host%8',                       # LIKE 와일드카드 리터럴
}


def _matching_ids(values, negate=False):
    md = MetaData()
    t = Table('p', md, Column('id', Integer, primary_key=True), Column('source', String))
    eng = create_engine('sqlite://')
    md.create_all(eng)
    with eng.begin() as conn:
        conn.execute(insert(t), [{'id': k, 'source': v} for k, v in ROWS.items()])
        clause = _name_list_exact_clause(t.c.source, values)
        if negate:
            clause = ~clause
        return set(conn.execute(select(t.c.id).where(clause)).scalars())


def test_equals_matches_individual_object_in_list():
    assert _matching_ids(['Host_8']) == {1, 2, 3, 4}


def test_not_equals_excludes_policies_containing_object():
    assert _matching_ids(['Host_8'], negate=True) == {5, 6, 7}


def test_multiple_values_are_or():
    assert _matching_ids(['Host_80', 'Other']) == {5, 6}


def test_like_wildcards_are_literal():
    assert _matching_ids(['Host%8']) == {7}
