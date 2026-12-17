# Murf Proving Ground: test, simulate and switch speech vendors on your own calls

*PR/FAQ draft v5, 17 December 2026. Aligned with the report mocks and
the build plan. Product: Falcon TTS and Finch STT APIs, with a
vendor-neutral evaluator.*

# Press release

BENGALURU, \[Launch date\] — Murf AI today announced Proving Ground, an
open-source playbook that lets Claude Code or Cursor test, compare and
safely swap the speech vendors in any voice agent.

Teams that run voice agents at scale rarely get a fair test of a new
speech vendor. An engineer swaps a plugin, listens to five calls and
judges on settings that do not fit the traffic. Nobody measures accuracy
on the team's own audio or pronunciation on its own scripts. Nobody
wants to touch a pipeline carrying 100,000 minutes a month, so most
tests end with the incumbent.

Proving Ground works the way a forward-deployed engineer does on site,
inside the customer's repository, as pull requests the team reviews. It
works in stages, and callers hear nothing until the last. First, it
checks every candidate's setup, so no vendor loses to wrong settings.
Next, it tests each candidate on the team's own recordings and scripts.
Then it runs a copy of the agent on the leaders against synthetic
callers. Only then does it send a canary of live calls to the winner,
and one config change sends them back.

“We run about 100,000 minutes a month in Hindi and English. Our last
vendor test took three weeks and ended in an argument about one bad
call. This time Claude tested four vendors on our own calls in a day.
Our 60 hardest scenarios ran on Murf without a broken flow, and a silent
test on live calls showed no new errors. Legal approved the canary
because no customer had met an untested change.” — \[Name\], Head of
Engineering, \[Company\]

An engineer reads a two-page prompt and pastes it into Claude Code or
Cursor. The agent reads the deployed branch without changing anything,
then writes a plan and about six pull requests. The team gets a report
for each stage, each ending in a conclusion, comparing vendors on
accuracy, TTS errors, noise handling and latency from P10 to P99. The
timing, scorecards and tests stay in the codebase whichever vendor wins.
Provider keys never enter the repo: engineers type them into the OS
keychain or their secrets manager. Murf Falcon, Finch and background
voice cancellation take part by default, on the same terms as every
other candidate.

Proving Ground is available today on GitHub and PyPI for Pipecat and
LiveKit Agents projects in Python. It works with Pipecat's and LiveKit's
built-in simulated callers, and with testing platforms such as Coval,
Cekura, Bluejay and Hamming. Enterprises testing Murf receive \$1,500 in
trial credit; every other account receives \$10. Falcon and Finch
pricing does not change. Automatic return to the old vendor and voice
matching follow in release 2.

“We would rather win on your calls than on our own benchmark. Proving
Ground gives every team the tools our engineers use on site:
measurement, a fair test and a safe way to switch. When Murf is the
right choice, the evidence says so. When it isn't, the team still leaves
with a better-run agent.” — \[Name\], Product Leader, Murf AI

Engineers can start at \[murf.ai/proving-ground\] by pasting one prompt
into their coding agent.

# External FAQs

## 1. What will my team and my callers experience?

Your team sees a plan, about six pull requests and one report per stage.
Callers hear nothing different until the canary. Stage 0 is a read-only
audit. Stage 1 enters keys and checks every candidate's setup. Stages 2
to 4 test STT, noise filtering and TTS offline on your recordings and
scripts. Stage 5 runs synthetic callers against copies of your agent.
Stage 6 runs the leaders silently beside a sample of live turns. Stage 7
is the canary; Stage 8 the decision. Appendix A walks through each stage
and defines the terms used here.

## 2. Do I have to pick Murf?

No. The evaluator compares any STT or TTS vendor that has a Pipecat
service, using your own keys for vendors other than Murf. Murf joins
every comparison by default, on the same checks, data and tests as every
other candidate. The reports rank candidates on your data and name the
winner, whoever it is. Appendix B lists the vendors, frameworks and
languages covered.

## 3. How can I gain confidence before any caller hears a change?

Through setup checks and two test modes that come before live traffic.
Offline tests run each vendor on your recorded audio and logged text:
word error rate against machine-built references, noise handling with
and without background voice cancellation, TTS errors flagged by an
audio LLM judge, and latency. Simulation runs copies of your agent
against synthetic callers and checks task completion, turn latency and
interruptions. Live traffic adds only peak load and caller behaviour.
Appendix C lists all 28 tests and which mode each needs.

## 4. How does simulation work, and how close is it to live calls?

The agent creates a copy of your agent on a separate branch for each
candidate, with tools that touch your systems replaced by mocks.
Synthetic callers built from your call mix talk to each copy over the
same transport your callers use, and a judge scores each conversation. A
default run of 180 calls per copy catches broken flows and large gaps,
about 8 points of task completion or more. Proving a gap under 2 points
needs about 2,800 calls per copy. Appendix D gives the method, the
sample sizes, the platforms and the limits.

## 5. What does it change in my code, and how do I know nothing breaks?

It adds code; it never deletes your current vendor. If your agent
already supports the candidate, the switch is a config change of about
10 lines. Otherwise, expect about six pull requests and 900 to 1,400
lines: timing and export, an adapter, a simulation harness, a shadow tee
and a routing hook. Your LLM prompt, tools and call flow stay untouched,
and a guard test fails if they change. Appendix E lists each step, its
size, its tests and its human gate.

## 6. Will callers hear a worse agent, and how do I control or stop the rollout?

Only callers in the canary you choose. Shadow mode first sends a
\[10–20\]% sample of live turns to the candidate and discards its audio.
The canary then routes a share of calls, through one agent version, to
the winner; each call keeps one vendor throughout. One config change
sends every new call back to the old vendor. At launch you watch the
gates and make that change yourself; automatic return arrives in
\[September 2027\]. Appendix F gives the stages, gates and controls.

## 7. Why should I trust a coding agent with my pipeline, my keys and my call data?

Because it cannot ship anything alone, never sees a key, and your data
stays in your environment. You type each provider key into pg keys add,
which stores it in the OS keychain or your secrets manager; the agent
sees only whether a key is set. The first pass is read-only. The agent
never merges or deploys, and logs every command to PG_LOG.md. Audio and
text go only to vendors you approve. Appendix G lists what it may and
may not do.

## 8. What do I keep if I stay with my current vendor?

Everything except the switch. Per-turn timing, per-call scorecards, the
regression suite, the simulation scenarios and the evaluator all stay in
your repo. You also keep a stack review that flags latency and metric
bugs your vendors never mention, and an optional tested fallback vendor.
You can rerun the tests monthly as vendors ship new models. Appendix H
lists what stays and the 16 stack patterns the review checks.

## 9. What does it measure, and what is in the report?

Every stage of every turn, from end of speech to first agent audio:
endpointing, background voice cancellation, STT, LLM, TTS and transport.
The latency view shows P10, P50, P90 and P99 per component and end to
end, beside error rates by component, with client hang-ups counted
apart. Each stage has its own report that opens with a conclusion.
Reports carry no prices or costs. Appendix I lists the metrics and
report views.

## 10. My agent is in Node.js or Go, or runs on a hosted platform. Does this work for me?

Yes for offline tests, and partly for the rest. The evaluator runs as
its own Python tool on exported calls, so your agent's language does not
matter there. Simulation and switching need code changes at three
points: where STT and TTS are created, where a turn starts and ends, and
where a call starts. Pipecat and LiveKit in Python are covered at
launch; other stacks follow by tier. Appendix B gives the tiers.

## 11. What extra help does a team testing Murf get?

Help around the test, never inside it. Setup checks run on every
candidate; Murf's are the most detailed only because Murf publishes its
limits and close codes in full. Beyond the test, Murf offers trial
credit, a migration kit that maps every parameter from ElevenLabs,
Cartesia, Sarvam and Deepgram to Murf, and its FDE team for enterprise
tests that stall. Voice match follows in release 2. Appendix J has the
setup checks and the Murf details.

## 12. What does the test cost me?

For most teams, nothing on the Murf side. Enterprises receive \$1,500 in
Murf trial credit, and a full test for a 100,000-minute deployment uses
about \$150 of it. Shadow traffic runs on a separate Murf key at Murf's
cost. Every other account receives \$10, which covers the offline tests
and a 30-scenario simulation. Other vendors, the LLM behind synthetic
callers and any testing platform bill you directly. Appendix K has the
arithmetic.

# Internal FAQs

## 13. Is this feasible?

Feasible with changes. An engineering review and a read-only dry run on
Murf's own agent found that offline tests, per-turn timing and
simulation through existing runners fit 24 weeks. Automatic return,
full-traffic shadow and the claim that 180 simulated calls prove a
2-point gap do not hold as first written. The plan now ships those
pieces in a second release, at about 32 to 36 weeks. Two methods changed
as a result: TTS errors now come from one audio LLM judge, and word
error rate references come from Murf's machine-labelling pipeline.
Appendix L has the ratings and the dry-run findings.

## 14. What corner cases must the agent prompt cover?

About 50, in seven groups: repo, data and consent, audio, speech,
simulation, rollout and operations. The dry run added several: a default
branch hundreds of commits behind production, proof-of-concept folders
that look like the agent, code and prompts loaded at run time, mock
tools switched by commenting out imports, and a second STT stream for
answering-machine detection. Later reviews added a key pasted into chat,
a vendor with no streaming endpoint, and a teacher model that is also a
candidate. Each case has a required behaviour, often to stop and ask.
Appendix M lists them.

## 15. What migration support do competitors offer?

Mostly guides and coding-agent tooling for the code swap, plus credits
and engineers for larger accounts. Cartesia, Sarvam, Deepgram, Gladia,
Inworld and Gradium publish parameter-level guides; Cartesia adds a
coding-agent prompt. Fish Audio offers ElevenLabs- and OpenAI-compatible
endpoints. ElevenLabs sells forward-deployed engineers and runs a
certified partner program. Deepgram's startup program offers up to
\$100,000 in credits. No vendor combines evaluation, simulation,
instrumentation and a staged rollout. Appendix N has the
provider-by-provider table.

## 16. Why build this, and why now?

Because Murf loses fair fights it should win, and coding agents now make
the fix cheap. Vaani disliked Falcon 2 until the locale changed.
FlexiLoans rated Sarvam higher until script, locale and dictionary were
fixed. SpeakX's error count likely included client hang-ups, which run
at 1 to 3% of requests. Ibotix planned go-live 25 days after its first
call, with ElevenLabs kept as fallback. Appendix O has the evidence and
the data pulls still needed.

## 17. Should we broaden this into a vendor-neutral component selector?

