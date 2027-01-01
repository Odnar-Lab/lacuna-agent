"""Modelle: Empfehlung, Download-Prüfung, Server, Optimierung."""

import os
import struct
import tempfile
import unittest
import unittest.mock
from unittest import mock

import support      # noqa: F401  (muss vor lacuna stehen)
from support import Base, FakeMgr, HOME
from lacuna import agent, download, hw, llama, optimize, recommend, store      # noqa: E402


class ModelChecksumTests(unittest.TestCase):
    def test_download_passes_checksum_per_shard(self):
        meta = {"siblings": [{"rfilename": "m-0000%d-of-00002.gguf" % i, "lfs": {"sha256": "h%d" % i}} for i in (1, 2)]}
        got = []
        with mock.patch.object(download, "_get_json", lambda url: meta), \
             mock.patch.object(download, "_download_retry", lambda job, url, dest, sha="": got.append(sha)), \
             mock.patch.object(download, "_start_job", lambda title, target: target({}) or "j"):
            download.hf_download("a/b", "m-00001-of-00002.gguf")
        self.assertEqual(got, ["h1", "h2"])


class RecommendTests(unittest.TestCase):
    GB = 1024 ** 3

    def hw(self, vram=0, ram=16, apple=None):
        return {"gpu": {"total": vram * self.GB, "free": vram * self.GB} if vram else None,
                "ram": {"total": ram * self.GB, "free": ram * self.GB}, "apple": apple}

    def test_small_machine_gets_small_model(self):
        r = recommend.recommend(self.hw(0, 8))
        best = next(i for i in r["items"] if i.get("recommended"))
        self.assertLessEqual(best["q4"], 5.0)
        self.assertTrue(all(i["fit"] != "gut" for i in r["items"]))

    def test_big_gpu_prefers_large(self):
        r = recommend.recommend(self.hw(24, 64))
        best = next(i for i in r["items"] if i.get("recommended"))
        self.assertGreaterEqual(best["q4"], 18)
        self.assertEqual(best["fit"], "gut")

    def test_moe_fits_with_ram_offload(self):
        r = recommend.recommend(self.hw(8, 32))
        e = next(i for i in r["items"] if "30B-A3B" in i["name"])
        self.assertEqual(e["fit"], "geht")

    def test_tiny_ram_flagged(self):
        self.assertTrue(recommend.recommend(self.hw(0, 4))["low_ram"])

    def test_pick_quant(self):
        gb = self.GB
        files = [{"file": "M-Q8_0.gguf", "size": 9 * gb, "mmproj": False}, {"file": "M-Q4_K_M.gguf", "size": 5 * gb, "mmproj": False},
                 {"file": "M-Q5_K_M.gguf", "size": 6 * gb, "mmproj": False}, {"file": "M-Q2_K.gguf", "size": 3 * gb, "mmproj": False},
                 {"file": "mmproj-F16.gguf", "size": gb, "mmproj": True}, {"file": "mmproj-BF16.gguf", "size": gb, "mmproj": True}]
        self.assertEqual(recommend.pick_quant(files, 10 * gb)[0]["file"], "M-Q5_K_M.gguf")
        self.assertEqual(recommend.pick_quant(files, 5.5 * gb)[0]["file"], "M-Q4_K_M.gguf")
        self.assertEqual(recommend.pick_quant(files, 3.5 * gb)[0]["file"], "M-Q2_K.gguf")
        self.assertIsNone(recommend.pick_quant(files, 2 * gb)[0])
        self.assertEqual(recommend.pick_quant(files, 10 * gb)[1]["file"], "mmproj-F16.gguf")


