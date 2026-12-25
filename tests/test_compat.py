import tempfile
import os
from unittest.mock import patch
import unittest
from pathlib import Path
from stemulate.compat import default_output, cache_directory, migrate_settings, migrate_output_default

class FakeSettings:
    def __init__(self, values):
        self.values = dict(values)
    def allKeys(self):
        return list(self.values)
    def value(self, key, default=None, type=None):
        return self.values.get(key,default)
    def contains(self,key):
        return key in self.values
    def setValue(self,key,value):
        self.values[key]=value
    def sync(self):
        pass

class CompatibilityTests(unittest.TestCase):
    def test_default_paths_respect_old_install(self):
        with tempfile.TemporaryDirectory() as d:
            home=Path(d)
            self.assertEqual(default_output(home),home/"Stemulate")
            (home/"StemScribe").mkdir()
            self.assertEqual(default_output(home),home/"Stemulate")
            previous=home/"StemScribe"/".stemscribe-cache"
            self.assertEqual(cache_directory(previous.parent),previous.parent/".stemulate-cache")
            previous.mkdir()
            self.assertEqual(cache_directory(previous.parent),previous)
            (home/"Stemulate").mkdir()
            self.assertEqual(default_output(home),home/"Stemulate")
    def test_recovery_cache_generation_is_scoped_and_non_destructive(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            out=root/"album";out.mkdir()
            original=out/".stemulate-cache";original.mkdir()
            (original/"untouched").write_text("old cached stems")
            legacy=out/".stemscribe-cache";legacy.mkdir()
            with patch.dict(os.environ, {"STEMULATE_CACHE_GENERATION":"0.1.10.fresh123"}):
                self.assertEqual(cache_directory(out),out/".stemulate-cache-0.1.10.fresh123")
            with patch.dict(os.environ, {"STEMULATE_CACHE_GENERATION":"../invalid"}):
                self.assertEqual(cache_directory(out),original)
            release=root/"release";release.mkdir()
            (release/"cache-generation").write_text("0.1.10.fresh123\n")
            with patch.dict(os.environ, {"STEMULATE_CACHE_GENERATION":""}), patch("stemulate.compat.sys.prefix",str(release/"venv")):
                self.assertEqual(cache_directory(out),out/".stemulate-cache-0.1.10.fresh123")
            self.assertEqual((original/"untouched").read_text(),"old cached stems")
            self.assertTrue(legacy.is_dir())
    def test_old_default_rewritten_once_custom_retained(self):
        home = Path("/fake-home")
        legacy = FakeSettings({"output": str(home/"StemScribe")})
        current = FakeSettings({})
        migrate_settings(current, legacy)
        migrate_output_default(current, home)
        self.assertEqual(current.values["output"], str(home/"Stemulate"))
        self.assertEqual(legacy.values["output"], str(home/"StemScribe"))
        current.setValue("output", str(home/"StemScribe"))
        migrate_output_default(current, home)
        self.assertEqual(current.values["output"], str(home/"StemScribe"))
        custom = FakeSettings({"output": "/my/custom/projects"})
        migrate_output_default(custom, home)
        self.assertEqual(custom.values["output"], "/my/custom/projects")
    def test_preference_migration_once_without_overwrite(self):
        legacy=FakeSettings({"bpm":180,"device":"mps","output":"/my/projects"})
        current=FakeSettings({"device":"cpu"})
        migrate_settings(current,legacy)
        self.assertEqual(current.values["bpm"],180)
        self.assertEqual(current.values["device"],"cpu")
        self.assertEqual(current.values["output"],"/my/projects")
        self.assertEqual(legacy.values["device"],"mps")
        legacy.setValue("bpm",200)
        migrate_settings(current,legacy)
        self.assertEqual(current.values["bpm"],180)

if __name__ == "__main__":
    unittest.main()
