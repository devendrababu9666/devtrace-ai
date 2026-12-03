"""Unit tests for the secret scanner.

Fake credentials are assembled at runtime so this file itself never contains a string the
scanner (or any other secret scanner) would flag.
"""

import pytest

from scripts.hooks.scan_staged_secrets import scan_diff, scan_text

FAKES = {
    "anthropic_api_key": "sk-" + "ant-" + "api03-" + "A" * 40,
    "openai_api_key": "sk-" + "proj-" + "b" * 40,
    "github_token": "gh" + "p_" + "C" * 36,
    "aws_access_key_id": "AK" + "IA" + "ABCDEFGHIJKLMNOP",
    "private_key_block": "-----BEGIN " + "RSA PRIVATE KEY-----",
    "jwt": "ey" + "J" + "a" * 12 + ".ey" + "J" + "b" * 12 + "." + "c" * 12,
    "password_assignment": "pass" + 'word = "' + "hunter2hunter2" + '"',
}


@pytest.mark.parametrize("kind", sorted(FAKES))
def test_detects_each_secret_kind(kind: str) -> None:
    assert kind in scan_text(f"value: {FAKES[kind]}")


@pytest.mark.parametrize(
    "text",
    [
        "ANTHROPIC_API_KEY=",
        "POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-devtrace}",
        "password = os.environ['DB_PASSWORD']",
        "task-ant-colony and sk-short",
        "Refs: REQ-0001",
    ],
)
def test_ignores_non_secrets(text: str) -> None:
    assert scan_text(text) == []


def _diff(path: str, added: list[str], removed: list[str] = (), start: int = 10) -> str:
    lines = [
        f"diff --git a/{path} b/{path}",
        f"--- a/{path}",
        f"+++ b/{path}",
        f"@@ -{start},{len(removed)} +{start},{len(added)} @@",
        *(f"-{r}" for r in removed),
        *(f"+{a}" for a in added),
    ]
    return "\n".join(lines) + "\n"


def test_reports_path_and_line_of_added_secret() -> None:
    diff = _diff("app/config.py", ["x = 1", f"KEY = '{FAKES['github_token']}'"])
    findings = scan_diff(diff)
    assert [(f.path, f.line_no, f.kind) for f in findings] == [("app/config.py", 11, "github_token")]


def test_removed_secret_is_not_blocked() -> None:
    diff = _diff("app/config.py", ["KEY = os.environ['KEY']"], removed=[f"KEY = '{FAKES['github_token']}'"])
    assert scan_diff(diff) == []


def test_new_file_header_from_dev_null() -> None:
    diff = (
        "diff --git a/new.txt b/new.txt\nnew file mode 100644\n--- /dev/null\n+++ b/new.txt\n"
        f"@@ -0,0 +1 @@\n+{FAKES['aws_access_key_id']}\n"
    )
    assert [(f.path, f.line_no) for f in scan_diff(diff)] == [("new.txt", 1)]
