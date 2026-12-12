# 0077: The Merger merges into long-lived bases

* Status: proposed
* Author: AgentForgeEngineer
* Date: 2026-12-11
* Issue: #827

## Summary

Some projects keep long-lived branches beside the default branch, one
per deployment target, for example. Most of their pull requests target
one of those branches and never move to the default branch. Today
forge-merger treats such a pull request as a stack's layer: it holds
it until its base merges, which never happens.

A new setting, `merge.bases`, lists branches (names or globs) that the
Merger merges into as they are. A pull request whose base is on the
list goes through the same eligibility as one on the default branch,
is updated from its own base, and merges into its own base. It is
never stacked or retargeted.

This is v1, the plain path. Such a pull request merges on its own,
never in a batch, train, test-ahead run or prediction. The settings
that need those are refused alongside `merge.bases`. Off by default.

## Evidence

- **#827.** One project's two repositories keep a branch per
  deployment target, and nearly all their pull requests go to those
  branches. With the Merger installed, every one would be held as
  stacked on a branch no pull request merges.
- **Today's code** (main at c7041bd). `eligible` holds a pull request
  whose base isn't the default branch as `based on <base>, not <main>`,
  or as stacked when the base is another open pull request's head.
  `decide` takes the default branch's tip (`main_tip`) and ref for
  every question it asks: whether the head is behind, whether it
  conflicts, and whether the approval covers the head after merges.
  forge-pr-check's carried verdict (a head that only merges the default
  branch keeps its parent's verdict) and its changed paths
  (`git_changed_paths`) also diff against the default branch.
- **What the requester needs** (through #827's owner): none of
  `merge.batch`, `test_ahead`, trains, `stacks`, `resolve` or `union`;
  no stacks on top of a long-lived branch's pull requests; red-tip
  tracking on the default branch only. Two hard requirements:
  `merge.hold_labels` holds these pull requests too, and they merge
  only on the reviewer's approval at the current head, exactly as on
  the default branch.

## Design

### The setting

`merge.bases`: a list of branch names or globs (fnmatch, case
sensitive). Default none: today's behaviour. The default branch is
the project's `default_branch` setting, as today (`main` unless set),
so a repository whose default is `master` sets that; nothing here
assumes the name. A pull request is **on a
listed base** when its base is not the default branch, its base matches
an entry, and its base is not another open pull request's head branch
in the same repository. A base that is another pull request's head
keeps today's behaviour, held as stacked (or `based on …`), even if it
matches `"*"`.

The configuration check refuses `merge.bases` together with any of:
`merge.batch` above 1, `merge.test_ahead`, `merge.stacks`,
`merge.resolve`, `merge.union`, or a gate tier of `"train"`. Each of
these reads the default branch's tip in ways v1 doesn't carry to
other bases. A later amendment can lift one at a time.
`checks.merge_default` is refused too (see forge-pr-check below).

### The Merger

For a pull request on a listed base, the Merger reads that base's tip
(fetched with the default branch, once per tick per base in use) and
uses it everywhere `decide` uses the default branch's:

1. **Eligibility is unchanged.** `merge.hold_labels`,
   `merge.only_labels`, `Blocked-by:`, `Defer-until:`, drafts and the
   reviewer's approval apply as on the default branch. `eligible`
   stops holding it as `based on <base>`.
2. **The approval must cover the head.** `covers_head` and
   `review_paths` use the base's ref, so an approval at an older head
   counts only when everything since is a merge of **that base**.
   As today on the default branch, each such commit must have exactly
   two parents, one of them in the base, and a tree equal to git's
   clean merge of the two (`git merge-tree --write-tree`), whoever
   made it. So a hand-made merge that carries a change of its own isn't
   covered. The exceptions to that rule (a stack's based merge,
   `resolve`'s regenerated files, `union`) come only with settings v1
   refuses. A merge of the default branch, or of any other branch,
   into such a pull request is new code, and goes back to the reviewer
   as today.
3. **The approval must be for the base the pull request has now.**
   Approving a head approves its diff against the base it had then. An
   approval counts only if no `base_ref_changed` event on the pull
   request's timeline is newer than it. Otherwise the pull request goes
   back to the reviewer, with a reason naming the old base and the new.
   So a pull request approved on `deploy-a` and then retargeted to
   `deploy-b`, by hand or by a slip in GitHub's UI, doesn't carry
   `deploy-a`'s divergence into `deploy-b` on that approval. The same
   rule holds on the default branch, for a pull request retargeted onto
   it; that part is fixed on its own, ahead of this design.
4. **Behind and conflicts.** It is behind when the base's tip isn't in
   its head; the update is GitHub's update-branch, which merges the
   pull request's own base. A conflict with the base goes back to the
   author with `CONFLICT_REASON`, naming the base.
5. **Already landed.** A head already in its base's tip is skipped as
   landed (`LANDED_REASON`, naming the base).
6. **The build check, CI and gates** are judged on the head as today.
   A gate's `{base}` placeholder is the listed base's tip, where it is
   the default branch's today (so the default gate,
   `forge-commit-identity {base}..{head}`, reads the pull request's own
   commits). A gate that reads the default branch itself, not through
   `{base}`, still does: `forge-closing-keywords`'s default range
   starts at `default_branch`, so on a listed base it also reads the
   base's divergence. That can refuse more, never less. No gate is
   given the default branch's tip on purpose.
7. **It merges into its base** with the project's merge method, and
   is never retargeted.
8. **The default branch's red tip** (`main_red`) neither holds these
   pull requests nor puts them first. Red-tip tracking stays on the
   default branch.

The queue is one queue, in today's order. A merge into one base does
not make the pull requests on another base, or on the default branch,
behind.

`next.json` and the flow page give each entry's base when it isn't
the default branch. Held reasons and hand-backs name the base where
they name the default branch today.

### forge-pr-check

forge-pr-check builds a pull request's head as it is (`prepare`
checks the head out, whatever its base), so a project with a build
check needs no change to have heads on a listed base checked. What
reads the default branch:

