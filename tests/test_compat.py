import tempfile
import unittest
from pathlib import Path
from stemulate.compat import default_output, cache_directory, migrate_settings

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
            self.assertEqual(default_output(home),home/"StemScribe")
            previous=home/"StemScribe"/".stemscribe-cache"
            self.assertEqual(cache_directory(previous.parent),previous.parent/".stemulate-cache")
            previous.mkdir()
            self.assertEqual(cache_directory(previous.parent),previous)
            (home/"Stemulate").mkdir()
            self.assertEqual(default_output(home),home/"Stemulate")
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
