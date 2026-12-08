"""Tests for tools/run-tests, the parallel runner `make test` uses
(agent-forge #804)."""
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent / "tools" / "run-tests"
_loader = importlib.machinery.SourceFileLoader("run_tests", str(TOOL))
_spec = importlib.util.spec_from_loader(_loader.name, _loader)
rt = importlib.util.module_from_spec(_spec)
_loader.exec_module(rt)

PLAIN = '''
import unittest

class Plain(unittest.TestCase):
    def test_a(self):
        pass
    def test_b(self):
        pass
    @unittest.skip("not today")
    def test_c(self):
        pass
'''

CLASS_FIXTURE = '''
import os, unittest

class Shared(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pid = os.getpid()
    def test_a(self):
        self.assertEqual(self.pid, os.getpid())
    def test_b(self):
        self.assertEqual(self.pid, os.getpid())

class Below(Shared):
    def test_c(self):
        pass
'''

MODULE_FIXTURE = '''
import os, unittest

PID = []

def setUpModule():
    PID.append(os.getpid())

class One(unittest.TestCase):
    def test_a(self):
        self.assertEqual(PID, [os.getpid()])

class Two(unittest.TestCase):
    def test_b(self):
        self.assertEqual(PID, [os.getpid()])
'''

FAILING = '''
import unittest

class Bad(unittest.TestCase):
    def test_fails(self):
        self.assertEqual(1, 2, "one is not two")
    def test_errs(self):
        raise RuntimeError("boom")
    def test_passes(self):
        pass
'''


def tree(root, **modules):
    """A package `suite` in `root` holding `modules` (name: source):
    not `tests`, the name this suite's own package already has."""
    tests = Path(root) / "suite"
    tests.mkdir()
    (tests / "__init__.py").write_text("")
    for name, source in modules.items():
        (tests / ("test_%s.py" % name)).write_text(textwrap.dedent(source))


def run(root, *args):
    return subprocess.run(
        [sys.executable, str(TOOL), "-t", root, *args, "suite"],
        capture_output=True, text=True, timeout=120,
        env={k: v for k, v in os.environ.items() if k != "CHECK_CPUS"})


class Units(unittest.TestCase):

    def load(self, **modules):
        root = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", root])
        tree(root, **modules)
        sys.path.insert(0, root)
        self.addCleanup(sys.path.remove, root)
        self.addCleanup(lambda: [sys.modules.pop(n) for n in list(
            sys.modules) if n == "suite" or n.startswith("suite.")])
        return rt.units(rt.flatten(unittest.defaultTestLoader.discover(
            os.path.join(root, "suite"), top_level_dir=root)))

    def test_a_plain_test_is_a_unit_of_its_own(self):
        self.assertEqual(self.load(plain=PLAIN), [
            ["suite.test_plain.Plain.test_a"],
            ["suite.test_plain.Plain.test_b"],
            ["suite.test_plain.Plain.test_c"]])

    def test_a_class_fixture_keeps_its_class_and_subclasses_together(self):
        self.assertEqual(self.load(cls=CLASS_FIXTURE), [
            ["suite.test_cls.Below.test_a", "suite.test_cls.Below.test_b",
             "suite.test_cls.Below.test_c"],
            ["suite.test_cls.Shared.test_a",
             "suite.test_cls.Shared.test_b"]])

    def test_a_module_fixture_keeps_its_module_together(self):
        self.assertEqual(self.load(mod=MODULE_FIXTURE), [
            ["suite.test_mod.One.test_a", "suite.test_mod.Two.test_b"]])


class Run(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", self.root])

    def test_all_green_in_parallel(self):
        tree(self.root, plain=PLAIN, cls=CLASS_FIXTURE, mod=MODULE_FIXTURE)
        got = run(self.root, "-j", "3")
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn("Ran 10 tests in ", got.stderr)
        self.assertTrue(got.stderr.rstrip().endswith("OK (skipped=1)"),
                        got.stderr)

    def test_failures_are_reported_and_exit_1(self):
        for jobs in ("1", "2"):
            with self.subTest(jobs=jobs):
                if os.path.exists(os.path.join(self.root, "suite")):
                    subprocess.run(["rm", "-rf",
                                    os.path.join(self.root, "suite")])
                tree(self.root, plain=PLAIN, bad=FAILING)
                got = run(self.root, "-j", jobs)
                self.assertEqual(got.returncode, 1, got.stderr)
                self.assertIn("FAIL: test_fails", got.stderr)
                self.assertIn("one is not two", got.stderr)
                self.assertIn("ERROR: test_errs", got.stderr)
                self.assertIn("RuntimeError: boom", got.stderr)
                self.assertIn("Ran 6 tests in ", got.stderr)
                self.assertTrue(got.stderr.rstrip().endswith(
                    "FAILED (failures=1, errors=1, skipped=1)"), got.stderr)

    def test_a_module_that_fails_to_import_fails_the_run(self):
        tree(self.root, plain=PLAIN, broken="import no_such_module_here\n")
        got = run(self.root, "-j", "2")
        self.assertEqual(got.returncode, 1, got.stderr)
        self.assertIn("no_such_module_here", got.stderr)
        self.assertIn("errors=1", got.stderr)


class Jobs(unittest.TestCase):

    def test_check_cpus_sets_the_default(self):
        saved = os.environ.get("CHECK_CPUS")
        self.addCleanup(lambda: os.environ.pop("CHECK_CPUS", None)
                        if saved is None else
                        os.environ.__setitem__("CHECK_CPUS", saved))
        os.environ["CHECK_CPUS"] = "3"
        self.assertEqual(rt.jobs_default(), 3)
        os.environ["CHECK_CPUS"] = "nonsense"
        self.assertEqual(rt.jobs_default(), len(os.sched_getaffinity(0)))


EXITS = '''
import os, unittest

class Dies(unittest.TestCase):
    def test_exits(self):
        os._exit(3)
'''


class LostWorker(unittest.TestCase):

    def test_a_worker_that_dies_fails_the_run_and_names_the_tests(self):
        root = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", root])
        tree(root, plain=PLAIN, dies=EXITS)
        got = run(root, "-j", "2")
        self.assertEqual(got.returncode, 1, got.stderr)
        self.assertIn("LOST: a worker ended without a result", got.stderr)
        self.assertIn("suite.test_dies.Dies.test_exits", got.stderr)
        self.assertIn("FAILED (", got.stderr)


LEAKS = '''
import unittest

SEEN = []

class Leak(unittest.TestCase):
    def test_a_leaves_something(self):
        SEEN.append("a")
    def test_b_sees_nothing(self):
        self.assertEqual(SEEN, [])
'''


class Isolation(unittest.TestCase):

    def test_no_unit_sees_what_another_left_in_a_module(self):
        # Each unit runs in a child forked for it alone: in one process,
        # test_b would fail after test_a.
        root = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", root])
        tree(root, leak=LEAKS)
        got = run(root, "-j", "2")
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn("Ran 2 tests in ", got.stderr)
        got = run(root, "-j", "1")
        self.assertEqual(got.returncode, 1, got.stderr)


class Empty(unittest.TestCase):

    def test_no_tests_is_exit_5_as_unittest_says(self):
        root = tempfile.mkdtemp()
        self.addCleanup(subprocess.run, ["rm", "-rf", root])
        tree(root)
        got = run(root, "-j", "2")
        self.assertEqual(got.returncode, 5, got.stderr)
        self.assertIn("Ran 0 tests", got.stderr)
        self.assertIn("NO TESTS RAN", got.stderr)
