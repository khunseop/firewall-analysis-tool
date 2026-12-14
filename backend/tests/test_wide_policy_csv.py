from app.services.wide_policy.csv_reader import dedup_flows, guess_mapping, preview
from app.services.wide_policy.types import ColumnMapping, DedupResult, Flow

CSV = 'src,dst,proto,dport,from,to\n10.1.1.1,10.2.2.2,6,443,trust,untrust\n10.1.1.1,10.2.2.2,TCP,443,trust,untrust\n10.1.1.1,10.2.2.2,17,53,trust,untrust\n10.1.1.1,10.2.2.2,1,0,trust,untrust\nfe80::1,10.2.2.2,tcp,22,trust,untrust\n'
M = ColumnMapping(src_ip="src", dst_ip="dst", protocol="proto", dst_port="dport", src_zone="from", dst_zone="to")


def test_dedup_normalizes_protocol_and_removes_duplicates():
    r = dedup_flows(CSV.encode(), M, use_zones=True)
    assert r.total_rows == 5
    assert sorted((f.protocol, f.dst_port) for f in r.flows) == [("tcp", 443), ("udp", 53)]
    assert len(r.other_protocol) == 1 and r.bad_rows == 1
    assert r.bad_examples and r.bad_examples[0][0] == 6


def test_zones_ignored_when_use_zones_false():
    r = dedup_flows(CSV.encode(), M, use_zones=False)
    assert all(f.src_zone == "" and f.dst_zone == "" for f in r.flows)


def test_cp949_and_utf16_and_quoted_comma():
    text = 'src,dst,proto,dport,메모\n10.1.1.1,10.2.2.2,tcp,80,"가,나"\n'
    m = ColumnMapping(src_ip="src", dst_ip="dst", protocol="proto", dst_port="dport")
    for enc in ("cp949", "utf-16", "utf-8-sig"):
        assert len(dedup_flows(text.encode(enc), m, use_zones=False).flows) == 1


def test_guess_mapping_splunk_names():
    g = guess_mapping(["src_ip", "dest_ip", "transport", "dest_port", "src_zone", "dest_zone", "app", "_time"])
    assert g == {"src_ip": "src_ip", "dst_ip": "dest_ip", "protocol": "transport", "dst_port": "dest_port",
                 "src_zone": "src_zone", "dst_zone": "dest_zone", "application": "app", "time": "_time"}


def test_guess_mapping_missing_is_none_and_case_insensitive():
    g = guess_mapping(["SRC", "Dest"])
    assert g["src_ip"] == "SRC" and g["dst_ip"] == "Dest" and g["protocol"] is None


def test_time_min_max_collected():
    text = 'src,dst,proto,dport,_time\n10.1.1.1,10.2.2.2,tcp,80,2026-11-01 00:00\n10.1.1.2,10.2.2.2,tcp,80,2026-11-30 23:00\n'
    m = ColumnMapping(src_ip="src", dst_ip="dst", protocol="proto", dst_port="dport", time="_time")
    r = dedup_flows(text.encode(), m, use_zones=False)
    assert (r.time_min, r.time_max) == ("2026-11-01 00:00", "2026-11-30 23:00")


def test_preview_returns_header_and_n_rows():
    h, rows = preview(CSV.encode(), n=2)
    assert h[0] == "src" and len(rows) == 2


def test_bad_examples_capped_at_200():
    body = "src,dst,proto,dport\n" + "x,y,tcp,80\n" * 300
    m = ColumnMapping(src_ip="src", dst_ip="dst", protocol="proto", dst_port="dport")
    r = dedup_flows(body.encode(), m, use_zones=False)
    assert r.bad_rows == 300 and len(r.bad_examples) == 200


def test_bad_port_is_bad_row_and_application_kept():
    text = "src,dst,proto,dport,app\n10.1.1.1,10.2.2.2,tcp,abc,web\n10.1.1.1,10.2.2.2,tcp,80,web\n"
    m = ColumnMapping(src_ip="src", dst_ip="dst", protocol="proto", dst_port="dport", application="app")
    r = dedup_flows(text.encode(), m, use_zones=False)
    assert r.bad_rows == 1 and r.flows[0].application == "web"


def test_serialization_roundtrip():
    r = dedup_flows(CSV.encode(), M, use_zones=True)
    assert DedupResult.from_dict(r.to_dict()) == r
    f = r.flows[0]
    assert Flow.from_dict(f.to_dict()) == f
    assert ColumnMapping.from_dict(M.to_dict()) == M
