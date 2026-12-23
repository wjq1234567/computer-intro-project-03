"""Smoke tests using the distributable entry point, never a personal workspace."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from filmset import tools
from filmset.native import practice

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "filmset"
ENTRY = PLUGIN / "launch.py"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class Distribution(unittest.TestCase):
    def test_marketplace_manifests_and_skill_match(self):
        market = read(REPO / ".agents/plugins/marketplace.json")
        [listing] = market["plugins"]
        self.assertEqual(market["name"], "filmset-tools")
        self.assertEqual((REPO / listing["source"]["path"]).resolve(), PLUGIN)
        self.assertEqual(listing["source"]["source"], "local")
        new = read(PLUGIN / "plugin.json")
        old = read(PLUGIN / ".codex-plugin/plugin.json")
        self.assertEqual(listing["name"], new["name"])
        self.assertRegex(new["version"], r"^\d+\.\d+\.\d+$")
        for key in ("name", "version", "description", "author", "homepage", "repository", "keywords"):
            self.assertEqual(new[key], old[key])
        self.assertEqual(new["extensions"]["com.openai"]["interface"], old["interface"])
        for key in ("composerIcon", "logo"):
            self.assertTrue((PLUGIN / old["interface"][key]).is_file())
        folder = PLUGIN / old["skills"] / new["name"]
        self.assertIn("\nname: filmset\n", (folder / "SKILL.md").read_text(encoding="utf8"))
        self.assertTrue((folder / "agents/openai.yaml").is_file())
        self.assertTrue(ENTRY.is_file())

    def test_relative_document_links(self):
        docs = [REPO / "README.md", *(REPO / "docs").glob("*.md"), PLUGIN / "README.md",
                *(PLUGIN / "manual").glob("*.md"), PLUGIN / "skills/filmset/SKILL.md"]
        for doc in docs:
            for link in re.findall(r"\]\(([^ )]+)\)", doc.read_text(encoding="utf-8")):
                if "://" in link:
                    continue
                filename, _, anchor = link.partition("#")
                target = (doc.parent / filename).resolve() if filename else doc
                self.assertTrue(target.is_file(), (doc, link))
                self.assertTrue(target.is_relative_to(PLUGIN if doc.is_relative_to(PLUGIN) else REPO))
                if anchor:
                    self.assertIn("# " + anchor, target.read_text(encoding="utf-8"), (doc, link))

    def test_published_example_is_valid(self):
        sample = (PLUGIN / "manual/使用指南.md").read_text(encoding="utf-8").split("\x60\x60\x60jsonl\n")[1]
        rows = [json.loads(line) for line in sample.split("\x60\x60\x60")[0].strip().splitlines()]
        from filmset.project import validate
        self.assertEqual([validate(row)["duration"] for row in rows], [4.2, 4.8])


class Launcher(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name) / "小测试 01 'alpha'"
        self.cwd.mkdir()

    def cli(self, *args, env=None):
        process_env = dict(os.environ, FILMSET_PYTHON=sys.executable,
                           PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        process_env.pop("FILMSET_WORKSPACE", None)
        process_env.update(env or {})
        return subprocess.run([sys.executable, "-B", str(ENTRY), *args],
                              cwd=self.cwd, env=process_env, timeout=45, capture_output=True,
                              text=True, encoding="utf8")

    def test_offline_doctor_in_empty_project(self):
        result = self.cli("doctor", "--json", env={"FILMSET_FFMPEG": str(self.cwd / "missing")})
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["ready"])
        self.assertIsNone(report["ffmpeg"])
        self.assertEqual(report["version"], read(PLUGIN / "plugin.json")["version"])
        self.assertEqual(Path(report["workspace"]), self.cwd.resolve() / ".filmset")
        self.assertEqual(list(self.cwd.iterdir()), [])

    def test_workspace_precedence_and_cache_protection(self):
        with patch.dict(os.environ, FILMSET_WORKSPACE=str(self.cwd)):
            self.assertEqual(tools.workspace(), self.cwd.resolve())
            self.assertEqual(tools.workspace(self.cwd / "second"), self.cwd.resolve() / "second")
            with self.assertRaisesRegex(ValueError, "插件安装目录"):
                tools.workspace(PLUGIN / "work")
            with self.assertRaises(ValueError):
                tools.workspace(PLUGIN)
        self.assertEqual(list(self.cwd.iterdir()), [])

    def test_default_frames_and_reopen(self):
        result = self.cli("build", "--demo", "moon", "--target", "frames")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        frames = sorted(self.cwd.glob(".filmset/projects/*/frames/*.png"))
        self.assertEqual(len(frames), 3)
        for f in frames:
            with Image.open(f) as frame:
                frame.verify()
        times = [f.stat().st_mtime_ns for f in frames]
        result = self.cli("build", "--demo", "moon", "--target", "frames",
                          "--workspace", ".filmset", env={"FILMSET_WORKSPACE": str(self.cwd / "other")})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(times, [f.stat().st_mtime_ns for f in frames])
        self.assertFalse((self.cwd / "other").exists())

    def test_bad_input_never_creates_project(self):
        for args, error in [(("open", "--no-browser", "不存在.jsonl"), "没有找到输入文件"),
                            (("build", "--demo", "native", "--silent"), "保留独立音轨"),
                            (("build", "--target", "frames", "--silent"), "仅用于普通剧本"),
                            (("open", "--port", "65536", "--no-browser"), "端口"),
                            (("build", "--workspace", str(PLUGIN)), "插件安装目录")]:
            result = self.cli(*args)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
        self.assertEqual(list(self.cwd.iterdir()), [])

    def test_incomplete_music_library_does_not_overwrite(self):
        folder = self.cwd / "乐曲"
        folder.mkdir()
        result = self.cli("music", str(folder))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("原版 MP3", result.stderr)
        self.assertFalse((self.cwd / ".filmset").exists())
        existing = self.cwd / ".filmset/music/catalog.json"
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"previous")
        result = self.cli("music", str(folder))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(existing.read_bytes(), b"previous")


class NativePractice(unittest.TestCase):
    def test_timing_and_signals(self):
        schedule = practice.timeline_for_practice()
        self.assertEqual(schedule["total"], 15)
        self.assertEqual([s["code"] for s in schedule["shots"]], ["01", "02", "03"])
        self.assertEqual(len(schedule["cues"]), 6)
        sound = practice.effects(schedule["total"])
        self.assertEqual(sound.shape, (schedule["dubbing"]["samples"], 2))
        self.assertTrue(np.isfinite(sound).all())
        self.assertLess(np.abs(sound).max(), 1.0)
        hz = practice.HZ
        def section(at):
            return sound[int(hz * (at - .10)):int(hz * (at + .10)), 0]
        self.assertGreater(np.abs(section(9.55)).max(), np.abs(section(6.93)).max() * 1.4)
        for at, expected in [(1.93, 440), (9.55, 440), (14.55, 660)]:
            wave = section(at)
            f = np.fft.rfftfreq(len(wave), 1/hz)[np.argmax(np.abs(np.fft.rfft(wave)))]
            self.assertAlmostEqual(f, expected, delta=1)

    def test_music_length_hash_and_peak(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp) / "music"
            practice.music(directory)
            tracks = read(directory / "catalog.json")["tracks"]
            self.assertEqual(len({t["id"] for t in tracks}), 3)
            for track in tracks:
                raw = (directory / (track["id"] + ".f32")).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), track["sha256"])
                self.assertEqual(len(raw), track["samples"] * 8)
                self.assertTrue(track["generated"])
                signal = np.frombuffer(raw, dtype="<f4").reshape(-1, 2)
                self.assertEqual(len(signal), 12 * practice.HZ)
                self.assertTrue(0.01 < np.abs(signal).max() < 1)
                self.assertLess(np.abs(signal[0] - signal[-1]).max(), .04)

    def test_incomplete_destination_is_never_replaced(self):
        with TemporaryDirectory() as tmp, patch.object(practice, "tool", return_value="ffmpeg"), \
                patch.object(practice, "executable", return_value="ffprobe"):
            folder = Path(tmp) / "examples/sound-v2"
            folder.mkdir(parents=True)
            (folder / "mine").write_bytes(b"previous")
            with self.assertRaisesRegex(ValueError, "未覆盖"):
                practice.prepare(Path(tmp))
            self.assertEqual((folder / "mine").read_bytes(), b"previous")
            self.assertEqual(len(list(folder.iterdir())), 1)
