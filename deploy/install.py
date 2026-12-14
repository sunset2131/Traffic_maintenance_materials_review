"""Offline GOC R3 installer. Linux x86_64, Python >=3.11, Docker Compose v2."""
import argparse
import base64
import hashlib
import http.client
from ipaddress import ip_network
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
DEPLOY = ROOT / "deploy" if (ROOT / "deploy").is_dir() else ROOT
TEMPLATE = ROOT / "site.ini.example"
TAR = "review-images.tar"
FILES = {"install.py", TEMPLATE.name, TAR, TAR+".sha256", "GOC-HANDOFF.md", "goc-topology.svg",
         "deploy/compose.yaml", "deploy/listeners.yaml", "deploy/nginx-goc.conf", "deploy/init_env.py"}
IMAGES = {"frontend": "regulatory-review-frontend:goc-r3", "backend": "regulatory-review-backend:goc-r3",
          "goc-auth": "goc-auth-service:1.0.0", "aios-adapter": "aios-adapter:1.0.0",
          "document-service": "document-processing-service:offline-review-aa57d2e90b5c"}
VOLUMES = ("uploads", "outputs", "settings", "logs", "data")
SECRETS = ("SETTINGS_ENCRYPTION_KEY", "GOC_AUTH_CLIENT_KEY", "DOCUMENT_SERVICE_DEFAULT_TOKEN", "AIOS_CLIENT_KEY")
GROUPS = {
    "site": "ENVIRONMENT_ID PUBLIC_ORIGIN NGINX_TRUSTED_CIDRS PROJECT_NAME INGRESS_PREFIX SETTINGS_ALLOWED_CLIENT_CIDRS",
    "postgresql": "DATABASE_URL",
    "goc": "GOC_VERIFY_URL",
    "aios": "AIOS_HOST AIOS_SDK_API_KEY AIOS_ASSISTANT_ID AIOS_EXTERNAL_USER_ID AIOS_CA_FILE AIOS_TOKEN_TTL_SECONDS AIOS_TIMEOUT_SECONDS AIOS_MAX_CONCURRENCY AIOS_HANDOVER_ENABLED",
    "integration": "AUTH_ASSET_LEDGER_TOKEN AUTH_REVIEW_READ_TOKENS AUTH_REVIEW_READ_SYSTEM_IDS AUTH_REVIEW_READ_DOMAINS AUTH_REVIEW_READ_CIDRS",
    "upgrade": "PREVIOUS_ENV_FILE PREVIOUS_COMPOSE_FILE BACKUP_REFERENCE",
}
DEFAULTS = dict(PROJECT_NAME="regulatory-review", INGRESS_PREFIX="172.30.249", AIOS_TOKEN_TTL_SECONDS="3600",
                AIOS_TIMEOUT_SECONDS="120", AIOS_MAX_CONCURRENCY="1", AIOS_HANDOVER_ENABLED="false")
IMMUTABLE = {"ENVIRONMENT_ID", "PROJECT_NAME", "DATABASE_URL", "GOC_VERIFY_URL", "INGRESS_PREFIX",
             *GROUPS["upgrade"].split()}


