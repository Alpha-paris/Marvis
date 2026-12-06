"""Checks for the 2.1 changes: the project keeps working wherever it is copied, and the voice saves memory."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_companion  # noqa: E402,F401  (shared environment: temp data folder, fake models)
from companion import kokoro, settings, stt  # noqa: E402


class LibraryPath(unittest.TestCase):
    def test_whisper_finds_dylibs_next_to_binary(self):
        with tempfile.TemporaryDirectory() as d:
            env = stt._lib_env(Path(d) / "whisper-cli")
            self.assertTrue(env["DYLD_FALLBACK_LIBRARY_PATH"].startswith(str(Path(d).resolve())))

    def test_existing_library_path_is_kept(self):
        os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = "/opt/keep"
        try:
            env = stt._lib_env(Path("/x/bin/whisper-server"))
            self.assertTrue(env["DYLD_FALLBACK_LIBRARY_PATH"].endswith(os.pathsep + "/opt/keep"))
        finally:
            del os.environ["DYLD_FALLBACK_LIBRARY_PATH"]


class NoOldAccountPaths(unittest.TestCase):
    def test_default_whisper_paths_live_in_this_project(self):
        for key in ("whisper_cli", "whisper_model"):
            self.assertTrue(settings.DEFAULT_CONFIG[key].startswith(str(settings.PROJECT_ROOT)), key)

    def test_saved_config_has_no_other_account(self):
        real = settings.APP_ROOT / "data" / "config.json"
        if real.is_file():
            self.assertNotIn("/Users/neuroai", real.read_text())


class VoiceMemory(unittest.TestCase):
    def setUp(self):
        self.saved = (kokoro.MODEL, kokoro.MODEL_FULL, kokoro.MODEL_INT8)
        self.tmp = tempfile.TemporaryDirectory()
        full, int8 = Path(self.tmp.name) / "full.onnx", Path(self.tmp.name) / "int8.onnx"
        full.write_bytes(b"x"); int8.write_bytes(b"x")
        kokoro.MODEL_FULL, kokoro.MODEL_INT8, kokoro.MODEL = full, int8, full

    def tearDown(self):
        kokoro.MODEL, kokoro.MODEL_FULL, kokoro.MODEL_INT8 = self.saved
        self.tmp.cleanup()

    def test_full_voice_kept_when_memory_is_fine(self):
        self.assertFalse(kokoro.use_light_model(40))
        self.assertFalse(kokoro.use_light_model(None))
        self.assertEqual(kokoro.MODEL, kokoro.MODEL_FULL)

    def test_light_voice_when_memory_is_tight(self):
        self.assertTrue(kokoro.use_light_model(6))
        self.assertEqual(kokoro.MODEL, kokoro.MODEL_INT8)
        self.assertFalse(kokoro.use_light_model(5))   # already light: no second restart


if __name__ == "__main__":
    unittest.main()