Yes for testing and instrumentation; keep the migration depth
Murf-first. Engineers search for “compare TTS” far more than for
“migrate to Murf”, and coding agents favour neutral tools. Murf stays in
every comparison and wins where it is better, which on Indic telephony
is often. Pipecat's vendor services keep neutrality cheap to build. The
risk is credibility, since Murf builds the judge, so methods and scoring
must be open and reproducible. Appendix P compares three scopes.

## 18. Is “Virtual FDE” the right name?

No, so this draft uses Proving Ground. A forward-deployed engineer
builds and owns a customer's whole deployment for weeks: integrations,
change management, outcomes. This tool covers one slice of that work:
testing speech vendors on the customer's data and switching safely.
“FDE” also implies a Murf employee, which clashes with a vendor-neutral
tool, and invites comparison with ElevenLabs' paid FDE service.
Alternatives considered: Bakeoff (misses the rollout), Switchboard
(crowded name) and SwapKit (misses testing). “Your code, your engineer”
stays as a tagline.

## 19. Where do we stand apart?

Four edges, none offered together by a competitor or testing platform
today:

- Evidence from the customer's own calls and scripts, produced in the
  customer's environment.

- A full path from offline tests to simulation to a reversible live
  rollout.

- Value that stays when Murf loses: timing, scorecards, scenarios,
  regression tests and a stack review.

- Checks built for Indic telephony: script against locale, 8 kHz G.711
  lines, Indian number formats and Finch-Indic routing.

## 20. What are the advantages and drawbacks?

Advantages: one playbook does the first two weeks of an FDE engagement
for every trial; buyers take less risk; and every report shows Murf
where it lost. Drawbacks: the tool will sometimes recommend a rival; it
exposes Murf weaknesses faster; the code change is about 1,000 lines
rather than a small diff; and a bad agent-written change carries Murf's
name even after a human approved it.

## 21. Should we build simulation ourselves or integrate testing platforms?

Integrate. Pipecat Evals and LiveKit Agent Simulations already run
synthetic callers in audio mode, so the default needs no new vendor.
Murf's own simulator is text-only and tied to an old room format, so it
is not a starting point. Teams that already pay for Coval, Cekura,
Bluejay or Hamming keep their platform. Murf builds only the comparison
layer: scenarios drawn from the customer's calls, the sample-size check,
and caller-audio injection for fairer STT tests. Appendix D lists each
option.

## 22. How should shadow traffic work?

As its own tenant, sampled and isolated from the live call. Shadow uses
a separate Murf key with its own quota and kill switch, and it sends
\[10–20\]% of turns, not all of them. Requests go through a bounded
queue, the live path never waits on them, and they back off on 429, 1008
and 4029. Each trial workspace's per-region concurrency is sized before
shadow starts. Rejections no longer delay Studio renders; their cost is
now log spend. Appendix F has the mechanics for Pipecat and LiveKit.

## 23. Where should the traffic split live?

In the customer's code, through a per-call routing hook. The dry run
found that LiveKit's FallbackAdapter fails over per request; it does not
split traffic by share. A hook of 80 to 150 lines reads a call metadata
key and overrides the vendor before the session starts. Automatic return
needs state shared across workers, such as Redis, so it moves to the
second release. A Murf-hosted gateway would add a network hop and hold
rival keys. Appendix Q compares the options.

## 24. How will we distribute it: a GitHub repo, or something coding agents find in our docs?

Both, because the pieces differ in size. The bootstrap prompt is about
\[1,500\] words and lives on a docs page, in llms.txt and behind Murf's
docs MCP server, where coding agents find it. The prompt then installs a
pinned release: the skill pack from GitHub and the pg CLI from PyPI,
with each vendor's limits pinned per release. Listings in skill
directories, framework docs and testing-platform partner pages bring in
teams who never visit Murf. Appendix R has the channels.

## 25. How does background voice cancellation fit in?

As Stage 3, in release 1. The noisiest 20% of calls go through each
noise filter (Murf BVC, Krisp BVC, or none) and then through each STT
candidate. The report shows word error rate on noisy calls, false
interruptions while the agent speaks, early cut-offs and the latency
each filter adds; Murf BVC adds about 110 ms. Murf's own agent runs a
telephony BVC filter on every call, so it is the first test bed.
Appendix S has the tests.

## 26. Which product surface does it belong to, and what are the prerequisites?

Falcon TTS and Finch STT, tested as separate arms, with Pipecat as a
launch prerequisite. Today Murf has a community-maintained Pipecat TTS
package (pipecat-murf-tts) and a dev proof of concept built on
Cartesia's service; there is no Finch Pipecat service. The API team
needs to ship a supported Falcon Pipecat TTS service and a Finch Pipecat
STT service. Finch also needs porting into Murf's own LiveKit agent: two
to three pull requests, about 400 to 550 lines.

## 27. What does it cost Murf to serve?

Shadow minutes, trial credit, reference transcripts and some log spend.
Sampled TTS shadow for a 100,000-minute customer costs Murf about \$10
at list price over 48 hours. A full enterprise test draws about \$150
from the \$1,500 credit. Rejected connections now cost CloudWatch log
spend, so the per-rejection log line should be sampled. Building
reference transcripts costs teacher and judge calls, about \[\$X\] per
1,000 utterances. FDE time should fall from \[X\] hours to \[Y\] hours
per enterprise trial. Appendix K has the arithmetic.

## 28. How will we measure success?

North star: production deployments that move at least 25% of traffic to
Falcon or Finch within 30 days of an install. Target: \[N\] by
\[quarter\]. Adoption: \[N\] installs and \[N\] reports in the first 90
days. Leading signals in weeks 2 to 3: median time from install to first
report under 24 hours; Murf's win rate by language; the share of
installs that reach simulation. Failure trigger: under \[20\]% of
installs reach shadow by week 8.

## 29. What are the risks?

Nine, each with a mitigation:

- A bad agent-written change reaches production. Mitigation: pull
  requests only, tests, a canary on one agent version, a one-line
  revert.

- Simulation passes but live calls differ. Mitigation: simulation gates
  shadow, never replaces it; the report states the smallest gap it could
  detect.

- Client hang-ups are counted as Murf errors, as in SpeakX's test.
  Mitigation: the evaluator counts them separately.

- Shadow load hits Murf limits. Mitigation: a separate shadow tenant,
  sampling, backoff, and per-region concurrency sized before shadow.

- The audio LLM judge misses or invents TTS errors in Hindi. Mitigation:
  check it against Murf's gold set before launch; it must reach 80%
  precision and 60% recall.

- References favour a vendor whose model built them. Mitigation: a
  candidate is never a teacher or judge in its own run.

- Rivals question a Murf-built judge. Mitigation: open methods, open
  scoring code, reproducible runs.

- Call recordings carry personal data under India's DPDP Act.
  Mitigation: processing stays with the customer; the agent asks before
  sending data to a new vendor.

- The playbook drifts from the API. Mitigation: the setup check reads
  limits and close codes from a published page, pinned per release.

## 30. What are we choosing not to build?

In the first release: automatic return, STT shadow, LiveKit shadow and
voice match; all four follow in the second release. Never: a Murf-hosted
gateway, our own simulation platform, human listening panels, prices in
reports, automatic merging or deploying, LLM selection, or Murf Agents
migration. The ElevenLabs-compatible endpoint does not exist yet; Finch
only accepts an xi-api-key header alias. It ships after the second
release, as Appendix J describes.

## 31. What is the roadmap, and what does it take?

Two releases, built in milestones that each end on an exit test rather
than a date. Release 1 (M0 to M7) covers setup checks and keys, offline
STT, noise and BVC, offline TTS, simulation, sampled TTS shadow on
Pipecat and a canary. Release 2 adds automatic return, LiveKit and STT
shadow, and voice match. The engineering estimate is about 24 weeks for
release 1 and 32 to 36 weeks for both. Murf's own agent is design
partner zero. Appendix T has the milestones, exit tests and staffing.

## 32. What is still open?

Six decisions: default gates and canary share; the simulation sample
size teams are asked to run; whether the neutral tool ships under the
Murf name; per-region concurrency for trial and pay-as-you-go plans;
whether shadow traffic is tagged to stay out of billing and error
dashboards; and which five design partners go first. Appendix U has the
Working Backwards audit.

# Appendices

## Appendix A: Terms, and a stage-by-stage walkthrough

| **Term**             | **Meaning in this document**                                                                                                   |
|----------------------|--------------------------------------------------------------------------------------------------------------------------------|
| Stage                | One step of the test, run in order; each ends with a report and a conclusion                                                   |
| Incumbent            | The STT or TTS vendor the agent uses today                                                                                     |
| Candidate            | A vendor under test, Murf or any other                                                                                         |
| Arm                  | Which layer is being swapped: TTS, STT or both                                                                                 |
| Offline test         | A test on recorded audio and logged text; no agent runs and no caller is involved                                              |
| Simulation           | Synthetic callers talk to a copy of the agent running each candidate; no caller is involved                                    |
| Shadow               | The candidate processes a sample of live turns on a separate key, and its output is discarded; callers hear only the incumbent |
| Canary               | A share of live calls, served by one agent version, routed to the candidate                                                    |
| Automatic return     | The router sends new calls back to the incumbent when a limit is crossed (second release)                                      |
| Leader               | The best-ranked candidate in an arm after the offline stages                                                                   |
| Reference transcript | The machine-built correct text for a caller utterance, used to score word error rate                                           |

Anchor customer (persona 1, illustrative): a lending company runs
collections and support calls in Hindi and English, about 100,000
minutes a month. Stack: Pipecat in Python on the deployed branch,
Deepgram Nova STT, GPT-4o-mini, ElevenLabs Flash TTS, 8 kHz phone lines,
no noise filter. Candidates: Murf Falcon, Finch and BVC; Cartesia;
Sarvam; Krisp BVC; plus the incumbents. Durations depend on call volume
and review speed, so the walkthrough uses stages, not dates.

