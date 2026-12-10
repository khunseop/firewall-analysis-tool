"""값이 많은 정책은 PAN-OS 한 줄 한도를 넘지 않도록 여러 set 명령으로 나눠 append한다."""
import re

from app.schemas.policy_builder import NewPolicyRow
from app.services.policy_builder.cli_generator import (
    generate_field_append_command,
    generate_policy_set_command,
)


def _values_per_line(command: str) -> list:
    counts = []
    for line in command.split("\n"):
        n = sum(len(g.split()) for g in re.findall(r"\[ (.*?) \]", line))
        # 리스트 문법이 아닌 단일 값 필드도 1개로 센다
        n += len(re.findall(r" (?:from|source|source-user|to|destination|service|application) (?!\[)", line))
        counts.append(n)
    return counts


def _row(**kw):
    base = dict(row_index=0, rule_name="big rule", rule_action="allow", disabled=False,
                from_zone="trust", to_zone="untrust", source="", source_user="", destination="",
                service="", application="any", description="", log_end="", log_setting="")
    base.update(kw)
    return NewPolicyRow(**base)


def _items(prefix, n):
    return ",".join(f"{prefix}{i}" for i in range(n))


def test_small_policy_stays_one_line():
    cmd, err, _ = generate_policy_set_command(_row(source=_items("s", 100), destination=_items("d", 100)), None)
    assert err is None
    assert "\n" not in cmd


def test_large_policy_split_into_lines_of_at_most_150_values():
    cmd, err, counts = generate_policy_set_command(
        _row(source=_items("s", 200), destination=_items("d", 250), service=_items("p", 10)), None,
    )
    assert err is None
    lines = cmd.split("\n")
    assert len(lines) > 1
    assert all(line.startswith('set rulebase security rules "big rule" ') for line in lines)
    assert max(_values_per_line(cmd)) <= 150
    # 첫 줄에 기본 속성(disabled/action), 모든 값이 빠짐없이 한 번씩 들어감
    assert "disabled no action allow" in lines[0]
    for i in range(200):
        assert len(re.findall(rf"(?<![\w-])s{i}(?![\w-])", cmd)) == 1
    for i in range(250):
        assert len(re.findall(rf"(?<![\w-])d{i}(?![\w-])", cmd)) == 1
    assert counts["source"] == 200 and counts["destination"] == 250


def test_large_append_split_too():
    diffs = {"source": {"added": [f"s{i}" for i in range(320)]}}
    cmd, err, counts = generate_field_append_command("r1", diffs, "vsys1")
    assert err is None
    lines = cmd.split("\n")
    assert len(lines) == 3
    assert all(line.startswith("set vsys vsys1 rulebase security rules r1 source [ ") for line in lines)
    assert max(_values_per_line(cmd)) <= 150
    assert counts["source"] == 320


_FIELDS = ("from", "source", "source-user", "to", "destination", "service", "application")


def test_split_first_line_has_every_field_and_attributes():
    """첫 줄만 실행되고 뒷줄이 누락돼도 빈 필드가 any로 열리지 않도록 모든 필드·속성을 첫 줄에 둔다."""
    cmd, err, _ = generate_policy_set_command(
        _row(source=_items("s", 400), destination=_items("d", 3), service=_items("p", 2),
             description="big one", log_end="yes", log_setting="fwd prof"), None,
    )
    assert err is None
    lines = cmd.split("\n")
    first = lines[0]
    for cli in ("from", "source", "to", "destination", "service", "application"):
        assert f" {cli} " in first
    assert 'description "big one"' in first and "log-end yes" in first and 'log-setting "fwd prof"' in first
    for line in lines[1:]:
        assert "description" not in line and "log-end" not in line
    assert max(_values_per_line(cmd)) <= 150


def test_names_with_spaces_are_quoted_in_split_lines():
    names = [f"grp {i}" for i in range(320)]
    cmd, err, _ = generate_policy_set_command(_row(source=",".join(names)), None)
    assert err is None
    for n in names:
        assert f'"{n}"' in cmd


def test_non_breaking_space_and_tab_are_quoted():
    cmd, err, _ = generate_policy_set_command(
        _row(rule_name="rule\u00a0nbsp", source="grp\ttab", destination="h1"), None,
    )
    assert err is None
    assert '"rule nbsp"' in cmd and '"grp tab"' in cmd


def test_unusual_whitespace_becomes_plain_space():
    """엑셀·웹에서 붙여넣은 NBSP·전각 공백·제로폭 문자가 명령에 섞이지 않도록 일반 공백으로 바꾼다."""
    cmd, err, _ = generate_policy_set_command(
        _row(rule_name="web rule", source="grp　a,​h1", destination="h2"), None,
    )
    assert err is None
    assert '"web rule"' in cmd and '"grp a"' in cmd and " h1 " in cmd + " "
    assert all(ch == " " or not ch.isspace() for ch in cmd)
    assert "​" not in cmd
