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
DEVICE_ENV = "HUB_DEVICE_TICKET="   # a job that carries it may work on devices: devgate joins its network too (devgate.py)
_OPTIONS = ["--internal", "-o", "com.docker.network.bridge.gateway_mode_ipv4=isolated"]


class Unchanged:
    """Leaves commands as they are (tests). With the real builders such a container would not start."""

    def attach(self, command: list[str]):
        return command, lambda: None

    def sweep(self) -> None:
        pass


class JobNetworks:
    def __init__(self, hub: str | None = None, run=subprocess.run):
        self.hub = hub or launcher.HUB
        self.run = run

    def _docker(self, *args: str):
        return self.run(["docker", *args], capture_output=True, text=True, timeout=60)

    def _service(self, name: str) -> str:
        """The one container of a service of this hub (found by the labels Compose gives it), "" if it is not running."""
        found = self._docker("ps", "-q", "--filter", f"label=com.docker.compose.project={self.hub}",
                             "--filter", f"label=com.docker.compose.service={name}")
        ids = (found.stdout or "").split()
        return ids[0] if len(ids) == 1 else ""

    def _proxy(self) -> str:
        """The container of this hub's egress proxy."""
        proxy = self._service("egress")
        if not proxy:
            raise OSError("the egress proxy is not running")
        return proxy

    def attach(self, command: list[str]):
        """(the command on a new network of its own, a function that removes the network again). A command that does
        not ask for the jobs' network comes back unchanged. OSError when the network can not be made: the job then
        fails, it never falls back to another network."""
        at = command.index("--network") + 1 if "--network" in command else 0
        if not at or command[at] != launcher.NETWORK:
            return command, lambda: None
        container = command[command.index("--name") + 1]
        network = container   # the job and its network have one name
        proxy = self._proxy()
        self._remove(network, proxy)   # one of the same name from a job that was cut off
        if self._docker("network", "create", *_OPTIONS, "--label", f"{LABEL}={self.hub}", network).returncode:
            raise OSError("the job's network could not be made")
        if self._docker("network", "connect", "--alias", "egress", network, proxy).returncode:
            self._remove(network, proxy)
            raise OSError("the egress proxy could not join the job's network")

        devgate = ""
        if any(part.startswith(DEVICE_ENV) for part in command):   # the forwarder to the hub's devices, only for such a job
            devgate = self._service("devgate")
            if not devgate or self._docker("network", "connect", "--alias", "devgate", network, devgate).returncode:
                self._remove(network, proxy)
                raise OSError("the device forwarder could not join the job's network")

        def release():
            self._docker("rm", "-f", container)   # normally gone already (--rm)
            self._remove(network, proxy, devgate)

        return [*command[:at], network, *command[at + 1:]], release

    def _remove(self, network: str, proxy: str, devgate: str = "") -> None:
        if devgate:
            self._docker("network", "disconnect", "-f", network, devgate)
        self._docker("network", "disconnect", "-f", network, proxy)
        self._docker("network", "rm", network)

    def sweep(self) -> None:
        """Remove the networks left over from jobs that were going when the runner stopped."""
        try:
            listed = self._docker("network", "ls", "--filter", f"label={LABEL}={self.hub}", "--format", "{{.Name}}")
            names = (listed.stdout or "").split()
            proxy = self._proxy() if names else ""
            devgate = self._service("devgate") if names else ""
        except (OSError, subprocess.SubprocessError) as error:
            print(f"runner: could not clear old job networks: {type(error).__name__}", file=sys.stderr, flush=True)
            return
        for name in names:
            self._remove(name, proxy, devgate)   # disconnecting one that was never on it just fails quietly