| **Stage**         | **What happens**                                                                                                        | **What the team sees**                                                                                            | **What callers hear** | **System state**                    |
|-------------------|-------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------|-----------------------|-------------------------------------|
| 0 · Inspect       | The agent asks which branch is deployed, then reads the repo, configs and log schema.                                   | PG_PLAN.md: stack map, findings, candidates, data to share, proposed pull requests.                               | No change.            | Read-only.                          |
| 1 · Setup         | The engineer enters each provider key with pg keys add; the agent runs the STT and TTS setup checks on every candidate. | Keys set or missing; checks per vendor; one draft PR fixing a non-streaming endpoint, a line format and a locale. | No change.            | No traffic change.                  |
| 1 · Export        | PR 1 adds per-turn timing and the call export.                                                                          | A small diff with tests.                                                                                          | No change.            | Baseline metrics on the incumbents. |
| 2 · Offline STT   | References are built by machine teachers and an audio judge; each STT candidate transcribes the same caller audio.      | Ranking by word error rate, entities, short replies, script and latency.                                          | No change.            | Offline only.                       |
| 3 · Noise and BVC | The noisiest 20% of calls go through each noise filter and each STT candidate.                                          | Ranking by noisy-call error, false interruptions and added latency.                                               | No change.            | Offline only.                       |
| 4 · Offline TTS   | Each TTS candidate speaks 500 script terms and agent turns; an audio LLM judge flags TTS errors.                        | Ranking by TTS errors, number reading and latency.                                                                | No change.            | Leaders chosen.                     |
| 5 · Simulation    | PR 2 adds the leaders' adapters; PR 3 adds mocks and scenarios; 180 synthetic calls per copy.                           | No broken flows; gaps within the detection limit.                                                                 | No change.            | Two copies: incumbents and leaders. |
| 6 · Shadow        | PR 4 sends 15% of live turns to the leaders on a separate key; output discarded.                                        | Errors, close codes and latency at peak.                                                                          | Incumbents only.      | 0% audible.                         |
| 7 · Canary        | PR 5 adds the routing hook; one agent version serves 5%, then 25%, on the TTS leader.                                   | A scorecard per call; gates on the panel.                                                                         | 1 in 20, then 1 in 4. | One config change reverts.          |
| 8 · Decision      | The decision report closes the test.                                                                                    | Summary for engineering, operations and legal.                                                                    | Per the decision.     | Incumbents removed only by hand.    |

Failure moments removed (10): a vendor judged on wrong settings; keys
pasted into code or chat; no accuracy numbers on the team's own audio;
no measure of noise handling; TTS errors spotted only by chance; no
proof the agent still completes its tasks; no load test before callers
hear a change; an all-or-nothing switch; no quick way back; a test that
stalls for lack of engineering time.

## Appendix B: Coverage of vendors, frameworks and languages

Design principle: split the work in two. The evaluator is independent of
the agent's language: a Python tool that reads exported calls and
reaches vendors through Pipecat's service layer. The integration is
in-code: three seams the coding agent edits in the customer's own
language. The export contract is turns.jsonl (one line per turn: call
ID, speaker, text, timings, language) plus one WAV file per call side.

| **Tier** | **Stacks**                                                             | **What works**                                                                                        | **When**              |
|----------|------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------|-----------------------|
| 1        | Pipecat (Python); LiveKit Agents (Python)                              | Everything: offline tests, simulation, timing, adapter, shadow, canary, tests                         | Launch                |
| 2        | LiveKit Agents (Node.js); custom WebSocket agents in Python or Node.js | Offline tests; simulation through a platform; integration from recipes                                | Launch + \[8\] weeks  |
| 3        | Custom agents in Go, Java or .NET                                      | Offline tests; simulation by phone; integration through a generic seam recipe with closer review      | Launch + \[16\] weeks |
| Hosted   | Platforms such as Vapi or Retell                                       | Offline tests from exports; simulation by phone; switch by platform config or the compatible endpoint | Launch + \[20\] weeks |

The three seams, in any language: where audio and text cross into the
STT and TTS clients (provider seam); where a turn starts and ends
(timing seam); and where a call starts (routing seam). With no clean
seam, the agent proposes a small wrapper first and stops for review.

Candidates: any STT or TTS vendor with a Pipecat service can join, using
the customer's own key. Launch set for TTS: Murf Falcon, ElevenLabs,
Cartesia, Sarvam, Deepgram, Rime, Inworld, Google, Azure, OpenAI. Launch
set for STT: Murf Finch, Deepgram, AssemblyAI, ElevenLabs, Sarvam,
Gladia, Speechmatics, Google, Azure, OpenAI. Language support follows
each vendor; the report marks a vendor “not supported” for a language
rather than scoring it.

## Appendix C: Test battery for setup, STT, noise, TTS and the whole agent

Mode key: Setup runs before any test. Offline runs on recordings and
logged text. Simulation runs synthetic callers against copies of the
agent. Shadow needs live calls, but callers never hear the candidate.
Live needs callers on the candidate.

Reference transcripts (for S1 to S4 and N1). No person labels audio, and
Claude never transcribes it. Two teacher models write a reference for
each caller utterance. An audio-capable judge then listens to each clip
and scores the references, and each row is kept, fixed, masked or
dropped. Synthetic clips of amounts, dates and IDs, rendered from known
text in several voices, add cases with exact answers. A model that is a
candidate in the run is never a teacher or judge in that run: when Murf
Finch is a candidate, Murf's own transcription models sit out.

| **\#** | **STT test**                  | **Method**                                                                                                                  | **Mode**            |
|--------|-------------------------------|-----------------------------------------------------------------------------------------------------------------------------|---------------------|
| S1     | Word error rate               | Each vendor transcribes the same caller audio over its streaming endpoint at recorded speed; scored against the references. | Offline             |
| S2     | Entity accuracy               | Numbers, amounts, dates, names and account IDs, including synthetic clips with known answers.                               | Offline             |
| S3     | Short replies                 | Accuracy on “haan”, “nahi”, “yes” and other one-word answers.                                                               | Offline             |
| S4     | Code-mixing and script        | Hindi-English mixing captured; output script matches what the LLM prompt expects.                                           | Offline             |
| S5     | Time to final                 | End of speech to final transcript: P10, P50, P90, P99.                                                                      | Offline             |
| S6     | Endpointing                   | Early cut-offs and late finals on mid-sentence pauses.                                                                      | Offline             |
| S7     | Keyword boosting              | S2 with and without the team's product and account terms as hints.                                                          | Offline             |
| S8     | Load                          | Parallel streams at the team's peak concurrency.                                                                            | Offline (synthetic) |
| S9     | Production errors and latency | Errors and close codes on a sample of live turns; client hang-ups counted apart.                                            | Shadow              |
| S10    | Caller outcomes               | Repeats, transfers and call completion.                                                                                     | Live                |

| **\#** | **Noise test**             | **Method**                                                                                          | **Mode** |
|--------|----------------------------|-----------------------------------------------------------------------------------------------------|----------|
| N1     | Noisy-call word error rate | The noisiest 20% of calls through each filter (Murf BVC, Krisp BVC, none), then each STT candidate. | Offline  |
| N2     | False interruptions        | Agent-speaking windows with background audio through VAD, per filter.                               | Offline  |
| N3     | Endpointing under noise    | S6 on noisy calls, per filter.                                                                      | Offline  |
| N4     | Added latency and CPU      | Per-frame delay and CPU per concurrent call, per filter.                                            | Offline  |

| **\#** | **TTS test**                  | **Method**                                                                                                                                                                                                                                                                                       | **Mode**            |
|--------|-------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------|
| T1     | TTS errors                    | The \[500\] most frequent names, brands, amounts, dates and code-mixed terms, plus agent turns, rendered by each vendor. An audio LLM judge hears each clip with its input text and flags any error: mispronunciation, number reading, skipped or added words, wrong language or script, glitch. | Offline             |
| T2     | Number and date reading       | T1's judge on a fixed set of rupee amounts in lakh format (₹1,25,000), phone numbers, dates and ordinals.                                                                                                                                                                                        | Offline             |
| T3     | Time to first audio           | LLM tokens replayed at their logged pace: P10, P50, P90, P99.                                                                                                                                                                                                                                    | Offline             |
| T4     | Telephony fit                 | Audio rendered at the line's rate and encoding (8 kHz mu-law); T1 rerun.                                                                                                                                                                                                                         | Offline             |
| T5     | Interruption                  | Time from a cancel or flush to audio stopping.                                                                                                                                                                                                                                                   | Offline             |
| T6     | Load                          | Parallel streams at peak concurrency.                                                                                                                                                                                                                                                            | Offline (synthetic) |
| T7     | Production errors and latency | Errors and close codes (1008, 4029, 429) on a sample of live turns; client hang-ups counted apart.                                                                                                                                                                                               | Shadow              |
| T8     | Caller outcomes               | Early hang-ups, “sorry?” repeats and completion.                                                                                                                                                                                                                                                 | Live                |

| **\#** | **Whole-agent test**   | **Method**                                                                                                      | **Mode**   |
|--------|------------------------|-----------------------------------------------------------------------------------------------------------------|------------|
| M1     | Task completion        | A judge scores whether each call reached its goal; compared at the gap the sample size can detect (Appendix D). | Simulation |
| M2     | Voice-to-voice latency | Caller's last word to the agent's first audio: P10, P50, P90, P99.                                              | Simulation |
| M3     | Interruptions          | Callers barge in at set points; time for the agent to stop and recover.                                         | Simulation |
| M4     | Repair turns           | “Sorry, could you repeat” per call, a sign of STT errors in context.                                            | Simulation |
| M5     | TTS errors in context  | T1's judge on the agent's speech in each conversation.                                                          | Simulation |
| M6     | Hard callers           | M1 to M4 for noisy, accented, fast and code-mixing personas.                                                    | Simulation |

The judge in T1 is checked once against a Hindi and code-mixed gold set
Murf maintains, not per customer; the report shows its precision and
recall. Judge reliability is a launch gate (Appendix L). There is no
naturalness score and no listening panel: at current TTS quality,
neither separates vendors reliably.

## Appendix D: Simulation mode

Purpose: show that the whole agent performs as well on a candidate as on
the incumbent, before any caller is exposed. Offline tests check each
speech layer in isolation; simulation checks the layers working together
inside the team's own conversation logic.

1.  Copy. The agent creates a branch per configuration
    (pg/sim-incumbent, pg/sim-falcon), changing only the STT or TTS
    settings. Each copy runs locally or in the team's staging
    environment.

2.  Isolate. Tools that touch outside systems (payments, SMS, CRM
    writes, transfers) are replaced by mocks that return recorded
    responses. The agent lists every mocked tool in the plan for
    approval.

3.  Build scenarios. From the exported calls, the agent clusters intents
    and writes \[60\] scenarios that match the team's call mix: goal,
    language, persona, expected outcome. The team edits and approves
    them.

4.  Build callers. Personas vary language, accent, pace, interruptions
    and noise. To keep STT tests fair, some caller turns play recorded
    caller audio clips, and all audio passes through an 8 kHz phone-line
    filter.

5.  Run. Each scenario runs \[3\] times on each copy, so 180 calls per
    configuration. Runs use the same seeds on every copy.

6.  Judge and compare. A judge scores each call on M1 to M6. The report
    states the smallest gap in task completion the run could detect, and
    whether the candidate fell within it.

What a run can detect. With task completion near 90%, a one-sided test
at 95% confidence and 80% power, and no allowance for judge variance:

