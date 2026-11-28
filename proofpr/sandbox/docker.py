"""The Docker sandbox: every piece of the target app's code runs here, never on the host.

- The app runs in containers on a per-scan network, with CPU, memory and process limits,
  no privileges, and ports published only to 127.0.0.1.
- Databases (Postgres, MySQL, MongoDB, Redis) and a third-party stub run beside it.
- Proof tests and load tests run in a separate runner container on the same network.
- Shell commands for the Fixer run in a throwaway container with no network.
- Phase 2: the app can run as N replicas behind an nginx load balancer.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import docker
import httpx
from docker.errors import BuildError, NotFound
from docker.types import Mount

from ..config import RUNNER_IMAGE
from ..harness.trace import Trace
from .images import LOADGEN, RUNNER_DOCKERFILE, STUB_DOCKERFILE, STUB_SERVER, context_tar, generate_dockerfile

STUB_IMAGE = "proofpr-stub:0.1"
LB_IMAGE = "nginx:1.27-alpine"

LIMITS = dict(mem_limit="768m", nano_cpus=1_500_000_000, pids_limit=512, security_opt=["no-new-privileges"])

SERVICES = {
    "postgres": {"image": "postgres:16-alpine", "alias": "proofpr-postgres", "port": 5432,
                 "env": {"POSTGRES_USER": "proofpr", "POSTGRES_PASSWORD": "proofpr", "POSTGRES_DB": "app"},
                 "url": "postgres://proofpr:proofpr@proofpr-postgres:5432/app",
                 "ready": ["pg_isready", "-U", "proofpr", "-d", "app"]},
    "mysql": {"image": "mysql:8.4", "alias": "proofpr-mysql", "port": 3306,
              "env": {"MYSQL_ROOT_PASSWORD": "proofpr", "MYSQL_DATABASE": "app", "MYSQL_USER": "proofpr", "MYSQL_PASSWORD": "proofpr"},
              "url": "mysql://proofpr:proofpr@proofpr-mysql:3306/app",
              "ready": ["mysqladmin", "ping", "-h", "127.0.0.1", "-uproofpr", "-pproofpr"]},
    "mongodb": {"image": "mongo:7", "alias": "proofpr-mongo", "port": 27017, "env": {},
                "url": "mongodb://proofpr-mongo:27017/app", "ready": None},
    "redis": {"image": "redis:7-alpine", "alias": "proofpr-redis", "port": 6379, "env": {},
              "url": "redis://proofpr-redis:6379", "ready": ["redis-cli", "ping"]},
}
DIRECTIVE_RE = re.compile(r"^#\s*proofpr:\s*([a-z_]+)\s*=\s*(\S+)", re.M)


class Sandbox:
    def __init__(self, scan_id: str, repo_dir: Path, proofs_dir: Path, evidence_dir: Path, trace: Trace):
        self.client = docker.from_env()
        self.scan_id = scan_id
        self.repo_dir = repo_dir
        self.proofs_dir = proofs_dir
        self.evidence_dir = evidence_dir
        self.trace = trace
        self.prefix = f"proofpr-{scan_id}"
        self.image_tag = f"{self.prefix}-app:latest"
        self.app_name = f"{self.prefix}-app"
        self.lb_name = f"{self.prefix}-lb"
        self.stub_name = f"{self.prefix}-stub"
        self.network = None
        self.port = 3000
        self.health_path = "/"
        self.env: dict[str, str] = {}
        self.facts = None
        self.replicas = 1
        self.services: list[str] = []
        self.crash_count = 0

    # ---------- setup ----------

    def setup(self) -> None:
        self.network = self.client.networks.create(f"{self.prefix}-net", driver="bridge")
        self._ensure_image(RUNNER_IMAGE, {"Dockerfile": RUNNER_DOCKERFILE}, "proof-test runner")
        self._ensure_image(STUB_IMAGE, {"Dockerfile": STUB_DOCKERFILE, "stub.py": STUB_SERVER}, "third-party stub")
        (self.proofs_dir / "_proofpr_loadgen.py").write_text(LOADGEN, encoding="utf-8")
        self._run_aliased(STUB_IMAGE, self.stub_name, "proofpr-stub", ports={"8080/tcp": ("127.0.0.1", None)})

    def _ensure_image(self, tag: str, files: dict[str, str], label: str) -> None:
        try:
            self.client.images.get(tag)
        except NotFound:
            self.trace.log(f"  building the {label} image (first run only)...")
            self.client.images.build(fileobj=context_tar(files), custom_context=True, tag=tag, rm=True)

    def configure(self, port: int | None, health_path: str | None, env: dict[str, str] | None, facts=None) -> None:
        self.facts = facts
        dockerfile = self.repo_dir / "Dockerfile"
        if dockerfile.exists():
            m = re.search(r"^\s*EXPOSE\s+(\d+)", dockerfile.read_text(encoding="utf-8", errors="ignore"), re.M)
            if m:
                self.port = int(m.group(1))
            elif port:
                self.port = port
        elif port:
            self.port = port
        self.health_path = health_path if isinstance(health_path, str) and health_path.startswith("/") else "/"
        self.env = {**(env or {}), "PORT": str(self.port)}
        self._start_services()

    def _start_services(self) -> None:
        wanted = set()
        stores = set(self.facts.data_stores) if self.facts is not None else set()
        if stores & {"postgres", "prisma", "drizzle", "sequelize", "typeorm", "mysql"}:
            flavour = self._sql_flavour()
            if flavour:
                wanted.add(flavour)
        if "mongodb" in stores:
            wanted.add("mongodb")
        if "redis" in stores:
            wanted.add("redis")
        for name in sorted(wanted):
            spec = SERVICES[name]
            self.trace.log(f"  starting {name} for the app")
            self._run_aliased(spec["image"], f"{self.prefix}-{name}", spec["alias"], environment=spec["env"])
            self.services.append(name)
            for key in list(self.env):
                if self._is_url_for(key, name):
                    self.env[key] = spec["url"]
            if name in ("postgres", "mysql") and "DATABASE_URL" not in self.env:
                self.env["DATABASE_URL"] = spec["url"]
        for name in self.services:
            self._wait_service(name)

    RESET_COMMANDS = {
        "postgres": ["psql", "-U", "proofpr", "-d", "postgres", "-c", "DROP DATABASE IF EXISTS app WITH (FORCE)", "-c", "CREATE DATABASE app OWNER proofpr"],
        "mysql": ["mysql", "-uroot", "-pproofpr", "-e",
                  "DROP DATABASE IF EXISTS app; CREATE DATABASE app; GRANT ALL ON app.* TO 'proofpr'@'%'; FLUSH PRIVILEGES;"],
        "mongodb": ["mongosh", "--quiet", "--eval", "db.getSiblingDB('app').dropDatabase()"],
        "redis": ["redis-cli", "FLUSHALL"],
    }

    def reset_services(self) -> None:
        """Empty every database so each test and each fix attempt starts from the same state.
        The app recreates its schema and seed data when it starts, as it would on a fresh deploy."""
        for name in self.services:
            try:
                c = self.client.containers.get(f"{self.prefix}-{name}")
                c.reload()
                if c.status != "running":
                    c.start()
                    self._wait_service(name)
                result = c.exec_run(self.RESET_COMMANDS[name])
                if result.exit_code != 0:
                    self.trace.write("service_reset_failed", service=name, output=result.output.decode("utf-8", "replace")[-500:])
            except NotFound:
                pass

    def _sql_flavour(self) -> str | None:
        """Which SQL server the app needs; None for SQLite (a file inside the app container)."""
        schema = self.repo_dir / "prisma" / "schema.prisma"
        if schema.exists():
            text = schema.read_text(encoding="utf-8", errors="ignore")
            provider = re.search(r'datasource\s+\w+\s*\{[^}]*provider\s*=\s*"(\w+)"', text, re.S)
            if provider:
                return {"postgresql": "postgres", "postgres": "postgres", "mysql": "mysql"}.get(provider.group(1))
        stores = set(self.facts.data_stores) if self.facts is not None else set()
        if "mysql" in stores and "postgres" not in stores:
            return "mysql"
        if "postgres" in stores or not stores & {"sqlite"}:
            return "postgres"
        return None

    @staticmethod
    def _is_url_for(key: str, service: str) -> bool:
        k = key.upper()
        return {
            "postgres": "DATABASE_URL" in k or "POSTGRES" in k or k == "PG_URL",
            "mysql": "DATABASE_URL" in k or "MYSQL" in k,
            "mongodb": "MONGO" in k,
            "redis": "REDIS" in k,
        }[service]

    def _wait_service(self, name: str, timeout: float = 90) -> None:
        spec = SERVICES[name]
        if not spec["ready"]:
            time.sleep(3)
            return
        container = self.client.containers.get(f"{self.prefix}-{name}")
        deadline = time.time() + timeout
        while time.time() < deadline:
            if container.exec_run(spec["ready"]).exit_code == 0:
                return
            time.sleep(1.5)
        self.trace.write("service_not_ready", service=name)

    def _run_aliased(self, image: str, name: str, alias: str, **kwargs):
        self._remove(name)
        endpoint = self.client.api.create_endpoint_config(aliases=[alias])
        return self.client.containers.run(
            image, name=name, detach=True, network=self.network.name,
            networking_config={self.network.name: endpoint}, **LIMITS, **kwargs,
        )

    def build(self) -> tuple[bool, str]:
        """Build the app image from the repo. Returns (ok, build log)."""
        dockerfile = "Dockerfile"
        if not (self.repo_dir / "Dockerfile").exists():
            dockerfile = ".proofpr.Dockerfile"
            text = generate_dockerfile(self.facts, self.port, {k: v for k, v in self.env.items() if k != "PORT"})
            (self.repo_dir / dockerfile).write_text(text, encoding="utf-8")
            exclude = self.repo_dir / ".git" / "info" / "exclude"
            if exclude.exists() and dockerfile not in exclude.read_text(encoding="utf-8"):
                with exclude.open("a", encoding="utf-8") as f:
                    f.write(f"\n{dockerfile}\n")
        try:
            # Our own build context: the repo's .dockerignore rules, plus never .git (history,
            # remote config) and never host-side node_modules.
            ignore = self.repo_dir / ".dockerignore"
            patterns = [p.strip() for p in ignore.read_text(encoding="utf-8", errors="ignore").splitlines()
                        if p.strip() and not p.startswith("#")] if ignore.exists() else []
            patterns = [p for p in patterns if p.lstrip("!") not in (dockerfile,)]
            context = docker.utils.tar(str(self.repo_dir), exclude=patterns + [".git", "**/.git", "node_modules", "**/node_modules"])
            _, logs = self.client.images.build(
                fileobj=context, custom_context=True, dockerfile=dockerfile, tag=self.image_tag, rm=True, forcerm=True
            )
            return True, _join_build_log(logs)
        except BuildError as e:
            return False, _join_build_log(e.build_log) + f"\n{e.msg}"

    # ---------- the app ----------

    def app_names(self) -> list[str]:
        return [self.app_name] if self.replicas == 1 else [f"{self.app_name}-{i}" for i in range(1, self.replicas + 1)]

    def start_app(self, reset_data: bool = True) -> None:
        for c in self.client.containers.list(all=True, filters={"name": self.app_name}):
            c.remove(force=True)
        self._remove(self.lb_name)
        if reset_data:
            self.reset_services()
        publish = self.replicas == 1
        for name in self.app_names():
            self.client.containers.run(
                self.image_tag, name=name, detach=True, network=self.network.name, environment=self.env,
                ports={f"{self.port}/tcp": ("127.0.0.1", None)} if publish else None, **LIMITS,
            )
        if self.replicas > 1:
            self._start_lb()

    def _start_lb(self) -> None:
        upstreams = "\n".join(f"    server {n}:{self.port};" for n in self.app_names())
        conf = (
            f"upstream app {{\n{upstreams}\n}}\n"
            "server {\n  listen 80;\n  client_max_body_size 20m;\n"
            "  location / {\n    proxy_pass http://app;\n    proxy_set_header Host $host;\n"
            "    proxy_set_header X-Forwarded-For $remote_addr;\n    proxy_next_upstream off;\n  }\n}\n"
        )
        conf_file = self.evidence_dir / "lb.conf"
        conf_file.write_text(conf, encoding="utf-8")
        self.client.containers.run(
            LB_IMAGE, name=self.lb_name, detach=True, network=self.network.name,
            ports={"80/tcp": ("127.0.0.1", None)},
            mounts=[Mount(target="/etc/nginx/conf.d/default.conf", source=str(conf_file), type="bind", read_only=True)],
            **LIMITS,
        )

    @property
    def internal_url(self) -> str:
        return f"http://{self.lb_name}:80" if self.replicas > 1 else f"http://{self.app_name}:{self.port}"

    @property
    def host_url(self) -> str:
        name, port = (self.lb_name, 80) if self.replicas > 1 else (self.app_name, self.port)
        return f"http://127.0.0.1:{self._host_port(name, port)}"

    def _host_port(self, name: str, port: int) -> str:
        c = self.client.containers.get(name)
        c.reload()
        return c.attrs["NetworkSettings"]["Ports"][f"{port}/tcp"][0]["HostPort"]

    def is_running(self) -> bool:
        names = self.app_names() + ([self.lb_name] if self.replicas > 1 else [])
        try:
            for name in names:
                c = self.client.containers.get(name)
                c.reload()
                if c.status != "running":
                    return False
            return True
        except NotFound:
            return False

    def wait_healthy(self, timeout: float = 90) -> bool:
        deadline = time.time() + timeout
        targets = self.app_names()
        while time.time() < deadline:
            if not self.is_running():
                time.sleep(1)
                if not self.is_running():
                    return False
            try:
                if self.replicas == 1:
                    httpx.get(self.host_url + self.health_path, timeout=3)
                else:  # every replica must answer through the load balancer
                    for _ in targets:
                        httpx.get(self.host_url + self.health_path, timeout=3)
                return True
            except (httpx.HTTPError, KeyError, IndexError, TypeError):
                time.sleep(1)
        return False

    def fresh_app(self) -> bool:
        """Recreate the app containers from the image: clean state for the next test."""
        self.start_app()
        return self.wait_healthy()

    def ensure_running(self) -> bool:
        """Restart the app if it died. Returns True when it had crashed."""
        if self.is_running():
            return False
        self.crash_count += 1
        crash_log = self.evidence_dir / f"crash-{self.crash_count}.log"
        crash_log.write_text(self.logs(300), encoding="utf-8")
        self.trace.write("app_crash", log_file=str(crash_log))
        self.fresh_app()
        return True

    def restart_app(self) -> None:
        """Restart (not recreate) every replica: in-memory state is lost, files on disk survive."""
        for name in self.app_names():
            self.client.containers.get(name).restart(timeout=5)
        self.wait_healthy()

    def logs(self, tail: int = 200) -> str:
        parts = []
        for name in self.app_names():
            try:
                text = self.client.containers.get(name).logs(tail=tail).decode("utf-8", errors="replace")
            except NotFound:
                text = "(container not found)"
            parts.append(text if self.replicas == 1 else f"--- {name} ---\n{text}")
        return "\n".join(parts)

    # ---------- directives (test preconditions) ----------

    def directives_of(self, test_file: str) -> dict[str, str]:
        path = self.proofs_dir / test_file
        head = "\n".join(path.read_text(encoding="utf-8", errors="ignore").split("\n")[:20]) if path.exists() else ""
        return {k: v for k, v in DIRECTIVE_RE.findall(head)}

    def apply_directives(self, d: dict[str, str]) -> None:
        replicas = int(d.get("replicas", "1"))
        self.replicas = max(1, min(replicas, 4))

    def stub(self, **params) -> dict:
        url = f"http://127.0.0.1:{self._host_port(self.stub_name, 8080)}"
        path = "/__proofpr/reset" if params.get("reset") else "/__proofpr/config"
        query = {k: v for k, v in params.items() if k != "reset"}
        return httpx.get(url + path, params=query, timeout=5).json()

    def after_start_directives(self, d: dict[str, str]) -> None:
        if "dependency_delay_ms" in d or "dependency_status" in d:
            self.stub(delay_ms=int(d.get("dependency_delay_ms", 0)), status=int(d.get("dependency_status", 200)))
        if d.get("database_down") == "true":
            for name in self.services:
                self.client.containers.get(f"{self.prefix}-{name}").stop(timeout=5)

    def reset_directives(self) -> None:
        self.stub(reset=True)
        for name in self.services:  # bring stopped databases back
            c = self.client.containers.get(f"{self.prefix}-{name}")
            c.reload()
            if c.status != "running":
                c.start()
                self._wait_service(name)
        if self.replicas != 1:
            self.replicas = 1
            self.fresh_app()

    # ---------- runner and shell ----------

    def run_pytest(self, test_file: str, timeout: int = 180, extra: list[str] | None = None,
                   whole_file: bool = True) -> tuple[int, str]:
        """Run a proof/smoke test file (or the node ids in `extra`) in the runner container."""
        targets = [f"/proofs/{test_file}"] if whole_file else []
        command = ["pytest", "-q", "-p", "no:cacheprovider", "--tb=short", "-rA", *(extra or []), *targets]
        return self._runner(command, timeout)

    def load_test(self, method: str, path: str, body: str, headers: dict, steps: str, seconds: float) -> list[dict]:
        command = ["python", "/proofs/_proofpr_loadgen.py", "--url", self.internal_url + path, "--method", method,
                   "--body", body, "--headers", json.dumps(headers), "--steps", steps, "--seconds", str(seconds)]
        code, output = self._runner(command, timeout=int(seconds * len(steps.split(",")) + 60))
        try:
            return json.loads(output.strip().split("\n")[-1])
        except json.JSONDecodeError:
            return [{"error": output[-2000:]}]

    def _runner(self, command: list[str], timeout: int) -> tuple[int, str]:
        shared = self.evidence_dir / "shared"  # lets the two phases of a restart_between test share state
        shared.mkdir(exist_ok=True)
        return self._run_container(
            RUNNER_IMAGE, command, network=self.network.name,
            # COLUMNS keeps pytest from cutting the failure reasons the harness classifies.
            environment={"BASE_URL": self.internal_url, "STUB_URL": "http://proofpr-stub:8080", "COLUMNS": "1000"},
            mounts=[Mount(target="/proofs", source=str(self.proofs_dir), type="bind", read_only=True),
                    Mount(target="/shared", source=str(shared), type="bind", read_only=False)],
            timeout=timeout,
        )

    def clear_shared(self) -> None:
        shared = self.evidence_dir / "shared"
        if shared.exists():
            for p in shared.iterdir():
                if p.is_file():
                    p.unlink()

    def run_shell(self, command: str, timeout: int = 120) -> tuple[int, str]:
        """Run a shell command against the repo in a throwaway container with no network.
        .git is mounted read-only on top: nothing inside can plant git hooks or config that
        the host's git would later execute."""
        mounts = [Mount(target="/work", source=str(self.repo_dir), type="bind", read_only=False)]
        if (self.repo_dir / ".git").is_dir():
            mounts.append(Mount(target="/work/.git", source=str(self.repo_dir / ".git"), type="bind", read_only=True))
        return self._run_container(
            self.image_tag, ["sh", "-c", command], network_mode="none", working_dir="/work",
            mounts=mounts, timeout=timeout,
        )

    def refresh_lockfile(self) -> tuple[int, str]:
        """After a fix changed package.json, bring package-lock.json in line (no install scripts run)."""
        return self._run_container(
            "node:22-alpine", ["sh", "-c", "npm install --package-lock-only --ignore-scripts --no-audit --no-fund"],
            network=self.network.name, working_dir="/work",
            mounts=[Mount(target="/work", source=str(self.repo_dir), type="bind", read_only=False)],
            timeout=300,
        )

    def _run_container(self, image: str, command: list[str], timeout: int, **kwargs) -> tuple[int, str]:
        container = self.client.containers.run(image, command, detach=True, **LIMITS, **kwargs)
        try:
            try:
                code = container.wait(timeout=timeout).get("StatusCode", 1)
            except Exception:
                container.kill()
                code = 124
            output = container.logs().decode("utf-8", errors="replace")
            if code == 124:
                output += f"\n[harness] stopped after {timeout} seconds"
            return code, output
        finally:
            container.remove(force=True)

    # ---------- teardown ----------

    def teardown(self) -> None:
        for c in self.client.containers.list(all=True, filters={"name": self.prefix}):
            c.remove(force=True)
        if self.network is not None:
            try:
                self.network.remove()
            except Exception:
                pass
        try:
            self.client.images.remove(self.image_tag, force=True)
        except Exception:
            pass

    def _remove(self, name: str) -> None:
        try:
            self.client.containers.get(name).remove(force=True)
        except NotFound:
            pass


def _join_build_log(chunks) -> str:
    lines = []
    for chunk in chunks or []:
        if isinstance(chunk, dict):
            lines.append(chunk.get("stream") or chunk.get("error") or "")
    return "".join(lines)[-20_000:]
