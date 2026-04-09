from code_indexer.index.manifest import Manifest, diff_files


def test_diff_first_run():
    old = Manifest()
    new_hashes = {"a.py": "h1", "b.py": "h2"}
    changed, removed, unchanged = diff_files(old, new_hashes)
    assert changed == {"a.py", "b.py"}
    assert removed == set()
    assert unchanged == set()


def test_diff_incremental():
    old = Manifest(files={"a.py": "h1", "b.py": "old"})
    new_hashes = {"a.py": "h1", "b.py": "new", "c.py": "c"}
    changed, removed, unchanged = diff_files(old, new_hashes)
    assert "b.py" in changed and "c.py" in changed
    assert "a.py" in unchanged
    assert removed == set()