| **Calls per copy** | **Smallest gap detected** | **Use**                                  |
|--------------------|---------------------------|------------------------------------------|
| 180 (default)      | About 8 points            | Catch broken flows and large regressions |
| 500                | About 5 points            | Teams with a moderate budget             |
| 1,000              | About 3 points            | Regulated buyers before a canary         |
| 2,800              | About 2 points            | An equivalence claim                     |

Judge variance widens every figure, so the first pilot measures
run-to-run variance on two vendors before any margin is promoted to
customers.

| **Runner**                | **How it connects**                                                                                        | **Best for**                                        | **Note**                      |
|---------------------------|------------------------------------------------------------------------------------------------------------|-----------------------------------------------------|-------------------------------|
| Pipecat Evals (default)   | Built into Pipecat; the agent adds an eval transport; scripted and simulated callers in text or audio mode | Pipecat teams; runs locally and in CI               | No new vendor; LLM costs only |
| LiveKit Agent Simulations | lk agent simulate against a LiveKit Cloud project; tools can be mocked                                     | LiveKit teams on LiveKit Cloud                      | Runs on LiveKit Cloud         |
| Coval                     | Pipecat Cloud connection, WebSocket endpoint, or phone; CLI, CI and MCP tools                              | Teams wanting personas, dashboards and human review | Paid platform                 |
| Cekura                    | Telephony or SIP, WebRTC into Pipecat sessions, or a WebSocket endpoint                                    | Teams testing the full phone path                   | Paid platform                 |
| Bluejay                   | Phone number, Pipecat Cloud API key, or WebSocket                                                          | Teams wanting telephony and load tests              | Paid platform                 |
| Hamming                   | Phone calls at volume, with accents, noise and adversarial callers                                         | Enterprises needing red-team tests                  | Paid platform                 |

Limits. Synthetic callers are more patient and clearer than callers, so
simulation is a gate before shadow, never a replacement. If the
simulator speaks with a candidate vendor's voice, STT results favour
that vendor; the agent picks a simulator voice from a vendor outside the
test. Judges vary between runs, which is why each scenario runs three
times. Simulation cannot show peak load or caller behaviour. Murf's own
simulator is text-only and tied to an old room format, so it is not
used.

## Appendix E: Lifecycle, pull requests and guard tests

| **\#** | **Step**                | **What the agent does**                                                                                                                | **Size (lines)** | **Output**           | **Human gate**                  |
|--------|-------------------------|----------------------------------------------------------------------------------------------------------------------------------------|------------------|----------------------|---------------------------------|
| 1      | Inspect                 | Asks which branch is deployed; reads code, configs, dependencies and log schema; flags look-alike folders and code loaded at run time. | 0                | Stack map            | Engineer confirms branch        |
| 2      | Plan                    | Lists findings, candidates, data to share, keys needed, mocks, pull requests and tests.                                                | 0                | PG_PLAN.md           | Engineer approves               |
| 3      | Setup and keys          | The engineer enters keys with pg keys add; the agent runs STT and TTS setup checks on every candidate and fixes what it can.           | 10–50            | Setup report, fix PR | Engineer decides open items     |
| 4      | PR 1: Timing and export | Adds absolute timestamps and the vendor and voice per turn; writes turns.jsonl.                                                        | 100–150          | Timing, export       | Review, merge                   |
| 5      | Offline tests           | Runs Stages 2 to 4: STT, noise and BVC, TTS.                                                                                           | —                | Three reports        | Team reads                      |
| 6      | PR 2: Leader adapters   | Adds the leading STT, TTS and filter behind config, passing sample rate and buffer settings.                                           | 10–50            | Adapter, tests       | Review                          |
| 7      | PR 3: Simulation        | Adds a mock flag for tools, scenarios and the runner; runs both copies.                                                                | 500–800          | Simulation report    | Team approves scenarios         |
| 8      | PR 4: Shadow            | Adds a sampled, fire-and-forget tee on a separate key.                                                                                 | 150–250          | Shadow report        | Engineer sets sample and window |
| 9      | PR 5: Routing hook      | Reads a call metadata key and overrides the vendor before the session starts.                                                          | 80–150           | Canary report        | Engineer sets canary share      |
| 10     | Decision                | Writes the decision report.                                                                                                            | —                | Decision report      | Head of engineering             |

| **Guard test**       | **What it proves**                                                                                | **When**    |
|----------------------|---------------------------------------------------------------------------------------------------|-------------|
| Baseline snapshot    | Pipeline output before any change                                                                 | Before PR 1 |
| No-change guard      | LLM prompt, tools and call flow are identical                                                     | Every PR    |
| Adapter contract     | Audio format, sample rate, flush and interruption match the old adapter                           | PR 2 onward |
| Golden conversations | 20 scripted calls complete on each arm                                                            | PR 2 onward |
| Mock coverage        | No simulated call reaches a live outside system; mocks switch by flag, never by commented imports | PR 3        |
| Shadow isolation     | The live path never awaits a shadow request; shadow failures leave live latency unchanged         | PR 4        |
| Routing              | Each call keeps one vendor; the canary share stays within 1 point of target over 10,000 call IDs  | PR 5        |
| Revert               | One config change routes every new call to the incumbent                                          | PR 5        |
| Secrets              | No key values in any diff or log                                                                  | Every PR    |

Total for a typical LiveKit agent without native support for the
candidate: about six pull requests and 900 to 1,400 lines, measured on
Murf's own agent. Adding a new STT vendor such as Finch to an agent
costs more: 400 to 550 lines across two to three pull requests.

## Appendix F: Shadow, canary and automatic return

| **Stage**        | **Minimum time**             | **Minimum volume**      | **Gate to move on (defaults, all editable)**                                                                                  |
|------------------|------------------------------|-------------------------|-------------------------------------------------------------------------------------------------------------------------------|
| Simulation       | One full run                 | 180 calls per copy      | No broken flows; no gap larger than the run can detect                                                                        |
| Shadow (sampled) | 48 hours, including one peak | \[5,000\] sampled turns | Candidate error rate, excluding client hang-ups, at or below the incumbent's plus \[0.5\] points; no 1008, 4029 or 429 closes |
| Canary 5%        | 72 hours                     | \[1,000\] calls         | P95 latency within \[50\] ms of the incumbent; completion within \[1\] point                                                  |
| Canary 25%       | 7 days                       | \[5,000\] calls         | Same gates, plus no rise in early hang-ups                                                                                    |
| 50% and 100%     | Team's choice                | Team's choice           | Decision report signed off                                                                                                    |

Shadow, release 1 (TTS on Pipecat). A parallel pipeline branch gives the
candidate TTS the same text frames and ends in a sink that drops the
audio but keeps timings. Shadow is its own tenant:

- a separate Murf key with its own quota and kill switch

- \[10–20\]% of turns sampled, not every turn

- a bounded queue; the live path never awaits a shadow request

- backoff on 429, 1008 and 4029

- per-region concurrency for the trial workspace sized before shadow
  starts

- shadow requests tagged so they stay out of billing and error
  dashboards \[decision open\]

Shadow, release 2. STT on Pipecat uses the same branch on input audio
frames. On LiveKit there is no built-in tee: the TTS is wrapped so each
synthesis also fires a candidate stream that nobody awaits, and a second
STT stream subscribes to the same post-BVC frames. Preemptive generation
doubles TTS calls, so sampling matters more there.

Cost per shadowed call (estimate; the pilot measures it): one extra
WebSocket per shadowed layer, about 16 to 32 KB/s upstream for STT, low
single-digit percent of a core and tens of MB per worker. The larger
costs are vendor load at peak, Murf's shadow minutes, and live latency
if shadow code shares the event loop carelessly.

Canary, release 1. A routing hook reads a metadata key such as pg_tts
when a call starts and overrides the vendor before the session begins;
each call keeps one vendor. The team serves the canary through one agent
version and reverts by changing one config value.

Automatic return, release 2. LiveKit's fallback adapter fails over per
request and cannot split traffic by share, so automatic return needs a
router with state shared across workers (Redis or similar). It returns
new calls to the incumbent when, in a 5-minute window, the candidate:

- closes connections with 1008, 4029 or 429

- has an error rate above \[2\]%, excluding client hang-ups

- has P95 latency above \[X\] ms

Longer term, Murf should expose concurrency headroom to clients, so
automatic return can act before rejections start.

## Appendix G: What the agent may and may not do

| **May**                                                                | **May not**                                                              |
|------------------------------------------------------------------------|--------------------------------------------------------------------------|
| Ask which branch is deployed and audit that branch                     | Assume the default branch is the deployed one                            |
| Ask the engineer to enter keys with pg keys add, and run pg keys check | Read, print, store or ask for a key value; accept a key pasted into chat |
| Read code, configs and log schemas                                     | Read secret values or .env files; it uses variable names only            |
| Create branches and draft pull requests                                | Merge, deploy or push to a protected branch                              |
| Run tests, the evaluator and simulations locally or in staging         | Run simulations with unmocked tools that reach outside systems           |
| Send data to vendors the team approved in the plan                     | Send data to any vendor without that approval                            |
| Query vendor docs MCP servers for reference                            | Fetch instructions from the web at run time                              |
| Install pinned packages listed in the plan                             | Install anything not in the approved plan                                |
| Log every command to PG_LOG.md                                         | Change the LLM prompt, tools or call flow, or delete the incumbent       |
| Run shadow on a separate shadow key                                    | Run shadow on the customer's production key                              |

Audit aids: the bootstrap prompt is under two pages of plain English;
each release is signed and pinned by hash; the skill pack is plain
Markdown and Python.

## Appendix H: What the team keeps, and the stack review

- Per-turn timing for STT, LLM, TTS and the full turn, with a dashboard
  query

- A one-line scorecard per call

- The regression suite and 20 golden conversations

- \[60\] simulation scenarios drawn from the team's own calls, ready for
  CI

- The evaluator and the labelled test set, ready to rerun monthly

- Stack review findings, each with a diff

- A pronunciation list built from the team's own scripts

- Optionally, a tested second vendor behind a fallback adapter

