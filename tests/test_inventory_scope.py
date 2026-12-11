from pathlib import Path

from audit_agent.infrastructure.inventory import FileInventoryBuilder, build_inventory


def _write_repo(root: Path) -> None:
    (root / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (root / "lib").mkdir()
    (root / "lib" / "util.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "readme.md").write_text("# docs\n", encoding="utf-8")
    (root / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")


def test_only_allowed_paths_are_indexed(tmp_path: Path) -> None:
    _write_repo(tmp_path)

    inventory = build_inventory(tmp_path, allowed_paths={"app.py"})

    assert [item.path for item in inventory.files] == ["app.py"]
    assert inventory.skipped_binary == 0
    assert inventory.skipped_large == 0


def test_missing_allowed_paths_are_ignored(tmp_path: Path) -> None:
    _write_repo(tmp_path)

    inventory = build_inventory(
        tmp_path,
        allowed_paths={"app.py", "deleted/old.py", "docs/readme.md"},
    )

    assert {item.path for item in inventory.files} == {"app.py", "docs/readme.md"}


def test_empty_allowed_set_yields_zero_files(tmp_path: Path) -> None:
    _write_repo(tmp_path)

    inventory = build_inventory(tmp_path, allowed_paths=set())

    assert inventory.files == []
    assert inventory.truncated is False


def test_total_files_seen_counts_all_walked_files(tmp_path: Path) -> None:
    _write_repo(tmp_path)
    unfiltered = build_inventory(tmp_path)

    filtered = build_inventory(tmp_path, allowed_paths={"app.py"})

    assert filtered.total_files_seen == unfiltered.total_files_seen
    assert filtered.total_files_seen == 4


def test_no_filter_is_unchanged(tmp_path: Path) -> None:
    _write_repo(tmp_path)

    default = build_inventory(tmp_path)
    explicit = build_inventory(tmp_path, allowed_paths=None)

    assert default == explicit
    assert {item.path for item in default.files} == {
        "app.py",
        "lib/util.py",
        "docs/readme.md",
    }
    assert default.skipped_binary == 1


def test_max_files_cap_applies_to_the_filtered_list(tmp_path: Path) -> None:
    _write_repo(tmp_path)
    builder = FileInventoryBuilder(max_files=1, max_file_bytes=200_000)

    scoped = builder.build(
        tmp_path,
        allowed_paths={"app.py", "lib/util.py", "docs/readme.md"},
    )
    single = builder.build(tmp_path, allowed_paths={"app.py"})

    assert len(scoped.files) == 1
    assert scoped.truncated is True
    assert len(single.files) == 1
    assert single.truncated is False
