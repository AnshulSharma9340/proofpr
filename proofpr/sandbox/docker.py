"""The Docker sandbox: every piece of the target app's code runs here, never on the host.

- The app runs in its own container on a per-scan network, with CPU, memory and
  process limits, no privileges, and its port published only to 127.0.0.1.
- Proof tests run in a separate runner container on the same network.
- Shell commands for the Fixer run in a throwaway container with no network.
"""

from __future__ import annotations

import io
import re
import time
from pathlib import Path

import docker
import httpx
from docker.errors import BuildError, NotFound
from docker.types import Mount

from ..config import RUNNER_IMAGE
from ..harness.trace import Trace

RUNNER_DOCKERFILE = b"""
FROM python:3.12-slim
RUN pip install --no-cache-dir pytest==8.3.4 httpx==0.28.1
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /proofs
"""

LIMITS = dict(
    mem_limit="768m",
    nano_cpus=1_500_000_000,
    pids_limit=512,
    security_opt=["no-new-privileges"],
)

GENERATED_DOCKERFILE = """FROM node:22-alpine
WORKDIR /app
COPY package*.json ./
RUN npm install --omit=dev
COPY . .
ENV PORT={port}
EXPOSE {port}
CMD ["npm", "start"]
"""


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
        self.network = None
        self.port = 3000
        self.health_path = "/"
        self.env: dict[str, str] = {}
        self.crash_count = 0

    # ---------- setup ----------

    def setup(self) -> None:
        self.network = self.client.networks.create(f"{self.prefix}-net", driver="bridge")
        try:
            self.client.images.get(RUNNER_IMAGE)
        except NotFound:
            self.trace.log("  building the proof-test runner image (first run only)...")
            self.client.images.build(fileobj=io.BytesIO(RUNNER_DOCKERFILE), tag=RUNNER_IMAGE, rm=True)

    def configure(self, port: int | None, health_path: str | None, env: dict[str, str] | None) -> None:
        dockerfile = self.repo_dir / "Dockerfile"
        if dockerfile.exists():
            m = re.search(r"^\s*EXPOSE\s+(\d+)", dockerfile.read_text(encoding="utf-8", errors="ignore"), re.M)
            if m:
                self.port = int(m.group(1))
        if port and not dockerfile.exists():
            self.port = port
        self.health_path = health_path or "/"
        self.env = {"PORT": str(self.port), **(env or {})}

    def build(self) -> tuple[bool, str]:
        """Build the app image from the repo. Returns (ok, build log)."""
        dockerfile = "Dockerfile"
        if not (self.repo_dir / "Dockerfile").exists():
            dockerfile = ".proofpr.Dockerfile"
            (self.repo_dir / dockerfile).write_text(GENERATED_DOCKERFILE.format(port=self.port), encoding="utf-8")
            exclude = self.repo_dir / ".git" / "info" / "exclude"
            if exclude.exists() and dockerfile not in exclude.read_text(encoding="utf-8"):
                with exclude.open("a", encoding="utf-8") as f:
                    f.write(f"\n{dockerfile}\n")
        try:
            _, logs = self.client.images.build(
                path=str(self.repo_dir), dockerfile=dockerfile, tag=self.image_tag, rm=True, forcerm=True
            )
            return True, _join_build_log(logs)
        except BuildError as e:
            return False, _join_build_log(e.build_log) + f"\n{e.msg}"

    # ---------- the app container ----------

    def start_app(self) -> None:
        self._remove(self.app_name)
        self.client.containers.run(
            self.image_tag,
            name=self.app_name,
            detach=True,
            network=self.network.name,
            environment=self.env,
            ports={f"{self.port}/tcp": ("127.0.0.1", None)},
            **LIMITS,
        )

    @property
    def internal_url(self) -> str:
        return f"http://{self.app_name}:{self.port}"

    @property
    def host_url(self) -> str:
        c = self.client.containers.get(self.app_name)
        c.reload()
        binding = c.attrs["NetworkSettings"]["Ports"][f"{self.port}/tcp"][0]
        return f"http://127.0.0.1:{binding['HostPort']}"

    def is_running(self) -> bool:
        try:
            c = self.client.containers.get(self.app_name)
            c.reload()
            return c.status == "running"
        except NotFound:
            return False

    def wait_healthy(self, timeout: float = 60) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not self.is_running():
                return False
            try:
                httpx.get(self.host_url + self.health_path, timeout=3)
                return True  # any HTTP answer means the server is up
            except (httpx.HTTPError, KeyError, IndexError, TypeError):
                time.sleep(1)
        return False

    def fresh_app(self) -> bool:
        """Recreate the app container from its image: clean state for the next test."""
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

    def logs(self, tail: int = 200) -> str:
        try:
            c = self.client.containers.get(self.app_name)
            return c.logs(tail=tail).decode("utf-8", errors="replace")
        except NotFound:
            return "(app container not found)"

    # ---------- runner and shell ----------

    def run_pytest(self, test_file: str, timeout: int = 180) -> tuple[int, str]:
        """Run one proof/smoke test file in the runner container. Returns (exit code, output)."""
        command = ["pytest", "-q", "-p", "no:cacheprovider", "--tb=short", "-rA", f"/proofs/{test_file}"]
        return self._run_container(
            RUNNER_IMAGE,
            command,
            network=self.network.name,
            environment={"BASE_URL": self.internal_url},
            mounts=[Mount(target="/proofs", source=str(self.proofs_dir), type="bind", read_only=True)],
            timeout=timeout,
        )

    def run_shell(self, command: str, timeout: int = 120) -> tuple[int, str]:
        """Run a shell command against the repo in a throwaway container with no network."""
        return self._run_container(
            self.image_tag,
            ["sh", "-c", command],
            network_mode="none",
            working_dir="/work",
            mounts=[Mount(target="/work", source=str(self.repo_dir), type="bind", read_only=False)],
            timeout=timeout,
        )

    def _run_container(self, image: str, command: list[str], timeout: int, **kwargs) -> tuple[int, str]:
        container = self.client.containers.run(image, command, detach=True, **LIMITS, **kwargs)
        try:
            try:
                status = container.wait(timeout=timeout)
                code = status.get("StatusCode", 1)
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
        self._remove(self.app_name)
        for c in self.client.containers.list(all=True, filters={"network": f"{self.prefix}-net"}):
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
