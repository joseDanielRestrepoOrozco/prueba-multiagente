import json

import pytest
from pydantic_ai import ModelRetry

from audit_agent.agents.security.tools import RepositoryContext
from audit_agent.agents.security.tools import list_repository_files as list_files
from audit_agent.agents.security.tools import read_repository_file as read_file
from audit_agent.agents.security.tools import search_repository_code as search_code
from audit_agent.infrastructure.inventory import FileTextReader, build_inventory


@pytest.fixture()
def repository(tmp_path) -> RepositoryContext:
    (tmp_path / "app.py").write_text(
        "import os\n"
        'password = "SuperSecret12345"\n'
        "def run(user_input):\n"
        "    return eval(user_input)\n",
        encoding="utf-8",
    )
    (tmp_path / "web.js").write_text(
        "const token = 'abc';\nfetch(userInput)\n",
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text("# Demo\nNo risky calls here.\n", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "vendor.js").write_text("eval(vendor)\n", encoding="utf-8")

    return RepositoryContext(
        inventory=build_inventory(tmp_path),
        reader=FileTextReader(tmp_path, max_file_bytes=200_000),
    )


def _payload(raw: str) -> dict:
    return json.loads(raw)


def test_list_files_returns_inventory_only(repository: RepositoryContext) -> None:
    payload = _payload(list_files(repository))

    assert payload["files"] == ["app.py", "web.js", "README.md"] or set(payload["files"]) == {
        "app.py",
        "web.js",
        "README.md",
    }
    assert payload["total"] == 3
    assert not any("node_modules" in path for path in payload["files"])


def test_list_files_filters_by_glob(repository: RepositoryContext) -> None:
    payload = _payload(list_files(repository, pattern="*.py"))

    assert payload["files"] == ["app.py"]


def test_read_file_returns_numbered_slice(repository: RepositoryContext) -> None:
    payload = _payload(read_file(repository, "app.py", start_line=2, end_line=3))

    assert payload["path"] == "app.py"
    assert payload["total_lines"] >= 4
    assert payload["start_line"] == 2
    assert payload["end_line"] == 3
    assert "2: password" in payload["content"]
    assert "3: def run" in payload["content"]
    assert "import os" not in payload["content"]


def test_read_file_caps_number_of_lines(repository: RepositoryContext) -> None:
    ctx = RepositoryContext(
        inventory=repository.inventory,
        reader=repository.reader,
        max_read_lines=2,
    )

    payload = _payload(read_file(ctx, "app.py"))

    assert payload["end_line"] - payload["start_line"] + 1 == 2
    assert payload["truncated"] is True


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "node_modules/vendor.js", ""])
def test_read_file_rejects_paths_outside_inventory(
    repository: RepositoryContext,
    path: str,
) -> None:
    with pytest.raises(ModelRetry):
        read_file(repository, path)


def test_search_code_is_literal_and_case_insensitive(repository: RepositoryContext) -> None:
    payload = _payload(search_code(repository, "EVAL"))

    paths = {match["path"] for match in payload["matches"]}
    assert paths == {"app.py"}
    assert payload["matches"][0]["line"] == 4
    assert "eval(user_input)" in payload["matches"][0]["text"]
    assert payload["truncated"] is False


def test_search_code_can_be_case_sensitive(repository: RepositoryContext) -> None:
    payload = _payload(search_code(repository, "Eval", case_sensitive=True))

    assert payload["matches"] == []


def test_search_code_caps_results(repository: RepositoryContext) -> None:
    ctx = RepositoryContext(
        inventory=repository.inventory,
        reader=repository.reader,
        max_search_results=1,
    )

    payload = _payload(search_code(ctx, "eval"))

    assert len(payload["matches"]) == 1
    assert payload["truncated"] is True


def test_search_code_rejects_empty_query(repository: RepositoryContext) -> None:
    with pytest.raises(ModelRetry):
        search_code(repository, "  ")