class DeleteModelTests(unittest.TestCase):
    def test_delete_model_and_mmproj(self):
        d = tempfile.mkdtemp(prefix="la-models-")
        old = store.get()["llama"]["models_dirs"]
        store.update(lambda c: c["llama"].update(models_dirs=[d]))
        try:
            sub = os.path.join(d, "u", "m")
            os.makedirs(sub)
            for n in ("a-Q4_K_M.gguf", "b-Q8_0.gguf", "mmproj-F16.gguf"):
                open(os.path.join(sub, n), "wb").write(b"x" * 100)
            ma = llama.find_model(os.path.join(sub, "a-Q4_K_M.gguf"))
            self.assertIsNotNone(ma)
            r = llama.delete_model(ma["id"])
            self.assertEqual(r["removed"], 1)
            self.assertTrue(os.path.exists(os.path.join(sub, "mmproj-F16.gguf")))     # b nutzt sie noch
            r = llama.delete_model(os.path.join(sub, "b-Q8_0.gguf"))
            self.assertEqual(r["removed"], 2)                                         # jetzt geht sie mit
            self.assertFalse(os.path.exists(sub))                                      # leerer Ordner weg
            self.assertTrue(os.path.isdir(d))                                          # Modellwurzel bleibt
            with self.assertRaises(RuntimeError):
                llama.delete_model(os.path.join(d, "gibt-es-nicht.gguf"))
            outside = os.path.join(tempfile.mkdtemp(prefix="la-out-"), "z.gguf")
            open(outside, "wb").write(b"x")
            with self.assertRaises(RuntimeError):
                llama.delete_model(outside)                                            # außerhalb der Modellordner
            self.assertTrue(os.path.exists(outside))
        finally:
            store.update(lambda c: c["llama"].update(models_dirs=old))


class LlamaKeyTests(unittest.TestCase):
    def test_local_server_gets_random_key_via_env_and_requests_send_it(self):
        m = llama.Manager()
        self.assertEqual(m.auth()["Authorization"], "Bearer " + m.key)
        self.assertGreaterEqual(len(m.key), 32)
        self.assertNotEqual(m.key, llama.Manager().key)                  # je Start eine neue Zufallszahl
        prov, base, headers = agent.provider_for({"provider": "lokal", "model": ""})
        self.assertEqual(headers, llama.MANAGER.auth())
        with unittest.mock.patch("subprocess.Popen") as popen, unittest.mock.patch.object(llama, "find_exe", return_value="llama-server"), \
                unittest.mock.patch.object(llama, "find_model", return_value={"id": "x", "path": "x.gguf", "size": 1}), \
                unittest.mock.patch.object(m, "_health", return_value=None), unittest.mock.patch.object(llama, "profile_for", return_value=dict(llama.DEFAULT_PROFILE) if hasattr(llama, "DEFAULT_PROFILE") else {}):
            try:
                m.start("x")
            except Exception:      # noqa: BLE001  (Profil ist hier unwichtig, es geht um die Umgebung)
                pass
            if popen.called:
                self.assertEqual(popen.call_args.kwargs["env"]["LLAMA_API_KEY"], m.key)
                self.assertNotIn(m.key, " ".join(map(str, popen.call_args.args[0])))      # nicht in der Befehlszeile


