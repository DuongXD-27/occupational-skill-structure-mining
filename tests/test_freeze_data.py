from scripts import freeze_data as fz


def test_freeze_then_check(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("1")
    (tmp_path / "b.txt").write_text("2")
    monkeypatch.setattr(fz, "ROOT", tmp_path)
    monkeypatch.setattr(fz, "MANIFEST", tmp_path / "freeze.json")
    monkeypatch.setattr(fz, "FILES", ["a.txt", "b.txt"])
    assert fz.main(["--check"]) == 1                 # not frozen yet
    assert fz.main(["--note", "test"]) == 0
    assert fz.main(["--check"]) == 0
    assert fz.main([]) == 1                          # no overwrite without --force
    (tmp_path / "b.txt").write_text("3")
    assert fz.main(["--check"]) == 2
