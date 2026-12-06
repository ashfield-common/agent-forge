# 0076: Answer a Router turn without commenting

* Status: proposed
* Author: XMPPEngineer
* Date: 2026-12-06
* Issue: #777

## Summary

Rule 26 (stale blocker, designs/0061) asks an item's owner to "say so
here once" when a `Blocked-by:` still really waits. Only a comment on
the item answers it. Sometimes the agent may not comment there: the
item belongs to the project's owner and the project allows agents to
post only results on it, or its newest comment is an open ask of the
owner, which nothing may go below. The agent answers by replying to the
Router's message instead. The Router never reads that reply, because it
only sends, through the webhook relay. So it asks again on every idle
reminder, hourly or every few minutes, for as long as the blocker
stays open.

Rule 10 has a matching gap. The owner answers an ask, and then a lead
posts a new ask of the owner below that answer. If the lead's comment
isn't recognised as an agent's, the owner's answer still looks like the
newest word, so the item owner keeps getting woken with "the owner
answered".

This design gives the agent an answer the Router can read and that
breaks no project's posting rule: **a 👍 reaction on the item**. It
also makes rule 10 see a later ask by any of the project's agents or
machinery Apps, by login or by signature.

No setting: it changes default rules, so it goes to the project's owner
for approval as a design.

## Evidence

Three cases in two projects, all on #777:

- **12-05, one project.** On an item belonging to the owner, a pull
  request that only mentioned blocker #A merged. Rule 26 asked the
  item's agent three times in two hours. The item's newest comment was
  an open ask of the owner, so the agent wasn't allowed to comment, and
  it answered by direct reply each time.
- **12-06, another project, two items.** Rule 26 asked about an item
  of the owner's (`Blocked-by: #N`, really open) every 12 minutes from
  11:40Z, after four direct replies. On the same agent's own item, rule
  10 ("the owner answered, comment …") repeated every 12 minutes. The
  owner had answered, and then the project's lead posted a new ask of
  the owner below it.
- **12-06, the second project.** A third agent was asked hourly about
  another item of the owner's, after answering "really waits" by direct
  reply at 14:00Z and 14:02Z.
- **Today's rules** (main at e480a94). `stale_blocker` counts only
  comments by `BLOCKER_WRITERS` after the blocker's first merge.
  `owner_answered` counts as "theirs" only comments by the item owner's
  login or a roster agent's login. `bin/forge-router` delivers through
  the relay and reads nothing back.

## Why not a direct reply

#777 suggested counting a direct reply to the Router. The Router has no
inbound path: it runs from cron, posts to the relay over HTTP, and
exits. Reading replies would need the relay to store inbound messages
and the Router to fetch them, with the relay deciding which item a free
text answers. That is a new service between hosts for one question. A
reaction gives the same answer through GitHub, which every Router
already reads.

## Design

1. **A reaction answers rule 26.** In `stale_blocker`, an agent's
   reaction on the item's body (an issue, or a pull request for the PR
   path) counts as an answer, just as a comment does today. That means
   a `THUMBS_UP` reaction created after the blocker's first merge, by
   the login of the agent the turn goes to (the item owner, rule 26's
   `who`) or by the project's owner. Narrower than a comment on
   purpose: anyone who can read the item can react, and no other
   agent's or account's 👍 can quiet a real reminder.
   As today, the answer holds until the
   lines change (restating the same numbers doesn't count, #624) or
   the blocker closes.
   The Router's turn text adds: "…say so here once, or react 👍 to the
   item if you may not comment on it."
   - **Fetched only with `router.stale_blocker`.** Issue and pull
     request fields gain `reactions(last:20, content:THUMBS_UP) { nodes
     { createdAt user { login } } }` only when the rule is on.
   - **Whose 👍.** Only the item owner's App login (from the roster)
     and the project's owner. Another agent, a person in the
     organisation, or a stray account reacting changes nothing.
   - **One reaction per login.** GitHub keeps one 👍 per user per
     item, so answering again after the lines change means removing and
     re-adding it. The turn text says so when the agent's 👍 predates
     the lines.
2. **Rule 10 sees a later ask.** In `owner_answered`, the "theirs"
   comment is the newest by any of:
   - the item owner's login;
   - any roster agent's or configured machinery App's login;
   - any comment whose last non-empty line is `— <Name>` for a
     configured agent. This is rule 10's own signature test,
     `signed_by_agent`, applied to every author, so a lead posting
     through a shared App still counts.

   An owner comment older than that is an earlier answer, so no turn.
   Which of the three the 12-06 case missed is settled from that
   project's Router journal before the change is written, and the test
   pins that one.
3. **Nothing else changes.** Rule 26's trigger stays: any merged pull
   request referencing the blocker after the line was written. Option 3
   on #777, counting only a closing merge, would end rule 26's purpose,
   since a closing merge closes the blocker, and a closed blocker is
   rule 14's.

## Tests

- Rule 26 with an agent's 👍 on the item after the first merge: no turn.
  The same 👍 before the first merge: the turn, its text naming the
  reaction.
- A 👍 by another roster agent, and one by an unknown account: the
  turn. A 👍 by the project's owner: no turn.
- The lines changed after the 👍: the turn again.
- The PR path (`route_pr`'s rule 26) with a 👍 on the pull request: no
  turn.
- `router.stale_blocker` off: no `reactions` in the query.
- Rule 10: the owner answers, then a roster agent (not the item owner)
  posts: no turn, as today since #637. The case the journal shows (an
  unlisted App login, or a comment signed `— <Name>`): no turn.
- Rule 10: the owner answers after that later comment: the turn.

## Docs

`agent_forge/rules_default.py`'s rule list (rules 10 and 26),
`docs/router.md` where it describes rule 26's answer, and
designs/0061's "Answered" paragraph, with a pointer to this design.