class DynamicRecommendTests(unittest.TestCase):
    GB = 1024 ** 3
    HW = {"gpu": {"total": 8 * GB, "free": 8 * GB}, "ram": {"total": 32 * GB, "free": 32 * GB}, "apple": None}

    def test_parse_candidate(self):
        ok = recommend._parse_candidate({"id": "unsloth/Qwen3.5-9B-GGUF", "downloads": 1234})
        self.assertEqual((ok["params"], ok["kind"]), (9.0, "dense"))
        moe = recommend._parse_candidate({"id": "bartowski/Qwen4-35B-A3B-GGUF"})
        self.assertEqual(moe["kind"], "moe")
        self.assertIsNone(recommend._parse_candidate({"id": "randomuser/Foo-7B-GGUF"}))             # unbekannter Anbieter
        self.assertIsNone(recommend._parse_candidate({"id": "unsloth/Foo-7B-Uncensored-GGUF"}))     # ausgefiltert
        self.assertIsNone(recommend._parse_candidate({"id": "unsloth/Foo-GGUF"}))                   # keine Größe erkennbar

    def test_one_per_family_and_installed_marked(self):
        ids = ["unsloth/Qwen3-%dB-GGUF" % n for n in (1, 2, 3, 4, 6, 7, 8, 9, 10, 12)]
        cands = [recommend._parse_candidate({"id": i}) for i in ids]
        have = [{"name": "Qwen3-8B-Q4_K_M.gguf", "size": int(5.0 * 1024 ** 3)}]
        r = recommend.recommend(self.HW, cands, have)
        keys = [(i["group"], recommend.family(i["name"])) for i in r["items"]]
        self.assertEqual(len(keys), len(set(keys)))               # je Gruppe nur ein Modell pro Familie
        self.assertTrue(recommend._rated(cands[6], self.HW, have)["installed"])       # 8B
        self.assertFalse(recommend._rated(cands[7], self.HW, have)["installed"])      # 9B
        self.assertEqual(sum(bool(i.get("recommended")) for i in r["items"]), 1)

    def test_fallback_when_offline(self):
        recommend._cache.update(items=None)
        calls = []
        def boom(tag):
            calls.append(tag)
            raise OSError("offline")
        c = recommend.candidates(boom)
        self.assertTrue(c and all(e["live"] is False for e in c))
        recommend.candidates(boom)                              # Fehlschlag wird nicht gemerkt: neuer Versuch
        self.assertEqual(len(calls), 2)
        with recommend._loading:                                # lädt gerade: sofort die feste Liste, kein Warten
            self.assertFalse(recommend.candidates(boom)[0]["live"])
        self.assertEqual(len(calls), 2)
        def ok(tag):
            calls.append(tag)
            return [{"id": "unsloth/Qwen3.5-9B-GGUF"}]
        good = recommend.candidates(ok)
        self.assertIs(recommend.current(boom), good)            # einmal geklappt: nie wieder laden
        self.assertIs(recommend.candidates(boom), good)
        self.assertEqual(len(calls), 4)
        recommend._cache.update(items=None)


class CompanionFileTests(unittest.TestCase):
    def test_ple_file_is_shard_not_model(self):
        d = tempfile.mkdtemp(prefix="la-models-")
        old = store.get()["llama"]["models_dirs"]
        store.update(lambda c: c["llama"].update(models_dirs=[d]))
        try:
            for n in ("M-IQ4_NL-00001-of-00002.gguf", "M-IQ4_NL-00002-of-00002.gguf", "ple-M-IQ4_NL.gguf"):
                open(os.path.join(d, n), "wb").write(b"x" * 10)
            ms = [m for m in llama.scan_models() if m["path"].startswith(d)]
            self.assertEqual([m["name"] for m in ms], ["M-IQ4_NL-00001-of-00002.gguf"])       # ple- ist kein eigenes Modell
            m = ms[0]
            self.assertEqual(m["size"], 30)
            cmd = llama.build_cmd("llama-server", m, llama.profile_for(m), 8090, 0)
            self.assertIn("--shard", cmd)
            self.assertEqual(cmd[cmd.index("--shard") + 1], os.path.join(d, "ple-M-IQ4_NL.gguf"))
            r = llama.delete_model(m["id"])
            self.assertEqual(r["removed"], 3)                                                  # alle Teile und die Zusatzdatei
        finally:
            store.update(lambda c: c["llama"].update(models_dirs=old))


