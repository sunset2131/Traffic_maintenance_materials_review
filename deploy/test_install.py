import os
import contextlib
import io
import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import install
from test_site_config import sample


class InstallTests(unittest.TestCase):
    def test_replay(self):
        cfg = install.parse(sample())
        env = install.derive(cfg, {}, "active")
        self.assertEqual(env, install.derive(cfg, env, "active"))
        self.assertEqual(len({env[k] for k in install.SECRETS}), 4)
        self.assertEqual(install.decode(install.encode(env)), env)
        self.assertNotIn("AIOS_SDK_API_KEY", install.database_env(env))
        self.assertEqual(install.changed(cfg, install.fingerprints(cfg)), [])
        self.assertEqual(install.changed(dict(cfg, AIOS_SDK_API_KEY="new"), install.fingerprints(cfg)), ["AIOS_SDK_API_KEY"])

    @unittest.skipUnless(os.name == "posix", "Linux filesystem permissions")
    def test_init_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)/"private"/"site.ini"
            install.initialize(dest)
            dest.write_text("private")
            with self.assertRaises(install.Stop):
                install.initialize(dest)
            self.assertEqual(dest.read_text(), "private")

    def test_database_transition(self):
        for actual, stage, upgrading in [("empty", "ready", False), ("unknown", "start", False),
                                        ("20261213_01", "start", False), ("20261214_02", "start", False),
                                        ("empty", "start", True)]:
            with self.assertRaises(install.Stop):
                install.check_db(actual, stage, upgrading)
        install.check_db("20261214_02", "migrating", False)
        install.check_db("20261213_01", "start", True)
        install.check_db("empty", "start", False)

    def test_wrong_tags(self):
        with patch.object(install, "image_id", return_value="wrong"):
            with self.assertRaises(install.Stop):
                install.missing_images({"images":{"one":"abc"}, "config_ids":{"one":"def"}})


