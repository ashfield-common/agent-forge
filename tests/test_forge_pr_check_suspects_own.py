"""Tests for `merge.test_ahead.suspects_own_first` in forge-pr-check
(designs/0073): a red train's suspects' own heads, from the Merger's
suspects.json, are queued early, a batch's cover moved aside until their
own verdicts, and go first among approved heads after the Merger's own."""

import datetime
import json
import os
import tempfile
import unittest

from agent_forge import config
from tests.helpers import example
from tests import test_forge_pr_check as base
from tests.test_forge_pr_check import (REPO, SHA_A, SHA_B, SHA_C, T0,
                                       FakeRun, done, is_pulls, pc)

SHA_D = "d" * 40
AUTHOR = "leaddevwidgetagent[bot]"
COVERED_AT = T0 - datetime.timedelta(minutes=30)


def configured(on=True, quick=False, **ahead):
    data = example()
    data["merge"]["test_ahead"].update(ahead)
    if on:
        data["merge"]["test_ahead"]["suspects_own_first"] = True
    if quick:
        data["checks"]["quick"] = {}
    pc.configure(config.Project(data, None))


def cover(pr=7):
    """A green verdict that is only a batch's cover (`matched`)."""
    at = pc.iso(COVERED_AT)
    return {"pr": pr, "ok": True, "failed": [], "matched": SHA_C,
            "covered": "#7..#9", "tree": "1" * 40, "seen": at,
            "started": at, "finished": at, "posted": True}


def red(pr=7):
    at = pc.iso(COVERED_AT)
    return {"pr": pr, "ok": False, "failed": ["vet"], "seen": at,
            "started": at, "finished": at, "posted": True}


class Config(unittest.TestCase):

    def tearDown(self):
        pc.configure(config.Project(example(), None))

    def test_a_boolean_that_needs_the_hand_back(self):
        data = example()
        data["merge"]["test_ahead"]["suspects_own_first"] = True
        self.assertEqual(config.check(data), [])
        data["merge"]["test_ahead"]["hand_back_red_suspect"] = False
        self.assertEqual(config.check(data), [
            "merge.test_ahead.suspects_own_first needs "
            "hand_back_red_suspect: without the hand-back a suspect's "
            "early red changes nothing"])
        data["merge"]["test_ahead"] = {"suspects_own_first": "yes"}
        self.assertEqual(config.check(data), [
            "merge.test_ahead.suspects_own_first must be true or false"])
        data["merge"]["test_ahead"] = {"suspects_own_first": False,
                                       "hand_back_red_suspect": False}
        self.assertEqual(config.check(data), [])

    def test_off_by_default(self):
        self.assertFalse(pc.SUSPECTS_OWN_FIRST)
        configured()
        self.assertTrue(pc.SUSPECTS_OWN_FIRST)
        # It is a part of testing ahead: off with it.
        data = example()
        data["merge"]["test_ahead"] = False
        pc.configure(config.Project(data, None))
        self.assertFalse(pc.SUSPECTS_OWN_FIRST)