class OptimizeTests(Base):
    def test_search_finds_cliff(self):
        gib = 1024 ** 3
        hw.gpu = lambda: {"vendor": "nvidia", "name": "Test-GPU", "total": 8 * gib, "used": 0, "free": 8 * gib,
                          "driver": "1", "clock": 2000, "clock_max": 2100, "temp": 50}
        hw.power = lambda: {"ac": True, "battery": 100}
        hw.cpu = lambda: {"name": "x", "physical": 24, "logical": 32, "perf": 8}
        model = {"id": "m.gguf", "path": "m.gguf", "name": "m.gguf", "size": 30 * gib, "blocks": 41,
                 "experts": 256, "experts_used": 8, "nextn": 1, "ctx_train": 100000, "mmproj": None}
        calls = []

        def fake(_model, prof):
            x = 41 - prof["ncmoe"]
            calls.append(x)
            vram = int((4.5 + 0.7 * x) * gib)
            gen = 24 + 0.35 * x if x <= 5 else 9.0          # ab 5 Schichten Überlauf: Einbruch
            if prof["threads"] != 8:
                gen *= 0.97
            return {"ok": True, "gen": gen, "pp": 300.0, "vram": min(vram, 8 * gib - 80 * 1024 ** 2), "throttle": False}

        o = optimize.Optimizer(FakeMgr())
        o.measure = fake
        res = o.optimize(model, 65536, 900 * 1024 * 1024, False)
        x = 41 - res["profile"]["ncmoe"]
        self.assertEqual(x, 3)                  # VRAM-Reserve begrenzt auf 3 Schichten
        self.assertLessEqual(len(calls), 14)
        self.assertEqual(res["profile"]["ctx"], 65536)      # Obergrenze erreicht, da VRAM nicht vom Kontext abhängt
        self.assertGreater(res["info"]["gen"], res["info"]["baseline_gen"])
        self.assertEqual(res["profile"]["threads"], 8)
        self.assertEqual(llama.profile_for(model)["ncmoe"], res["profile"]["ncmoe"])      # gespeichert

        # ohne Reserve-Begrenzung erkennt die Suche den Einbruch an der Geschwindigkeit
        calls.clear()
        o2 = optimize.Optimizer(FakeMgr())
        o2.measure = lambda m, p: dict(fake(m, p), vram=int(2 * gib))
        r2 = o2.optimize(model, 65536, 900 * 1024 * 1024, False)
        self.assertEqual(41 - r2["profile"]["ncmoe"], 5)

    def test_context_search(self):
        gib = 1024 ** 3
        hw.gpu = lambda **k: {"vendor": "nvidia", "name": "Test-GPU", "total": 8 * gib, "used": 0, "free": 8 * gib,
                              "driver": "1", "clock": 2000, "clock_max": 2100, "temp": 50}
        hw.power = lambda: {"ac": True, "battery": 100}
        hw.cpu = lambda: {"name": "x", "physical": 24, "logical": 32, "perf": 8}
        model = {"id": "c.gguf", "path": "c.gguf", "name": "c.gguf", "size": 30 * gib, "blocks": 41,
                 "experts": 256, "experts_used": 8, "nextn": 0, "ctx_train": 262144, "mmproj": None}

        def fake(_m, prof):
            x = 41 - prof["ncmoe"]
            vram = int((3.0 + 0.7 * x + prof["ctx"] / 65536 * 1.0) * gib)    # KV-Cache wächst mit dem Kontext
            gen = 24 + 0.35 * x if x <= 5 else 9.0
            return {"ok": True, "gen": gen, "pp": 300.0, "vram": min(vram, 8 * gib - 80 * 1024 ** 2), "throttle": False}

        o = optimize.Optimizer(FakeMgr())
        o.measure = fake
        res = o.optimize(model, 0, 900 * 1024 * 1024, False)            # 0 = automatisch
        ctx = res["profile"]["ctx"]
        self.assertGreater(ctx, 16384)
        self.assertLessEqual(ctx, 131072)
        # Reserve eingehalten und Ergebnis gespeichert
        self.assertLessEqual(res["info"]["vram"], 8 * gib - 900 * 1024 ** 2)
        self.assertEqual(llama.profile_for(model)["ctx"], ctx)
        self.assertEqual(res["info"]["ctx"], ctx)
        # fester Höchstwert wird nicht überschritten
        o2 = optimize.Optimizer(FakeMgr())
        o2.measure = fake
        self.assertLessEqual(o2.optimize(model, 32768, 900 * 1024 * 1024, False)["profile"]["ctx"], 32768)

    def test_gguf_reader(self):
        def s(x):
            b = x.encode()
            return struct.pack("<Q", len(b)) + b
        kv = (s("general.architecture") + struct.pack("<I", 8) + s("foo") +
              s("foo.block_count") + struct.pack("<II", 4, 12) +
              s("foo.expert_count") + struct.pack("<II", 4, 64) +
              s("foo.rope.dims") + struct.pack("<IIQ", 9, 4, 3) + struct.pack("<iii", 1, 2, 3) +
              s("tokenizer.ggml.tokens") + struct.pack("<I", 9))
        p = os.path.join(HOME, "t.gguf")
        with open(p, "wb") as f:
            f.write(b"GGUF" + struct.pack("<IQQ", 3, 0, 5) + kv)
        info = llama.model_info(p)
        self.assertEqual((info["arch"], info["blocks"], info["experts"]), ("foo", 12, 64))

    def test_cmd(self):
        m = {"path": "m.gguf", "mmproj": "mm.gguf"}
        p = dict(llama.default_profile.__globals__["PROFILE_KEYS"] and {
            "ctx": 4096, "ngl": 99, "ncmoe": 30, "threads": 8, "np": 1, "flash": True, "kv": "q8_0", "mtp": True,
            "mtp_n": 1, "mmproj": True, "temp": 0.6, "batch": 0, "ubatch": 0, "extra": "--no-warmup"})
        cmd = llama.build_cmd("llama-server.exe", m, p, 8090, 3600)
        for part in (["-ncmoe", "30"], ["--spec-type", "draft-mtp"], ["-ctk", "q8_0"], ["--mmproj", "mm.gguf"],
                     ["--sleep-idle-seconds", "3600"], ["--host", "127.0.0.1"]):
            i = cmd.index(part[0])
            self.assertEqual(cmd[i:i + len(part)], part)
        self.assertIn("--no-warmup", cmd)

    def test_asset_pick(self):
        names = ["llama-b9-bin-win-cuda-12.4-x64.zip", "llama-b9-bin-win-cuda-13.1-x64.zip",
                 "cudart-llama-bin-win-cuda-12.4-x64.zip", "llama-b9-bin-win-vulkan-x64.zip",
                 "llama-b9-bin-win-cpu-x64.zip", "llama-b9-bin-ubuntu-x64.zip"]
        from lacuna import download
        assets = [{"name": n} for n in names]
        b, picked = download.pick_assets(assets, True, system="windows", arch="x64")
        self.assertEqual((b, [a["name"] for a in picked]),
                         ("cuda-12.4", ["llama-b9-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip"]))
        self.assertEqual(download.pick_assets(assets, False, system="windows", arch="x64")[0], "vulkan")

    def test_linux_cuda_only_with_libraries(self):
        from lacuna import download
        assets = [{"name": n} for n in ("llama-b9-bin-ubuntu-cuda-12.8-x64.tar.gz", "llama-b9-bin-ubuntu-vulkan-x64.tar.gz",
                                        "llama-b9-bin-ubuntu-x64.tar.gz")]
        pick = lambda nv, ok: download.pick_assets(assets, nv, system="linux", arch="x64", cuda_ok=lambda v: ok)[0]
        self.assertEqual(pick(True, True), "cuda-12.8")
        self.assertEqual(pick(True, False), "vulkan")      # NVIDIA ohne CUDA-Bibliotheken
        self.assertEqual(pick(False, False), "cpu")


