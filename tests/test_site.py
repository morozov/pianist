"""Building the site never deletes a folder it did not build."""

from pathlib import Path

import pytest

from pianist import site


def test_refuses_a_folder_it_did_not_build(tmp_path: Path) -> None:
    keep = tmp_path / "keep.txt"
    keep.write_text("mine")
    with pytest.raises(ValueError):
        site.build(tmp_path)
    assert keep.read_text() == "mine"


def test_replaces_a_site_it_built(tmp_path: Path) -> None:
    out = tmp_path / "site"
    site.build(out)
    (out / "stale.txt").write_text("old")
    site.build(out)
    assert not (out / "stale.txt").exists()
    assert (out / "index.html").exists()
