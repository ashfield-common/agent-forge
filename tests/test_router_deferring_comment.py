"""Tests for designs/0074: a comment on an owned issue that ends with a
`Defer-until:` still to come wakes the owner once (rule 12), is neither
reminded of nor holds back an offer (rule 15), and once the time passes
gives way to rule 24's wake."""

import datetime
import unittest

from agent_forge import router
from agent_forge import rules_default as rules
from tests.test_forge_router import LEADDEV, NOW, REVIEWER, T1, T2, T3, comment
from tests.test_router_idle_offer import (IDLE, configure, context, directory,
                                          entry, owned)

TOMORROW = "2026-10-10T09:00:00Z"
PERSON = "someone"
OWNER = "example-owner"


def deferring(at=T2, until=TOMORROW, who=REVIEWER, cid=700):
    return comment(who, at, body="Not before the release.\n\nDefer-until: %s"
                   % until, cid=cid)


def route(node, when=NOW, previous=None):
    ctx = context(issues=[node], when=when, previous=previous)
    return rules.route_issue(ctx.issues[0], ctx.roster, ctx)


def told(node, decided):
    """`ctx.previous` for a run that sent `decided`."""
    return {"at": T2, "items": {str(node["number"]): [{
        "agent": decided["who"], "rule": decided["rule"],
        "event": decided["event"], "kind": "turn", "suppressed": None}]}}


class RuleTwelve(unittest.TestCase):

    def setUp(self):
        configure(self, {})

    def test_a_deferring_comment_wakes_the_owner_once_saying_so(self):
        d = route(owned(31, comments=[deferring()]))
        self.assertEqual((d["who"], d["rule"], d["event"]), ("LeadDev", 12, T2))
        self.assertTrue(d["line"].endswith(
            "(comment 700) (deferred until 2026-10-10T09:00:00Z)"), d["line"])
        self.assertTrue(d["deferred"])

    def test_a_deferral_older_than_the_comment_is_rule_twelve_as_today(self):
        d = route(owned(31, body="Defer-until: %s" % TOMORROW,
                        comments=[comment(REVIEWER, T2)]))
        self.assertEqual(d["rule"], 12)
        self.assertNotIn("deferred", d["line"])
        self.assertFalse(d.get("deferred"))

    def test_a_body_edited_after_the_comment_defers_it(self):
        node = owned(31, body="Defer-until: %s" % TOMORROW,
                     comments=[comment(REVIEWER, T2)])
        node["lastEditedAt"] = T3
        self.assertTrue(route(node).get("deferred"))

    def test_a_person_or_the_projects_owner_defers_the_same_way(self):
        for who in (PERSON, OWNER):
            with self.subTest(who=who):
                d = route(owned(31, comments=[deferring(who=who)]))
                self.assertEqual(d["rule"], 12)
                self.assertTrue(d.get("deferred"))

    def test_the_owner_answering_ends_it(self):
        d = route(owned(31, comments=[deferring(),
                                      comment(LEADDEV, T3, cid=701)]))
        self.assertIsNone(d["who"])

    def test_anything_said_after_it_is_rule_twelve_as_today(self):
        d = route(owned(31, comments=[deferring(),
                                      comment(PERSON, T3, cid=701)]))
        self.assertEqual((d["rule"], d["event"]), (12, T3))
        self.assertFalse(d.get("deferred"))

    def test_once_the_time_passes_rule_twenty_four_wakes_the_owner(self):
        node = owned(31, comments=[deferring(until=T3)])
        before = route(node, when=datetime.datetime(
            2026, 10, 9, 12, 30, tzinfo=datetime.timezone.utc))
        self.assertEqual((before["rule"], before["event"]), (12, T2))
        after = route(node, previous=told(node, before))
        self.assertEqual((after["who"], after["rule"], after["event"]),
                         ("LeadDev", 24, T3))
        self.assertIn("has passed", after["line"])

    def test_without_the_runs_clock_rule_twelve_as_today(self):
        ctx = context(issues=[owned(31, comments=[deferring()])])
        d = rules.route_issue(ctx.issues[0], ctx.roster)
        self.assertEqual(d["rule"], 12)
        self.assertFalse(d.get("deferred"))


class RuleFifteen(unittest.TestCase):

    def setUp(self):
        configure(self, {})

    def sweep(self, issues):
        first = context(issues=issues)
        decided = rules.route_issue(first.issues[-1], first.roster, first)
        ctx = context(issues=issues, previous=told(issues[-1], decided),
                      listing=directory(entry("WidgetLeadDev")))
        return rules.sweep(ctx)

    def test_no_idle_reminder_and_other_work_is_offered(self):
        got = self.sweep([owned(30), owned(31, comments=[deferring()])])
        self.assertEqual([(d.agent, d.rule, d.event) for d in got],
                         [("LeadDev", 15, IDLE)])
        self.assertTrue(got[0].line.startswith('#30 "item 30" is yours'),
                        got[0].line)
        self.assertNotIn("it is your turn", got[0].line)

    def test_a_turn_that_isnt_deferred_is_still_reminded(self):
        got = self.sweep([owned(30), owned(31, comments=[
            comment(REVIEWER, T2)])])
        self.assertIn("it is your turn", got[0].line)

    def test_the_deferred_issue_itself_is_not_offered(self):
        got = self.sweep([owned(31, comments=[deferring()])])
        self.assertFalse(any("#31" in d.line for d in got
                             if isinstance(d, router.Decision)))


if __name__ == "__main__":
    unittest.main()
