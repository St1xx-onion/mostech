"""Offline tests for the single-file MostechOS network service."""
import importlib.util
import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location(
    "mostechos_net", os.path.join(ROOT, "src", "mostechos_net.py"))
mn = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mn)

PORT = 18431


class TestKeys(unittest.TestCase):
    def test_one_key_per_program(self):
        mn.register("unit-a")
        mn.register("unit-b")
        progs = mn.load_programs()
        self.assertIn("unit-a", progs)
        self.assertIn("unit-b", progs)
        self.assertNotEqual(progs["unit-a"]["key"], progs["unit-b"]["key"])

    def test_register_is_idempotent(self):
        first = mn.register("unit-a")
        second = mn.register("unit-a")
        self.assertEqual(first["key"], second["key"])


class TestHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        mn.register("web")
        mn.register("bot")
        cls.server = ThreadingHTTPServer(("127.0.0.1", PORT), mn.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:{0}".format(PORT)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def get(self, path):
        try:
            resp = urlopen(self.base + path, timeout=3)
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))
        with resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_root_route(self):
        status, data = self.get("/")
        self.assertEqual(status, 200)
        self.assertEqual(data["product"], "MostechOS-net")
        self.assertIn("programs", data)

    def test_key_login(self):
        key = mn.program_key("web")
        status, data = self.get("/programs?key=" + key)
        self.assertEqual(status, 200)
        self.assertTrue(data["granted"])
        self.assertIn("web", data["programs"])

    def test_master_key_login(self):
        status, data = self.get("/programs?key=" + mn.master_key())
        self.assertEqual(status, 200)
        self.assertTrue(data["granted"])

    def test_wrong_key_refused(self):
        status, data = self.get("/programs?key=nope")
        self.assertEqual(status, 403)
        self.assertFalse(data["granted"])

    def test_internet_view(self):
        status, data = self.get("/internet?key=" + mn.master_key())
        self.assertEqual(status, 200)
        for prog in data["programs"].values():
            self.assertIn("internet", prog)

    def test_register_over_http(self):
        status, data = self.get("/register?name=via-http")
        self.assertEqual(status, 201)
        self.assertIn("key", data)


class TestStartup(unittest.TestCase):
    def test_open_port_never_raises(self):
        ok, method = mn.open_port(mn.DEFAULT_PORT)
        self.assertTrue(ok)
        self.assertIsInstance(method, str)

    def test_state_file_helpers(self):
        path = os.path.join(mn.NETDIR, "probe_state.json")
        mn.save_json(path, {"pid": 1})
        self.assertEqual(mn.load_json(path, {})["pid"], 1)


class TestUpdate(unittest.TestCase):
    def test_parse_and_newer(self):
        self.assertEqual(mn.parse_version("1.2.3"), (1, 2, 3))
        self.assertTrue(mn.newer("1.1.1", "1.1.0"))
        self.assertFalse(mn.newer("1.0.9", "1.1.0"))
        self.assertFalse(mn.newer("junk", "1.1.0"))

    def test_apply_update_from_local_feed(self):
        src = os.path.join(mn.INCOMING, "candidate_9.9.9.py")
        os.makedirs(mn.INCOMING, exist_ok=True)
        with open(src, "w") as fh:
            fh.write("# candidate version 9.9.9\nVERSION = '9.9.9'\n")
        info = mn.apply_update({"version": "9.9.9", "url": src})
        self.assertTrue(info["updated"], info)
        self.assertEqual(info["to"], "9.9.9")
        # the record must exist and the new code must be in place
        last = mn.load_json(os.path.join(mn.NETDIR, "last_update.json"), {})
        self.assertEqual(last.get("to"), "9.9.9")
        with open(os.path.join(mn.NETDIR, "incoming",
                               "mostechos_net_9.9.9.py")) as fh:
            self.assertIn("9.9.9", fh.read())

    def test_bad_candidate_rejected(self):
        src = os.path.join(mn.INCOMING, "broken.py")
        os.makedirs(mn.INCOMING, exist_ok=True)
        with open(src, "w") as fh:
            fh.write("def broken(:\n")
        info = mn.apply_update({"version": "8.0.0", "url": src})
        self.assertFalse(info["updated"])
        self.assertIn("invalid", info["reason"])


class TestExec(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", PORT + 1), mn.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:{0}".format(PORT + 1)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def get(self, path):
        from urllib.error import HTTPError
        try:
            resp = urlopen(self.base + path, timeout=3)
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))
        with resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_exec_with_key(self):
        from urllib.parse import quote
        key = mn.master_key()
        status, data = self.get("/exec?key={0}&cmd={1}".format(
            key, quote("echo exec-works")))
        self.assertEqual(status, 200)
        self.assertTrue(data["granted"])
        self.assertIn("exec-works", data["stdout"])
        self.assertEqual(data["exit_code"], 0)

    def test_exec_needs_key(self):
        status, data = self.get("/exec?cmd=ls")
        self.assertEqual(status, 403)
        self.assertFalse(data["granted"])

    def test_root_reports_version(self):
        status, data = self.get("/")
        self.assertEqual(status, 200)
        self.assertEqual(data["version"], mn.VERSION)


class TestPublic(unittest.TestCase):
    def test_local_ip_is_usable(self):
        ip = mn.local_ip()
        self.assertIsInstance(ip, str)
        self.assertTrue(ip == "127.0.0.1" or "." in ip)

    def test_public_ip_never_raises(self):
        self.assertIsInstance(mn.public_ip(), str)   # "" when offline

    def test_public_command(self):
        import argparse
        ns = argparse.Namespace()
        self.assertEqual(mn.cmd_public(ns), 0)


class TestDoctor(unittest.TestCase):
    def test_capabilities_shape(self):
        caps = mn.detect_capabilities()
        for field in ("python", "root", "sudo_usable", "systemd", "cron",
                      "firewall", "chattr", "online", "rights"):
            self.assertIn(field, caps)
        self.assertRegex(caps["python"], r"^\d+\.\d+\.\d+$")
        self.assertIn(caps["rights"],
                      ("FULL", "PARTIAL", "PENDING (one sudo run upgrades it)"))

    def test_doctor_command(self):
        import argparse
        self.assertEqual(mn.cmd_doctor(argparse.Namespace()), 0)


class TestLauncher(unittest.TestCase):
    def test_launcher_finds_engine(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "launcher", os.path.join(ROOT, "mostech.py"))
        launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launcher)
        engine = launcher.find_engine()
        self.assertIsNotNone(engine)
        self.assertTrue(engine.endswith("mostechos_net.py"))


if __name__ == "__main__":
    unittest.main()