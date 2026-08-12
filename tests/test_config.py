"""Tests for the Config model (settings.py) — defaults and JSON persistence."""

import json

from app.ui.settings import Config, DEFAULT_SETTINGS


class TestDefaults:
    def test_ask_save_location_default_on(self):
        cfg = Config()
        assert cfg.ask_save_location is True

    def test_last_used_folder_default_empty(self):
        assert Config().last_used_folder == ""

    def test_defaults_in_settings_table(self):
        assert DEFAULT_SETTINGS["ask_save_location"] is True
        assert DEFAULT_SETTINGS["last_used_folder"] == ""


class TestPersistence:
    def test_round_trip(self, tmp_path):
        cfg = Config(
            ask_save_location=False,
            last_used_folder=r"C:\Users\me\Downloads\Videos",
            download_dir=str(tmp_path),
        )
        path = tmp_path / "cfg.json"
        cfg.save(path)

        loaded = Config.load(path)
        assert loaded.ask_save_location is False
        assert loaded.last_used_folder == r"C:\Users\me\Downloads\Videos"

    def test_missing_file_uses_defaults(self, tmp_path):
        cfg = Config.load(tmp_path / "does-not-exist.json")
        assert cfg.ask_save_location is True
        assert cfg.last_used_folder == ""

    def test_unknown_keys_ignored(self, tmp_path):
        path = tmp_path / "cfg.json"
        path.write_text(json.dumps({"ask_save_location": False, "bogus": 123}))
        cfg = Config.load(path)
        assert cfg.ask_save_location is False
        assert not hasattr(cfg, "bogus")

    def test_corrupt_file_falls_back(self, tmp_path):
        path = tmp_path / "cfg.json"
        path.write_text("{not json")
        cfg = Config.load(path)
        assert cfg.ask_save_location is True

    def test_save_persists_new_fields_defaults(self, tmp_path):
        path = tmp_path / "cfg.json"
        Config().save(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["ask_save_location"] is True
        assert data["last_used_folder"] == ""