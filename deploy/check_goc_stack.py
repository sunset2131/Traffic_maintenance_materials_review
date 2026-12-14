"""Exercise the packaged GOC stack in a disposable Linux Compose project."""
import argparse
import hashlib
import json
import os
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPCookieProcessor, HTTPSHandler, ProxyHandler, Request, build_opener

import init_env


HERE = Path(__file__).resolve().parent


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def check(condition, label):
    if not condition:
        raise RuntimeError("GOC check failed: " + label)


def test_http(origin, mock, cert, *, profiles=False, with_aios=False):
    jar = CookieJar()
    upload_tags = set()
    cookies = set()
    browser = build_opener(ProxyHandler({}), HTTPCookieProcessor(jar), NoRedirect(),
                           HTTPSHandler(context=ssl.create_default_context(cafile=str(cert))))

    def request(path, status=200, body=None, *, headers=None):
        req = Request(origin + path, headers=headers or {})
        if body is not None:
            req.data = json.dumps(body).encode()
            req.add_header("Content-Type", "application/json")
            req.add_unredirected_header("Origin", origin)
        try:
            result = browser.open(req, timeout=15)
        except HTTPError as e:
            result = e
        with result:
            check(result.status == status, f"{path.partition('?')[0]} expected {status}, got {result.status}")
            return result.headers, result.read()

    for attempt in range(30):
        try:
            request("/smc_api/health")
            break
        except (URLError, RuntimeError):
            if attempt == 29:
                raise
            time.sleep(0.5)

    def launch(scenario, expected=200):
        try:
            browser.open(mock + "/launch/" + scenario, timeout=5)
        except HTTPError as e:
            with e:
                check(e.code == 303, "mock redirect")
                target = e.headers["location"]
        else:
            raise RuntimeError("mock did not redirect")
        check(target.startswith(origin + "/smc/?"), "menu origin")
        headers, page = request(target[len(origin):])
        check(headers.get("referrer-policy") == "no-referrer", "referrer")
        check(b"/smc/assets/" in page, "built index")
        query = parse_qs(urlsplit(target).query)
        if scenario == "missing":
            check("snc-token" not in query, "missing token")
            return json.loads(request("/smc_api/auth/session")[1])
        headers, data = request("/smc_api/auth/goc", expected, {"snc_token": query["snc-token"][0]})
        if expected == 200:
            cookie = headers.get("set-cookie", "").lower()
            check(all(s in cookie for s in ("secure", "httponly", "samesite=lax", "path=/smc_api")), "cookie")
            value = next(c.value for c in jar if c.name == "goc_review_session")
            check(value and value not in cookies, "each login rotates the cookie")
            cookies.add(value)
            if profiles:
                tag = headers.get("x-upload-session-tag", "")
                check(len(tag) == 32 and tag not in upload_tags, "fresh upload recovery tag")
                upload_tags.add(tag)
                check(request("/smc_api/auth/session")[0].get("x-upload-session-tag") == tag,
                      "upload tag preserved by proxy")
        return json.loads(data)

    def anonymous():
        check(json.loads(request("/smc_api/auth/session")[1]) == {"state": "anonymous"}, "anonymous session")
        request("/smc_api/systems", 401)

    anonymous()
    request("/smc/settings")
    check(launch("alice")["username"] == "alice", "Alice")
    if with_aios:
        result = json.loads(request("/smc_api/settings/groups/review_ai/test",200,{"mode":"saved"})[1])
        check(result["status"]=="ok","AIOS synthetic probe")
        print("PASS synthetic probe via AIOS")
    old = next(iter(jar)).value
    old_tag = next(iter(upload_tags)) if profiles else None
    request("/smc_api/systems")
    check(launch("bob")["username"] == "bob", "Bob")
    if profiles:
        stale = {"X-Expected-Upload-Session": old_tag}
        _, rejected = request("/smc_api/review-uploads", 409, {}, headers=stale)
        check(json.loads(rejected)["detail"]["code"] == "UPLOAD_SESSION_CHANGED",
              "stale upload blocked through Nginx")
        print("PASS previous session cannot start an upload with the new cookie")
    check(launch("missing")["username"] == "bob", "restore")
    request("/smc_api/systems", 401, headers={"Cookie": "goc_review_session=" + old})
    request("/smc_api/auth/login", 404, {})
    request("/smc_api/auth/password", 404, {})
    for scenario, status, code in (("invalid", 401, "GOC_TOKEN_INVALID"), ("expired", 401, "GOC_TOKEN_INVALID"),
                                   ("malformed", 502, "GOC_BAD_RESPONSE"), ("unavailable", 502, "GOC_UNAVAILABLE"),
                                   ("timeout", 504, "GOC_TIMEOUT")):
        check(launch(scenario, status)["detail"]["code"] == code, scenario)
        anonymous()
    launch("alice")
    request("/smc_api/auth/logout", 200, {})
    anonymous()
    print("PASS TLS, GOC menu, sessions, user switch, rejection, failure recovery and logout")
    return cookies, upload_tags


