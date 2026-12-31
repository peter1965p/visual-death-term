import json
from vdterm import limits


def test_merken_und_lesen(tmp_path):
    d = tmp_path / "x/limits.json"
    limits.merken({"rate_limits": {"five_hour": {"used_percentage": 11, "resets_at": 2000}, "seven_day": {"used_percentage": 16, "resets_at": 900}}}, d)
    assert limits.lesen(1000, d) == {"fenster": (0.11, 2000)}  # abgelaufene Woche zählt nicht


def test_ohne_werte_nichts(tmp_path):
    d = tmp_path / "limits.json"
    assert limits.merken({}, d) == {} and not d.exists()
    d.write_text(json.dumps({"woche": ["x", 5]}))
    assert limits.lesen(1, d) == {}
