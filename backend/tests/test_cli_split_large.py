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
