"""Pre-upload check: the classification logic and the dialog on a real (offscreen) editor."""
from app import pre_upload_check as check


def _rows():
    return [(0, "a.png", "safe", 0.9), (1, "b.png", "explicit", 0.8), (2, "c.png", "suggestive", 0.6),
            (3, "d.png", "unknown", 0.0), (4, "e.png", "explicit", 0.95)]


def test_status_for_each_rating():
    assert check.status_for("explicit") == check.PROBLEM
    assert check.status_for("suggestive") == check.PROBLEM
    assert check.status_for("suggestive", include_suggestive=False) == check.OK
    assert check.status_for("safe") == check.OK
    assert check.status_for("unknown") == check.UNRATED
    assert check.status_for("nonsense") == check.UNRATED


def test_summary_counts_order_and_ready():
    summary = check.summarize(_rows())
    assert summary["counts"] == {"safe": 1, "suggestive": 1, "explicit": 2, "unrated": 1}
    assert [row[1] for row in summary["attention"]] == ["e.png", "b.png", "c.png", "d.png"]   # explicit (most sure first), suggestive, unrated
    assert [row[1] for row in summary["problems"]] == ["e.png", "b.png", "c.png"]
    assert [row[1] for row in summary["unrated"]] == ["d.png"]
    assert not summary["ready"]


def test_suggestive_can_be_allowed():
    summary = check.summarize(_rows(), include_suggestive=False)
    assert [row[1] for row in summary["problems"]] == ["e.png", "b.png"]


def test_ready_only_when_everything_is_rated_and_clean():
    assert check.summarize([(0, "a.png", "safe", 0.9)])["ready"]
    assert not check.summarize([])["ready"]
    assert not check.summarize([(0, "a.png", "unknown", 0.0)])["ready"]
