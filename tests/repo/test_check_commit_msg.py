from scripts.hooks.check_commit_msg import check, parse_trailers

WITH_TRAILERS = """Add upload endpoint

Body text explaining why.

Refs: REQ-0001, REQ-0002
Task: TASK-0010
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
# Please enter the commit message for your changes.
"""


def test_parses_trailers_from_last_paragraph() -> None:
    trailers = parse_trailers(WITH_TRAILERS)
    assert trailers["Refs"] == ["REQ-0001, REQ-0002"]
    assert trailers["Task"] == ["TASK-0010"]
    assert "Co-Authored-By" in trailers


def test_key_value_lines_in_body_are_not_trailers() -> None:
    message = "Subject\n\nNote: this is prose.\n\nCo-Authored-By: someone\n"
    assert "Note" not in parse_trailers(message)


def test_no_warning_when_traceability_trailer_present() -> None:
    assert check(WITH_TRAILERS) == []


def test_warns_when_no_traceability_trailer() -> None:
    warnings = check("Tidy imports\n\nCo-Authored-By: someone\n")
    assert len(warnings) == 1 and "traceability" in warnings[0]


def test_warns_on_long_subject() -> None:
    warnings = check("x" * 80 + "\n\nTask: TASK-0001\n")
    assert warnings == ["subject is 80 characters (limit 72)"]


def test_merge_commits_are_exempt() -> None:
    assert check("Merge branch 'm0/foundation'\n") == []
