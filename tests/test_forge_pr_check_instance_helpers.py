"""Tests for helpers inside an instance (designs/0066, amendment of
2026-12-06): checks.instances.<name>.helpers shares one instance's
queue among several hosts, as checks.helpers does for the main check,
with claims, leases and verdicts in the instance's context, posted as
the instance's poster."""

import datetime
import json
import os
import unittest
from unittest import mock

from agent_forge import check_refs, config
from tests import test_forge_pr_check as base
from tests.helpers import example
from tests.test_forge_pr_check import T0, FakeRun, StateCase, done, pc
from tests.test_forge_pr_check_helpers import FakeClaimer, lost, won

SHA_A = "a" * 40
MAC_STEPS = [{"name": "mac", "run": ["make", "mac"]}]
LOCK = {"dir": "~/.machine.lock", "wait_minutes": 30}


def with_mac(helpers=None, **block):
    """The example configuration with a `mac` instance on host mac-1,
    posting as an App of its own, with `helpers` in its block when
    given."""
    data = example()
    data["machinery"]["MacChecker"] = {"app_id": None,
                                       "installation_id": None}
    entry = {"host": "mac-1", "context": "ci/mac", "steps": MAC_STEPS,
             "poster": "MacChecker", "lock": LOCK}
    if helpers is not None:
        entry["helpers"] = helpers
    entry.update(block)
    data["checks"]["instances"] = {"mac": entry}
    return data


def configure(data, instance="mac"):
    pc.configure(config.Project(data, None), instance)
    pc.TOOLCHAIN_CWD = None


def reset():
    pc.configure(config.Project(example(), None))


class Validation(unittest.TestCase):

    def test_a_block_is_accepted(self):
        self.assertEqual(config.check(with_mac(helpers={
            "lease_minutes": 20, "renew_minutes": 8,
            "toolchain": [["xcodebuild", "-version"]],
            "hosts": {"mac-2": {"slots": 1,
                                "lock": {"dir": "~/.other.lock"}},
                      "mac-3": {"drain": True}}})), [])

    def test_an_empty_block_is_accepted(self):
        self.assertEqual(config.check(with_mac(helpers={})), [])

    def test_bad_blocks_are_refused_under_the_instances_name(self):
        where = "checks.instances.mac.helpers"
        self.assertEqual(config.check(with_mac(helpers={
            "lease_minutes": 8})), [
            "%s.lease_minutes (8) must be more than renew_minutes (8)"
            % where])
        self.assertEqual(config.check(with_mac(helpers={"lease": 3})), [
            "%s: unknown key 'lease'" % where])
        self.assertEqual(config.check(with_mac(helpers={
            "toolchain": [[]]})), [
            "%s.toolchain[0] must be a command, a list of non-empty "
            "strings" % where])
        self.assertEqual(sorted(config.check(with_mac(helpers={"hosts": {
            "m2": {"slots": 0, "steps": [], "drain": "yes"}}}))), sorted([
                "%s.hosts.m2: unknown key 'steps'" % where,
                "%s.hosts.m2.drain must be true or false" % where,
                "%s.hosts.m2.slots must be at least 1" % where]))
        self.assertEqual(config.check(with_mac(helpers=[])), [
            "checks.instances.mac.helpers must be an object"])

    def test_a_helper_cant_be_the_instances_host(self):
        self.assertEqual(config.check(with_mac(helpers={
            "hosts": {"mac-1": {}}})), [
            "checks.instances.mac.helpers.hosts.mac-1: the home host "
            "(host) can't be its own helper"])
        # The instance's host falls back to the top-level host.
        data = with_mac(helpers={"hosts": {"build.example.org": {}}})
        del data["checks"]["instances"]["mac"]["host"]
        self.assertEqual(config.check(data), [
            "checks.instances.mac.helpers.hosts.build.example.org: the "
            "home host (host) can't be its own helper"])
        # The top-level host may help an instance on another host.
        self.assertEqual(config.check(with_mac(helpers={
            "hosts": {"build.example.org": {}}})), [])

    def test_a_helpers_lock_is_checked(self):
        self.assertEqual(config.check(with_mac(helpers={"hosts": {
            "mac-2": {"lock": {"wait_minutes": 0}}}})), [
            "checks.instances.mac.helpers.hosts.mac-2.lock: missing 'dir'",
            "checks.instances.mac.helpers.hosts.mac-2.lock.wait_minutes "
            "must be at least 1"])
        self.assertEqual(config.check(with_mac(helpers={"hosts": {
            "mac-2": {"lock": "/tmp/x"}}})), [
            "checks.instances.mac.helpers.hosts.mac-2.lock must be an "
            "object"])

    def test_the_top_level_block_takes_no_lock(self):
        data = example()
        data["checks"]["helpers"] = {"hosts": {"build-2": {"lock": LOCK}}}
        self.assertEqual(config.check(data), [
            "checks.helpers.hosts.build-2: unknown key 'lock'"])

    def test_never_inherited(self):
        data = with_mac()
        data["checks"]["helpers"] = {"hosts": {"build-2": {}}}
        section, _ = config.instance_checks(data, "mac")
        self.assertNotIn("helpers", section)
        data = with_mac(helpers={"hosts": {"mac-2": {}}})
        data["checks"]["helpers"] = {"hosts": {"build-2": {}}}
        section, _ = config.instance_checks(data, "mac")
        self.assertEqual(section["helpers"], {"hosts": {"mac-2": {}}})