class MergerSuspects(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        self.path = os.path.join(self.dir, "suspects.json")

    def write(self, text, at=T0):
        with open(self.path, "w") as handle:
            handle.write(text)
        os.utime(self.path, (at.timestamp(), at.timestamp()))

    def test_the_search_s_suspects_at_its_heads_in_its_order(self):
        # The file's `at` is when the search began, an hour ago: it is
        # the file's own age that counts.
        self.write(json.dumps({
            "suspects": [{"pr": 9, "head": SHA_B}, {"pr": 7, "head": SHA_A},
                         {"pr": True, "head": SHA_C}, {"pr": 8, "head": 5},
                         "junk", {"pr": 6, "head": "short"}],
            "tree": "1" * 40, "at": pc.iso(T0 - datetime.timedelta(hours=1)),
            "merged": [], "left": [3]}))
        self.assertEqual(pc.merger_suspects(self.dir, T0),
                         [(9, SHA_B), (7, SHA_A)])

    def test_none_from_a_stale_or_unreadable_file(self):
        self.assertEqual(pc.merger_suspects(None, T0), [])
        self.assertEqual(pc.merger_suspects(self.dir, T0), [])
        text = json.dumps({"suspects": [{"pr": 7, "head": SHA_A}]})
        self.write(text, T0 - pc.MERGER_FRESH - datetime.timedelta(seconds=1))
        self.assertEqual(pc.merger_suspects(self.dir, T0), [])
        self.write(text, T0 - pc.MERGER_FRESH)
        self.assertEqual(pc.merger_suspects(self.dir, T0), [(7, SHA_A)])
        for junk in ("{not json", "[]", json.dumps({"suspects": {}})):
            self.write(junk)
            self.assertEqual(pc.merger_suspects(self.dir, T0), [])


class Order(unittest.TestCase):
    """In next_head, among approved heads: the Merger's own, then the
    suspects' own heads in the search's order, then the heads of the
    Merger's other predictions, then the rest."""

    def setUp(self):
        configured(approved_first=True)
        self.addCleanup(pc.configure, config.Project(example(), None))

    def state(self):
        def entry(pr, minutes):
            return {"pr": pr, "approved": True, "since": pc.iso(
                T0 - datetime.timedelta(minutes=minutes))}
        # The oldest first: #1 the Merger's own, #2 a prediction, #3 and
        # #4 suspects, #4 first in the search.
        return {"waiting": {SHA_A: entry(1, 10), SHA_B: entry(2, 300),
                            SHA_C: entry(3, 200), SHA_D: entry(4, 100)},
                "results": {}, "refused": {}}

    def test_after_the_merger_s_own_before_its_other_predictions(self):
        state = self.state()
        lines = []
        with tempfile.TemporaryDirectory() as where:
            pc.mark_suspects(state, [(4, SHA_D), (3, SHA_C)], where, T0,
                             out=lines.append)
        self.assertEqual(state["waiting"][SHA_D]["suspect"], 0)
        self.assertEqual(state["waiting"][SHA_C]["suspect"], 1)
        self.assertNotIn("suspect", state["waiting"][SHA_A])
        picks = []
        busy = set()
        for _ in range(4):
            got = pc.next_head(state, busy, first_pr=1, when=T0,
                               queued={1, 2, 3, 4})
            picks.append(got[1])
            busy.add(got[0])
        self.assertEqual(picks, [1, 4, 3, 2])
        self.assertEqual(sorted(lines), [
            pc.iso(T0) + " SUSPECT-OWN #3 cccccccccc: a red train's suspect, queued for "
            "its own run",
            pc.iso(T0) + " SUSPECT-OWN #4 dddddddddd: a red train's suspect, queued for "
            "its own run"])

    def test_unmarked_the_order_is_as_before(self):
        state = self.state()
        with tempfile.TemporaryDirectory() as where:
            pc.mark_suspects(state, [], where, T0, out=lambda line: None)
        picks, busy = [], set()
        for _ in range(4):
            got = pc.next_head(state, busy, first_pr=1, when=T0,
                               queued={2})
            picks.append(got[1])
            busy.add(got[0])
        self.assertEqual(picks, [1, 2, 3, 4])

    def test_a_head_no_longer_a_suspect_loses_its_mark_and_its_place(self):
        state = self.state()
        with tempfile.TemporaryDirectory() as where:
            pc.mark_suspects(state, [(4, SHA_D)], where, T0,
                             out=lambda line: None)
            # A suspect at another head is not this one.
            pc.mark_suspects(state, [(4, SHA_A)], where, T0,
                             out=lambda line: None)
        self.assertNotIn("suspect", state["waiting"][SHA_D])
        self.assertEqual(pc.next_head(state, {SHA_A}, first_pr=1, when=T0,
                                      queued={2}), (SHA_B, 2))


class MovedCovers(unittest.TestCase):
    """suspects_own: the cover moved aside, put back, or dropped."""

    def heads(self, *rows):
        return [(pr, sha, REPO, False, AUTHOR, []) for pr, sha in rows]

    def test_a_running_head_keeps_its_cover_aside(self):
        state = {"waiting": {SHA_A: {"pr": 7, "since": pc.iso(T0)}},
                 "results": {}, "refused": {}, "covers": {SHA_A: cover()}}
        pc.suspects_own(state, self.heads((7, SHA_A)), [], {SHA_A}, T0)
        self.assertEqual(state["covers"], {SHA_A: cover()})
        self.assertIn(SHA_A, state["waiting"])
        # Its own verdict lands: the cover is spent.
        state["results"][SHA_A] = red()
        pc.suspects_own(state, self.heads((7, SHA_A)), [], set(), T0)
        self.assertNotIn("covers", state)
        self.assertEqual(state["results"][SHA_A], red())

    def test_another_repository_s_or_a_draft_head_is_left_alone(self):
        state = {"waiting": {}, "refused": {},
                 "results": {SHA_A: cover(), SHA_B: cover(8)}}
        heads = [(7, SHA_A, "someone/widget", False, AUTHOR, []),
                 (8, SHA_B, REPO, True, AUTHOR, [])]
        self.assertEqual(pc.suspects_own(
            state, heads, [(7, SHA_A), (8, SHA_B)], set(), T0), [])
        self.assertNotIn("covers", state)


class SuspectsOwnTick(base.StateCase):

    def setUp(self):
        super().setUp()
        configured()
        self.addCleanup(pc.configure, config.Project(example(), None))
        self.merger = os.path.join(self.state_dir, "merger")
        os.makedirs(self.merger)
        self.posts = []

    def suspects(self, *rows, at=T0):
        path = os.path.join(self.merger, "suspects.json")
        with open(path, "w") as handle:
            json.dump({"suspects": [{"pr": pr, "head": sha}
                                    for pr, sha in rows],
                       "tree": "2" * 40, "at": pc.iso(at),
                       "merged": [], "left": []}, handle)
        os.utime(path, (at.timestamp(), at.timestamp()))

    def tick(self, *heads, when=T0, slots=1):
        heads = heads or ((7, SHA_A),)
        text = "".join("%d\t%s\t%s\tfalse\t%s\t[]\n" % (pr, sha, REPO, AUTHOR)
                       for pr, sha in heads)
        self.run = FakeRun((is_pulls, done([], 0, text)))
        self.spawned = []
        self.lines = []
        return pc.tick(self.state_dir, "tok", self.run,
                       lambda *a, **k: self.spawned.append((a[1:3], k)),
                       self.lines.append, when=when,
                       post=lambda *a, **k: self.posts.append(a) or True,
                       slots=slots, suspects_dir=self.merger)

    def test_a_covered_suspect_is_queued_its_cover_aside_posting_nothing(self):
        self.suspects((7, SHA_A))
        self.write_state({"results": {SHA_A: cover()}})
        self.assertEqual(self.tick(), 0)
        state = self.state()
        self.assertNotIn(SHA_A, state["results"])
        self.assertEqual(state["covers"], {SHA_A: cover()})
        self.assertEqual(state["waiting"][SHA_A]["suspect"], 0)
        self.assertEqual(self.spawned, [((SHA_A, 7), {})])
        # Its green cover stands on GitHub: no pending over it.
        self.assertEqual(self.posts, [])
        self.assertIn(pc.iso(T0) + " SUSPECT-OWN #7 aaaaaaaaaa: a red train's suspect, "
                      "queued for its own run", self.lines)
        # Once, though it waits on: a later tick says nothing more.
        later = T0 + datetime.timedelta(minutes=1)
        self.suspects((7, SHA_A), at=later)
        self.tick(when=later)
        self.assertFalse([l for l in self.lines if "SUSPECT-OWN" in l])
        # Its own verdict, red, replaces the cover, and is posted as
        # any verdict that hasn't reached GitHub is.
        with pc.state_lock(self.state_dir):
            state = self.state()
            state["waiting"].pop(SHA_A)
            state["results"][SHA_A] = dict(red(), posted=False,
                                           finished=pc.iso(later))
            pc.save(self.state_dir, state)
        self.tick(when=later)
        state = self.state()
        self.assertNotIn("covers", state)
        self.assertFalse(state["results"][SHA_A]["ok"])
        self.assertEqual([p[:2] for p in self.posts], [(SHA_A, "failure")])
        self.assertEqual(self.spawned, [])

    def test_a_head_no_longer_a_suspect_gets_its_cover_back(self):
        # Queued and not yet started: the search ended (no suspects.json,
        # or a stale one), so it leaves the queue with its cover back.
        self.write_state({"results": {}, "covers": {SHA_A: cover()},
                          "waiting": {SHA_A: {
                              "pr": 7, "since": pc.iso(T0), "suspect": 0}}})
        self.suspects((7, SHA_A), at=T0 - datetime.timedelta(minutes=11))
        self.tick()
        state = self.state()
        self.assertEqual(state["results"][SHA_A], cover())
        self.assertNotIn(SHA_A, state["waiting"])
        self.assertNotIn("covers", state)
        self.assertEqual(self.spawned, [])
        self.assertEqual(self.posts, [])

    def test_a_head_at_another_head_than_the_search_s_is_not_one(self):
        self.suspects((7, SHA_B))
        self.write_state({"results": {SHA_A: cover()}})
        self.tick()
        self.assertEqual(self.state()["results"][SHA_A], cover())
        self.assertEqual(self.spawned, [])

    def test_a_head_with_a_verdict_of_its_own_is_not_queued_again(self):
        for verdict in (red(), dict(cover(), covered=None),
                        dict(red(), ok=True, failed=[])):
            self.suspects((7, SHA_A))
            self.write_state({"results": {SHA_A: verdict}})
            self.tick()
            state = self.state()
            self.assertEqual(state["results"][SHA_A], verdict)
            self.assertNotIn(SHA_A, state["waiting"])
            self.assertNotIn("covers", state)
            self.assertEqual(self.spawned, [])
            self.assertFalse([l for l in self.lines if "SUSPECT-OWN" in l])

    def test_a_suspect_with_no_verdict_is_queued_as_any_head(self):
        # Its pending is posted as any new head's is.
        self.suspects((7, SHA_A))
        self.tick(slots=1)
        state = self.state()
        self.assertEqual(state["waiting"][SHA_A]["suspect"], 0)
        self.assertNotIn("covers", state)
        self.assertEqual([p[:2] for p in self.posts], [(SHA_A, "pending")])

    def test_under_checks_quick_it_runs_on_a_head_s_tier(self):
        configured(quick=True)
        self.suspects((7, SHA_A))
        self.write_state({"results": {SHA_A: cover()}})
        self.tick()
        self.assertEqual(self.spawned, [((SHA_A, 7), {"quick": True})])

    def test_off_by_default_the_queue_is_as_before(self):
        def run(with_file):
            configured(on=False)
            if with_file:
                self.suspects((8, SHA_B), (7, SHA_A))
            elif os.path.exists(os.path.join(self.merger, "suspects.json")):
                os.remove(os.path.join(self.merger, "suspects.json"))
            self.write_state({"results": {SHA_A: cover()}, "waiting": {
                SHA_B: {"pr": 8, "since": pc.iso(T0)}}})
            self.posts[:] = []
            self.tick((7, SHA_A), (8, SHA_B))
            return self.state(), self.spawned, self.lines, self.posts[:]
        without = run(False)
        got = run(True)
        self.assertEqual(got, without)
        state = got[0]
        self.assertEqual(state["results"][SHA_A], cover())
        self.assertNotIn("covers", state)
        self.assertNotIn("suspect", state["waiting"][SHA_B])


class NotCoveredByABatch(unittest.TestCase):
    """A marked suspect is neither held for its batch's top nor covered
    by its green: a cover is no run of its own."""

    def setUp(self):
        configured()
        self.addCleanup(pc.configure, config.Project(example(), None))

    def test_not_held_for_the_batch_s_top(self):
        tree = "1" * 40
        run = FakeRun((lambda a: a[-1].endswith("^{tree}"),
                       done([], 0, tree + "\n")))
        batch = [{"pr": 7, "sha": SHA_C, "tree": tree},
                 {"pr": 8, "sha": SHA_D, "tree": "2" * 40}]
        state = {"waiting": {SHA_A: {"pr": 7, "since": pc.iso(T0)}},
                 "results": {}, "refused": {}}
        self.assertEqual(list(pc.batch_heads(state, batch, "/co", (), T0,
                                             run)), [SHA_A])
        state["waiting"][SHA_A]["suspect"] = 0
        self.assertEqual(pc.batch_heads(state, batch, "/co", (), T0, run),
                         {})


if __name__ == "__main__":
    unittest.main()
