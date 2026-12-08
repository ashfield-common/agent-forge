# Everything a change must pass. Standard library Python only.
PYTHON ?= python3

.PHONY: all test check-neutral replay-compare
all: test check-neutral

# The tests, one per worker process, in parallel (tools/run-tests,
# agent-forge #804): JOBS workers, default $CHECK_CPUS or every CPU.
# JOBS=1 runs them in one process, in order.
JOBS ?=
test:
	$(PYTHON) -W error::ResourceWarning tools/run-tests $(if $(JOBS),-j $(JOBS))

check-neutral:
	tools/check-neutral

# The library's days replayed at two versions, as a Markdown table
# (docs/merger-sim.md). DAYS: library kinds or trace files.
BEFORE ?= origin/main
AFTER ?= .
DAYS ?= ordinary heavy bad
replay-compare:
	$(PYTHON) -m tests.merger_compare --before $(BEFORE) --after $(AFTER) \
		$(foreach d,$(DAYS),--day $(d))
