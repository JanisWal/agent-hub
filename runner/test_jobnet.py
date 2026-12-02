"""Every container of a job gets a network of its own (runner/jobnet.py)."""
import subprocess
import unittest

from runner import jobnet, launcher


class FakeDocker:
    def __init__(self, proxies="abc123\n", fail=(), left=""):
        self.calls, self.proxies, self.fail, self.left = [], proxies, fail, left

    def __call__(self, command, **_):
        args = command[1:]
        self.calls.append(args)
        out = self.proxies if args[0] == "ps" else self.left if args[:2] == ["network", "ls"] else ""
        return subprocess.CompletedProcess(command, 1 if args[:2] in [list(f) for f in self.fail] else 0, out, "")


def command(name, network=launcher.NETWORK):
    return ["docker", "run", "--name", name, "--network", network, "image"]


class JobNetworkTest(unittest.TestCase):
    def test_each_job_gets_its_own_network_with_only_the_proxy_on_it(self):
        docker = FakeDocker()
        nets = jobnet.JobNetworks("hub", docker)
        one, release_one = nets.attach(command("agent-hub-job-run-1"))
        two, release_two = nets.attach(command("agent-hub-job-run-2"))
        self.assertEqual((one[5], two[5]), ("agent-hub-job-run-1", "agent-hub-job-run-2"))
        created = [c for c in docker.calls if c[:2] == ["network", "create"]]
        for call in created:
            self.assertIn("--internal", call)
            self.assertIn("com.docker.network.bridge.gateway_mode_ipv4=isolated", call)
            self.assertIn("hub.jobnet=hub", call)
        self.assertIn(["network", "connect", "--alias", "egress", "agent-hub-job-run-1", "abc123"], docker.calls)
        release_one()
        self.assertEqual(docker.calls[-3:], [["rm", "-f", "agent-hub-job-run-1"],
                                             ["network", "disconnect", "-f", "agent-hub-job-run-1", "abc123"],
                                             ["network", "rm", "agent-hub-job-run-1"]])

    def test_without_its_own_network_a_job_does_not_start(self):
        for docker in (FakeDocker(proxies=""), FakeDocker(fail=[("network", "create")]),
                       FakeDocker(fail=[("network", "connect")])):
            with self.assertRaises(OSError):
                jobnet.JobNetworks("hub", docker).attach(command("agent-hub-job-run-3"))

    def test_other_networks_stay_as_they_are(self):
        docker = FakeDocker()
        same, _ = jobnet.JobNetworks("hub", docker).attach(command("x", "host"))
        self.assertEqual((same[5], docker.calls), ("host", []))

    def test_the_builders_name_the_placeholder(self):
        built = launcher.build_login_command(user_id=1)
        self.assertEqual(built[built.index("--network") + 1], launcher.NETWORK)

    def test_left_over_networks_go_at_the_start(self):
        docker = FakeDocker(left="agent-hub-job-run-9\n")
        jobnet.JobNetworks("hub", docker).sweep()
        self.assertIn(["network", "rm", "agent-hub-job-run-9"], docker.calls)


if __name__ == "__main__":
    unittest.main()