class Stop(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Stop(message)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def fingerprints(fields):
    result = {key: digest(value) for key, value in fields.items()}
    if fields["AIOS_CA_FILE"]:
        result["AIOS_CA_FILE"] = digest(fields["AIOS_CA_FILE"] + sha(Path(fields["AIOS_CA_FILE"])))
    return result


def changed(fields, hashes):
    return sorted(k for k, v in fingerprints(fields).items() if hashes.get(k) != v)


def parse(text):
    group, fields, groups = None, {}, set()
    for n, line in enumerate(text.split("\n"), 1):
        if not line.strip() or line.lstrip().startswith(("#", ";")):
            continue
        error = f"site.ini 第 {n} 行格式错误、重复或字段未知"
        if line.startswith("[") and line.endswith("]"):
            group = line[1:-1]
            require(group in GROUPS and group not in groups, error)
            groups.add(group)
            continue
        key, sep, value = line.partition("=")
        key = key.rstrip()
        require(group and sep and key in GROUPS[group].split() and key not in fields and value.isprintable(), error)
        fields[key] = value.strip()
    required = "ENVIRONMENT_ID PUBLIC_ORIGIN NGINX_TRUSTED_CIDRS DATABASE_URL GOC_VERIFY_URL AIOS_HOST AIOS_SDK_API_KEY AIOS_ASSISTANT_ID AIOS_EXTERNAL_USER_ID".split()
    for names in GROUPS.values():
        for key in names.split():
            fields[key] = fields.get(key) or DEFAULTS.get(key, "")
    invalid = {key for key in required if not fields[key] or re.fullmatch(
        r"(?i)<.*>|\$\{.*\}|changeme|待填.*|your[_-].*|xxx+", fields[key])}
    def check(key, test):
        try:
            if not test(fields[key]):
                invalid.add(key)
        except (ValueError, OSError, UnicodeError):
            invalid.add(key)

    def endpoint(value, goc=False):
        u = urlsplit(value)
        return (u.hostname and u.scheme in (("http","https") if goc else ("https",))
                and not re.search(r"[\s@\\?#$%'<>]", value) and not u.netloc.endswith(":") and u.port != 0
                and (u.path.startswith("/") and len(u.path)>1 if goc else not u.path)
                and re.fullmatch(r"[A-Za-z0-9.:-]+", u.hostname))

    def db_url(value):
        from init_env import validate_database_url
        validate_database_url(value)
        u = urlsplit(value)
        return u.password and not u.query.lower().startswith("host=") and (
            not u.query or all(part.split("=")[0] in {"sslmode", "connect_timeout", "application_name"}
                               for part in u.query.split("&")))

    if str(DEPLOY) not in sys.path:
        sys.path.insert(0, str(DEPLOY))
    check("DATABASE_URL", db_url)
    check("PROJECT_NAME", lambda v: re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", v))
    check("ENVIRONMENT_ID", lambda v: re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", v))
    check("INGRESS_PREFIX", lambda v: ip_network(v+".0/29").is_private and
          not ip_network(v+".0/29").is_loopback and len(v.split(".")) == 3)
    check("PUBLIC_ORIGIN", endpoint)
    check("GOC_VERIFY_URL", lambda v: endpoint(v, True))
    check("AIOS_HOST", endpoint)
    check("AIOS_SDK_API_KEY", lambda v: re.fullmatch(r"[!-~]{1,16384}", v))
    check("AIOS_HANDOVER_ENABLED", lambda v: v in {"true","false"})
    for key in ("AIOS_TIMEOUT_SECONDS","AIOS_MAX_CONCURRENCY","AIOS_TOKEN_TTL_SECONDS"):
        check(key, lambda v: re.fullmatch("[1-9][0-9]{0,8}", v) and (key != "AIOS_MAX_CONCURRENCY" or int(v)<=128))
    for key in ("NGINX_TRUSTED_CIDRS","AUTH_REVIEW_READ_CIDRS","SETTINGS_ALLOWED_CLIENT_CIDRS"):
        if fields[key]:
            check(key, lambda v: all(ip_network(c.strip()).prefixlen > 0 for c in v.split(",")))
    for names in (GROUPS["upgrade"].split(), GROUPS["integration"].split()[1:]):
        if any(fields[k] for k in names):
            invalid.update(k for k in names if not fields[k])
    if fields["AUTH_REVIEW_READ_DOMAINS"]:
        check("AUTH_REVIEW_READ_DOMAINS", lambda v: all(s.strip() in {"B","M","S","S-OS"} for s in v.split(",")))
        check("AUTH_REVIEW_READ_SYSTEM_IDS", lambda v: v=="*" or all(re.fullmatch("[1-9][0-9]*", s.strip()) for s in v.split(",")))
    for key in ("AUTH_ASSET_LEDGER_TOKEN","AUTH_REVIEW_READ_TOKENS"):
        if fields[key]:
            check(key, lambda v: all(re.fullmatch("[!-~]{32,}", s.strip()) for s in v.split(",")))
    for key in ("PREVIOUS_ENV_FILE","PREVIOUS_COMPOSE_FILE","AIOS_CA_FILE"):
        if fields[key]:
            check(key, lambda v: Path(v).is_absolute() and Path(v).resolve()==Path(v) and Path(v).is_file())
    def ca(value):
        data = Path(value).read_bytes()
        return b"PRIVATE KEY" not in data and ssl.create_default_context(cafile=value)
    if fields["AIOS_CA_FILE"]:
        check("AIOS_CA_FILE", ca)
    if invalid:
        missing = [f"[{section}] {key}" for section, names in GROUPS.items()
                   for key in names.split() if key in invalid]
        raise Stop("请按模板填写或修正 site.ini 字段 " + ", ".join(missing))
    return fields


def derive(cfg, previous, mode):
    env = {k:v for k,v in cfg.items() if k not in {"ENVIRONMENT_ID","PROJECT_NAME",*GROUPS["upgrade"].split()}}
    for k in SECRETS:
        env[k] = previous.get(k) or (base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
                                     if k == SECRETS[0] else secrets.token_hex(32))
    require(len(set(env[k] for k in SECRETS)) == 4 and len(base64.urlsafe_b64decode(env[SECRETS[0]]))==32
            and all(re.fullmatch(r"[!-~]{32,}", env[k]) for k in SECRETS[1:]), "内部密钥不完整或冲突")
    env.update(REVIEW_ENVIRONMENT_ID=cfg["ENVIRONMENT_ID"], REVIEW_PROJECT_NAME=cfg["PROJECT_NAME"],
               REVIEW_ACTIVATION_MODE=mode, REVIEW_GOC_SOURCE_SHA256=digest(cfg["GOC_VERIFY_URL"]),
               TLS_ENABLED="false", FRONTEND_BEHIND_PROXY="true", PUBLISH_ADDRESS="127.0.0.1", PUBLISH_PORT="8080",
               AIOS_PRIVATE_CA=str(bool(cfg["AIOS_CA_FILE"])).lower(),
               AIOS_CA_SHA256=sha(Path(cfg["AIOS_CA_FILE"])) if cfg["AIOS_CA_FILE"] else "",
               DOCUMENT_CLIENT_TOKENS=json.dumps({"platform":env[SECRETS[2]]},separators=(",",":")))
    return env


def encode(env):
    return "".join(k+"="+json.dumps(v, ensure_ascii=False).replace("$","$$")+"\n" for k,v in sorted(env.items()))


def decode(text):
    return {k:json.loads(v).replace("$$","$") for k,v in (line.split("=",1) for line in text.splitlines())}


def database_env(env):
    return {k:env[k] for k in ("DATABASE_URL","REVIEW_PROJECT_NAME","REVIEW_ENVIRONMENT_ID","REVIEW_GOC_SOURCE_SHA256")}


def check_db(actual, stage, upgrading):
    valid = {"20261214_02"} if stage != "start" else set()
    if stage in ("start", "migrating"):
        valid.add("20261213_01" if upgrading else "empty")
    require(actual in valid, "数据库状态与安装记录不符，请核对原库、版本和备份")


def private(path, directory=False):
    require(path.resolve()==path.absolute() and not path.is_symlink(), "私有路径禁止符号链接或路径跳转")
    info = path.stat()
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink==1
    require(valid and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode)==(0o700 if directory else 0o600),
            "请核对私有路径属主，目录权限 0700、文件 0600")


def save(path, content):
    private(path.parent, True)
    if path.exists() or path.is_symlink():
        private(path)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
        parent = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        Path(name).unlink(missing_ok=True)


def initialize(path):
    require(not path.is_symlink() and path.resolve()==path.absolute() and not path.exists(), "配置已存在或路径非法，未覆盖")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    private(path.parent, True)
    with os.fdopen(os.open(path, os.O_WRONLY|os.O_EXCL|os.O_CREAT, 0o600),"wb") as f:
        f.write(TEMPLATE.read_bytes())


def verify():
    path = ROOT/"manifest.json"
    require(path.is_file() and not path.is_symlink(), "缺少原始 manifest.json")
    data = json.loads(path.read_bytes())
    require(data["platform"]=="linux/amd64" and set(data["sha256"])==FILES and
            set(data["images"])==set(data["config_ids"])==set(IMAGES.values()), "交付清单不符合 R3")
    for name, expected in data["sha256"].items():
        p = ROOT/name
        require(p.resolve()==p and p.is_file() and sha(p)==expected, "文件校验失败 "+name)
    require((ROOT/(TAR+".sha256")).read_text().strip()==data["sha256"][TAR]+"  "+TAR, "镜像包摘要不一致")
    return data


def docker(*args, env=None, optional=False, seconds=180, stdin=None):
    clean = {k:os.environ[k] for k in ("PATH","HOME","XDG_RUNTIME_DIR","DOCKER_HOST") if k in os.environ}
    require(clean.get("DOCKER_HOST","unix://").startswith("unix://"), "仅支持本机 Docker")
    p = subprocess.run(["docker", *args], input=stdin, text=True, encoding="utf-8", capture_output=True,
                       cwd=DEPLOY, timeout=seconds, env={**clean, **(env or {})})
    if optional and p.returncode:
        return None
    require(p.returncode==0, "Docker 操作失败，请检查本机服务、资源与当前步骤")
    return p.stdout.strip()


def image_id(tag):
    info = docker("image","inspect","--format","{{.Os}}/{{.Architecture}} {{.Id}}",tag,optional=True)
    if info is None:
        require(not docker("image","ls","--quiet",tag), "无法读取现有镜像")
        return None
    arch, identity = info.split()
    require(arch=="linux/amd64", "镜像架构错误 "+tag)
    return identity


def missing_images(data):
    missing = []
    for tag, expected in data["images"].items():
        actual = image_id(tag)
        if not actual:
            missing.append(tag)
        else:
            require(actual in (expected,data["config_ids"][tag]), "拒绝覆盖不匹配的镜像 "+tag)
    return missing


def compose(env, *args, **options):
    return docker("compose","--project-name",env["REVIEW_PROJECT_NAME"],"--env-file","/dev/null",
                  "-f","compose.yaml",*args, env=env, **options)


def service_config(raw):
    # Compose escapes literal dollars when emitting a reusable configuration.
    services = json.loads(raw)["services"]
    for service in services.values():
        for key, value in service.get("environment",{}).items():
            if isinstance(value,str):
                service["environment"][key] = value.replace("$$","$")
    return services


def rendered(env):
    services = service_config(compose(env,"config","--format","json"))
    require({k:v["image"] for k,v in services.items()}==IMAGES and not any("build" in v for v in services.values()),
            "交付镜像集合或构建项异常")
    ports = [(k,p["host_ip"],str(p["published"]),p["target"]) for k,v in services.items() for p in v.get("ports",[])]
    require(ports==[("frontend","127.0.0.1","8080",8080)],"端口必须仅发布前端回环地址")
    for key, svc in services.items():
        for field,value in svc["environment"].items():
            if field in env and field != "AIOS_CA_FILE" and env[field]:
                require(value==env[field], "Compose 参数失真 "+field)
            if field=="AIOS_SDK_API_KEY":
                require(key=="aios-adapter", "AIOS 授权范围错误")
    return services


INSPECT_DB = """
from db.session import engine
from db.schema import _check_environment
from sqlalchemy import text
with engine.begin() as conn:
    conn.exec_driver_sql("SET TRANSACTION READ ONLY")
    def get(q):
        return conn.scalar(text(q))
    if get("SELECT to_regclass('public.alembic_version') IS NOT NULL"):
        rev = conn.execute(text("SELECT version_num FROM public.alembic_version")).scalar_one()
        if rev == '20261214_02':
            _check_environment(conn)
        print(rev)
    else:
        used = get("SELECT EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema')")
        print("unknown" if used else "empty")
"""


def db(env, action):
    scope = database_env(env)
    command = ["run","--rm","--pull","never","--read-only","--tmpfs","/tmp","--cap-drop","ALL"]
    for field in scope:
        command.extend(["-e", field])
    command += [IMAGES["backend"], "python", "-B"]
    command += ["-c", INSPECT_DB] if action=="inspect" else ["scripts/manage_database.py",action]
    try:
        out = docker(*command, env=scope, seconds=900)
    except Stop:
        raise Stop("数据库检查失败（"+action+"），请核对数据库连接、权限、迁移版本与环境绑定") from None
    return out.splitlines()[-1]


def containers(project):
    ids = docker("ps","-aq","--filter","label=com.docker.compose.project="+project).split()
    result = {}
    if ids:
        for container in json.loads(docker("inspect",*ids)):
            svc = container["Config"]["Labels"]["com.docker.compose.service"]
            require(svc in IMAGES and svc not in result, "项目有未知或重复的容器，请核查")
            result[svc] = container
    return result


def volumes(project):
    names = docker("volume","ls","-q","--filter","name=^"+project+"_").split()
    found = {}
    if names:
        for vol in json.loads(docker("volume","inspect",*names)):
            labels = vol.get("Labels") or {}
            key = labels.get("com.docker.compose.volume")
            require(labels.get("com.docker.compose.project")==project and key in VOLUMES and
                    vol["Name"]==project+"_"+key and vol["Driver"]=="local","数据卷归属不一致")
            found[key] = vol["CreatedAt"]
    return found


def preflight(env, current):
    require(platform.system()=="Linux" and platform.machine()=="x86_64", "请使用 Linux amd64")
    version = docker("compose","version","--short").lstrip("v").split(".")
    require(tuple(map(int,version[:2])) >= (2,24), "需要 Compose 2.24 或更新版本")
    require(int(docker("version","--format","{{.Server.Version}}").split(".")[0])>=24,"需要 Docker 24 或更新版本")
    project = env["REVIEW_PROJECT_NAME"]
    target = ip_network(env["INGRESS_PREFIX"]+".0/29")
    nets = docker("network","ls","-q").split()
    for network in json.loads(docker("network","inspect",*nets)):
        for ipam in network["IPAM"].get("Config") or []:
            if ipam.get("Subnet") and target.overlaps(ip_network(ipam["Subnet"])):
                require(network["Name"]==project+"_ingress" and
                        (network.get("Labels") or {}).get("com.docker.compose.project")==project and
                        ipam["Subnet"]==str(target), "入口子网冲突，请核对 INGRESS_PREFIX")
    frontend = current.get("frontend")
    if frontend and frontend["State"]["Running"]:
        require(frontend["NetworkSettings"]["Ports"].get("8080/tcp")==[{"HostIp":"127.0.0.1","HostPort":"8080"}],
                "前端已有发布端口与预期不符")
    else:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            try:
                sock.bind(("127.0.0.1",8080))
            except OSError:
                raise Stop("回环端口 8080 被占用") from None


def previous_config(cfg, current, found):
    require(set(current)==set(IMAGES)-{"aios-adapter"} and set(found)==set(VOLUMES)
            and all(c["State"]["Status"]=="exited" for c in current.values()),
            "升级要求旧四容器已 stop 并保留原五卷")
    path = Path(cfg["PREVIOUS_ENV_FILE"])
    private(path)
    old = service_config(docker("compose","-p",cfg["PROJECT_NAME"],"--env-file",str(path),
                               "-f",cfg["PREVIOUS_COMPOSE_FILE"],"config","--format","json"))
    require(set(old)==set(current), "旧版编排与容器不符")
    for name,item in old.items():
        container = current[name]
        actual = dict(v.split("=",1) for v in container["Config"]["Env"] if "=" in v)
        require(item["image"]==container["Config"]["Image"] and
                all(actual.get(k)==v for k,v in item["environment"].items() if v is not None),
                "请提供原容器对应的配置与编排")
    prev = old["backend"]["environment"]
    require(prev["DATABASE_URL"]==cfg["DATABASE_URL"] and old["goc-auth"]["environment"]["GOC_VERIFY_URL"]==cfg["GOC_VERIFY_URL"]
            and prev["SETTINGS_ALLOWED_ORIGINS"]==cfg["PUBLIC_ORIGIN"],"原数据库、入口或 GOC 来源不一致")
    require(prev["SETTINGS_TRUSTED_PROXY_CIDRS"]==cfg["INGRESS_PREFIX"]+".6/32","原入口网段不符")
    require({m["Name"] for m in current["backend"]["Mounts"] if m["Type"]=="volume"}==
            {cfg["PROJECT_NAME"]+"_"+k for k in VOLUMES},"原卷挂载不一致")
    require(all(prev.get(k) for k in SECRETS[:3]),"原密钥缺失，拒绝重置")
    return prev


def probe(env, external):
    u = urlsplit(env["PUBLIC_ORIGIN"])
    if external:
        conn = http.client.HTTPSConnection(u.hostname, u.port, timeout=6)
        headers = {}
    else:
        conn = http.client.HTTPConnection("127.0.0.1", 8080, timeout=6)
        headers = {"Host":u.netloc,"X-Forwarded-Proto":"https","X-Forwarded-For":"127.0.0.1"}
    try:
        conn.request("GET","/smc_api/health",headers=headers)
        response = conn.getresponse()
        health = json.loads(response.read(8192))
        if response.status!=200 or health.get("service")!="regulatory-review":
            return False
        if env["REVIEW_ACTIVATION_MODE"]=="restricted":
            return health.get("mode")=="restricted"
        if health.get("mode")=="restricted":
            return False
        conn.request("GET","/smc_api/auth/session",headers=headers)
        response = conn.getresponse()
        return response.status==200 and json.loads(response.read(4096))=={"state":"anonymous"}
    except (ValueError, OSError, AttributeError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def healthy(current, services):
    if set(current)!=set(services):
        return False
    for key, service in services.items():
        c = current[key]
        actual = dict(v.split("=",1) for v in c["Config"]["Env"] if "=" in v)
        if (c["Image"]!=image_id(service["image"]) or c["State"].get("Health",{}).get("Status")!="healthy"
                or any(c["Config"]["Labels"].get(k)!=v for k,v in service.get("labels",{}).items())
                or not c["State"]["Running"] or any(actual.get(k)!=v for k,v in service["environment"].items()
                                                   if v is not None)):
            return False
    return True


def install(cfg, folder, data, action):
    project = cfg["PROJECT_NAME"]
    env_file, record = folder/"review.env", folder/"install.json"
    pending_file = folder/"review.env.next"
    require(cfg["PREVIOUS_ENV_FILE"] not in {str(env_file),str(pending_file),str(record)},
            "旧配置与新配置目录冲突，请通过 --config 为 R3 使用独立私有目录")
    for path in (env_file,record,pending_file):
        if path.exists() or path.is_symlink():
            private(path)
    state = json.loads(record.read_bytes()) if record.exists() else {}
    # Recover only a checkpointed write. An interrupted first write has no DB side effects.
    if state and pending_file.exists() and state.get("env_digest")==sha(pending_file):
        require(action!="check","配置写入曾中断，请重跑原安装命令以恢复")
        os.replace(pending_file,env_file)
    if state:
        require(env_file.is_file() and state["env_digest"]==sha(env_file),"内部配置缺失或被更改，请恢复原备份")
        require(state.get("stage") in ("migrating","starting","ready") and
                state.get("mode") in ("restricted","active"),"安装记录无效，请恢复原备份")
    previous = decode(env_file.read_text(encoding="utf-8")) if env_file.exists() else {}
    upgrade = bool(cfg["PREVIOUS_ENV_FILE"])
    mode = "restricted" if upgrade else "active"
    stage = state.get("stage","start")
    print("预检  项目、五卷、端口、版本、配置和标签",flush=True)
    current = containers(project)
    found = volumes(project)
    if state:
        require(previous and all(previous.get(k) for k in SECRETS) and
                state["keys"]==[digest(previous[k]) for k in SECRETS],"原内部密钥缺失或不匹配，停止")
        require(state["images"]==data["images"] and state["upgrade"]==upgrade,"包版本或升级来源不一致")
        require(state["project"]==project,"安装记录项目名不匹配")
        require(not state.get("volumes") or state["volumes"]==found,"原数据卷缺失或被替换，停止")
        require(stage!="ready" or set(found)==set(VOLUMES),"缺少原数据卷")
        if "backend" in current:
            running = dict(v.split("=",1) for v in current["backend"]["Config"]["Env"] if "=" in v)
            require(running.get("DATABASE_URL")==cfg["DATABASE_URL"] and
                    all(running.get(k)==previous[k] for k in SECRETS[:3]),"现有容器与原库或内部凭据不符")
        mode = state["mode"]
        delta = changed(cfg,state["fields"])
        if delta:
            print("配置变更字段  "+", ".join(delta))
            require(not IMMUTABLE.intersection(delta),"不能重配数据库、项目、环境标识、网段或 GOC 来源")
            require(action=="reconfigure" and stage in ("starting","ready"),
                    "请核实后显式使用 --reconfigure")
    else:
        require(not env_file.exists(), "发现未登记的内部配置，拒绝重置密钥")
        require(action in ("check","upgrade" if upgrade else "new"),"请使用正确的新装或 --upgrade 入口")
        if upgrade:
            previous = previous_config(cfg,current,found)
        else:
            require(not found and not current,"发现已有项目或数据卷，禁止作为新装")
    require(action!="upgrade" or upgrade, "缺少原配置、编排和备份记录")
    if action=="reconfigure":
        require(stage in ("starting","ready"),"请先使用原配置完成迁移，之后再重配")
    if action=="activate":
        require(upgrade and stage=="ready" and mode=="restricted", "仅可激活已完成受限启动的升级")
    env = derive(cfg,previous,mode)
    if upgrade:
        for k in (*GROUPS["integration"].split(),"SETTINGS_ALLOWED_CLIENT_CIDRS"):
            if not env[k] and previous.get(k):
                env[k] = previous[k]
    preflight(env,current)
    services = rendered(env)
    missing = missing_images(data)
    if missing:
        root = Path(docker("info","--format","{{.DockerRootDir}}"))
        require(shutil.disk_usage(root if os.access(root,os.R_OK) else "/").free >
                max(4*1024**3, (ROOT/TAR).stat().st_size*3), "请为镜像导入预留磁盘空间")
    if action=="check":
        print("本机静态预检通过。缺少本地镜像",len(missing),"个。未导入、未创建容器、未连接数据库。")
        return
    if missing:
        print("导入  本地五镜像归档",flush=True)
        docker("image","load","-i",str(ROOT/TAR),seconds=1800)
        require(not missing_images(data),"镜像未全部导入")
    print("核库  只读检查专用库与部署归属",flush=True)
    actual = db(env,"inspect")
    check_db(actual,stage,upgrade)
    if action=="activate":
        require(healthy(current,services) and probe(env,False),"受限实例未就绪")
        counts = json.loads(db(env,"pending"))
        print("待办盘点",json.dumps(counts,sort_keys=True))
        require(counts["blocking"]==0,"仍有未隔离待办，请按手册核对，保持受限")
        mode = env["REVIEW_ACTIVATION_MODE"] = "active"
        services = rendered(env)

    def checkpoint(step):
        state.update(project=project,upgrade=upgrade,mode=mode,images=data["images"],stage=step,
                     fields=fingerprints(cfg), keys=[digest(env[k]) for k in SECRETS],
                     volumes=found, revision=actual, env_digest=digest(encode(env)))
        save(record,json.dumps(state,sort_keys=True)+"\n")

    if not state or action in ("activate","reconfigure"):
        save(pending_file,encode(env))
        checkpoint("migrating" if not state else "starting")
        os.replace(pending_file,env_file)
    if actual!="20261214_02":
        print("迁移  PostgreSQL → 20261214_02",flush=True)
        db(env,"upgrade")
        actual = db(env,"inspect")
        require(actual=="20261214_02","数据库升级未完成")
    db(env,"check")
    if stage!="ready" or not healthy(current,services) or action in ("activate","reconfigure"):
        checkpoint("starting")
        print("启动  禁止构建与在线拉取",flush=True)
        compose(env,"up","-d","--no-build","--pull","never","--wait","--wait-timeout","150",seconds=240)
        current = containers(project)
    require(healthy(current,services),"容器健康或运行参数与清单不一致，请查 compose ps -a")
    found = volumes(project)
    require(set(found)==set(VOLUMES), "未发现完整五卷")
    require(probe(env,False),"回环探测失败，请核对 NGINX_TRUSTED_CIDRS 与实际网关")
    checkpoint("ready")
    print("应用已安装",mode,actual)
    for name in IMAGES:
        print(name,"healthy")
    print("外部 HTTPS 入口", "已验证" if probe(env,True) else "待配置或核验，请检查 Nginx、DNS 和证书")
    if mode=="restricted":
        print("受限模式。完成核验后使用 --activate。")
        print("待办盘点",json.dumps(json.loads(db(env,"pending")),sort_keys=True))
    print("现场 GOC 与 AIOS 联调待验证。未触发推理。菜单地址",env["PUBLIC_ORIGIN"]+"/smc/?isAddShsncToken=true")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path.home()/".config/regulatory-review/site.ini")
    group = parser.add_mutually_exclusive_group()
    for flag in ("init","check","upgrade","activate","reconfigure"):
        group.add_argument("--"+flag,action="store_const",const=flag,dest="action")
    args = parser.parse_args()
    path = args.config.expanduser().absolute()
    try:
        require(sys.version_info>=(3,11) and sys.platform=="linux","需要 Linux 与 Python 3.11+")
        require(not path.resolve().is_relative_to(ROOT) and path.name not in ("review.env","review.env.next","install.json"),
                "配置必须位于包外独立私有目录")
        data = verify()
        if args.action=="init":
            initialize(path)
            print("请填写",path,"后运行 python3 install.py")
            return 0
        private(path.parent,True)
        private(path)
        cfg = parse(path.read_text(encoding="utf-8-sig"))
        with socket.socket(socket.AF_UNIX) as lock:
            try:
                lock.bind("\0regulatory-review-"+cfg["PROJECT_NAME"])
            except OSError:
                raise Stop("已有同项目安装进程，禁止并发") from None
            install(cfg,path.parent,data,args.action or "new")
        return 0
    except Stop as error:
        print("安装已停止",error,file=sys.stderr)
    except (Exception, KeyboardInterrupt) as exc:
        print("安装已停止",type(exc).__name__,"请核对私有文件、Docker 和当前步骤。未删除数据。",file=sys.stderr)
    return 1


if __name__=="__main__":
    sys.exit(main())