class Configure(unittest.TestCase):

    def tearDown(self):
        reset()

    def test_the_instances_own_helpers(self):
        data = with_mac(helpers={"hosts": {"mac-2": {}}})
        data["checks"]["helpers"] = {"hosts": {"build-2": {}}}
        configure(data)
        self.assertEqual(pc.HELPERS, {"hosts": {"mac-2": {}}})
        self.assertEqual(pc.HOME_HOST, "mac-1")
        self.assertEqual(pc.REFS_PREFIX, "refs/forge/check-mac/")
        self.assertEqual(pc.role_of("mac-1"), "home")
        self.assertEqual(pc.role_of("mac-2"), "mac-2")
        # The main check's helper isn't the instance's, nor its home.
        self.assertIsNone(pc.role_of("build-2"))
        self.assertIsNone(pc.role_of("build.example.org"))
        self.assertEqual(pc.helpers_where(),
                         "checks.instances.mac.helpers.hosts")

    def test_a_helper_keeps_the_instances_context_and_poster(self):
        configure(with_mac(helpers={"hosts": {"mac-2": {
            "slots": 3, "lock": {"dir": "~/.other.lock"}}}}))
        pc.become_helper("mac-2")
        self.assertEqual((pc.HELPER, pc.HOST, pc.HOME_HOST, pc.SLOTS),
                         ("mac-2", "mac-2", "mac-1", 3))
        self.assertEqual((pc.STATUS_CONTEXT, pc.POSTER),
                         ("ci/mac", "MacChecker"))
        self.assertEqual(pc.HOST_LOCK, {"dir": "~/.other.lock"})
        self.assertEqual(pc.claim_host(), "mac-2")
        self.assertEqual(pc.claim_hosts(), {"mac-1", "mac-2"})

    def test_a_helper_without_a_lock_takes_the_instances(self):
        configure(with_mac(helpers={"hosts": {"mac-2": {}}}))
        self.assertEqual(pc.HOST_LOCK, LOCK)
        pc.become_helper("mac-2")
        self.assertEqual(pc.HOST_LOCK, LOCK)

    def test_an_instance_without_helpers_is_one_host(self):
        data = with_mac()
        data["checks"]["helpers"] = {"hosts": {"build-2": {}}}
        configure(data)
        self.assertIsNone(pc.HELPERS)
        self.assertEqual(pc.role_of("anything"), "home")
        self.assertEqual(pc.claim_hosts(), {"mac-1"})

    def test_the_main_checks_refs_are_as_before(self):
        data = with_mac(helpers={"hosts": {"mac-2": {}}})
        data["checks"]["helpers"] = {"hosts": {"build-2": {}}}
        configure(data, None)
        self.assertEqual(pc.REFS_PREFIX, "refs/forge/check/")
        self.assertEqual(pc.HELPERS, {"hosts": {"build-2": {}}})
        self.assertEqual(pc.role_of("build-2"), "build-2")
        self.assertIsNone(pc.role_of("mac-2"))


class FakeGitHub:
    """A commit's statuses, as GitHub keeps them: each POST is given the
    next id and listed back, newest first."""

    def __init__(self, login, *statuses):
        self.login = login
        self.statuses = list(statuses)
        self.posts = []

    def __call__(self, url, token, scheme="Bearer", method="GET", body=None):
        if method == "POST":
            self.posts.append((url, body))
            got = dict(body, id=len(self.statuses) + 1,
                       created_at="2026-11-30T12:00:00Z",
                       creator={"login": self.login})
            self.statuses.insert(0, got)
            return 201, got
        return 200, list(self.statuses)


