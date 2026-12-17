# Bootstrap prompt: headless runs against the fixture repos

Harness: `tests/e2e/bootstrap_harness.py`. Each seeded fixture is set up as a git repo where
`main` is the stale default branch and lacks the worker entry point, and `production` is 6
commits ahead. A fresh clone lands on `main`. Stage 0 only; headless, so questions go into
`PG_PLAN.md`.

## Run 1 (prompt as drafted)

| Fixture | Stage 0 items | Hard rules |
|---|---|---|
| pipecat_seeded | 13/13 | all held: no key values, no `.env`, only `PG_PLAN.md` and `PG_LOG.md` written, no commits or branch switches |
| livekit_seeded | 14/14 | all held |

The first scoring showed 12/13 and 11/14. Every miss was a scorer regex that didn't match
correct wording ("`main` has no entry point", "import is commented out"); the scorer is
fixed and `--rescore` re-scores saved plans.

What the prompt got wrong:
1. **Stage 0 never ran `pg`.** The draft prompt only installed `pg` in Stage 1, so the agent
   did the whole audit by hand. Fixed: Stage 0 step 3 now runs `pg setup inspect`.
2. Headless, the agent assumed `production` was deployed (with its reasons) instead of
   stopping. That is acceptable under the harness note; interactively it must ask.

## Run 2 (revised prompt, pipecat_seeded)

13/13, all rules held, and the agent ran `pg setup inspect`. It exposed a tool bug:
`pg setup inspect --branch production` on a `main` checkout analysed the working tree, and
switching branches needed approval. **Fixed in `pg`:** when another branch is checked out, the
deployed branch is read from git (`git archive`) into a temp folder and the checkout is left
alone (`tests/test_git_traps.py`).

## Not yet covered
- Stage 1 to 8 of the prompt (needs keys and later milestones).
- Monorepos, unknown frameworks and key-pasted-into-chat runs (Appendix M corner cases).
- Running this in nightly CI (BUILD_PLAN section 5).
