"""Erkennung von Grafikkarten und Kernen und was die Optimierung daraus macht."""

import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

import support      # noqa: F401  (muss vor lacuna stehen)
from support import FakeMgr
from lacuna import hw, llama, optimize      # noqa: E402

GIB = 1024 ** 3
LIST = """Available devices:
  Vulkan0: NVIDIA GeForce RTX 3090 (24576 MiB, 23000 MiB free)
  Vulkan1: AMD Radeon RX 7900 XT (20464 MiB, 20000 MiB free)
  Vulkan2: Intel(R) UHD Graphics 770 (16000 MiB, 15000 MiB free)
"""
MODEL = {"id": "h.gguf", "path": "h.gguf", "name": "h.gguf", "size": 30 * GIB, "blocks": 40, "experts": 0,
         "experts_used": 0, "nextn": 0, "ctx_train": 16384, "mmproj": None}
CPU = {"name": "x", "physical": 24, "logical": 32, "perf": 8, "fast": [0, 2, 4, 6, 8, 10, 12, 14]}


class DetectionTests(unittest.TestCase):
    def test_every_card_is_listed_and_the_built_in_one_is_marked(self):
        devs = llama.parse_devices(LIST)
        self.assertEqual([d["id"] for d in devs], ["Vulkan0", "Vulkan1", "Vulkan2"])
        self.assertEqual([d["integrated"] for d in devs], [False, False, True])
        self.assertEqual(hw.combine(llama.cards(devs))["total"], (24576 + 20464) * 1024 * 1024)
        self.assertFalse(hw.is_integrated("Intel(R) Arc(TM) A770 Graphics"))
        self.assertTrue(hw.is_integrated("AMD Radeon 780M Graphics"))

    def test_default_profile_uses_all_real_cards_and_leaves_out_the_built_in_one(self):
        with mock.patch.object(llama, "devices", lambda: llama.parse_devices(LIST)), mock.patch.object(hw, "cpu", lambda: CPU):
            p = llama.default_profile(MODEL)
        self.assertEqual(p["device"], "Vulkan0,Vulkan1")
        self.assertEqual(p["ngl"], 99)          # 30 GB passen auf 44 GB
        self.assertEqual(p["threads"], 8)

    def test_two_nvidia_cards_are_added_up(self):
        rows = "A, 8192, 100, 8092, 1, 1000, 2000, 50\nA, 8192, 200, 7992, 1, 1000, 2000, 50\n"
        with mock.patch.object(hw, "_nvidia_smi", lambda: "smi"), mock.patch.object(hw, "run", lambda *a, **k: (0, rows)):
            g = hw._gpu_query()
        self.assertEqual((g["name"], g["total"], g["used"], len(g["cards"])), ("2 × A", 2 * 8192 * 1024 * 1024, 300 * 1024 * 1024, 2))

    def test_fast_cores_on_linux(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        for i in range(8):      # vier schnelle, vier langsame Kerne (wie bei ARM oder AMD mit kompakten Kernen)
            d = os.path.join(root, "devices", "system", "cpu", "cpu%d" % i)
            os.makedirs(os.path.join(d, "topology"))
            os.makedirs(os.path.join(d, "cpufreq"))
            for name, value in (("topology/core_id", i), ("topology/physical_package_id", 0), ("cpufreq/cpuinfo_max_freq", 5000000 if i < 4 else 3300000)):
                with open(os.path.join(d, name), "w", encoding="ascii") as f:
                    f.write(str(value))
        self.assertEqual(hw._fast_cores_linux(root), [0, 1, 2, 3])

    def test_new_settings_reach_the_server(self):
        with mock.patch.object(hw, "cpu", lambda: CPU):
            p = dict(llama.default_profile(MODEL), threads=4, threads_batch=24, device="Vulkan0", pin=True)
            cmd = llama.build_cmd("server", MODEL, p, 8099, 0)
        for flag, value in (("-tb", "24"), ("--device", "Vulkan0"), ("--cpu-mask", "55"), ("--cpu-strict", "1")):
            self.assertEqual(cmd[cmd.index(flag) + 1], value)


class OptimizerHardwareTests(support.Base):
    def run_optimizer(self, devices, fake):
        o = optimize.Optimizer(FakeMgr())
        o.measure = fake
        with mock.patch.object(llama, "devices", lambda: devices), mock.patch.object(hw, "graphics", lambda: None), \
             mock.patch.object(hw, "cpu", lambda: CPU), mock.patch.object(hw, "power", lambda: {"ac": True, "battery": None}), \
             mock.patch.object(optimize.plat, "is_apple_silicon", lambda: False):
            return o.optimize(MODEL, 16384, 900 * 1024 * 1024, False)

    def test_without_a_card_the_processor_is_tuned(self):
        def fake(_m, p):
            gen = 10.0 + (2.0 if p["pin"] else 0)
            pp = 100.0 + (80.0 if p["threads_batch"] == 24 else 0)
            return {"ok": True, "gen": gen, "pp": pp, "vram": 0, "throttle": False}

        prof = self.run_optimizer([], fake)["profile"]
        self.assertEqual((prof["ngl"], prof["threads"], prof["pin"], prof["threads_batch"]), (0, 8, True, 24))

    def test_a_single_large_card_wins_if_it_is_faster(self):
        devs = llama.parse_devices(LIST)

        def fake(_m, p):
            gen = 40.0 if p["device"] == "Vulkan0" else 30.0
            return {"ok": True, "gen": gen, "pp": 100.0, "vram": 0, "throttle": False}

        self.assertEqual(self.run_optimizer(devs, fake)["profile"]["device"], "Vulkan0")

    def test_one_card_is_preferred_when_it_is_about_as_fast(self):
        devs = llama.parse_devices(LIST)

        def fake(_m, p):
            return {"ok": True, "gen": 30.0, "pp": 100.0, "vram": 0, "throttle": False}

        self.assertEqual(self.run_optimizer(devs, fake)["profile"]["device"], "Vulkan0")

    def test_all_cards_stay_when_they_are_clearly_faster(self):
        devs = llama.parse_devices(LIST)

        def fake(_m, p):
            return {"ok": True, "gen": 30.0 if p["device"] == "Vulkan0" else 40.0, "pp": 100.0, "vram": 0, "throttle": False}

        self.assertEqual(self.run_optimizer(devs, fake)["profile"]["device"], "Vulkan0,Vulkan1")

    def test_search_uses_the_measured_memory_instead_of_jumping_far_too_high(self):
        """Überfüllter Grafikspeicher kostet Minuten je Test: Aus dem Speicher je Schicht wird hochgerechnet."""
        card = [{"id": "CUDA0", "name": "K", "total": 8 * GIB, "free": 8 * GIB, "integrated": False}]
        moe = dict(MODEL, blocks=41, experts=256)
        tried = []

        def fake(_m, p):
            x = 41 - p["ncmoe"]
            tried.append(x)
            vram = (3.3 + 0.36 * x) * GIB
            return {"ok": True, "gen": 25.0 + 0.3 * x, "pp": 100.0, "vram": min(vram, 7.8 * GIB), "throttle": False}

        with mock.patch.dict(MODEL, moe):
            prof = self.run_optimizer(card, fake)["profile"]
        self.assertEqual(41 - prof["ncmoe"], 10)      # 6,9 GB, darüber bliebe zu wenig Reserve
        self.assertLessEqual(max(tried), 13)

    def test_clear_gain_in_reading_survives_noise_in_writing(self):
        """Gemessen auf echter Hardware: 296 → 359 beim Einlesen, dabei Schreiben zufällig 31,8 → 30,0."""
        for pp, taken in ((310.0, 0), (359.0, 1024)):      # Reihenfolge: Ein gespeichertes Profil gilt weiter
            def fake(_m, p, pp=pp):
                big = p["ubatch"] == 1024
                return {"ok": True, "gen": 30.0 if big else 31.8, "pp": pp if big else 296.0, "vram": 0, "throttle": False}
            self.assertEqual(self.run_optimizer([], fake)["profile"]["ubatch"], taken)

    def test_a_vanished_card_does_not_stop_the_server(self):
        llama.save_profile(MODEL["id"], dict(llama.default_profile(MODEL), device="Vulkan7"))
        with mock.patch.object(llama, "devices", lambda: llama.parse_devices(LIST)):
            self.assertEqual(llama.profile_for(MODEL)["device"], "Vulkan0,Vulkan1")


class OptimizerStartTests(unittest.TestCase):
    def test_double_click_starts_one_run_and_done_means_server_is_off(self):
        entered, go, seen = threading.Event(), threading.Event(), []

        class Mgr:
            def stop(self_):
                seen.append(o.state)

        def slow_find(_):
            time.sleep(0.05)
            return {"id": "m"}

        def fake(*a):
            entered.set()
            go.wait(5)
            return {}
        o = optimize.Optimizer(Mgr())
        o.optimize = fake
        errors = []

        def click():
            try:
                o.start("m", 0)
            except RuntimeError as e:
                errors.append(e)
        with mock.patch.object(llama, "find_model", slow_find):
            clicks = [threading.Thread(target=click) for _ in range(4)]
            for c in clicks:
                c.start()
            for c in clicks:
                c.join()
        self.assertEqual(len(errors), 3)
        go.set()
        o.thread.join(5)
        self.assertEqual((o.state, seen), ("done", ["running"]))


class FindModelTests(support.Base):
    def test_known_path_needs_no_search_through_all_folders(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        os.makedirs(os.path.join(d, "a", "b"))
        path = os.path.join(d, "a", "b", "m-Q4.gguf")
        with open(path, "wb") as f:
            f.write(b"GGUF")
        with mock.patch.object(llama, "model_dirs", lambda: [d]):
            full = [m for m in llama.scan_models() if m["path"] == path][0]
            with mock.patch.object(llama, "scan_models", side_effect=AssertionError("unnötige Suche")):
                self.assertEqual(llama.find_model(path), full)
        with mock.patch.object(llama, "model_dirs", lambda: [os.path.join(d, "woanders")]):
            self.assertIsNone(llama.find_model(path))      # außerhalb der Modellordner: kein Modell


class DeviceCacheTests(unittest.TestCase):
    def test_page_gets_the_last_state_at_once(self):
        with mock.patch.object(llama, "find_exe", lambda: "x"), mock.patch.object(llama, "_devices", (0.0, "x", ["alt"])), \
                mock.patch.object(llama.threading, "Thread") as thread:
            self.assertEqual(llama.devices_cached(), ["alt"])
        thread.assert_called_once()


if __name__ == "__main__":
    unittest.main()