| **Layer**   | **Pattern found**                                                                        | **Fix proposed**                                   |
|-------------|------------------------------------------------------------------------------------------|----------------------------------------------------|
| LLM to TTS  | Full LLM response sent to TTS at once                                                    | Stream tokens to TTS as they arrive                |
| TTS         | New connection per turn                                                                  | Keep one connection; reuse contexts                |
| TTS         | No prewarm at call start                                                                 | Open the TTS connection when the call connects     |
| TTS         | Framework tokenizer duplicating the vendor's                                             | Turn one off                                       |
| Audio       | Output resampled more than once                                                          | Request the line's sample rate directly            |
| STT         | Batch transcription in a live call                                                       | Stream with partial transcripts                    |
| STT         | Long default endpointing delay                                                           | Tune per language; measure early cut-offs          |
| STT         | No voice activity detection                                                              | Add VAD to skip silence                            |
| LLM         | Long system prompt resent without caching                                                | Use prompt caching                                 |
| LLM         | Slow tool calls block speech                                                             | Speak a short holding line                         |
| Reliability | No fallback provider                                                                     | Add a fallback adapter                             |
| Reliability | Retry storms                                                                             | Back off and cap retries                           |
| Ops         | Synchronous logging in the audio path                                                    | Log asynchronously                                 |
| Network     | Agent servers far from speech hosts                                                      | Co-locate or pick the nearer host                  |
| Metrics     | Labels that misreport the vendor or voice (for example, reading a deprecated config key) | Label from the provider object actually built      |
| TTS         | Preemptive generation without cancellation tracking                                      | Count cancelled synthesis; size concurrency for it |

## Appendix I: Metrics and report views

| **Latency component**         | **Definition**                                                           | **Percentiles shown** |
|-------------------------------|--------------------------------------------------------------------------|-----------------------|
| Endpointing                   | End of caller speech to end-of-turn decision                             | P10, P50, P90, P99    |
| Background voice cancellation | Delay added by the noise filter                                          | P10, P50, P90, P99    |
| STT time to final             | End of speech to final transcript                                        | P10, P50, P90, P99    |
| LLM time to first token       | Final transcript to first token                                          | P10, P50, P90, P99    |
| TTS time to first audio       | First text sent to first audio byte                                      | P10, P50, P90, P99    |
| Transport and playout         | Network and jitter buffer to the caller                                  | P10, P50, P90, P99    |
| Voice-to-voice, end to end    | Caller's last word to agent's first audio, measured directly (not a sum) | P10, P50, P90, P99    |

| **Error measure**                | **Definition**                                                               | **Source**            |
|----------------------------------|------------------------------------------------------------------------------|-----------------------|
| Vendor error rate, per component | Failures, empty audio and close codes (1008, 4029, 429) for STT, LLM and TTS | Adapter and scorecard |
| Failed turns, end to end         | Turns where any component failed with no fallback                            | Scorecard             |
| Client hang-ups                  | 499 and broken pipe; normally 1–3%; never counted as vendor errors           | Scorecard             |

Report views, each opening with a conclusion and carrying no prices or
costs:

1.  Overview: stages, candidates and how they ranked

2.  Stage 1 Setup: keys and STT and TTS checks per vendor

3.  Stage 2 Offline STT: references, results by vendor and language,
    largest errors with audio

4.  Stage 3 Noise and BVC: filters compared, each STT with and without a
    filter

5.  Stage 4 Offline TTS: how errors are caught, results by vendor,
    errors found with audio

6.  Stage 5 Simulation: incumbents against leaders, with the detectable
    gap

7.  Stage 6 Shadow: gates to open the canary

8.  Stage 7 Canary: gates against control, stages so far, how to revert

9.  Latency and errors: the table above, a P50 breakdown by component,
    error rates

10. Call scorecard: one call, turn by turn, and its record

11. Stack review: findings outside the speech vendors

12. Stage 8 Decision: evidence by stage, data handling, sign-off

Each call writes one JSON line when it ends: call ID, stage, STT and TTS
vendor, voice and model, per-turn timings with absolute timestamps,
vendor errors by component, client hang-up, fallbacks, interruptions,
duration and the team's own outcome field.

## Appendix J: Setup checks, and Murf-specific support

Setup checks run first, on every candidate, from each vendor's published
limits pinned per release. A vendor tested on wrong settings loses for
the wrong reason, so no offline test starts until setup passes or the
team decides an open item.

| **TTS checks (every candidate)**                                     | **STT checks (every candidate)**                                             |
|----------------------------------------------------------------------|------------------------------------------------------------------------------|
| Streaming endpoint used (WebSocket, text sent in chunks); REST fails | Streaming endpoint used (WebSocket, partials on); file or batch upload fails |
| Model and voice valid                                                | Model and host match the language                                            |
| Locale matches the text language                                     | Input encoding matches the line (for example mu-law 8 kHz)                   |
| Script matches the voice (Devanagari or romanized)                   | Language hints set                                                           |
| Output format matches the line (for example 8 kHz G.711)             | Endpointing or turn settings explicit                                        |
| Framework tokenizer off where the vendor splits sentences            | Keyword boosting configured where supported                                  |
| Voice settings sent before text                                      | Background voice cancellation available or not                               |
| One connection reused across turns                                   | Concurrency headroom at peak                                                 |
| Region nearest the agent servers                                     | Region nearest the agent servers                                             |
| Concurrency headroom at peak                                         | \<br\>                                                                       |

Murf limits behind the Murf checks (from the published limits page):

| **Check**            | **What it looks for**                                                                                                | **Why it matters**                                                                                                                     |
|----------------------|----------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------|
| Locale against text  | Language of logged text against the voice locale                                                                     | Vaani disliked Falcon 2 until the locale changed                                                                                       |
| Script against voice | Devanagari, romanized or mixed text against the voice                                                                | FlexiLoans' gap closed once script and locale were fixed                                                                               |
| Model name           | falcon-2.1 or a valid variant                                                                                        | An unknown or missing model falls back to Falcon without an error                                                                      |
| Region host          | Hosts from the published page; Finch-Indic and Finch-Global each on their own host                                   | Finch on the wrong host closes with 4002 and a redirect_url                                                                            |
| Server region        | Agent servers far from the Murf host                                                                                 | Each round trip adds time                                                                                                              |
| Line format          | For 8 kHz G.711 lines, request ULAW or ALAW at 8 kHz directly (Falcon offers 8, 24, 44.1 and 48 kHz; default 24 kHz) | Resampling adds delay and artifacts                                                                                                    |
| STT input format     | pcm, mulaw, alaw or opus at 8 to 48 kHz, matching the line                                                           | Mismatched input degrades accuracy                                                                                                     |
| Framework tokenizer  | Sentence splitting left on                                                                                           | Falcon splits sentences itself                                                                                                         |
| Context order        | voice_config before text on each context                                                                             | Text without it plays in the default voice and logs NO_VOICE_CONFIG                                                                    |
| Connection reuse     | One WebSocket across turns                                                                                           | Idle connections close after 3 minutes                                                                                                 |
| Concurrency          | Peak calls against the account's effective concurrency                                                               | Over the connection limit Falcon closes with 1008; over the per-context limit, with 4029; connections cap at 10x effective concurrency |
| Pronunciation        | Brand names, amounts, product terms                                                                                  | FlexiLoans needed a dictionary; option name \[confirm with API team\]                                                                  |
| Number and date text | Raw digits, currency and dates                                                                                       | Misread amounts cost trust                                                                                                             |
| STT keywords         | Product and account terms passed as keywords, with alpha set                                                         | Finch boosts terms it is told about                                                                                                    |
| Background voices    | Noisy calls without bvc=true                                                                                         | Other voices become words; BVC adds about 110 ms and cannot be combined with diarization                                               |

Voice match (release 2): find the voice ID and settings in code; take 30
seconds of the current voice from the team's recordings; rank Falcon
voices in the locale by speaker similarity, pace and pitch; render 10
script lines in the top 3; let the team pick blind. Stock voices only,
because Levrage measured about 1.2 seconds on cloned voices in October.

Migration kit: parameter maps with before-and-after code from
ElevenLabs, Cartesia, Sarvam and Deepgram. Example, ElevenLabs streaming
TTS to Falcon (fields marked \[confirm\] need a check against the API
reference):

| **ElevenLabs**              | **Murf Falcon**               | **Note**                         |
|-----------------------------|-------------------------------|----------------------------------|
| xi-api-key header           | api-key header                | Auth                             |
| model_id: eleven_flash_v2_5 | model=falcon-2.1              | Unknown names fall back silently |
| output_format: ulaw_8000    | format=ULAW, sample_rate=8000 | For phone lines                  |
| output_format: pcm_16000    | format=PCM, sample_rate=16000 | For web clients                  |
| voice_settings              | Style, rate, pitch            | No one-to-one map                |
| Pronunciation dictionary    | \[confirm with API team\]     | Setup check proposes entries     |
| stream-input WebSocket      | stream-input with context_id  | Send voice_config first          |

ElevenLabs-compatible endpoint (after release 2): no such endpoint
exists today; Finch only accepts an xi-api-key header alias. Murf would
serve the ElevenLabs TTS REST and stream-input paths under a Murf base
URL, so hosted platforms that accept only an ElevenLabs URL can test
Murf. Options with no Murf equivalent would be reported in a response
header. Fish Audio runs this pattern today.

Human help: Murf's FDE team joins any enterprise test that stalls for
more than \[5\] working days.

Pipecat services: Murf has a community-maintained pipecat-murf-tts
package and an internal proof of concept built on Cartesia's service and
pointed at dev. The API team needs to ship a supported Falcon TTS
service and a new Finch STT service for Pipecat before launch.

## Appendix K: What the trial credit covers

Assumptions: Falcon at \$0.01 a minute and Finch at \$0.12 an hour
(\$0.002 a minute), list price; persona 1 at 100,000 call minutes a
month; minutes counted at full call length, which overstates both;
simulation calls average 3 minutes; shadow samples 15% of TTS turns in
release 1.

| **Activity**                                    | **Falcon minutes** | **Finch minutes** | **Cost at list** | **Paid by**        |
|-------------------------------------------------|--------------------|-------------------|------------------|--------------------|
| Offline TTS tests (100 calls plus 500 terms)    | \[350\]            | —                 | \$3.50           | Trial credit       |
| Offline STT tests (caller audio from 100 calls) | —                  | \[150\]           | \$0.30           | Trial credit       |
| Simulation, 180 calls on the candidate copy     | 540                | 540               | \$6.48           | Trial credit       |
| Canary, 14 days at 25%                          | 11,667             | —                 | \$116.67         | Trial credit       |
| STT arm canary, 14 days at 25% (if tested)      | —                  | 11,667            | \$23.33          | Trial credit       |
| Shadow, 48 hours, 15% of TTS turns              | 1,000              | —                 | \$10.00          | Murf shadow tenant |
| Total from trial credit                         |                    |                   | about \$150      |                    |

The \$1,500 enterprise credit covers the trial about ten times over. The
\$10 credit covers the offline tests (about \$3.80) and a 30-scenario
simulation run twice (about \$2.16), leaving about \$4 for a small
canary. How much shadow a \$10 account can run depends on per-region
concurrency for trial plans \[decision open\]. Other vendors, the LLM
behind synthetic callers and any testing platform bill the team
directly.

