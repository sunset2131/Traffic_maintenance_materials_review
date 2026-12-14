"""Offline export regression tests. Docker is not required."""
import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import package_goc as release


class PackageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "source"
        self.source.mkdir()
        for name in (*release.FILES, *release.GUIDE):
            shutil.copy(release.HERE / name, self.source / name)
        (self.source / ".env").write_text("must not ship")
        patcher = patch.object(release, "HERE", self.source)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_prepare_only_runtime_files(self):
        release.prepare(self.root)
        deploy = self.root / "deploy"
        guide = (self.root / "GOC-HANDOFF.md").read_text(encoding="utf-8")
        self.assertIn("(./goc-topology.svg)", guide)
        self.assertTrue((self.root / "goc-topology.svg").is_file())
        self.assertEqual({p.name for p in deploy.iterdir()}, set(release.FILES))
        config = (deploy / "compose.yaml").read_text(encoding="utf-8")
        self.assertNotIn("build:", config)
        self.assertNotIn(":local", config)
        for image in release.IMAGES.values():
            self.assertIn(image, config)

    def test_reject_filled_template(self):
        template = self.source / "site.ini.example"
        original = template.read_text(encoding="utf-8")
        for i, changed in enumerate((
            original.replace("AIOS_SDK_API_KEY =", "AIOS_SDK_API_KEY = padded="),
            original + "\nGOC_AUTH_CLIENT_KEY=should-not-ship\n",
            original + "\n  AUTH_ASSET_LEDGER_TOKEN=private\n",
            original + "\n# GOC_AUTH_CLIENT_KEY=padded=\n",
            original.replace("GOC_VERIFY_URL =", ""),
        )):
            with self.subTest(case=i):
                template.write_text(changed, encoding="utf-8")
                target = self.root / str(i)
                target.mkdir()
                with self.assertRaisesRegex(ValueError, "populated"):
                    release.prepare(target)

    def test_skip_export_if_either_destination_exists(self):
        output = self.root / "release.zip"
        for path in (output, self.root / "release.zip.sha256"):
            path.write_text("keep")
            with self.assertRaises(FileExistsError):
                release.package(output)
            self.assertEqual(path.read_text(), "keep")
            path.unlink()

    def test_image_manifest_must_match(self):
        path = self.root / "images.tar"
        config = b'{"architecture":"amd64","os":"linux"}'
        manifest = [{"Config": "config.json", "RepoTags": ["service:goc"], "Layers": ["layer.tar"]}]
        with tarfile.open(path, "w") as tar:
            for name, data in (("config.json", config), ("manifest.json", json.dumps(manifest).encode()),
                               ("layer.tar", b"layer")):
                entry = tarfile.TarInfo(name)
                entry.size = len(data)
                tar.addfile(entry, io.BytesIO(data))
        image_id = "sha256:" + hashlib.sha256(config).hexdigest()
        release.verify_tar(path, {"service:goc": image_id})
        for wrong in ({"service:local": image_id}, {"service:goc": "wrong"}):
            with self.assertRaises(ValueError):
                release.verify_tar(path, wrong)

        blob = json.dumps({"config": {"digest": image_id}, "layers": []}).encode()
        identity = hashlib.sha256(blob).hexdigest()
        entry = {"digest": "sha256:" + identity,
                 "annotations": {"io.containerd.image.name": "docker.io/library/service:goc"}}
        index = json.dumps({"manifests": [entry]}).encode()
        with tarfile.open(path, "a") as tar:
            for name, data in (("index.json", index), ("blobs/sha256/" + identity, blob),
                               (release.oci_path(image_id), config)):
                item = tarfile.TarInfo(name)
                item.size = len(data)
                tar.addfile(item, io.BytesIO(data))
        configs = release.verify_tar(path, {"service:goc": entry["digest"]})
        self.assertEqual(configs, {"service:goc": image_id})
        with self.assertRaisesRegex(ValueError, "OCI image ID"):
            release.verify_tar(path, {"service:goc": "wrong"})

    def test_oci_only_archive(self):
        def identity(content):
            return "sha256:" + hashlib.sha256(content).hexdigest()

        config = b'{"architecture":"amd64","os":"linux"}'
        layer = b"test layer"
        manifest = json.dumps({"config": {"digest": identity(config)},
                               "layers": [{"digest": identity(layer)}]}).encode()
        index = {"manifests": [{"digest": identity(manifest), "annotations": {
            "org.opencontainers.image.ref.name": "service:goc"}}]}
        path = self.root / "oci.tar"
        files = {"oci-layout": b'{"imageLayoutVersion":"1.0.0"}', "index.json": json.dumps(index).encode()}
        for content in (config, layer, manifest):
            files[release.oci_path(identity(content))] = content
        expected = {"service:goc": identity(manifest)}
        for corrupt in (False, True):
            if corrupt:
                files[release.oci_path(identity(config))] = b"mismatch"
            with tarfile.open(path, "w") as archive:
                for name, data in files.items():
                    item = tarfile.TarInfo(name)
                    item.size = len(data)
                    archive.addfile(item, io.BytesIO(data))
            if corrupt:
                with self.assertRaisesRegex(ValueError, "Invalid OCI config"):
                    release.verify_tar(path, expected)
            else:
                self.assertEqual(release.verify_tar(path, expected), {"service:goc": identity(config)})

    def test_reject_arm_even_for_expected_id(self):
        with self.assertRaisesRegex(ValueError, "platform"):
            release.config_digest(io.BytesIO(b'{"architecture":"arm64","os":"linux"}'))


if __name__ == "__main__":
    unittest.main()
