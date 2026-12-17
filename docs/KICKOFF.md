# Proving Ground: kickoff package

Everything needed to start building Proving Ground in Claude Code.

| Path | What it is |
|---|---|
| `CLAUDE.md` | Rules and first tasks; Claude Code reads it automatically |
| `docs/BUILD_PLAN.md` | Scope, milestones M0–M7, exit tests, test pyramid |
| `docs/report-mocks/index.html` | Static report mocks (sample data); open in a browser and click through |
| `docs/PRFAQ_Proving_Ground_v5.md` / `.pdf` | Product intent, test battery, corner cases and milestones |
| `prompt/BOOTSTRAP.draft.md` | Draft of the prompt customers paste; to be tested against fixture repos |

## Getting started
1. Create a new repo `proving-ground` and copy this folder's contents into its root.
2. Open it in Claude Code and ask: "Read CLAUDE.md and docs/BUILD_PLAN.md, then plan milestone M2."
3. Milestones M0 and M1 need the API and agents teams (Pipecat services, the limits page, vendor keys, gate experiments); run them in parallel.

The report mocks load the Inter and JetBrains Mono fonts from Google Fonts; offline they fall back to system fonts.