def run(folder, source, args):
    project = "review-goc-check-" + secrets.token_hex(6)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"https://127.0.0.1:{port}"
    db_password = secrets.token_hex(24)
    env_file = folder / "check.env"
    source_url = "http://mock-goc:8000/user/passport/findUserByToken"
    contents, _ = init_env.render(f"postgresql+psycopg://postgres:{db_password}@pg:5432/postgres", "", source_url)
    contents = contents.replace("PUBLIC_ORIGIN=http://127.0.0.1:8080", "PUBLIC_ORIGIN=" + origin)
    init_env.publish(env_file, contents)
    cert = folder / "cert.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-keyout", str(folder / "key.pem"), "-out", str(cert)], check=True, stderr=subprocess.DEVNULL)
    (folder / "edge.conf").write_text(
        "server { listen 9443 ssl; ssl_certificate /check/cert.pem; ssl_certificate_key /check/key.pem; "
        "include /etc/nginx/goc.inc; }\n"
    )
    overlay = folder / "check.yaml"
    overlay.write_text(f"""services:
  pg:
    image: postgres:15.9
    environment:
      POSTGRES_PASSWORD: '{db_password}'
    tmpfs: [/var/lib/postgresql/data]
    networks: [goc]
    healthcheck:
      test: [CMD, pg_isready, -U, postgres, -h, 127.0.0.1]
      interval: 2s
      timeout: 2s
      retries: 15
  mock-goc:
    build: '{source / "mock_goc"}'
    networks: [goc, goc_egress]
    ports: ['127.0.0.1::8000']
    environment:
      MOCK_APP_URL: '{origin}/smc/?isAddShsncToken=true'
  frontend:
    ports: ['127.0.0.1:{port}:9443']
  edge:
    image: nginx:stable-alpine
    network_mode: service:frontend
    volumes:
      - '{folder / "edge.conf"}:/etc/nginx/conf.d/default.conf:ro'
      - '{HERE / "nginx-goc.conf"}:/etc/nginx/goc.inc:ro'
      - '{cert}:/check/cert.pem:ro'
      - '{folder / "key.pem"}:/check/key.pem:ro'
""")
    # Do not inherit a deployment's database URL, service credentials or project settings.
    env = {k: os.environ[k] for k in ("PATH", "HOME", "DOCKER_HOST", "XDG_RUNTIME_DIR") if k in os.environ}
    env.update(PLATFORM_BACKEND_IMAGE=args.backend, PLATFORM_FRONTEND_IMAGE=args.frontend,
               REVIEW_ACTIVATION_MODE="active", AIOS_HOST="https://unused.invalid",
               AIOS_SDK_API_KEY=secrets.token_hex(32), AIOS_ASSISTANT_ID="unused", AIOS_EXTERNAL_USER_ID="unused",
               GOC_AUTH_IMAGE=args.auth, DOCUMENT_SERVICE_IMAGE=args.document,
               FRONTEND_BEHIND_PROXY="true", NGINX_TRUSTED_CIDRS="127.0.0.1/32", PUBLISH_PORT="0",
               INGRESS_PREFIX=f"172.29.{secrets.randbelow(220) + 10}")

    def compose(*command, reject=None):
        result = subprocess.run(["docker", "compose", "-p", project, "--env-file", str(env_file),
                                 "-f", str(HERE / "compose.yaml"), "-f", str(overlay), *command],
                                env=env, cwd=folder, capture_output=True, text=True)
        if reject:
            check(result.returncode != 0 and reject in result.stderr, "expected deployment identity rejection")
            return
        if result.returncode:
            # Don't print config, logs, URLs, passwords or credentials from a failing container.
            raise RuntimeError(f"Compose {command[0]} failed: " + result.stderr.strip().split("\n")[-1].replace(db_password, "***")[:240])
        return result.stdout

    try:
        compose("build", "mock-goc")
        compose("up", "--no-build", "-d", "--wait", "--wait-timeout", "60", "pg", "mock-goc", "goc-auth")
        compose("run", "--rm", "--no-deps", "backend", "python", "scripts/manage_database.py", "upgrade")
        compose("run", "--rm", "--no-deps", "backend", "python", "scripts/manage_database.py", "check")
        if args.verify_profiles:
            identity = compose("exec", "-T", "pg", "psql", "-U", "postgres", "-Atc",
                               "SELECT environment_id,project_name,goc_source FROM platform_auth.deployment_identity")
            env_id = next(line.split("=", 1)[1] for line in contents.splitlines()
                          if line.startswith("REVIEW_ENVIRONMENT_ID="))
            check(identity.strip() == "|".join([env_id, project, hashlib.sha256(source_url.encode()).hexdigest()]),
                  "Compose deployment identity")
            for field, value in (("REVIEW_ENVIRONMENT_ID", "other"), ("REVIEW_PROJECT_NAME", "other"),
                                 ("REVIEW_GOC_SOURCE_SHA256", "f" * 64)):
                compose("run", "--rm", "--no-deps", "-e", field + "=" + value, "backend", "python",
                        "scripts/manage_database.py", "check", reject="数据库与当前部署环境不匹配")
            compose("run", "--rm", "--no-deps", "-e", "GOC_VERIFY_URL=http://other.invalid/verify",
                    "goc-auth", reject="GOC source fingerprint mismatch")
            print("PASS deployment binding and rejection of environment, project, fingerprint and endpoint changes")
        compose("up", "--no-build", "-d", "--wait", "--wait-timeout", "100")
        compose("exec", "-T", "edge", "nginx", "-t")
        mock = "http://" + compose("port", "mock-goc", "8000").strip()
        cookies, upload_tags = test_http(origin, mock, cert, profiles=args.verify_profiles)
        if args.verify_profiles:
            counts = compose("exec", "-T", "pg", "psql", "-U", "postgres", "-Atc",
                             "SELECT count(*),count(*) FILTER (WHERE (username,goc_user_id) IN "
                             "(('alice','101'),('bob','102'))),"
                             "(SELECT count(*) FROM platform_auth.goc_sessions) FROM platform_auth.goc_users")
            check(counts.strip() == "2|2|0", "verified profiles and logout")
            print("PASS two profiles across three sign-ins, distinct upload tags, no session after logout")
        logs = compose("logs", "--no-color").lower()
        check(all(c.lower() not in logs for c in cookies), "session cookie privacy")
        check(all(s not in logs for s in ("snc-token=", "mock+/", "mock%2b%2f",
                                           db_password, "mock-certification", *upload_tags)), "log privacy")
        print("PASS isolated PostgreSQL migration, Nginx config and log privacy")
    finally:
        failed = sys.exc_info()[0] is not None
        try:
            compose("down", "--timeout", "8", "--volumes", "--rmi", "local", "--remove-orphans")
        except (OSError, RuntimeError):
            if not failed:
                raise
            print(f"Cleanup failed for temporary project {project}", file=sys.stderr)