@unittest.skipUnless(os.name == "posix", "Linux checkpoints")
class RecoveryTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.output = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.cfg = install.parse(sample())
        self.data = {"images": install.IMAGES}
        self.env = self.folder/"review.env"
        self.record = self.folder/"install.json"
        self.list_volumes = install.volumes
        for name, value in dict(containers={}, volumes={}, preflight=None, rendered={},
                                missing_images=[], db=None, compose="", healthy=True, probe=True).items():
            setattr(self,name,stack.enter_context(patch.object(install,name,return_value=value)))
        self.full = {k:"original" for k in install.VOLUMES}

    def execute(self, action="new"):
        install.install(self.cfg,self.folder,self.data,action)

    def test_committed_migration_interruption_and_drift(self):
        self.db.side_effect = ["empty",None,KeyboardInterrupt]
        with self.assertRaises(KeyboardInterrupt):
            self.execute()
        original = self.env.read_bytes()
        self.assertEqual(json.loads(self.record.read_bytes())["stage"],"migrating")
        self.db.side_effect = ["20261214_02",None]
        self.volumes.side_effect = [{},self.full]
        self.execute()
        self.assertEqual(sum(c.args[1]=="upgrade" for c in self.db.call_args_list),1)
        self.assertEqual(self.env.read_bytes(),original)
        self.volumes.side_effect = None
        self.volumes.return_value = self.full
        self.cfg["AIOS_SDK_API_KEY"] = "private-test"
        with self.assertRaisesRegex(install.Stop,"reconfigure"):
            self.execute()
        self.assertNotIn("private-test",self.output.getvalue())
        self.env.write_bytes(b"broken")
        with self.assertRaisesRegex(install.Stop,"内部配置"):
            self.execute("reconfigure")

    def test_checkpointed_configuration_and_service_retry(self):
        replace = os.replace
        def interrupt(src,dst):
            if dst==self.env:
                raise KeyboardInterrupt
            replace(src,dst)
        self.db.side_effect = ["empty"]
        with patch.object(os,"replace",side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
            self.execute()
        pending = self.folder/"review.env.next"
        original = pending.read_bytes()
        with self.assertRaises(install.Stop):
            self.execute("check")
        self.assertFalse(self.env.exists())
        self.db.side_effect = ["empty",None,"20261214_02",None]
        self.compose.side_effect = install.Stop("unhealthy")
        with self.assertRaisesRegex(install.Stop,"unhealthy"):
            self.execute()
        self.assertEqual(self.env.read_bytes(),original)
        self.assertEqual(json.loads(self.record.read_bytes())["stage"],"starting")
        self.compose.side_effect = None
        self.db.side_effect = ["20261214_02",None]
        self.volumes.return_value = self.full
        self.execute()
        self.assertEqual(json.loads(self.record.read_bytes())["stage"],"ready")
        self.assertEqual(self.env.read_bytes(),original)
        self.volumes.return_value = dict(self.full,uploads="replacement")
        with self.assertRaisesRegex(install.Stop,"数据卷"):
            self.execute()

    def test_failed_migration_stops_before_startup(self):
        self.db.side_effect = ["empty",install.Stop("migration")]
        with self.assertRaisesRegex(install.Stop,"migration"):
            self.execute()
        self.compose.assert_not_called()
        self.assertEqual(json.loads(self.record.read_bytes())["stage"],"migrating")
        with self.assertRaisesRegex(install.Stop,"迁移"):
            self.execute("reconfigure")

    def test_correct_proxy_after_initial_loopback_failure(self):
        self.db.side_effect = ["empty",None,"20261214_02",None,"20261214_02",None]
        self.volumes.side_effect = [{},self.full,self.full,self.full]
        self.probe.side_effect = [False,True,False]
        with self.assertRaisesRegex(install.Stop,"回环探测"):
            self.execute()
        original = install.decode(self.env.read_text())
        self.cfg["NGINX_TRUSTED_CIDRS"] = "172.30.249.2/32"
        self.execute("reconfigure")
        after = install.decode(self.env.read_text())
        self.assertEqual(after,dict(original,NGINX_TRUSTED_CIDRS=self.cfg["NGINX_TRUSTED_CIDRS"]))
        self.assertEqual(json.loads(self.record.read_bytes())["stage"],"ready")

    def test_import_interruption_and_conflicting_tag(self):
        with patch.object(install,"missing_images",return_value=["missing"]), \
             patch.object(install,"docker",side_effect=["/",KeyboardInterrupt]), \
             patch.object(install,"ROOT",self.folder), patch.object(install.shutil,"disk_usage") as disk:
            disk.return_value.free = 10**10
            (self.folder/install.TAR).touch()
            with self.assertRaises(KeyboardInterrupt):
                self.execute()
        self.db.assert_not_called()
        self.assertFalse(self.record.exists())
        with patch.object(install,"missing_images",side_effect=install.Stop("conflict")), \
             self.assertRaisesRegex(install.Stop,"conflict"):
            self.execute()
        self.db.assert_not_called()

    @unittest.skipUnless(sys.platform=="linux","Linux abstract socket")
    def test_project_lock_is_independent_of_config_path(self):
        name = "test-"+os.urandom(8).hex()
        private = self.folder/"site.ini"
        private.write_text(sample().replace("regulatory-review",name),encoding="utf-8")
        private.chmod(0o600)
        with socket.socket(socket.AF_UNIX) as lock, patch.object(install,"verify",return_value=self.data), \
             patch.object(sys,"argv",["install.py","--config",str(private)]), \
             contextlib.redirect_stderr(self.output):
            lock.bind("\0regulatory-review-"+name)
            self.assertEqual(install.main(),1)
            self.assertIn("禁止并发",self.output.getvalue())
            self.containers.assert_not_called()

    def test_foreign_volumes_and_bad_ca(self):
        volume = {"Name":"trial_data","Labels":{"com.docker.compose.project":"other",
                  "com.docker.compose.volume":"data"},"Driver":"local"}
        with patch.object(install,"docker",side_effect=["trial_data",json.dumps([volume])]), \
             self.assertRaisesRegex(install.Stop,"归属"):
            self.list_volumes("trial")
        ca = self.folder/"bad.crt"
        ca.write_bytes(b"invalid")
        with self.assertRaisesRegex(install.Stop,"AIOS_CA_FILE"):
            install.parse(sample(AIOS_CA_FILE=str(ca)))
