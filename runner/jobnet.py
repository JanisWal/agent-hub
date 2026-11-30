"""One network per job. Standard library only.

Containers on a shared network can talk to each other. So there is none: every container of a job (a chat answer, an
agent run, the project's tests, a sign-in) gets a network of its own with two members, itself and the egress proxy
(known there as "egress"). Two jobs have no path to each other, whoever their user is.

The network is internal (no way out but the proxy) and "isolated" (the server has no address in it, so a container can
not reach the server's own services either; needs Docker 28 or newer). It is made right before the container starts and
removed right after it. The builders in launcher.py name the placeholder network `launcher.NETWORK`, which does not
exist: a container started without going through here does not start at all.
"""
import os
import subprocess
import sys

from . import launcher

LABEL = "hub.jobnet"          # marks the networks of this hub's jobs (value: the hub's name), for the sweep
_OPTIONS = ["--internal", "-o", "com.docker.network.bridge.gateway_mode_ipv4=isolated"]


class Unchanged:
    """Leaves commands as they are (tests). With the real builders such a container would not start."""

    def attach(self, command: list[str]):
        return command, lambda: None

    def sweep(self) -> None:
        pass


class JobNetworks:
    def __init__(self, hub: str | None = None, run=subprocess.run):
        self.hub = hub or os.environ.get("HUB_NAME", "agent-hub")
        self.run = run

    def _docker(self, *args: str):
        return self.run(["docker", *args], capture_output=True, text=True, timeout=60)

    def _proxy(self) -> str:
        """The container of this hub's egress proxy (found by the labels Compose gives it)."""
        found = self._docker("ps", "-q", "--filter", f"label=com.docker.compose.project={self.hub}",
                             "--filter", "label=com.docker.compose.service=egress")
        ids = (found.stdout or "").split()
        if len(ids) != 1:
            raise OSError("the egress proxy is not running")
        return ids[0]

    def attach(self, command: list[str]):
        """(the command on a new network of its own, a function that removes the network again). A command that does
        not ask for the jobs' network comes back unchanged. OSError when the network can not be made: the job then
        fails, it never falls back to another network."""
        at = command.index("--network") + 1 if "--network" in command else 0
        if not at or command[at] != launcher.NETWORK:
            return command, lambda: None
        container = command[command.index("--name") + 1]
        network = f"{self.hub}-job-{container}"
        proxy = self._proxy()
        self._remove(network, proxy)   # one of the same name from a job that was cut off
        if self._docker("network", "create", *_OPTIONS, "--label", f"{LABEL}={self.hub}", network).returncode:
            raise OSError("the job's network could not be made")
        if self._docker("network", "connect", "--alias", "egress", network, proxy).returncode:
            self._remove(network, proxy)
            raise OSError("the egress proxy could not join the job's network")

        def release():
            self._docker("rm", "-f", container)   # normally gone already (--rm)
            self._remove(network, proxy)

        return [*command[:at], network, *command[at + 1:]], release

    def _remove(self, network: str, proxy: str) -> None:
        self._docker("network", "disconnect", "-f", network, proxy)
        self._docker("network", "rm", network)

    def sweep(self) -> None:
        """Remove the networks left over from jobs that were going when the runner stopped."""
        try:
            listed = self._docker("network", "ls", "--filter", f"label={LABEL}={self.hub}", "--format", "{{.Name}}")
            names = (listed.stdout or "").split()
            proxy = self._proxy() if names else ""
        except (OSError, subprocess.SubprocessError) as error:
            print(f"runner: could not clear old job networks: {type(error).__name__}", file=sys.stderr, flush=True)
            return
        for name in names:
            self._remove(name, proxy)
