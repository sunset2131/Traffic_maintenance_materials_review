"""Linux-only, synthetic, no published ports. Use the phase 7 TLS peer and sealed adapter."""
import os
from pathlib import Path
import runpy
import secrets
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT.parent / "11-aios-adapter"
IMAGE = "goc-platform-tests:local"

EXERCISE = """
import os, time, httpx, threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pipeline.ai_client import create_chat_completion, ModelRequestError
from services.aios_client import PURPOSES

class Sink(BaseHTTPRequestHandler):
    hits = 0
    def do_POST(self):
        Sink.hits += 1
        self.send_response(200)
        self.end_headers()
    def log_message(self, *args):
        pass

def invoke(purpose):
    return create_chat_completion(messages=[dict(role='user',content='mock-material-A')],
                                  purpose=purpose).choices[0].message.content

with ThreadingHTTPServer(('127.0.0.1',0), Sink) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    url = 'http://127.0.0.1:' + str(server.server_port)
    httpx.post(url, trust_env=False)
    assert Sink.hits == 1
    Sink.hits = 0
    os.environ.update(AI_API_KEY='unused', AI_BASE_URL=url, HANDOVER_PROFILE_AI_BASE_URL=url,
                      HTTP_PROXY=url, HTTPS_PROXY=url)
    if os.getenv("BROKEN"):
        try:
            invoke("scoring")
        except ModelRequestError as exc:
            assert exc.code == 'AIOS_UNAVAILABLE'
        else:
            raise AssertionError
    else:
        with ThreadPoolExecutor(4) as pool:
            assert list(pool.map(invoke, sorted(PURPOSES))) == ['结果-A']*7
    assert Sink.hits == 0
    server.shutdown()
print('PASS')
"""

CONTROL = """
import os, ssl, httpx
with httpx.Client(verify=ssl.create_default_context(cafile='/ca.crt'),trust_env=False) as client:
    data=client.post('https://mock-aios:8443/control',headers={'X-Control-Key':os.environ['TEST_CONTROL']},
                     json={'mode':os.environ['MODE']}).json()
    print(data['exchange'],data['conversations'],data['chat'],data['consumed'],data['invalid'])
"""


def check(folder):
    harness = runpy.run_path(str(ADAPTER / "tests/run_mock.py"))
    harness["certificates"](folder)
    empty = folder/"empty"
    empty.touch()
    override = folder/"override.yaml"
    override.write_text("services:\n  adapter:\n    networks:\n      isolated:\n        aliases: [aios-adapter]\n")
    project = "aios-platform-" + secrets.token_hex(5)
    env = {**os.environ, "TEST_CLIENT":secrets.token_hex(32), "TEST_SDK":secrets.token_hex(32),
           "TEST_CONTROL":secrets.token_hex(32), "TEST_PKI":str(folder),
           "TEST_ORIGIN":"https://mock-aios:8443", "TEST_LIMIT":"2"}
    env.pop("COMPOSE_PROFILES",None)

    def run(*args, extra=None):
        result = subprocess.run(["docker", *args], cwd=ADAPTER, env={**env, **(extra or {})},
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        if result.returncode:
            import re
            raise RuntimeError(f"docker {args[0]} failed, lines " + str(re.findall(r'line (\d+)',result.stderr)))
        return result.stdout.strip()

    def compose(*args):
        return run("compose","--env-file",str(empty),"-p",project,"-f","compose.mock.yaml",
                   "-f",str(override), *args)

    def control(mode):
        return run("run","--rm","--pull","never","--network",project+"_isolated",
                   "-v",str(folder/"ca.crt")+":/ca.crt:ro","-e","TEST_CONTROL","-e","MODE",
                   "aios-adapter:1.0.0","python","-c",CONTROL,extra={"MODE":mode})

    # Only tracked source and explicitly included new code, no checkout secrets.
    source = folder/"backend"
    for base in ("pipeline", "services", "db", "migrations", "utils"):
        for path in (ROOT/"backend"/base).rglob("*.py"):
            dest = source/path.relative_to(ROOT/"backend")
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(path.read_bytes())
    for path in (ROOT/"backend").glob("*.py"):
        (source/path.name).write_bytes(path.read_bytes())

    def invoke(limit, broken=""):
        result = run("run","--rm","--pull","never","--network",project+"_isolated",
                     "-v",str(source)+":/app/backend:ro","-e","AIOS_CLIENT_KEY","-e","AIOS_MAX_CONCURRENCY",
                     "-e","DATABASE_URL=postgresql+psycopg://localhost/unused","-e","BROKEN",IMAGE,"python","-B","-c", EXERCISE,
                     extra={"AIOS_CLIENT_KEY":env["TEST_CLIENT"], "AIOS_MAX_CONCURRENCY":str(limit), "BROKEN":broken})
        assert result.endswith("PASS")

    try:
        compose("up","--build","-d","--wait","--wait-timeout","45","mock-aios","adapter")
        assert control("normal") == "0 0 0 0 0"
        for limit in (1,2):
            invoke(limit)
            n = 7*limit
            assert control("normal") == f"1 {n} {n} {n} 0"
            print("PASS seven purposes, global limit",limit,flush=True)
        control("broken")
        invoke(1,"yes")
        assert control("normal") == "1 15 15 15 0"
        logs = compose("logs","--no-color","adapter")
        assert all(secret not in logs for secret in (env["TEST_CLIENT"],env["TEST_SDK"],"mock-material-"))
        print("PASS broken stream without replay, 15 chats, zero legacy hits")
    finally:
        compose("down","--volumes","--rmi","local","--remove-orphans","--timeout","3")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(2)
    with tempfile.TemporaryDirectory() as temporary:
        check(Path(temporary))
