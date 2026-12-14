"""Run with python3 -m unittest discover -s deploy from the project root."""
import base64
import hashlib
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

import init_env


DSN = "postgresql+psycopg://app:opaque%23abc%24x@db.local:5432/review?sslmode=require"


class InitEnvTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.target = Path(directory.name) / "private" / "review.env"

    def test_all_compose_parameters_are_documented(self):
        template = init_env.TEMPLATE.read_text(encoding="utf-8")
        folder = init_env.TEMPLATE.parent
        compose = "\n".join((folder / file).read_text(encoding="utf-8")
                            for file in ("compose.yaml", "listeners.yaml"))
        expected = set(re.findall(r"\$\{([A-Z_0-9]+)", compose))
        expected.update(re.findall(r"^ +([A-Z_0-9]+): *$", compose, re.M))
        documented = re.findall(r"^(?:# )?([A-Z_0-9]+)=", template, re.M)
        self.assertCountEqual(expected, documented)

    def test_generated_pair_and_ip(self):
        for address in ("", "192.168.1.100"):
            content, origin = init_env.render(DSN, address, "https://goc.test/verify")
            fields = dict(line.split("=", 1) for line in content.splitlines() if line and not line.startswith("#"))
            self.assertEqual(fields["DATABASE_URL"], f"'{DSN}'")
            self.assertEqual(fields["PUBLISH_ADDRESS"], address or "127.0.0.1")
            self.assertEqual(origin, "http://" + fields["PUBLISH_ADDRESS"] + ":8080")
            self.assertEqual(fields["PUBLIC_ORIGIN"], origin)
            key = base64.urlsafe_b64decode(fields["SETTINGS_ENCRYPTION_KEY"])
            token = fields["DOCUMENT_SERVICE_DEFAULT_TOKEN"]
            goc_key = fields["GOC_AUTH_CLIENT_KEY"]
            self.assertEqual(len(bytes.fromhex(goc_key)), 32)
            self.assertNotIn(goc_key, (key.hex(), token))
            self.assertEqual(len(key), 32)
            self.assertEqual(len(bytes.fromhex(token)), 32)
            self.assertNotEqual(key.hex(), token)
            self.assertEqual(content.count(token), 1)
            self.assertIn("DOCUMENT_SERVICE_DEFAULT_TOKEN", fields["DOCUMENT_CLIENT_TOKENS"])
            self.assertNotIn("DOCUMENT_SERVICE_TOKEN", fields)
            self.assertNotIn("DOCUMENT_SERVICE_URL", fields)
            self.assertNotIn(token, init_env.render(DSN, address, "https://goc.test/verify")[0])

    def test_reject_goc_credentials_and_interpolation(self):
        for invalid in ("", "https://user@goc.test", "https://goc.test/?token=x",
                        "http://goc.test/$PATH", "http://goc.test/\nx", "http://goc.test/'"):
            with self.assertRaisesRegex(ValueError, "GOC"):
                init_env.render(DSN, "", invalid)

    def test_invalid_input_never_reports_dsn(self):
        for dsn in ("", DSN.replace("db.local", "127.0.0.1"), DSN + "\nEVIL=1",
                    "postgresql+psycopg://用户名:编码后的密码@数据库主机:5432/库名",
                    DSN.replace("db.local", "localhost."), DSN.replace("db.local", "[::ffff:127.0.0.1]"),
                    DSN.replace("opaque", "opaque@"), DSN.replace("db.local", "<db>"),
                    DSN.replace("opaque", "opaque'"), DSN.replace("5432", "99999"),
                    DSN.replace("%23", "%Z0"), DSN.replace("/review", "/"),
                    DSN.replace("postgresql+psycopg", "postgresql")):
            with self.assertRaises(ValueError) as error:
                init_env.render(dsn, "", "https://goc.test/verify")
            self.assertNotIn("opaque", str(error.exception))
        for ip in ("0.0.0.0", "224.1.1.1", "host:8080", "10.0.0.1\nTLS_ENABLED=true", "255.255.255.255"):
            with self.assertRaises(ValueError):
                init_env.render(DSN, ip, "https://goc.test/verify")

    @unittest.skipUnless(shutil.which("docker"), "Docker CLI not installed")
    def test_compose_resolves_private_file_and_isolates_callers(self):
        if subprocess.run(["docker", "compose", "version"], capture_output=True).returncode:
            self.skipTest("Compose plugin not installed")
        address = "https://goc.test/findUserByToken"
        content, origin = init_env.render(DSN, "192.168.1.100", address)
        for key, value in dict(AIOS_HOST="https://ai.test", AIOS_ASSISTANT_ID="test",
                               AIOS_SDK_API_KEY="test-only", AIOS_EXTERNAL_USER_ID="test").items():
            content = content.replace(key+"=\n", key+"="+value+"\n")
        variables = re.findall(r"^(?:# )?([A-Z_0-9]+)=", content, re.M)
        env = {k: v for k, v in os.environ.items() if k not in variables and not k.startswith("COMPOSE_")}
        env["PLATFORM_DEPLOYMENT_MODE"] = "native"  # The Compose marker is not a user-selectable setting.
        content = content.replace('DOCUMENT_CLIENT_TOKENS={', 'DOCUMENT_CLIENT_TOKENS={"other":"other-test-caller",')
        init_env.publish(self.target, content)
        result = subprocess.run(
            ["docker", "compose", "--env-file", str(self.target), "-f", "compose.yaml", "config", "--format", "json"],
            cwd=init_env.TEMPLATE.parent, env=env, capture_output=True, check=True,
        )
        services = json.loads(result.stdout)["services"]
        backend = services["backend"]["environment"]
        self.assertEqual(backend["REVIEW_ACTIVATION_MODE"], "restricted")
        self.assertNotIn("AIOS_SDK_API_KEY", backend)
        self.assertEqual(services["aios-adapter"]["environment"]["AIOS_CLIENT_KEY"], backend["AIOS_CLIENT_KEY"])
        frontend = services["frontend"]["environment"]
        callers = json.loads(services["document-service"]["environment"]["DOCUMENT_CLIENT_TOKENS"])
        goc = services["goc-auth"]["environment"]
        self.assertEqual(json.loads(goc["GOC_CLIENT_TOKENS"])["review"], backend["GOC_AUTH_CLIENT_KEY"])
        self.assertNotIn("GOC_VERIFY_URL", backend)
        self.assertEqual(backend["REVIEW_PROJECT_NAME"], "regulatory-review")
        self.assertRegex(backend["REVIEW_ENVIRONMENT_ID"], r"^[0-9a-f]{32}$")
        self.assertEqual(backend["REVIEW_GOC_SOURCE_SHA256"], hashlib.sha256(address.encode()).hexdigest())
        self.assertEqual(goc["GOC_VERIFY_URL"], address)
        self.assertFalse(services["goc-auth"].get("ports"))
        for other in (frontend, services["document-service"]["environment"]):
            self.assertNotIn(backend["GOC_AUTH_CLIENT_KEY"], json.dumps(other))
        self.assertEqual(frontend["FRONTEND_PUBLIC_ORIGIN"], origin)
        self.assertEqual(backend["PLATFORM_DEPLOYMENT_MODE"], "compose")
        self.assertNotIn("PLATFORM_DEPLOYMENT_MODE", frontend)
        self.assertNotIn("DATABASE_POOL_SIZE", backend)
        self.assertEqual(backend["DATABASE_URL"], DSN)
        self.assertEqual(backend["EVIDENCE_MARKDOWN_ENABLED"], "true")
        self.assertNotIn("EVIDENCE_MARKDOWN_ENABLED", frontend)
        self.assertNotIn("NPM_REGISTRY", frontend)
        self.assertNotIn("NPM_REGISTRY", backend)
        self.assertEqual(callers["other"], "other-test-caller")
        self.assertTrue(callers["platform"] and callers["platform"] == backend["DOCUMENT_SERVICE_DEFAULT_TOKEN"])
        self.assertIsNone(backend.get("DOCUMENT_SERVICE_URL"))
        self.assertIsNone(backend.get("DOCUMENT_SERVICE_TOKEN"))
        self.assertFalse(any(value in json.dumps(frontend) for value in (*callers.values(), DSN, backend["SETTINGS_ENCRYPTION_KEY"])))
        self.assertFalse(callers["other"] in json.dumps(backend))

        with self.target.open("a", encoding="utf-8") as stream:
            stream.write("\nEVIDENCE_MARKDOWN_ENABLED=false\nNPM_REGISTRY=https://npm.example.test/\n")
        updated = subprocess.run(
            ["docker", "compose", "--env-file", str(self.target), "-f", "compose.yaml", "config", "--format", "json"],
            cwd=init_env.TEMPLATE.parent, env=env, capture_output=True, check=True,
        )
        services = json.loads(updated.stdout)["services"]
        self.assertEqual(services["backend"]["environment"]["EVIDENCE_MARKDOWN_ENABLED"], "false")
        for name in ("frontend", "backend"):
            self.assertEqual(services[name]["build"]["args"]["NPM_REGISTRY"], "https://npm.example.test/")
            self.assertNotIn("NPM_REGISTRY", services[name]["environment"])

    def test_command_creates_once_and_never_prints_credentials(self):
        capture = io.StringIO()
        with patch("sys.argv", ["init_env.py", "--output", str(self.target)]), \
                patch.object(init_env, "getpass", return_value=DSN) as prompt, \
                patch("builtins.input", side_effect=["", "https://goc.test/findUserByToken"]), \
                contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
            self.assertEqual(init_env.main(), 0)
            original = self.target.read_bytes()
            self.assertEqual(init_env.main(), 1)
            self.assertEqual(original, self.target.read_bytes())
            prompt.assert_called_once()
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o600)
        self.assertNotIn("opaque", capture.getvalue())
        for key in ("SETTINGS_ENCRYPTION_KEY", "DOCUMENT_SERVICE_DEFAULT_TOKEN", "GOC_AUTH_CLIENT_KEY"):
            value = re.search(r"^" + key + r"=(.+)$", original.decode(), re.M).group(1)
            self.assertNotIn(value, capture.getvalue())

    def test_no_echo_fallback_or_partial_file(self):
        with patch("sys.argv", ["init_env.py", "--output", str(self.target)]), \
                patch.object(init_env, "getpass", side_effect=init_env.GetPassWarning), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(init_env.main(), 1)
        self.assertFalse(self.target.exists())
        with patch.object(os, "link", side_effect=OSError), self.assertRaises(OSError):
            init_env.publish(self.target, "secret")
        self.assertEqual(list(self.target.parent.iterdir()), [])

    def test_concurrent_writers_only_one_wins(self):
        def attempt(number):
            try:
                init_env.publish(self.target, str(number))
                return str(number)
            except FileExistsError:
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            winners = [value for value in pool.map(attempt, range(12)) if value is not None]
        self.assertEqual(winners, [self.target.read_text()])
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])


if __name__ == "__main__":
    unittest.main()
