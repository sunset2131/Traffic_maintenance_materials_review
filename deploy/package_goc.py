"""Export and verify a new offline Linux/amd64 GOC deployment ZIP (Python 3.12)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import tarfile
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
IMAGES = {
    "frontend": "regulatory-review-frontend:goc",
    "backend": "regulatory-review-backend:goc",
    "goc-auth": "goc-auth-service:1.0.0",
    "document-service": "document-processing-service:offline-review-aa57d2e90b5c",
}
FILES = ("compose.yaml", "listeners.yaml", "init_env.py", ".env.example", "nginx-goc.conf")
GUIDE = ("GOC-HANDOFF.md", "goc-topology.svg")
TAR = "review-images.tar"
# Only reviewed, non-site-specific settings belong in the public template.
DEFAULTS = (
    "DATABASE_URL=",
    "PUBLISH_ADDRESS=127.0.0.1",
    "PUBLIC_ORIGIN=http://127.0.0.1:8080",
    "SETTINGS_ENCRYPTION_KEY=",
    "DOCUMENT_SERVICE_DEFAULT_TOKEN=",
    "GOC_AUTH_CLIENT_KEY=",
    "GOC_VERIFY_URL=",
    "REVIEW_ENVIRONMENT_ID=",
    "REVIEW_GOC_SOURCE_SHA256=",
    'DOCUMENT_CLIENT_TOKENS={"platform":"${DOCUMENT_SERVICE_DEFAULT_TOKEN:?Run python3 init_env.py}"}',
    "TLS_ENABLED=false",
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def sha(path):
    with path.open("rb") as f:
        return digest(f)


def prepare(root):
    deploy = root / "deploy"
    deploy.mkdir()
    for name in (*FILES, *GUIDE):
        source = HERE / name
        require(source.is_file() and not source.is_symlink(), f"Invalid source: {name}")
        content = source.read_text(encoding="utf-8")
        if name == "compose.yaml":
            content, count = re.subn(r"^    build:\n(?:^      .*\n)+", "", content, flags=re.M)
            require(count == 2, "Review Compose build sections before exporting")
        if name in ("compose.yaml", ".env.example"):
            for image in ("regulatory-review-frontend", "regulatory-review-backend"):
                require(content.count(image + ":local") == 1, "Review platform image defaults")
                content = content.replace(image + ":local", image + ":goc")
        if name == ".env.example":
            active = tuple(line for line in content.splitlines() if line.strip() and not line.lstrip().startswith("#"))
            require(active == DEFAULTS, "Refusing a populated or modified environment template")
            secret = r"(?:DATABASE_URL|GOC_VERIFY_URL|[A-Z0-9_]+_(?:KEY|PASSWORD|TOKEN|TOKENS))"
            require(not re.search(r"^[ \t]*#.*?\b" + secret + r"[ \t]*=[ \t]*\S", content, re.M | re.I),
                    "Refusing a populated template comment")
        dest = deploy if name in FILES else root
        (dest / name).write_text(content, encoding="utf-8", newline="\n")


def inspect_images():
    result = subprocess.check_output(["docker", "image", "inspect", "--format",
                                      "{{.Os}}/{{.Architecture}} {{.Id}}", *IMAGES.values()], text=True)
    images = {}
    for name, info in zip(IMAGES.values(), result.splitlines(), strict=True):
        platform, image_id = info.split()
        require(platform == "linux/amd64", f"Wrong platform: {name}")
        images[name] = image_id
    return images


def oci_path(identity):
    require(re.fullmatch(r"sha256:[0-9a-f]{64}", identity), "Invalid OCI digest")
    return "blobs/" + identity.replace(":", "/")


def verify_oci(archive, expected):
    entries = json.load(archive.extractfile("index.json"))["manifests"]
    require(len(entries) == len(expected), "Unexpected OCI manifest count")
    configs = {}
    for entry in entries:
        labels = entry["annotations"]
        ref = labels.get("io.containerd.image.name") or labels.get("org.opencontainers.image.ref.name", "")
        tag = ref.removeprefix("docker.io/library/")
        require(tag in expected and tag not in configs, "Unexpected OCI tag")
        identity = entry["digest"]
        blob = archive.extractfile(oci_path(identity)).read()
        require("sha256:" + hashlib.sha256(blob).hexdigest() == identity, "Invalid OCI manifest")
        manifest = json.loads(blob)
        config_id = manifest["config"]["digest"]
        require(expected[tag] in (identity, config_id), "Unexpected OCI image ID")
        config = archive.extractfile(oci_path(config_id))
        require("sha256:" + digest(config) == config_id, "Invalid OCI config")
        for layer in manifest["layers"]:
            require(archive.getmember(oci_path(layer["digest"])).isfile(), "Missing OCI layer")
        configs[tag] = config_id
    return configs


def verify_tar(path, expected):
    with tarfile.open(path, "r:") as archive:
        names = set(archive.getnames())
        if "manifest.json" not in names:
            require("index.json" in names, "Missing Docker or OCI manifest")
            return verify_oci(archive, expected)
        rows = json.load(archive.extractfile("manifest.json"))
        found = {}
        for row in rows:
            for layer in row["Layers"]:
                require(archive.getmember(layer).isfile(), "Missing image layer")
            config_id = "sha256:" + digest(archive.extractfile(row["Config"]))
            for tag in row["RepoTags"]:
                require(tag not in found, "Duplicate tag")
                found[tag] = config_id
        require(len(rows) == len(expected) and found.keys() == expected.keys(), "Unexpected image tags")
        # Docker's classic store identifies configs. The containerd store can
        # identify OCI manifests instead. Check the tag -> manifest -> config chain.
        if found != expected:
            require("index.json" in names, "Unexpected image IDs")
            require(verify_oci(archive, expected) == found, "Unexpected OCI config")
        return found


def verify_compose(root):
    # Use the extracted initializer, no inherited deployment variables, no production DB.
    deploy = root / "deploy"
    env = {k: os.environ[k] for k in ("PATH", "HOME", "DOCKER_HOST", "XDG_RUNTIME_DIR") if k in os.environ}
    sample = root / "test.env"
    initializer = runpy.run_path(str(deploy / "init_env.py"))
    content, _ = initializer["render"]("postgresql+psycopg://test@db.invalid/test", "",
                                       "https://goc.invalid/user/passport/findUserByToken")
    initializer["publish"](sample, content)
    rendered = subprocess.check_output(["docker", "compose", "--env-file", str(sample),
                                        "-f", "compose.yaml", "config", "--format", "json"],
                                       cwd=deploy, env=env)
    services = json.loads(rendered)["services"]
    require({k: v["image"] for k, v in services.items()} == IMAGES, "Incorrect release images")
    require(all("build" not in v for v in services.values()), "Build still present")
    ports = [(k, p["host_ip"], str(p["published"]), p["target"])
             for k, v in services.items() for p in v.get("ports", [])]
    require(ports == [("frontend", "127.0.0.1", "8080", 8080)], "Unexpected port binding")


def export(root, archive):
    prepare(root)
    images = inspect_images()
    subprocess.run(["docker", "image", "save", "-o", str(root / TAR), *images], check=True)
    configs = verify_tar(root / TAR, images)
    tar_digest = sha(root / TAR)
    (root / (TAR + ".sha256")).write_text(f"{tar_digest}  {TAR}\n")
    files = [TAR, TAR + ".sha256", *GUIDE, *("deploy/" + name for name in FILES)]
    hashes = {name: tar_digest if name == TAR else sha(root / name) for name in files}
    manifest = {"platform": "linux/amd64", "images": images, "config_ids": configs, "sha256": hashes}
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    hashes["manifest.json"] = sha(root / "manifest.json")
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=1) as bundle:
        for name in hashes:
            bundle.write(root / name, name)
    extracted = root / "extracted"
    with zipfile.ZipFile(archive) as bundle:
        require(bundle.namelist() == list(hashes), "File list mismatch")
        for name, checksum in hashes.items():
            with bundle.open(name) as stream:
                require(digest(stream) == checksum, f"ZIP verification failed: {name}")
            if name != TAR:
                bundle.extract(name, extracted)
    verify_compose(extracted)


def package(output):
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.zip", output.name), "Choose a simple ZIP filename")
    checksum = output.with_suffix(".zip.sha256")
    if any(p.exists() or p.is_symlink() for p in (output, checksum)):
        raise FileExistsError("Choose a new ZIP and checksum path")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        archive = Path(tmp) / output.name
        export(Path(work), archive)
        sidecar = Path(tmp) / checksum.name
        sidecar.write_text(f"{sha(archive)}  {output.name}\n")
        os.link(archive, output)
        try:
            os.link(sidecar, checksum)
        except OSError:
            if archive.samefile(output):
                output.unlink()
            raise
        print("PASS image IDs, ZIP hashes, offline Compose, loopback ports")
        print(checksum.read_text().strip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    package(parser.parse_args().output)