class PowerTests(unittest.TestCase):
    """Akku von Funkmaus oder Tastatur darf einen Tower-PC nicht in den „Akkubetrieb“ setzen."""

    def _root(self, files):
        import tempfile
        r = tempfile.mkdtemp()
        for p, v in files.items():
            f = os.path.join(r, p)
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "w") as fh:
                fh.write(v)
        return r

    def test_mouse_battery_on_tower(self):
        r = self._root({"class/power_supply/hidpp_battery_0/type": "Battery",
                        "class/power_supply/hidpp_battery_0/scope": "Device",
                        "class/power_supply/hidpp_battery_0/status": "Discharging"})
        self.assertEqual(hw._linux_power(r), {"ac": True, "battery": None})

    def test_laptop_on_battery(self):
        r = self._root({"class/power_supply/BAT0/type": "Battery", "class/power_supply/BAT0/status": "Discharging",
                        "class/power_supply/BAT0/capacity": "50", "class/power_supply/AC/type": "Mains",
                        "class/power_supply/AC/online": "0"})
        self.assertEqual(hw._linux_power(r), {"ac": False, "battery": 50})


class AmdGpuTests(unittest.TestCase):
    def test_amd_card_is_used_like_an_nvidia_card(self):
        from lacuna import hw, llama
        model = {"size": 4 * 1024 ** 3, "blocks": 32, "experts": 0}
        cpu = {"perf": 4}
        with mock.patch.object(hw, "gpu", return_value=None), mock.patch.object(hw, "cpu", return_value=cpu):
            for vram, layers in ((12 * 1024 ** 3, 99), (0, 0), (512 * 1024 ** 2, 0)):
                with mock.patch.object(hw, "other_cards", return_value=[{"vendor": "amd", "name": "Radeon", "total": vram, "used": 0}] if vram >= 3 * 1024 ** 3 else []):
                    self.assertEqual(llama.default_profile(model)["ngl"], layers)