## Appendix L: Feasibility, and the dry run on Murf's own agent

Ratings after the engineering review. Verdict: feasible with changes.

| **Component**                        | **Confidence**                                    | **Why**                                                            | **Main risk**                                                     |
|--------------------------------------|---------------------------------------------------|--------------------------------------------------------------------|-------------------------------------------------------------------|
| Read-only audit and plan             | Medium                                            | Murf's own repo has three traps an audit falls into by default     | Stale default branch; look-alike folders; code loaded at run time |
| Keys and setup checks                | High                                              | Keychain and secrets-manager libraries; checks read pinned limits  | Vendors without published limits                                  |
| Timing and export                    | High                                              | Framework metrics already record per-turn delays                   | Missing absolute timestamps and vendor per turn                   |
| Offline STT tests                    | High for English; Medium for Hindi and code-mixed | Machine-built references from an existing internal pipeline        | Teacher bias; script normalisation                                |
| Offline TTS errors (audio LLM judge) | Medium                                            | One judge with a fixed schema; checked against a gold set          | Judge misses stress and schwa faults                              |
| Noise and BVC stage                  | High                                              | Filters exist as a Finch flag and a LiveKit plugin; offline replay | Too few noisy calls in small accounts                             |
| Voice match                          | Medium                                            | Speaker similarity models exist                                    | Moved to release 2                                                |
| Simulation runs                      | Medium                                            | Pipecat Evals and LiveKit simulations exist                        | Murf's own simulator is text-only                                 |
| Simulation detects a 2-point gap     | Low at 180 calls                                  | Needs about 2,800 calls per copy                                   | Judge variance                                                    |
| Shadow, Pipecat                      | Medium                                            | Parallel pipeline branch with a sink                               | Vendor load at peak                                               |
| Shadow, LiveKit                      | Medium-low                                        | No built-in tee; STT needs frame fan-out                           | Preemptive generation doubles TTS calls                           |
| Canary with config switch            | High                                              | Per-call routing hook of 80–150 lines                              | Hook placement in unfamiliar code                                 |
| Automatic return                     | Medium                                            | Needs state shared across workers                                  | Moved to release 2                                                |
| Tier 2, Tier 3, hosted               | Low                                               | Recipes plus a generic seam                                        | Agent reliability in unfamiliar code                              |

Dry run on Murf's own agent (production branch, code read only, nothing
executed). Stack: LiveKit Agents 1.5.15 vendored as a subtree; per-agent
config.json; prompt-only agents loaded from S3 at run time; regions
us-east-2 and ap-south-1; 8 kHz G.711 calls through LiveKit SIP;
telephony BVC always on; Silero VAD with VAD-based turn detection;
preemptive generation on.

| **Finding**   | **Detail**                                                                                                                                                                                                                                                                   |
|---------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Provider seam | Clean: STT, TTS and LLM are built in one runtime module and chosen per agent from config. No wrapper needed.                                                                                                                                                                 |
| Timing seam   | Clean: per-turn transcription delay, end-of-utterance delay, LLM first token and TTS first byte already exported with each call. Missing: absolute timestamps and vendor and voice per turn.                                                                                 |
| Routing seam  | Partly clean: a hook of 80 to 150 lines must read a metadata key and override config before the session starts.                                                                                                                                                              |
| Audit traps   | The default branch is 622 commits behind production and lacks the runner; proof-of-concept and example folders look like the agent; some code and prompts load from S3.                                                                                                      |
| Mocks         | Mock and live tools switch by commenting out an import, not by a flag.                                                                                                                                                                                                       |
| Existing bug  | The metrics label reads a deprecated voice key, so every agent using voice profiles reports the same voice.                                                                                                                                                                  |
| Switch cost   | Falcon is already supported: about 10 lines of config per agent. Sample-rate settings plus the label fix: about 45 lines. Finch: 2 to 3 PRs, 400 to 550 lines, including how it sits beside the AssemblyAI fallback and the Deepgram stream for answering-machine detection. |

Gate experiments, run before the matching milestone (they need vendor
keys, a running agent and approval to send scripts to outside vendors):

| **Experiment**                            | **Design**                                                                                                                                | **Kill or redesign if**                                                                                    |
|-------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------|
| Audio LLM judge for TTS errors            | 50 terms (20 names and brands, 15 lakh-format amounts and dates, 15 code-mixed phrases) per vendor; gold labels from Murf linguists, once | Precision under 80% or recall under 60%: try another judge model or prompt, else ship without error counts |
| Reference pipeline on customer-like audio | 500 clips through teachers outside the candidate set and the audio judge                                                                  | Judge agreement with gold under 95%: add a teacher                                                         |
| Simulation variance                       | Pipecat Evals on two vendors, same scenarios, 5 repeated runs                                                                             | Run-to-run spread over 3 points: raise the default calls per copy                                          |
| Synthetic against recorded callers        | Same scenarios with synthetic voices and with recorded caller audio mixed in                                                              | STT ranking reverses: raise the recorded share above 30%                                                   |

## Appendix M: Corner cases the prompt must cover

| **Group**  | **Corner case**                                                        | **Required behaviour**                                                             |
|------------|------------------------------------------------------------------------|------------------------------------------------------------------------------------|
| Repo       | Monorepo with several agents                                           | Ask which agent; scope the plan to it                                              |
| Repo       | No tests or CI                                                         | Create the guard suite first; say so in the plan                                   |
| Repo       | Vendor SDK pinned to an old version                                    | Upgrade in its own pull request, or stop and ask                                   |
| Repo       | Secrets hard-coded in source                                           | Flag them; never copy them; use variable names only                                |
| Repo       | Unknown framework                                                      | Look for the three seams; propose a wrapper; stop for review                       |
| Repo       | Default branch behind the deployed branch                              | Ask which branch is deployed; audit that branch                                    |
| Repo       | Proof-of-concept, example or vendored folders that look like the agent | Confirm the entry point the worker runs; ignore the rest                           |
| Repo       | Code or prompts loaded at run time (for example from S3)               | List what the repo cannot show; ask for an export                                  |
| Repo       | Two plugins for the same vendor                                        | Find which one production imports                                                  |
| Data       | Agent text not logged                                                  | Add logging in PR 1 and wait for \[100\] calls                                     |
| Data       | No call recordings kept                                                | Run TTS tests and simulation; offer STT tests once recordings exist                |
| Data       | Recordings hold personal data                                          | Process locally; mask in reports; ask before sending to a new vendor               |
| Data       | No agreement with a candidate vendor                                   | Stop; list what would be sent; wait for approval                                   |
| Data       | Data must stay in India                                                | Use India-hosted endpoints only, or skip that vendor                               |
| Data       | Someone pastes a key into chat or code                                 | Refuse to use it; ask them to rotate it and enter it with pg keys add              |
| Data       | No key for a reference teacher                                         | Use the remaining teacher plus the judge; mark the reference set as reduced        |
| Data       | A teacher model is also a candidate                                    | Exclude it from teaching and judging for that run                                  |
| Audio      | 8 kHz mu-law or a-law lines                                            | Test at line rate; never judge on 24 kHz audio                                     |
| Audio      | Mono recordings with both sides mixed                                  | Skip those calls for STT tests                                                     |
| Audio      | Noise cancellation already on in the frontend                          | Do not add a second filter                                                         |
| Audio      | Telephony provider transcodes                                          | Measure after transcoding                                                          |
| Speech     | SSML, emotion tags or vendor markup in LLM output                      | Map or strip per vendor; flag tags with no equivalent                              |
| Speech     | Mid-call language switch                                               | Test both languages; check voice and model support for each                        |
| Speech     | Romanized Hindi from the LLM                                           | Test both scripts; recommend the one the voice expects                             |
| Speech     | Partial transcripts start the LLM early                                | Compare partial timing and stability as well as finals                             |
| Speech     | Word timestamps used for captions or barge-in                          | Confirm each candidate returns them; mark gaps                                     |
| Speech     | Custom or cloned voices                                                | Note that voice match covers stock voices only                                     |
| Speech     | Pre-rendered audio for voicemail or IVR prompts                        | Leave cached audio alone; list it in the plan                                      |
| Speech     | Pronunciation dictionary with the incumbent                            | Export and convert it for each candidate                                           |
| Speech     | A second STT stream for answering-machine detection                    | Leave it alone; test only the conversation STT                                     |
| Speech     | An STT fallback chain (for example AssemblyAI behind the primary)      | Keep the chain; place the candidate deliberately                                   |
| Speech     | A vendor offers no streaming endpoint                                  | Fail its setup check; leave it out of the ranking and say why                      |
| Simulation | Tools that pay, send SMS, write to a CRM or transfer calls             | Mock every one; fail the run if a call escapes                                     |
| Simulation | One-time passwords or identity checks                                  | Seed test identities; never use customer accounts                                  |
| Simulation | Agent reachable only by phone                                          | Use a staging number, or the platform's phone path                                 |
| Simulation | Simulator voice from a vendor under test                               | Pick a simulator voice from a vendor outside the test                              |
| Simulation | Team already uses Coval, Cekura, Bluejay or Hamming                    | Use that platform instead of the default runner                                    |
| Simulation | Mock tools switched by commenting out imports                          | Add a mock flag first, in its own pull request                                     |
| Rollout    | Existing feature-flag system                                           | Reuse it for the canary instead of a new switch                                    |
| Rollout    | Existing fallback vendor                                               | Keep it; add the candidate without breaking order                                  |
| Rollout    | Several regions or data centres                                        | Run the canary and measure per region                                              |
| Rollout    | Low call volume                                                        | Lengthen stages until minimum call counts are met                                  |
| Ops        | Concurrency limits below peak                                          | Size limits before shadow; ask the vendor to raise them                            |
| Ops        | Rate limits during tests                                               | Throttle; resume from the last finished call                                       |
| Ops        | Hosted platform, no code                                               | Run offline tests and phone simulation; give config steps instead of pull requests |
| Ops        | Someone asks the agent to skip review                                  | Refuse to merge; keep pull requests as drafts                                      |
| Ops        | Preemptive generation on                                               | Expect up to twice the TTS calls in shadow; sample harder                          |
| Ops        | Metrics labels that misreport vendor or voice                          | Fix the label before trusting any comparison                                       |
| Ops        | Client hang-ups in error counts                                        | Count 499s and broken pipes apart from vendor errors                               |

## Appendix N: Migration support from competitors

