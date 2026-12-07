"""Tests for forge-prune-builds --remove-worktrees (designs/0075).

The failure that matters is **removing a worktree that held the only
copy of some work**, or one in use. So every rule that keeps a tree has
a test where only that rule stands between the tree and removal, and
each asserts the tree is still there. The trees are real linked
worktrees of a real repository with a local "remote".
"""

import os
import subprocess
import tempfile
import time
import unittest

from tests.helpers import Repo, load_tool

prune = load_tool("forge-prune-builds")

DAY = 86400.0
TAG = b"Signature: 8a477f597d28d172789f06886806bc55\n# a cache\n"


class Lab:
    """A bare remote, a main checkout under the agents' root, and linked
    worktrees beside it."""

    def __init__(self, test):
        self.repo = Repo(test)
        base = self.repo.dir
        self.remote = os.path.join(base, "remote.git")
        self.root = os.path.join(base, "agents")
        self.main = os.path.join(self.root, "main")
        os.makedirs(self.root)
        git = self.repo.git
        git(base, "init", "-q", "--bare", "-b", "main", self.remote)
        git(base, "clone", "-q", self.remote, self.main)
        self.config(self.main)
        self.write(self.main, "a.txt", "one\n")
        self.write(self.main, ".gitignore", ".env\ntarget/\n")
        git(self.main, "add", "-A")
        git(self.main, "commit", "-q", "-m", "first")
        git(self.main, "push", "-q", "origin", "main")
        self.now = time.time()

    def config(self, path):
        self.repo.git(path, "config", "user.name", "T")
        self.repo.git(path, "config", "user.email", "t@example.org")

    @staticmethod
    def write(tree, rel, text):
        path = os.path.join(tree, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            handle.write(text)

    def git(self, cwd, *args, **kw):
        return self.repo.git(cwd, *args, **kw)

    def tree(self, name, *, start="origin/main", branch=True):
        path = os.path.join(self.root, name)
        if branch:
            self.git(self.main, "worktree", "add", "-q", "-b", name, path, start)
        else:
            self.git(self.main, "worktree", "add", "-q", "--detach", path, start)
        return path

    def commit(self, tree, rel, text, message="change"):
        self.write(tree, rel, text)
        self.git(tree, "add", "-A")
        self.git(tree, "commit", "-q", "-m", message)
        return self.git(tree, "rev-parse", "HEAD").stdout.strip()

    def age(self, tree, days):
        """Every file in `tree` (not git data) last used `days` ago."""
        t = self.now - days * DAY
        for dirpath, dirs, files in os.walk(tree):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in files:
                if dirpath == tree and name == ".git":
                    continue
                os.utime(os.path.join(dirpath, name), (t, t))

    def squash(self, branch):
        """Squash-merge `branch` into main on the remote, as GitHub does,
        and return the merge commit."""
        self.git(self.main, "merge", "-q", "--squash", branch)
        self.git(self.main, "commit", "-q", "-m", "squash %s" % branch)
        self.git(self.main, "push", "-q", "origin", "main")
        return self.git(self.main, "rev-parse", "HEAD").stdout.strip()

    def run(self, *, days=7, dry_run=False, busy=(), agents=None, merges=None,
            high_water=None, low_water=None, usage=None, run=None):
        lines = []
        merges = merges or {}
        tally = prune.remove_worktrees(
            [self.root], days=days, dry_run=dry_run, now=self.now,
            busy=set(busy), run=run or self.repo.run(self.root),
            agents=agents or {}, merged_of=lambda b: merges.get(b, []),
            high_water=high_water, low_water=low_water,
            usage=usage or (lambda r: 50), out=lines.append)
        return tally, lines


class Removed(unittest.TestCase):
    def setUp(self):
        self.lab = Lab(self)

    def test_old_clean_and_pushed_is_removed(self):
        tree = self.lab.tree("alice-1")
        self.lab.commit(tree, "b.txt", "two\n")
        self.lab.git(tree, "push", "-q", "origin", "alice-1")
        self.lab.age(tree, 10)
        tally, lines = self.lab.run()
        self.assertFalse(os.path.exists(tree))
        self.assertEqual(tally.removed, 1)
        self.assertTrue(any("removed %s" % tree in l and "reachable" in l
                            for l in lines), lines)
        listed = self.lab.git(self.lab.main, "worktree", "list").stdout
        self.assertNotIn(tree, listed)
        # The branch it had out is left alone.
        self.lab.git(self.lab.main, "rev-parse", "--verify", "alice-1")

    def test_a_detached_head_on_the_remote_is_removed(self):
        tree = self.lab.tree("alice-2", branch=False)
        self.lab.age(tree, 10)
        tally, _ = self.lab.run()
        self.assertFalse(os.path.exists(tree))
        self.assertEqual(tally.removed, 1)

    def test_squash_merged_with_its_branch_gone_is_removed(self):
        tree = self.lab.tree("alice-3")
        self.lab.commit(tree, "b.txt", "two\n")
        self.lab.commit(tree, "c.txt", "three\n")
        # Main moves on meanwhile; the tree's own change is still the squash.
        self.lab.commit(self.lab.main, "z.txt", "other\n")
        self.lab.git(self.lab.main, "push", "-q", "origin", "main")
        merge = self.lab.squash("alice-3")
        self.lab.age(tree, 10)
        tally, lines = self.lab.run(merges={"alice-3": [merge]})
        self.assertFalse(os.path.exists(tree), lines)
        self.assertTrue(any("squash-merged" in l for l in lines), lines)

    def test_ignored_files_only_in_a_tagged_build_cache_are_removed(self):
        tree = self.lab.tree("alice-4")
        os.makedirs(os.path.join(tree, "target", "debug"))
        with open(os.path.join(tree, "target", "CACHEDIR.TAG"), "wb") as f:
            f.write(TAG)
        self.lab.write(tree, "target/debug/out.bin", "x")
        self.lab.age(tree, 10)
        tally, lines = self.lab.run()
        self.assertFalse(os.path.exists(tree), lines)

    def test_the_main_checkout_is_never_a_candidate(self):
        self.lab.age(self.lab.main, 100)
        tally, lines = self.lab.run(dry_run=True)
        self.assertTrue(os.path.isdir(os.path.join(self.lab.main, ".git")))
        self.assertFalse(any(self.lab.main + ":" in l or
                             self.lab.main + " " in l for l in lines), lines)
        self.assertEqual((tally.removed, tally.refused), (0, 0))


class Kept(unittest.TestCase):
    """Each rule alone keeps an otherwise removable tree."""

    def setUp(self):
        self.lab = Lab(self)

    def kept(self, tree, **kw):
        tally, lines = self.lab.run(**kw)
        self.assertTrue(os.path.isdir(tree), lines)
        self.assertEqual(tally.removed, 0, lines)
        return tally, lines

    def old(self, name, **kw):
        tree = self.lab.tree(name, **kw)
        self.lab.age(tree, 10)
        return tree

    def test_young_stays(self):
        tree = self.lab.tree("bob-1")
        self.lab.age(tree, 3)
        _, lines = self.kept(tree, dry_run=True)
        self.assertTrue(any("used 3.0 days ago" in l for l in lines), lines)

    def test_a_recent_read_keeps_it(self):
        tree = self.old("bob-2")
        t = self.lab.now - 10 * DAY
        os.utime(os.path.join(tree, "a.txt"), (self.lab.now - 3600, t))
        self.kept(tree)

    def test_untracked_file_stays_dirty(self):
        tree = self.lab.tree("bob-3")
        self.lab.write(tree, "notes.txt", "mine\n")
        self.lab.age(tree, 10)
        tally, _ = self.kept(tree)
        self.assertEqual(len(tally.dirty), 1)
        self.assertIn("1 untracked", tally.dirty[0][2])

    def test_a_change_stays_dirty(self):
        tree = self.lab.tree("bob-4")
        self.lab.write(tree, "a.txt", "edited\n")
        self.lab.age(tree, 10)
        tally, _ = self.kept(tree)
        self.assertIn("1 changed", tally.dirty[0][2])

    def test_mid_rebase_with_a_conflict_stays_dirty(self):
        tree = self.lab.tree("bob-5")
        self.lab.commit(tree, "a.txt", "mine\n")
        self.lab.commit(self.lab.main, "a.txt", "theirs\n")
        self.lab.git(tree, "rebase", "main", check=False)
        self.lab.age(tree, 10)
        tally, _ = self.kept(tree)
        self.assertEqual(len(tally.dirty), 1)

    def test_a_rebase_stopped_cleanly_stays_dirty(self):
        # `git status --porcelain` prints nothing for a rebase stopped at
        # an `edit`; the git directory still says one is under way.
        tree = self.lab.tree("bob-6")
        self.lab.commit(tree, "b.txt", "two\n")
        self.lab.git(tree, "push", "-q", "origin", "bob-6")
        env = dict(self.lab.repo.env, GIT_SEQUENCE_EDITOR="sed -i s/^pick/edit/")
        subprocess.run(["git", "rebase", "-i", "HEAD~1"], cwd=tree, env=env,
                       capture_output=True, check=True)
        self.assertEqual(self.lab.git(tree, "status", "--porcelain").stdout, "")
        self.lab.age(tree, 10)
        tally, _ = self.kept(tree)
        self.assertIn("unfinished operation", tally.dirty[0][2])

    def test_an_ignored_env_file_stays_dirty(self):
        tree = self.lab.tree("bob-7")
        self.lab.write(tree, ".env", "SECRET=1\n")
        self.lab.age(tree, 10)
        tally, _ = self.kept(tree)
        self.assertIn("ignored outside build output", tally.dirty[0][2])

    def test_ignored_files_in_an_untagged_target_stay_dirty(self):
        tree = self.lab.tree("bob-8")
        self.lab.write(tree, "target/notes.txt", "x")
        self.lab.age(tree, 10)
        self.kept(tree)

    def test_a_local_only_commit_stays_unpushed(self):
        tree = self.lab.tree("bob-9")
        self.lab.commit(tree, "b.txt", "local\n")
        self.lab.age(tree, 10)
        tally, _ = self.kept(tree)
        self.assertEqual(tally.unpushed, 1)

    def test_a_detached_local_commit_stays_unpushed(self):
        tree = self.lab.tree("bob-10", branch=False)
        self.lab.commit(tree, "b.txt", "local\n")
        self.lab.age(tree, 10)
        tally, _ = self.kept(tree)
        self.assertEqual(tally.unpushed, 1)

    def test_a_squash_that_is_not_this_tree_s_work_stays(self):
        tree = self.lab.tree("bob-11")
        self.lab.commit(tree, "b.txt", "two\n")
        merge = self.lab.squash("bob-11")
        # More work after the squash: the merge commit no longer covers it.
        self.lab.commit(tree, "c.txt", "after\n")
        self.lab.age(tree, 10)
        tally, _ = self.kept(tree, merges={"bob-11": [merge]})
        self.assertEqual(tally.unpushed, 1)

    def test_a_merged_pull_request_of_another_branch_does_not_count(self):
        tree = self.lab.tree("bob-12")
        self.lab.commit(tree, "b.txt", "two\n")
        self.lab.squash("bob-12")
        self.lab.age(tree, 10)
        # No merged pull request is known for this branch.
        tally, _ = self.kept(tree, merges={})
        self.assertEqual(tally.unpushed, 1)

    def test_a_stopped_agent_s_working_directory_stays(self):
        tree = self.old("bob-13")
        tally, lines = self.kept(
            tree, agents={os.path.realpath(tree): "Bob"}, dry_run=True)
        self.assertEqual(tally.live, 1)
        self.assertTrue(any("agent Bob" in l for l in lines), lines)

    def test_an_agent_working_inside_it_keeps_it(self):
        tree = self.old("bob-14")
        sub = os.path.join(os.path.realpath(tree), "sub")
        self.kept(tree, agents={sub: "Bob"})

    def test_locked_stays(self):
        tree = self.old("bob-15")
        self.lab.git(self.lab.main, "worktree", "lock", tree)
        tally, _ = self.kept(tree)
        self.assertEqual(tally.live, 1)

    def test_a_live_process_s_working_directory_stays(self):
        tree = self.old("bob-16")
        tally, _ = self.kept(tree, busy={os.path.realpath(tree) + "/src"})
        self.assertEqual(tally.live, 1)

    def test_git_refusing_keeps_it_and_counts_it(self):
        tree = self.old("bob-17")
        real = self.lab.repo.run(self.lab.root)

        def refusing(args, **kw):
            if args[3:5] == ["worktree", "remove"]:
                self.assertNotIn("--force", args)
                self.assertNotIn("-f", args)
                return subprocess.CompletedProcess(args, 128, "", "fatal: no\n")
            return real(args, **kw)
        tally, lines = self.kept(tree, run=refusing)
        self.assertEqual(tally.refused, 1)
        self.assertTrue(any("git refused" in l for l in lines), lines)

    def test_a_failed_fetch_keeps_it(self):
        tree = self.old("bob-18")
        real = self.lab.repo.run(self.lab.root)

        def offline(args, **kw):
            if args[3:4] == ["fetch"]:
                return subprocess.CompletedProcess(args, 1, "", "no network\n")
            return real(args, **kw)
        tally, _ = self.kept(tree, run=offline)
        self.assertEqual(tally.unpushed, 1)

    def test_a_link_to_a_worktree_is_not_a_candidate(self):
        tree = self.lab.tree("bob-19")
        outside = tempfile.mkdtemp(dir=self.lab.repo.dir)
        moved = os.path.join(outside, "bob-19")
        self.lab.git(self.lab.main, "worktree", "move", tree, moved)
        os.symlink(moved, tree)
        self.lab.age(moved, 10)
        self.kept(moved)

    def test_dry_run_changes_nothing(self):
        tree = self.lab.tree("bob-20")
        self.lab.age(tree, 10)
        before = self.lab.git(self.lab.main, "worktree", "list").stdout
        tally, lines = self.lab.run(dry_run=True)
        self.assertTrue(os.path.isdir(tree))
        self.assertEqual(tally.removed, 1)
        self.assertTrue(any(l.startswith("worktree: would remove %s" % tree)
                            for l in lines), lines)
        self.assertEqual(
            self.lab.git(self.lab.main, "worktree", "list").stdout, before)


class Pressure(unittest.TestCase):
    """With --high-water, oldest first and only until under --low-water."""

    def setUp(self):
        self.lab = Lab(self)
        self.trees = {}
        for name, days in (("p-a", 30), ("p-b", 10), ("p-c", 20)):
            self.trees[name] = self.lab.tree(name, branch=False)
            self.lab.age(self.trees[name], days)

    def left(self):
        return sorted(n for n, t in self.trees.items() if os.path.exists(t))

    def usage(self, root):
        return 60 + 10 * len(self.left())

    def test_oldest_first_until_under_low_water(self):
        # 90% used; under 75 means two go, the two oldest.
        tally, _ = self.lab.run(high_water=85, low_water=75, usage=self.usage)
        self.assertEqual(tally.removed, 2)
        self.assertEqual(self.left(), ["p-b"])

    def test_under_high_water_nothing_goes(self):
        tally, lines = self.lab.run(high_water=95, low_water=75,
                                    usage=self.usage, dry_run=True)
        self.assertEqual(tally.removed, 0)
        self.assertTrue(any("kept for reuse" in l for l in lines), lines)
        tally, _ = self.lab.run(high_water=95, low_water=75, usage=self.usage)
        self.assertEqual(self.left(), ["p-a", "p-b", "p-c"])

    def test_without_high_water_every_qualifying_tree_goes(self):
        tally, _ = self.lab.run()
        self.assertEqual(tally.removed, 3)
        self.assertEqual(self.left(), [])


class Supervisor(unittest.TestCase):
    def test_records_name_working_directories_running_stopped_or_retired(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "agents")
            elsewhere = os.path.join(d, "work")
            os.makedirs(os.path.join(root, ".retired"))
            os.makedirs(elsewhere)
            os.makedirs(os.path.join(root, "s1.worktree"))
            with open(os.path.join(root, "s1.json"), "w") as f:
                f.write('{"name": "Alice", "stopped": true}')
            os.symlink(elsewhere, os.path.join(root, "s2.worktree"))
            with open(os.path.join(root, "s2.json"), "w") as f:
                f.write("not json")
            os.makedirs(os.path.join(root, ".retired", "s3.worktree"))
            with open(os.path.join(root, ".retired", "s3.json"), "w") as f:
                f.write('{"name": "Carol"}')
            # A .json without a .worktree is no record.
            with open(os.path.join(root, "s4.json"), "w") as f:
                f.write('{"name": "Dan"}')
            config = os.path.join(d, "config.env")
            with open(config, "w") as f:
                f.write("AGENTS_ROOT='%s'\n" % root)
            dirs = prune.supervisor_roots([], {"HOME": d,
                                               "CLAUDE_AGENTS_CONFIG": config})
            found = prune.supervisor_agents(dirs)
            self.assertEqual(found, {
                os.path.realpath(os.path.join(root, "s1.worktree")): "Alice",
                os.path.realpath(elsewhere): "s2",
                os.path.realpath(os.path.join(root, ".retired", "s3.worktree")):
                    "Carol"})

    def test_owner_is_the_agent_else_the_name_prefix(self):
        agents = {"/a/x.worktree": "Alice"}
        self.assertEqual(prune.owner_of("/a/x.worktree", agents), "Alice")
        self.assertEqual(prune.owner_of("/a/bob-0089", agents), "bob")
        self.assertEqual(prune.owner_of("/a/carol_fix", agents), "carol")
        self.assertEqual(prune.owner_of("/a/plain", agents), "plain")


class Main(unittest.TestCase):
    def setUp(self):
        self.lab = Lab(self)
        self.state = tempfile.mkdtemp(dir=self.lab.repo.dir)
        self.env = {"FORGE_STATE_DIR": self.state, "HOME": self.lab.repo.dir}

    def main(self, *extra, env=None):
        lines, errors = [], []
        rc = prune.main(["--root", self.lab.root, *extra], out=lines.append,
                        err=errors.append, environ=env or self.env,
                        finished_of=lambda *a: None, busy=set(),
                        branch_of=lambda wt: "b", now=self.lab.now,
                        run=self.lab.repo.run(self.lab.root),
                        merged_of=lambda b: [])
        return rc, lines, errors

    def test_off_unless_given(self):
        tree = self.lab.tree("x-1", branch=False)
        self.lab.age(tree, 10)
        rc, lines, _ = self.main()
        self.assertEqual(rc, 0)
        self.assertTrue(os.path.isdir(tree))
        self.assertFalse(any("worktrees:" in l for l in lines))

    def test_summary_and_dirty_report_by_owner(self):
        clean = self.lab.tree("x-1", branch=False)
        for name in ("alice-1", "alice-2", "bob-1"):
            t = self.lab.tree(name)
            self.lab.write(t, "scratch.txt", "x")
        agent = self.lab.tree("s9.worktree")
        self.lab.write(agent, "wip.txt", "x")
        with open(os.path.join(self.lab.root, "s9.json"), "w") as f:
            f.write('{"name": "Carol"}')
        for name in ("x-1", "alice-1", "alice-2", "bob-1", "s9.worktree"):
            self.lab.age(os.path.join(self.lab.root, name), 10)
        report = os.path.join(self.lab.repo.dir, "dirty.txt")
        rc, lines, _ = self.main("--remove-worktrees", "7",
                                 "--report-dirty", report)
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(clean))
        self.assertIn("worktrees: removed 1", lines[-2])
        self.assertIn("left dirty 4, left unpushed 0, left live 0, refused 0",
                      lines[-2])
        self.assertTrue(lines[-1].startswith("forge-prune-builds: cleared"))
        with open(report) as f:
            text = f.read()
        self.assertIn("\nalice: 2\n", text)
        self.assertIn("\nbob: 1\n", text)
        self.assertIn("\nCarol: 1\n", text)
        self.assertLess(text.index("alice: 2"), text.index("bob: 1"))

    def test_flags_are_checked(self):
        for extra in (["--remove-worktrees", "0"],
                      ["--report-dirty", "/dev/null"]):
            rc, _, errors = self.main(*extra)
            self.assertEqual(rc, 2, extra)

    def test_a_root_over_the_cron_checkout_or_the_state_is_refused(self):
        env = dict(self.env, FORGE_CRON_CHECKOUT=self.lab.main)
        rc, _, errors = self.main("--remove-worktrees", "7", env=env)
        self.assertEqual(rc, 2)
        self.assertIn("cron checkout", errors[0])
        env = dict(self.env, FORGE_STATE_DIR=os.path.join(self.lab.root, "s"))
        rc, _, errors = self.main("--remove-worktrees", "7", env=env)
        self.assertEqual(rc, 2)
        self.assertIn("state directory", errors[0])


if __name__ == "__main__":
    unittest.main()