def run_package(package, fixtures):
    """Cold acceptance only. Supply a disposable offline namespace with pg, edge,
    portal and sdk running, fixtures.json (images, origin, mock), ca.crt and a
    private synthetic site.ini. The caller owns the namespace lifecycle.
    """
    package, fixtures = package.resolve(), fixtures.resolve()
    check(not any(line.split()[1]=="00000000" for line in Path("/proc/net/route").read_text().splitlines()[1:]),
          "requires isolated offline namespace")
    spec = json.loads((fixtures/"fixtures.json").read_bytes())
    site = fixtures/"site.ini"
    origin, mock = spec["origin"], spec["mock"]
    check(origin.startswith("https://127.0.0.1:") and set(spec["images"])=={"pg","edge","portal","sdk"},
          "isolated fixtures")
    import install
    cfg = install.parse(site.read_text(encoding="utf-8"))
    project = cfg["PROJECT_NAME"]
    check(project.startswith("r3check-") and cfg["PUBLIC_ORIGIN"]==origin and not cfg["PREVIOUS_ENV_FILE"]
          and cfg["GOC_VERIFY_URL"]==mock+"/user/passport/findUserByToken", "dedicated synthetic site")
    check(not install.containers(project) and not install.volumes(project), "new project only")
    for name, expected in spec["images"].items():
        check(install.docker("inspect","--format","{{.Image}}",name)==expected,"fixture image")
    check(all(install.image_id(tag) is None for tag in install.IMAGES.values()),"cold machine only")
    cmd = [sys.executable, str(package/"install.py"), "--config", str(site)]
    cert = fixtures/"ca.crt"
    env = dict(os.environ,SSL_CERT_FILE=str(cert))
    subprocess.run(cmd+["--check"], check=True, env=env)
    subprocess.run(cmd,check=True,env=env)
    services = install.containers(project)
    check(set(services)==set(install.IMAGES),"five services")
    for service, allowed in (("backend",False),("aios-adapter",True)):
        endpoint = urlsplit(cfg["AIOS_HOST"])
        connection = ("import socket,sys; s=socket.socket(); s.settimeout(3); "
                      "print(int(s.connect_ex((sys.argv[1],int(sys.argv[2])))==0))")
        check(install.docker("exec",services[service]["Id"],"python","-c",connection,
                             endpoint.hostname,str(endpoint.port or 443))==str(int(allowed)), "egress ACL")
    cookies,tags = test_http(origin,mock,cert,profiles=True,with_aios=True)
    logs = "\n".join(subprocess.check_output(["docker","logs",c["Id"]],stderr=subprocess.STDOUT,
                                            text=True) for c in services.values())
    secrets_used = install.decode((site.parent/"review.env").read_text())
    check("status=200" in logs and all(v.lower() not in logs.lower() for v in
          (*cookies,*tags,cfg["AIOS_SDK_API_KEY"],*(secrets_used[k] for k in install.SECRETS),
           "snc-token=", "mock+/", "mock%2B%2F")), "nonempty redacted service logs")
    print("PASS offline installation, outbound policy and log checks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-profiles", action="store_true", help="Check R3 profiles and session tags")
    parser.add_argument("--package-dir", type=Path)
    parser.add_argument("--fixtures-dir", type=Path)
    parser.add_argument("--auth-source", type=Path, default=HERE.parents[1] / "10-goc-auth-service")
    parser.add_argument("--backend", default="regulatory-review-backend:goc-r3")
    parser.add_argument("--frontend", default="regulatory-review-frontend:goc-r3")
    parser.add_argument("--document", default="document-processing-service:offline-review-aa57d2e90b5c")
    parser.add_argument("--auth", default="goc-auth-service:1.0.0")
    args = parser.parse_args()
    if args.package_dir or args.fixtures_dir:
        if not (args.package_dir and args.fixtures_dir):
            parser.error("--package-dir and --fixtures-dir are required together")
        run_package(args.package_dir,args.fixtures_dir)
        sys.exit(0)
    with tempfile.TemporaryDirectory(prefix="review-goc-") as tmp:
        run(Path(tmp), args.auth_source.resolve(), args)