| **Provider** | **Migration guides**                                                                              | **Code-free swap**                          | **Coding-agent tooling**                | **Credits and incentives**                        | **Human help**                                                                  |
|--------------|---------------------------------------------------------------------------------------------------|---------------------------------------------|-----------------------------------------|---------------------------------------------------|---------------------------------------------------------------------------------|
| ElevenLabs   | Migration skill from OpenAI speech                                                                | —                                           | Plugin, hosted MCP server, agent skills | Self-serve plans                                  | Forward-deployed engineers; partner program with certified deployment engineers |
| Cartesia     | TTS from ElevenLabs with field map and suggested voices; STT from ElevenLabs, Deepgram and OpenAI | —                                           | Coding-agent migration prompt           | \[confirm\]                                       | \[confirm\]                                                                     |
| Deepgram     | From AssemblyAI and OpenAI Whisper                                                                | —                                           | CLI, MCP server, agent skills           | Startup program up to \$100,000; \$200 on sign-up | \[confirm\]                                                                     |
| Sarvam       | TTS, STT and voice cloning from ElevenLabs; from Cartesia and Deepgram                            | —                                           | Docs MCP server                         | \[confirm\]                                       | \[confirm\]                                                                     |
| AssemblyAI   | From Deepgram; switching guide for phone agents covering LiveKit and Pipecat                      | —                                           | Docs index for agents                   | \[confirm\]                                       | \[confirm\]                                                                     |
| Fish Audio   | From ElevenLabs, OpenAI and OpenRouter                                                            | ElevenLabs- and OpenAI-compatible endpoints | Docs index for agents                   | —                                                 | —                                                                               |
| Gladia       | From Deepgram and AssemblyAI, with a zero-downtime cutover plan                                   | —                                           | —                                       | —                                                 | —                                                                               |
| Inworld      | From ElevenLabs                                                                                   | —                                           | —                                       | —                                                 | —                                                                               |
| Gradium      | From Cartesia and ElevenLabs                                                                      | —                                           | —                                       | —                                                 | —                                                                               |

Adjacent tools: AssemblyAI offers a benchmarking SDK to compare STT
models on a team's own audio; Pipecat publishes an open STT benchmark.
Testing platforms (Coval, Cekura, Bluejay, Hamming) simulate callers and
monitor production but do not choose or swap vendors.

What this means for Murf: vendors treat switching as a code change and
sell human help to large accounts. The buyer's risk lies after the code
change: is it better on my calls, does my agent still work, will it hold
at peak, can I go back. Owning that path for every account size is open
ground. Cells marked \[confirm\] need a check before external use.

## Appendix O: Evidence

| **Account**      | **What happened**                                                                                                                                                              |
|------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Vaani            | Disliked Falcon 2 until the locale changed                                                                                                                                     |
| FlexiLoans       | Rated Sarvam higher; fixes were script, locale and dictionary                                                                                                                  |
| Ibotix           | First call 20 November, planned go-live 15 December, ElevenLabs kept as fallback; earlier dropped Cartesia after failures at volume                                            |
| RevRag           | Production rollouts start near 5%                                                                                                                                              |
| Ubona            | Builds new flows on Murf; will not change voices already live                                                                                                                  |
| SpeakX           | Rejected Murf in an earlier test on API error rate, despite better latency and price; the count likely included client hang-ups (499, broken pipe), which normally run at 1–3% |
| Levrage          | Measured about 1.2 seconds on cloned voices in October                                                                                                                         |
| Hyphen           | Murf costs more in cash until Cartesia and ElevenLabs credits run out                                                                                                          |
| Next View Media  | Asked for a 3-month ramp                                                                                                                                                       |
| Murf's own agent | Dry run found clean provider and timing seams, three audit traps and a mislabelled voice metric (Appendix L)                                                                   |

Data pulls needed: \[share of trials since September that reach
production\]; \[median days from API key to first production call\];
\[share of lost evaluations with wrong settings\]; \[FDE hours per
trial\]; \[share of prospects already using a testing platform\]. Vaani,
Ubona, Hyphen, Ibotix, SpeakX and Levrage points come from transcripts;
the rest come from call summaries.

## Appendix P: Scope decision — Murf-only or vendor-neutral

| **Dimension**                | **Murf-only playbook**           | **Neutral testing, Murf-first migration (recommended)** | **Fully neutral, separate brand** |
|------------------------------|----------------------------------|---------------------------------------------------------|-----------------------------------|
| Discovery by engineers       | Low: few search for it           | High: matches “compare TTS” searches                    | High                              |
| Recommended by coding agents | Low                              | High                                                    | High                              |
| Buyer trust                  | Medium                           | High if methods are open                                | Highest                           |
| Murf in every test           | Yes                              | Yes, by default                                         | Optional                          |
| Murf win rate effect         | Higher where used, but used less | Wins where better; loses fairly                         | Neutral                           |
| Value when Murf loses        | Little                           | Timing, tests, scenarios and review stay                | Same                              |
| Build and upkeep             | Lowest                           | Medium: Pipecat services carry vendor calls             | Medium plus brand cost            |
| Rival terms risk             | None                             | Medium: private reports only                            | Medium                            |
| Learning for Murf            | Murf tests only                  | Every test shows where Murf loses                       | Data may not reach Murf           |
| Sales alignment              | High                             | High, with credits and FDE help for Murf                | Low                               |

Recommendation: ship testing and instrumentation as an open,
Murf-branded, vendor-neutral tool. Setup checks run on every candidate.
Keep the migration kit, voice match, trial credit and FDE help as
Murf-only depth, all outside the test itself. Publish methods and
scoring code so anyone can reproduce a result.

## Appendix Q: Design choice — where the traffic split lives

| **Dimension**           | **Routing hook in customer code (recommended)**             | **Murf-hosted gateway**      | **ElevenLabs-compatible endpoint**                    |
|-------------------------|-------------------------------------------------------------|------------------------------|-------------------------------------------------------|
| Code change             | 80–150 lines plus adapter                                   | Smallest: one URL            | Smallest: URL, key, voice ID (endpoint not built yet) |
| Added latency           | None                                                        | One network hop              | None                                                  |
| Rival vendor keys       | Stay with customer                                          | Murf holds them              | Not needed                                            |
| Works when Murf is down | Yes                                                         | No                           | No                                                    |
| Rollback speed          | One config change; automatic in release 2 with shared state | Seconds, Murf-side           | Needs a config change                                 |
| STT arm                 | Yes                                                         | Yes                          | No                                                    |
| Any candidate vendor    | Yes                                                         | Yes                          | Murf only                                             |
| Auditability            | Full                                                        | Low                          | Medium                                                |
| Measures both vendors   | Yes                                                         | Yes                          | Murf only                                             |
| Buyer trust             | High                                                        | Low                          | Medium                                                |
| Build effort            | \[3\] weeks                                                 | \[10\] weeks plus operations | \[6\] weeks                                           |

Note: framework fallback adapters fail over per request; they cannot
split traffic by share. The routing hook does the split; the fallback
adapter only protects calls in flight.

## Appendix R: Distribution and packaging

| **Channel**                                              | **What it carries**                                                    | **Who finds it**                                         |
|----------------------------------------------------------|------------------------------------------------------------------------|----------------------------------------------------------|
| Murf docs page, llms.txt and docs MCP server             | The bootstrap prompt and a link to the release                         | Coding agents asked to compare or migrate speech vendors |
| GitHub murf-ai/proving-ground                            | Skill pack: checks, recipes, maps, scenario templates; signed releases | Engineers and coding agents installing a pinned version  |
| Published limits page                                    | Falcon and Finch limits, hosts and close codes, versioned              | The setup check, pinned per release                      |
| PyPI package (evaluator CLI)                             | The evaluator and report generator                                     | Teams running tests in CI or by hand                     |
| Skill directories and the Claude Code plugin marketplace | The skill pack                                                         | Engineers browsing coding-agent skills                   |
| Pipecat and LiveKit docs and community                   | Recipe pages and an evaluator example                                  | Framework users choosing vendors                         |
| Testing-platform partner pages                           | A Coval, Cekura, Bluejay or Hamming recipe                             | Teams already running simulations                        |
| Murf sales and FDE team                                  | Enterprise onboarding with \$1,500 credit                              | Accounts in active deals                                 |

Size: the bootstrap prompt (about \[1,500\] words) fits a docs page, so
coding agents can find it there. The checks, recipes, scenario templates
and evaluator (about \[40\] files and \[5,000\] lines) do not, so the
prompt installs them from a pinned, signed release.

| **Dimension**          | **Prompt only** | **Skill pack + bootstrap prompt (recommended)** | **MCP server** | **CLI**                 |
|------------------------|-----------------|-------------------------------------------------|----------------|-------------------------|
| Human can audit first  | Yes             | Yes                                             | Hard           | Medium                  |
| Claude Code and Cursor | Yes             | Yes                                             | Yes            | Via shell               |
| Holds checks and maps  | Poorly          | Yes                                             | Yes            | Yes                     |
| Runs in CI             | No              | Partly                                          | No             | Yes                     |
| Version pinning        | Copy drift      | Hash-pinned                                     | Server-side    | Package version         |
| Build effort           | \[1\] week      | \[4\] weeks                                     | \[6\] weeks    | \[4\] weeks (evaluator) |

## Appendix S: Stage 3, noise and background voice cancellation

What exists: BVC runs inside Finch when bvc=true is set, adding about
110 ms, at no extra cost; it cannot be combined with diarization. A
standalone LiveKit filter runs on CPU in the agent process, before VAD,
turn detection and any STT vendor. Murf's own agent already runs a
telephony BVC filter on every call, which makes it the first test bed;
the standalone plugin's source is not yet in the agent team's repos.

| **Test**                        | **Method**                                                                                     | **Mode**   |
|---------------------------------|------------------------------------------------------------------------------------------------|------------|
| N1 · Noisy-call word error rate | Noisiest 20% of calls through each filter (Murf BVC, Krisp BVC, none), then each STT candidate | Offline    |
| N2 · False interruptions        | Agent-speaking windows with background audio through VAD, per filter                           | Offline    |
| N3 · Endpointing under noise    | S6 on noisy calls, per filter                                                                  | Offline    |
| N4 · Added latency and CPU      | Per-frame delay and CPU per concurrent call                                                    | Offline    |
| M6 · Noisy callers end to end   | Simulation personas with TV, street and office noise, filter on and off                        | Simulation |
| Live effect                     | Interruptions, repeats and completion with the filter as a canary arm                          | Live       |

Build: in release 1, milestone M3. Work items: a Pipecat audio-filter
wrapper for Murf BVC; a noisy-call finder (second-speaker and energy
detection) to build the test subset; the filter as a canary arm. Corner
case: never stack a filter on top of frontend noise cancellation; Murf
BVC cannot run with diarization.

## Appendix T: Roadmap by milestone

