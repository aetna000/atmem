# Repository instructions for coding agents

## AtMem engine changes

Follow the Rust development direction in [CONTRIBUTING.md](CONTRIBUTING.md). Implement new feature logic in Rust. Maintain the existing Python interfaces and use Python bindings for native features. Existing installations start in Classic mode.

## Release completion rule

For a coordinated AtFlows + AtMem + AtMem.ai release, follow
`docs/release-coordination.md` as well as the package-specific rules below.
Treat the three publication states separately: package release, website PR
merged, and live website deployed. The release lead owns the checks and
handoffs, but must not merge the private website PR on the owner's behalf.

A request to **prepare** a release authorizes version and documentation changes
only. A request to **create**, **publish**, or **make** a release is not complete
after pushing a branch or changing `pyproject.toml`.

For every release created by an agent:

1. Set one explicit release version in every package and installer constant
   that participates in the release. Keep the AtMem, AtBot, and OpenClaw bridge
   compatibility pins aligned.
2. Add `docs/releases/v<VERSION>.md` before tagging. The note must explain the
   user-visible change, exact install/upgrade commands, migration or opt-in
   behavior, compatibility, and honest limitations.
3. Run the applicable Python, companion, OpenClaw, build, metadata, and
   installed-artifact gates. Do not tag a failing or dirty commit.
   Update `docs/website/manifest.json` to the release version, review affected
   public guides and examples, and run `python scripts/check_website_docs.py`.
   Official website documentation is a release deliverable: prepare a separate
   owner-reviewed source-pin refresh in the private website repository. Only its
   `main` may publish to Firebase; do not self-merge or claim docs are live before
   production verification. Record pending website publication explicitly.
4. Commit and push the release changes before creating tags.
5. When AtBot changes, create and push the annotated
   `atbot-v<ATBOT_VERSION>` tag first. Wait for `publish-atmem-atbot` to succeed
   and verify the companion version exists on PyPI.
6. Create the annotated `v<VERSION>` tag on the exact reviewed commit and push
   it. Never move or overwrite a published tag.
7. Wait for the `publish` workflow to finish. Verify the GitHub release
   (stable or prerelease as applicable),
   AtMem PyPI version, and matching OpenClaw npm bridge rather than assuming a
   pushed tag produced them.
8. Report the branch, commit, tags, workflow result, release URL, and package
   versions. Clearly distinguish “release candidate pushed” from “release
   published.”

If credentials, protected-environment approval, or a failed external workflow
prevents completion, stop and report that exact blocker. Do not claim the
release exists merely because its source commit is in the repository.

## DolphinBench restart and launch prerequisites

Before preparing, optimizing, resuming, or launching another DolphinBench run,
read `docs/benchmarks/dolphin-lessons-and-readiness.md`, the linked audit evidence,
and the execution-readiness Spec Kit spec, plan, tasks, and launch checklist.
These repository artifacts are the durable source of truth; do not rely on
Codex context, cache, temporary files, or a remembered GO decision.

If this checkout predates those files, recover them from Git branch
`research/dolphin-execution-audit-20261025` (or its `origin/` tracking ref), starting
with `git show research/dolphin-execution-audit-20261025:docs/benchmarks/dolphin-lessons-and-readiness.md`.
Do not infer that a different active `.specify/feature.json` supersedes the
benchmark prerequisites.

Keep the original 390/600 result and the 83 untraced/zero-check,
84 traced/zero-check, and 43 traced/partial failure cohorts distinct.
First qualify execution with memory held fixed. Preserve OS/credential isolation;
use simulated app tools rather than real Notes, GitHub, or Google accounts.
Do not launch a full scored campaign until the readiness tasks and fresh,
identity-bound qualification receipts pass. A documented checklist is not an
implemented launch guard: verify that the actual entry point enforces it.

## Lesson from the failed learning work

The agent mishandled the learning effort: it spent excessive time, disk space,
and tokens on repeated development runs and code that did not demonstrate a
reliable improvement over native behavior. This was a failure, not an
achievement. Never repeat this pattern: establish the real user outcome and
native baseline first; run a small, controlled, cost-bounded test before
expanding; stop and reassess approaches that add cost without measured benefit;
track and clean up temporary artifacts; and report failures, uncertainty, and
resource use plainly. Never present memory retrieval, lesson exposure, a
model-generated score, or repeated runs as proof that an agent learned.