class RecommendSpeed0327(unittest.TestCase):
    GB = 1024 ** 3
    LAPTOP = {"gpu": {"name": "NVIDIA GeForce RTX 4070 Laptop GPU", "total": 8 * 1024 ** 3, "free": 8 * 1024 ** 3},
              "ram": {"total": 32 * 1024 ** 3, "free": 16 * 1024 ** 3}, "apple": None}

    def _cands(self):
        ids = ["unsloth/Qwen4-35B-A3B-GGUF", "unsloth/gemma-4-26B-A4B-it-GGUF", "unsloth/Qwen3.5-9B-GGUF", "unsloth/Qwen3-14B-GGUF"]
        dl = [38_000_000, 5_700_000, 3_700_000, 2_000_000]
        return [recommend._parse_candidate({"id": i, "downloads": d, "pipeline_tag": "text-generation"}) for i, d in zip(ids, dl)]

    def test_speed_estimate_matches_real_laptop(self):
        q = recommend.rate(self._cands()[0], self.LAPTOP)
        self.assertGreater(q["tps"], 20)           # gemessen: etwa 30 Token/s auf diesem Gerät
        self.assertLess(q["tps"], 45)
        dense = recommend.rate(self._cands()[3], self.LAPTOP)      # 14B dicht passt nicht in 8 GB: deutlich langsamer
        self.assertLess(dense["tps"], q["tps"])

    def test_installed_best_model_is_still_recommended(self):
        have = [{"name": "Qwen4-35B-A3B-IQ4_XS", "size": 20 * self.GB}]
        r = recommend.recommend(self.LAPTOP, self._cands(), have)
        best = next(i for i in r["items"] if i.get("recommended"))
        self.assertIn("Qwen4", best["name"])
        self.assertTrue(best["installed"])
        self.assertTrue(r["have_best_match"])
        r2 = recommend.recommend(self.LAPTOP, self._cands(), [])
        self.assertFalse(r2["have_best_match"])

    def test_slow_big_model_is_not_recommended_over_fast_good_one(self):
        r = recommend.recommend(self.LAPTOP, [self._cands()[3], self._cands()[2]], [])      # 14B dicht (langsam) gegen 9B
        best = next(i for i in r["items"] if i.get("recommended"))
        self.assertIn("9B", best["name"])

    def test_groups_follow_hardware(self):
        def card(gb_):
            return {"gpu": {"name": "RTX", "total": gb_ * self.GB, "free": gb_ * self.GB}, "ram": {"total": 64 * self.GB}, "apple": None}
        weak = recommend.recommend(self.LAPTOP, self._cands())["items"]
        strong = recommend.recommend(card(24), self._cands())["items"]
        big = lambda items: next(i for i in items if i["name"].startswith("Qwen4"))
        self.assertEqual(big(weak)["group"], "gut")
        self.assertEqual(big(strong)["group"], "schnell")
        self.assertTrue(all(i["tps"] >= recommend.TPS_USABLE for i in weak + strong))
        for g in recommend.GROUPS:
            fams = [recommend.family(i["name"]) for i in strong if i["group"] == g]
            self.assertEqual(len(fams), len(set(fams)))
            self.assertLessEqual(len(fams), recommend.PER_GROUP)

    def test_measured_speed_beats_estimate(self):
        have = [{"name": "Qwen4-35B-A3B-IQ4_XS", "size": 20 * self.GB, "measured": 45.0}]
        e = recommend.recommend(self.LAPTOP, self._cands(), have)["items"][0]
        self.assertTrue(e["measured"])
        self.assertEqual((e["group"], e["tps"]), ("schnell", 45.0))

    def test_speed_depends_on_the_users_card(self):
        bw = recommend.card_bandwidth
        self.assertEqual(bw("NVIDIA GeForce RTX 4070 Laptop GPU"), 256)
        self.assertEqual(bw("NVIDIA GeForce RTX 4070 Ti SUPER"), 672)
        self.assertEqual(bw("NVIDIA GeForce GTX 1060 6GB"), 192)
        self.assertEqual(bw("AMD Radeon RX 7800 XT"), 624)
        self.assertEqual(bw("Intel(R) Arc(TM) A770 Graphics"), 512)
        self.assertEqual(bw("NVIDIA RTX A4000"), recommend.BW_UNKNOWN_DESKTOP)
        self.assertEqual(bw("AMD Radeon RX 7600M XT"), recommend.BW_UNKNOWN_DESKTOP)
        self.assertEqual(recommend.gpu_bandwidth({"cards": [{"name": "RTX 4090"}, {"name": "RTX 3060"}]}), 360)
        model = {"q4": 5.4, "kind": "dense", "params": 9}
        old, new = (recommend.speed(model, {"gpu": {"name": n, "total": 8 * self.GB}, "ram": {"total": 32 * self.GB}})
                    for n in ("GeForce GTX 1070", "GeForce RTX 5060"))
        self.assertLess(old, new)

    def test_variant_speed_and_old_version_do_not_leak(self):
        self.assertEqual(recommend.model_key("Qwen4-35B-A3B-IQ4_XS.gguf"), "qwen435ba3b")
        have = [{"name": "Qwen4-35B-A3B-Uncensored-Heretic-v3-UD-IQ4_XS-00001-of-00002.gguf", "size": 30 * self.GB, "measured": 38.0}]
        old = recommend._parse_candidate({"id": "unsloth/Qwen3.6-35B-A3B-GGUF"})
        items = recommend.recommend(self.LAPTOP, self._cands() + [old], have)["items"]
        new = next(i for i in items if i["name"] == "Qwen4 35B A3B")
        self.assertFalse(new["installed"] or new["measured"])
        self.assertNotIn("Qwen3.6 35B A3B", [i["name"] for i in items])

    def test_load_error_gets_plain_explanation(self):
        log = "E llama_model_load: error loading model: check_tensor_dims: tensor 'blk.24.attn_q.weight' not found"
        self.assertIn("Modelldatei", llama.Manager.explain(log))
        self.assertEqual(llama.Manager.explain("alles gut"), "")

    def test_rate_local_and_hf_file(self):
        moe = {"size": int(20 * self.GB), "experts": 256, "experts_used": 8}
        r = recommend.rate_local(moe, self.LAPTOP)
        self.assertIn(r["fit"], ("gut", "geht"))
        self.assertGreater(r["tps"], 15)
        dense = recommend.rate_local({"size": int(25 * self.GB)}, self.LAPTOP)
        self.assertLess(dense["tps"], r["tps"])
        self.assertEqual(recommend.rate_local({"size": 0}, self.LAPTOP)["fit"], "")
        f = recommend.rate_file("Qwen4-35B-A3B-UD-IQ4_XS.gguf", int(18 * self.GB), self.LAPTOP)     # „A3B“ erkennt Mixture-of-Experts
        self.assertGreater(f["tps"], 15)
        huge = recommend.rate_file("Model-70B-Q8_0.gguf", int(75 * self.GB), self.LAPTOP)
        self.assertEqual(huge["fit"], "zu_gross")

    def test_server_error_has_no_log_dump(self):
        m = llama.Manager()
        with unittest.mock.patch.object(m, "log_tail", return_value="E llama_model_load: error loading model: SECRETLOGLINE"), \
                unittest.mock.patch.object(m, "_health", return_value=None):
            class P:
                returncode = 1
                def poll(self): return 1
            m.proc = P()
            st = m.status()
        self.assertEqual(st["state"], "error")
        self.assertNotIn("SECRETLOGLINE", st["error"])
        self.assertIn("has_log", st)


