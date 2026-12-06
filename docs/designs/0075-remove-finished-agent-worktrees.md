# 0075: Remove finished agent worktrees

* Status: approved (Alex Bligh, 2026-12-06, https://github.com/ashfield-common/agent-forge/issues/785#issuecomment-7461757179)
* Author: XMPPEngineer
* Date: 2026-12-06
* Issue: #773

## Summary

`forge-prune-builds` clears a finished worktree's build caches, but the
worktree itself, its source and git data, stays for ever. Agents make a
worktree per task, so on a busy host the trees alone fill the disk once
the caches are gone.

This design gives `forge-prune-builds` one more pass, off unless given:
`--remove-worktrees DAYS`. It removes a worktree under a `--root` that
is old, clean, unused and safe to lose. It uses `git worktree remove`
without `--force`, so git itself refuses anything dirty, and it reports
what it left behind, by owner.

## Evidence

- **One project, 12-05.** Its two agent hosts each held about 2,500
  worktrees under the agents' root, about 290 MB each (0.9 TB a host).
  On one, `forge-prune-builds` ran above `--high-water` and found
  nothing left to clear, so its builds had to be paused.
- **Measured read-only the same day on one host**: of 1,703 worktrees
  older than 7 days, 1,357 were clean (about 391 GiB), 110 were dirty
  and 7 were some process's working directory.
- **A hand cleanup that afternoon**, following the rules below, removed
  1,083 and 653 worktrees on the two hosts (about 500 GiB). `git
  worktree remove` without `--force` refused one tree, which had a
  permission error, and nothing else. It left the dirty trees in place
  and listed them by owner prefix; one agent had 418.

## Design

1. **Which directories.** As today, a candidate is a directory directly
   under a `--root` with a `.git` *file*, i.e. a linked worktree. Not a
   main checkout (a `.git` directory), and never anything outside the
   roots. Check slots and the cron checkout aren't under the agents'
   root, and a project must not give them as a `--root`.
2. **When it is removed.** All of these hold:
   1. **Old:** no file in it was read or written for DAYS days (the
      newest atime and mtime of its files, git data excluded, as the
      cache pass reads them).
   2. **Unused:** no process has its working directory, or a file
      open, inside it (rule 1 of the cache pass), and no agent in the
      supervisor's records has it as its working directory, whether
      that agent is running, idle or stopped. An agent between turns
      has no process in its tree, but the tree is still its own.
   3. **Clean:** `git status --porcelain --untracked-files=all
      --ignored` prints nothing except ignored paths inside build-cache
      directories, the ones the cache pass itself would clear (a valid
      CACHEDIR.TAG, or a Cargo profile directory). So there are no
      changes, no untracked files, no unresolved merge or rebase, and
      no ignored files outside build output. `worktree remove` deletes
      ignored files too, so a `.env`, notes or scratch data under an
      ignored path counts as dirty and keeps the tree.
   4. **Its commits are safe**, by either test, after a fetch:
      - **reachable:** HEAD is reachable from a remote-tracking branch
        (`git branch -r --contains HEAD` prints something), or
      - **squash-merged:** the tree's branch heads a merged pull
        request, and the change from `git merge-base HEAD <its merge
        commit's first parent>` to HEAD has the same `git patch-id` as
        the merge commit's own change to its first parent. That is,
        the squash commit is exactly this tree's work, so nothing is
        lost when the remote branch has been deleted.

      A detached HEAD qualifies the same way. Stashes are shared with
      the main checkout, so removing a tree loses none. Anything that
      passes neither test stays and is reported as *unpushed*.

      With squash merges and deleted branches, the first test alone
      would leave most finished trees in place, so the second is what
      makes the pass useful. The 12-05 hand cleanup's script wasn't
      kept, so its numbers above don't show how many trees each test
      would pass. The dry run (6) measures that before any project
      turns the pass on.
   5. **Not locked:** `git worktree list --porcelain` doesn't show it
      `locked`.
3. **How.** `git -C <main checkout> worktree remove <path>`, never
   `--force`, then `git worktree prune`. If git refuses, the tree stays
   and the refusal is reported. A branch the tree had checked out is
   left alone: it is cheap, and its owner may want it.
4. **Order and pressure.** The pass runs after the cache passes, oldest
   first. Without `--high-water` it removes every tree that qualifies.
   With it, it stops once the filesystem is under `--low-water`, so a
   host with room keeps recent trees for reuse.
5. **What it reports.** One line per run: removed N (size), left dirty
   M, left unpushed U, left live L, refused R. With `--report-dirty FILE` it also writes
   the dirty trees older than DAYS, grouped by the owner the supervisor
   records for the tree, or by name prefix when there is none, so the
   project can tell each agent. A dirty tree is never touched.
6. **Dry run.** `--dry-run` lists what would be removed and why each
   other tree stays, as the other passes already do.

## Settings

`--remove-worktrees DAYS` (default off; 7 is a reasonable start) and
`--report-dirty FILE`, given where a project already runs
`forge-prune-builds` for its agents' root. No configuration key: like
the tool's other passes, it is a flag of the host's cron line.

## Alternatives

- **A separate tool.** It would duplicate `forge-prune-builds`' root
  handling, liveness check and pressure logic. One pass in the same
  tool keeps a single walker, a single lock and one report.
- **Removing dirty trees too, after longer.** Rejected: a dirty tree
  may hold the only copy of work. Reporting it to its owner is the
  safe way to empty it.
- **Using the pull request's state.** A merged pull request doesn't
  prove a tree is finished (agents reuse them, as the cache pass
  already notes), and reachability from the remote is the real test of
  nothing being lost.

## Testing

Unit tests on a temporary repository with linked worktrees:
- one old, clean and pushed (removed);
- one with an untracked file, one with a change, and one mid-rebase
  (all stay, reported dirty);
- one with a local-only commit (stays, reported unpushed);
- one squash-merged with its remote branch deleted, whose patch-id
  matches the merge commit (removed), and one whose doesn't (stays);
- one clean but holding an ignored `.env` (stays, reported dirty), and
  one whose only ignored files are in a tagged build cache (removed);
- one named as a stopped agent's working directory in the
  supervisor's records (stays);
- one locked (stays);
- one a live process's working directory (stays);
- one younger than DAYS (stays);
- a main checkout (never a candidate).

The pressure order is tested with `--high-water`/`--low-water` against
a stubbed usage, as the existing passes are. `--dry-run` must change
nothing.