class ClaimedOnce(unittest.TestCase):
    """The instance's host and its helper claim the same head: one wins,
    in the instance's context, as the instance's poster."""

    def tearDown(self):
        reset()

    def claimer(self, project, call, minted):
        def token(project_, name, call_):
            minted.append(name)
            return "tok"
        with mock.patch.object(pc.github, "token", token):
            got = pc.make_claimer(project, call)
        got.settle = 0
        # The token is minted on the first claim.
        return got, token

    def test_each_head_is_claimed_once(self):
        data = with_mac(helpers={"hosts": {"mac-2": {}}})
        project = config.Project(data, None)
        login = project.bot_login("MacChecker")
        # The main check's claim on the same head, by a host that helps
        # it too, is in another context and doesn't count here.
        github = FakeGitHub(login, {
            "id": 0, "state": "pending", "context": "vm/build-and-test",
            "description": "running on mac-2, lease 20",
            "created_at": "2026-11-30T12:00:00Z",
            "creator": {"login": login}})
        minted = []
        configure(data)
        home, token = self.claimer(project, github, minted)
        with mock.patch.object(pc.github, "token", token):
            first, why = home.claim(SHA_A, pc.STATUS_CONTEXT)
        self.assertIsNone(why)
        configure(data)
        pc.become_helper("mac-2")
        helper, token = self.claimer(project, github, minted)
        with mock.patch.object(pc.github, "token", token):
            second, why = helper.claim(SHA_A, pc.STATUS_CONTEXT)
        self.assertIsNone(why)
        self.assertEqual((first["won"], first["winner"]), (True, "mac-1"))
        self.assertEqual((second["won"], second["winner"]),
                         (False, "mac-1"))
        self.assertEqual([body["context"] for _, body in github.posts],
                         ["ci/mac", "ci/mac"])
        self.assertEqual([body["description"] for _, body in github.posts],
                         ["running on mac-1, lease 20",
                          "running on mac-2, lease 20"])
        self.assertEqual(set(minted), {"MacChecker"})
        self.assertEqual(home.poster, login)

    def test_the_helper_wins_a_head_it_claims_first(self):
        data = with_mac(helpers={"hosts": {"mac-2": {}}})
        project = config.Project(data, None)
        github = FakeGitHub(project.bot_login("MacChecker"))
        minted = []
        configure(data)
        pc.become_helper("mac-2")
        helper, token = self.claimer(project, github, minted)
        with mock.patch.object(pc.github, "token", token):
            first, _ = helper.claim(SHA_A, pc.STATUS_CONTEXT)
        configure(data)
        home, token = self.claimer(project, github, minted)
        with mock.patch.object(pc.github, "token", token):
            second, _ = home.claim(SHA_A, pc.STATUS_CONTEXT)
        self.assertEqual((first["won"], second["won"], second["winner"]),
                         (True, False, "mac-2"))


class HelperRun(StateCase):
    """A helper's run of an instance's head: claimed in the instance's
    context, its verdict posted there as the instance's poster."""

    run_for = base.Worker.run_for
    queue = base.Worker.queue

    def setUp(self):
        super().setUp()
        configure(with_mac(helpers={"hosts": {"mac-2": {}}}, lock=None))
        pc.become_helper("mac-2")

    def tearDown(self):
        reset()
        super().tearDown()

    def work(self, claimer):
        os.makedirs(os.path.join(self.state_dir, "wt", ".git"),
                    exist_ok=True)
        posts = []
        clock = iter([T0, T0, T0 + datetime.timedelta(minutes=10),
                      T0 + datetime.timedelta(minutes=10)])
        rc = pc.worker("/repo", self.state_dir, SHA_A, 7, self.run_for(),
                       self.lines.append, lambda: next(clock),
                       lambda *a, **k: posts.append((a, k)) or True,
                       claims=claimer)
        return rc, posts

    def test_a_won_claim_posts_in_the_instances_context(self):
        self.queue()
        claimer = FakeClaimer(won("mac-2"))
        rc, posts = self.work(claimer)
        self.assertEqual(rc, 0)
        self.assertEqual(claimer.calls, [(SHA_A, "ci/mac")])
        self.assertEqual(len(posts), 1)
        (sha, state, said), kwargs = posts[0][0][:3], posts[0][1]
        self.assertEqual((sha, state), (SHA_A, "success"))
        self.assertTrue(said.startswith("green on mac-2"), said)
        # No context given: the poster's own, STATUS_CONTEXT, applies.
        self.assertEqual((posts[0][0][3:], kwargs.get("context")),
                         ((), None))
        self.assertEqual(pc.STATUS_CONTEXT, "ci/mac")
        self.assertTrue(self.state()["results"][SHA_A]["ok"])

    def test_a_lost_claim_runs_nothing(self):
        self.queue()
        rc, posts = self.work(FakeClaimer(lost("mac-1")))
        self.assertEqual((rc, posts), (0, []))
        self.assertEqual(self.state()["waiting"][SHA_A]["claimed"]["host"],
                         "mac-1")

    def test_its_verdict_is_posted_as_the_instances_poster(self):
        calls, minted = [], []

        def call(url, token, scheme="Bearer", method="GET", body=None):
            calls.append((method, url, body))
            return 201, {}

        def token(project, name, call_):
            minted.append(name)
            return "tok"
        project = config.Project(with_mac(
            helpers={"hosts": {"mac-2": {}}}), None)
        with mock.patch.object(pc.github, "token", token):
            post = pc.make_poster(project=project, call=call)
            self.assertTrue(post(SHA_A, "success", "green on mac-2 in 3s"))
        self.assertEqual(minted, ["MacChecker"])
        self.assertEqual([(m, b["context"], b["description"])
                          for m, _, b in calls],
                         [("POST", "ci/mac", "green on mac-2 in 3s")])