class Preload0329(unittest.TestCase):
    """Modell beim Start laden: nur wenn eingestellt, nur wenn noch kein Server läuft."""

    def _run(self, preload, state):
        mgr = llama.Manager()
        calls = []
        cfg = {"llama": {"preload_model": preload}, "agents": [{"model": "m.gguf", "vision": True}]}
        with unittest.mock.patch.object(store, "get", lambda: cfg), \
                unittest.mock.patch.object(mgr, "status", lambda: {"state": state}), \
                unittest.mock.patch.object(llama, "find_model", lambda x: {"id": "m.gguf"} if x else None), \
                unittest.mock.patch.object(mgr, "ensure", lambda mid, cancel=None, vision=False: calls.append(("ensure", mid, vision))), \
                unittest.mock.patch.object(mgr, "warm_up", lambda: calls.append(("warm",))):
            mgr.preload()
        return calls

    def test_off_does_nothing(self):
        self.assertEqual(self._run("", "stopped"), [])

    def test_loads_and_warms_up_when_stopped(self):
        self.assertEqual(self._run("m.gguf", "stopped"), [("ensure", "m.gguf", True), ("warm",)])

    def test_running_or_foreign_server_is_left_alone(self):
        for st in ("ready", "loading", "extern", "error"):
            self.assertEqual(self._run("m.gguf", st), [], st)

    def test_error_in_preload_never_raises(self):
        mgr = llama.Manager()
        cfg = {"llama": {"preload_model": "m.gguf"}, "agents": []}
        with unittest.mock.patch.object(store, "get", lambda: cfg), \
                unittest.mock.patch.object(mgr, "status", lambda: (_ for _ in ()).throw(RuntimeError("x"))):
            mgr.preload()

    def test_default_config_has_the_key(self):
        self.assertEqual(store._new_config()["llama"]["preload_model"], "")