- **`checks.merge_default`** (designs/0007) builds the head merged
  with the default branch's tip, which is wrong for a listed base. The
  configuration check refuses it alongside `merge.bases` in v1.
- **The carried verdict** (a head that only merges in a commit already
  in the default branch keeps its parent's verdict) still asks whether
  the merged-in parent is in the default branch. A merge of a listed
  base usually isn't, so that head is run, not carried. That is slower
  but not looser, and it needs no change.
- **Changed paths** (`git_changed_paths`, `tree_changes`) diff the
  head against its merge base with the default branch. For a head on
  a listed base, that is its own change plus the base's divergence: a
  superset. Instances scoped by path, and steps skipped by their
  traced paths, may run more than they need, never less. v1 leaves
  them as they are; a later amendment can diff against the base.
- Everything else (reviewed heads, armed labels, cache faults, the
  early label) is per head.

forge-pr-check needs no code change in v1. The refusal of
`merge_default` is in the shared configuration check.

## Tests

- Config: `merge.bases` with each refused setting is a problem; alone
  it is valid; non-list or non-string entries are problems.
- `eligible`: a pull request on a listed base isn't held for its base;
  on an unlisted one it is, as today; one whose base is another open
  pull request's head is stacked even with `"*"`; hold labels and
  `Blocked-by:` still hold it.
- `decide` with a listed base: behind gives UPDATE; a conflict with the
  base goes back to the author naming it; a head already in the base
  is skipped; an approval at an older head covers a clean merge of
  the base, but not a merge of the base that carries a change of its
  own, nor a merge of the default branch; green merges.
- Change of base: a pull request approved on one listed base and
  retargeted to another goes back to the reviewer, naming both; so does
  one retargeted from a listed base onto the default branch; an
  approval given after the retarget counts.
- Gates: `{base}` is the listed base's tip.
- Tick: a pull request on a listed base merges into it and isn't
  retargeted; a red default branch doesn't hold it.
- Config: `merge.bases` with `checks.merge_default` is a problem.
- forge-pr-check: a head on a listed base, built as it is, posts its
  verdict as any other.
- `make replay-compare` shows no change with `merge.bases` unset.

## Docs

`docs/config.md`: the `merge.bases` row and the refused combinations,
`checks.merge_default` among them, and that a listed base should be
protected as the default branch is: with `"*"` and protection on only
some branches, the Merger would merge into a branch anyone with push
access can rewrite. `docs/tools/forge-merger.md`: a paragraph on
long-lived bases, the change-of-base rule among it.