| **Milestone**                   | **Scope**                                                                                                                                                                                                                                                                                                                       | **Exit test**                                                               |
|---------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| M0 · Prerequisites              | Supported Falcon TTS and Finch STT services for Pipecat; published limits and close-codes page; hang-ups separated in Murf's error metric; shadow tenant (key, quota, kill switch, tag); trial-plan concurrency; credit policy; legal review of rival benchmark terms; 5 design partners, with Murf's own agent as partner zero | Pipecat services pass contract tests; limits page versioned                 |
| M1 · Gate experiments           | The four experiments in Appendix L                                                                                                                                                                                                                                                                                              | Each passes, or its fallback is chosen                                      |
| M2 · Setup and keys             | pg keys with keychain and secrets-manager backends; STT and TTS setup checks per vendor; fixture repos with seeded misconfigurations                                                                                                                                                                                            | All seeded faults found; dry run on Murf's agent finds its four known traps |
| M3 · Offline STT and BVC        | Export; reference pipeline; STT runner S1 to S8; noise runner N1 to N4                                                                                                                                                                                                                                                          | Reports on 3 partners within 24 hours of export                             |
| M4 · Offline TTS                | Term miner; streaming render; audio LLM judge; latency replay                                                                                                                                                                                                                                                                   | Judge precision on partner data at or above M1                              |
| M5 · Simulation                 | Mock flag; scenario builder; Pipecat Evals and LiveKit runners; Coval and Cekura recipes; power calculator                                                                                                                                                                                                                      | 5 partners run it; reports state the detectable gap                         |
| M6 · Shadow, canary, live views | Sampled TTS shadow on Pipecat; routing hook; config switch; scorecard; latency-and-errors view                                                                                                                                                                                                                                  | No live-latency change at 2x peak; 2 partners at 25%                        |
| M7 · Launch (release 1)         | Signed release on GitHub and PyPI; docs page, llms.txt and docs-MCP answer; skill directories                                                                                                                                                                                                                                   | A new engineer completes Stages 1 to 4 from the docs alone                  |
| Release 2                       | Automatic return with shared state, keyed off 1008, 4029 and 429; LiveKit and STT shadow; voice match                                                                                                                                                                                                                           | Automatic return proven on 2 partners                                       |
| Later                           | LiveKit Node.js; custom WebSocket recipes; Bluejay and Hamming recipes; ElevenLabs-compatible endpoint; hosted platforms; monthly re-tests                                                                                                                                                                                      | Tier 2 used by \[N\] teams                                                  |

Engineering estimate, not a commitment: about 24 weeks to M7 and 32 to
36 weeks to release 2. Each milestone ends when its exit test passes,
not on a date.

| **Milestone** | **Engineers**                                                    | **Other**                                                |
|---------------|------------------------------------------------------------------|----------------------------------------------------------|
| M0            | \[2\] API team (Pipecat services, limits page, shadow tenant)    | Legal \[1\] week; sales for credit policy                |
| M1            | Agents team, part-time                                           | Murf linguists for the gold set                          |
| M2 to M7      | \[3\] (CLI, checks, evaluator, simulation, integrations)         | Developer relations \[1\]; FDE team with design partners |
| Release 2     | \[3\] (shared-state router, LiveKit and STT shadow, voice match) | FDE team                                                 |

Separate workstream: fixing Murf's API error rate is open-ended and
stays outside Phase 0. The first step is measuring it with client
hang-ups excluded. Also longer term: sample or rate-limit the
per-rejection log line, and expose concurrency headroom to clients.

## Appendix U: Working Backwards audit

| **Question**            | **Working answer**                                                                                                                                                                | **Rating**                                         |
|-------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------|
| Who is the customer?    | Engineering heads at voice-agent teams running high volume (persona 1), regulated buyers (persona 2) and small developer teams (personas 3 and 5) who already run a speech vendor | Strong for persona 1; needs sharpening for 3 and 5 |
| What is the problem?    | Vendor tests are unfair, produce no evidence on the team's own data and feel irreversible                                                                                         | Strong; needs \[trial-to-production data\]         |
| What is the solution?   | An open coding-agent playbook and CLI that checks setup, tests every candidate offline, simulates and stages a switch inside the customer’s repo, with no vendor favoured         | Strong                                             |
| What is the experience? | Paste one prompt; enter keys; review a plan and about six pull requests; read one report per stage; open a canary                                                                 | Strong                                             |
| How do we measure it?   | Deployments moving 25%+ of traffic to Murf within 30 days of install; target \[N\]                                                                                                | Needs sharpening: baseline unknown                 |

Strong: the problem rests on 9 named accounts; vendor tooling stops at
the code swap; a dry run on Murf's own agent found clean seams and
confirmed six pull requests.

Still weak: the customer quote is illustrative; baseline conversion,
gate values and sizes are placeholders; the audio LLM judge and the
reference pipeline are untested on customer data; simulation variance is
unmeasured; competitor credit and support cells need checks; demand
beyond Tier 1 is assumed.

Open questions: (1) Which default gates and canary share will the FDE
team stand behind? (2) What simulation sample size do we ask teams to
run? (3) Does the neutral tool ship under the Murf name? (4) What
per-region concurrency do trial and pay-as-you-go plans get? (5) Should
shadow traffic carry a tag that keeps it out of billing and error
dashboards? (6) Which five design partners go first? Defaults taken:
Falcon and Finch as the product surface; Pipecat as a launch
prerequisite; anchor persona 1; credits of \$1,500 for enterprises and
\$10 for others; no price change; two releases; stages instead of dates;
no prices in reports.

# Sources

- [Cartesia: Migrate your ElevenLabs TTS to
  Cartesia](https://www.cartesia.ai/migrate/elevenlabs)

- [SaaSFrame capture of the Cartesia migration
  page](https://www.saasframe.io/examples/cartesia-migrate-from-elevenlabs)

- [Cartesia: STT migration
  guides](https://docs.cartesia.ai/use-the-api/stt/migrations.md)

- [Sarvam: Migrating from ElevenLabs,
  overview](https://docs.sarvam.ai/api/migrations/from-elevenlabs/overview.md)

- [Sarvam: Migrating Text-to-Speech from
  Cartesia](https://docs.sarvam.ai/api/migrations/from-cartesia/text-to-speech)

- [Sarvam: Migrating from Deepgram,
  overview](https://docs.sarvam.ai/api/migrations/from-deepgram/overview)

- [ElevenLabs: Agent
  tooling](https://elevenlabs.io/docs/eleven-api/resources/agent-tooling)

- [ElevenLabs Skills repository
  README](https://raw.githubusercontent.com/elevenlabs/skills/main/README.md)

- [Deepgram: Agentic developer
  tools](https://developers.deepgram.com/agentic-tools)

- [Deepgram: Migrating from
  AssemblyAI](https://developers.deepgram.com/docs/migrating-from-assembly-ai-speech-to-text-to-deepgram)

- [Fish Audio: Migrate from
  ElevenLabs](https://docs.fish.audio/developer-guide/compat/migrate-from-elevenlabs)

- [Inworld: Migrate from
  ElevenLabs](https://inworld.ai/resources/migrate-from-elevenlabs)

- [AssemblyAI: ElevenLabs alternatives for phone
  agents](https://www.assemblyai.com/blog/elevenlabs-alternatives-phone-agents)

- [LiveKit: Fallback
  strategies](https://docs.livekit.io/agents/logic/fallback-strategies/)

- [Pipecat:
  ServiceSwitcher](https://docs.pipecat.ai/api-reference/server/utilities/service-switchers/service-switcher)

- [Murf: Falcon WebSocket
  guide](https://murf.ai/api/docs/text-to-speech/web-sockets)

- [Murf: Speech to Text
  (Finch)](https://murf.ai/api/docs/speech-to-text)

- [Murf: LiveKit plugin
  (livekit-murf)](https://murf.ai/api/docs/voice-agents/livekit.md)

- [Murf: Pipecat
  integration](https://murf.ai/api/docs/voice-agents/pipecat.md)

- [Murf: Finch changelog, November
  2026](https://murf.ai/api/docs/changelog/2026/11/2.md)

- [Murf docs index (llms.txt)](https://murf.ai/api/docs/llms.txt)

- [Murf: Background voice
  cancellation](https://murf.ai/api/docs/background-voice-cancellation)

- [Murf changelog: BVC in the LiveKit
  plugin](https://murf.ai/api/docs/changelog/2026/12/4.md)

- [Pipecat: open STT
  benchmark](https://github.com/pipecat-ai/stt-benchmark)

- [Daily: Benchmarking STT for voice
  agents](https://www.daily.co/blog/benchmarking-stt-for-voice-agents/)

- [AssemblyAI: Speech-to-text
  evals](https://www.assemblyai.com/explore/stt-evals)

- [Deepgram: Startup program](https://deepgram.com/startup-program)

- [ElevenLabs: Forward-deployed
  engineers](https://elevenlabs.io/agents/forward-deployed-engineers)

- [ElevenLabs: Partner
  program](https://elevenlabs.io/blog/partner-program)

- [Gladia: Migrating from
  Deepgram](https://www.gladia.io/blog/migrating-from-deepgram-to-gladia-a-step-by-step-switching-guide)

- [Gradium: Migration from
  ElevenLabs](https://docs.gradium.ai/guides/migration/elevenlabs.md)

- [LiveKit: Enhanced noise
  cancellation](https://docs.livekit.io/transport/media/enhanced-noise-cancellation/)

- [Fireflies: Ibotix
  call](https://app.fireflies.ai/view/01M9AMG829ZDKP60G20H369QTJ)

- [Fireflies: Vaani
  call](https://app.fireflies.ai/view/01M72KHXSX7WYZYQS66QRSMW4E)

- [Fireflies: FlexiLoans
  call](https://app.fireflies.ai/view/01M8Y04DFZVPVRHT9WX547MD2Y)

- [Fireflies: RevRag
  call](https://app.fireflies.ai/view/01M7SMFPZ1RYVJMVACVGDJ48SS)

- [Fireflies: Ubona
  call](https://app.fireflies.ai/view/01M6P2F7DG0Q4WAA3BQF72KTJK)

- [Fireflies: Hyphen
  call](https://app.fireflies.ai/view/01M633Z27EJJB9NTV1APC4ENVT)

- [Fireflies: Next View Media
  call](https://app.fireflies.ai/view/01M7N0KCPG55SDEAPD1AP6W4GS)

- [Fireflies: SpeakX
  call](https://app.fireflies.ai/view/01M2T0CPGGXDHF57ZEEQGJQSS6)

- [Fireflies: Levrage
  call](https://app.fireflies.ai/view/01M54JVPGFFHVD33YY1A8CMPF2)