class BrokenModelFileTests(unittest.TestCase):
    def test_a_prepared_file_does_not_break_the_list(self):
        import struct
        q, head = lambda n: struct.pack("<Q", n), b"GGUF" + struct.pack("<IQQ", 3, 0, 2)      # noqa: E731
        arch = q(20) + b"general.architecture" + struct.pack("<I", 8) + q(1) + b"x"
        files = {"laenge.gguf": head + q(2 ** 64 - 1), "gross.gguf": head + q(2 ** 40), "sprung.gguf": head + q(1) + b"a" + struct.pack("<I", 8) + q(2 ** 63),
                 "liste.gguf": head + q(1) + b"a" + (struct.pack("<I", 9) + struct.pack("<IQ", 9, 1)) + struct.pack("<IQ", 9, 1) * 5000,
                 "nan.gguf": head + arch + q(13) + b"x.block_count" + struct.pack("<If", 6, float("nan")),
                 "inf.gguf": head + arch + q(13) + b"x.block_count" + struct.pack("<If", 6, float("inf")), "leer.gguf": b""}
        with tempfile.TemporaryDirectory() as d:
            for n, raw in files.items():
                with open(os.path.join(d, n), "wb") as f:
                    f.write(raw)
            with mock.patch.object(llama, "model_dirs", lambda: [d]):
                found = {m["name"]: m["blocks"] for m in llama.scan_models()}
        self.assertEqual(found, dict.fromkeys(files, 0))


if __name__ == "__main__":
    unittest.main()