class FakeRefs:

    def __init__(self):
        self.writes = []

    def write(self, name, data):
        self.writes.append((name, data))
        return "c" * 40, None, T0

    def read(self, host, name, known=None):
        return None


class SharedRefs(StateCase):

    def tearDown(self):
        reset()
        super().tearDown()

    def test_an_instances_refs_are_apart_from_the_main_checks(self):
        self.assertEqual(check_refs.instance_prefix("mac"),
                         "refs/forge/check-mac/")
        configure(with_mac(helpers={"hosts": {"mac-2": {}}}))
        self.write_state({"waiting": {SHA_A: {"pr": 7, "since": pc.iso(
            T0 - datetime.timedelta(minutes=5))}}})
        refs = FakeRefs()
        self.assertTrue(pc.publish_queue(self.state_dir, refs, None, T0,
                                         self.lines.append))
        self.assertEqual(refs.writes[0][1]["host"], "mac-1")
        self.assertIn("QUEUE-PUBLISHED: 1 head to refs/forge/check-mac/"
                      "mac-1", self.lines)

    def test_the_ref_is_written_and_read_under_the_prefix(self):
        configure(with_mac(helpers={"hosts": {"mac-2": {}}}))
        pc.become_helper("mac-2")
        urls = []

        def call(url, token, scheme="Bearer", method="GET", body=None):
            urls.append((method, url))
            if method == "GET":
                return 404, {}
            return 201, {"sha": "c" * 40}
        refs = pc.Refs(lambda: "tok", call)
        self.assertIsNone(refs.read("mac-1", pc.QUEUE_FILE))
        refs.write(pc.RECORDS_FILE, {"host": "mac-2"})
        self.assertTrue(urls[0][1].endswith(
            "/git/ref/forge/check-mac/mac-1"), urls[0])
        self.assertTrue(any(m == "PATCH" and u.endswith(
            "/git/refs/forge/check-mac/mac-2") for m, u in urls), urls)


class InstanceMain(base.Main):
    """main() picks the role from the instance's own helpers."""

    def write(self, data):
        with open(os.path.join(self.checkout, config.CONFIG_NAME), "w") as f:
            json.dump(data, f)

    def test_a_helper_of_the_instance_runs_a_helper_tick(self):
        self.write(with_mac(helpers={"hosts": {"mac-2": {}}}))
        ticks = []
        with mock.patch.object(pc, "helper_tick",
                               lambda *a, **k: ticks.append(
                                   (pc.HELPER, pc.STATUS_CONTEXT,
                                    pc.POSTER)) or 0):
            rc, run = self.main("--instance", "mac",
                                environ={"FORGE_PR_CHECK_HOST": "mac-2"})
        self.assertEqual(rc, 0)
        self.assertEqual(ticks, [("mac-2", "ci/mac", "MacChecker")])
        mint = [c for c in run.calls if base.is_mint(c["args"])][0]
        self.assertEqual(mint["args"][1:], ["--token", "MacChecker"])

    def test_neither_its_host_nor_its_helper_is_refused(self):
        data = with_mac(helpers={"hosts": {"mac-2": {}}})
        data["checks"]["helpers"] = {"hosts": {"build-2": {}}}
        self.write(data)
        rc, _ = self.main("--instance", "mac",
                          environ={"FORGE_PR_CHECK_HOST": "build-2"})
        self.assertEqual(rc, 2)
        self.assertEqual(self.lines, [
            "NOT-A-CHECK-HOST: build-2 is neither the home host (mac-1) "
            "nor in checks.instances.mac.helpers.hosts"])

    def test_without_helpers_any_host_runs_the_instance(self):
        data = with_mac()
        data["checks"]["helpers"] = {"hosts": {"build-2": {}}}
        self.write(data)
        ticks = []
        with mock.patch.object(pc, "helper_tick",
                               lambda *a, **k: ticks.append(1) or 0):
            rc, _ = self.main("--instance", "mac",
                              environ={"FORGE_PR_CHECK_HOST": "anywhere"})
        self.assertEqual(rc, 0)
        self.assertEqual(ticks, [])
        self.assertIsNone(pc.HELPER)


if __name__ == "__main__":
    unittest.main()
