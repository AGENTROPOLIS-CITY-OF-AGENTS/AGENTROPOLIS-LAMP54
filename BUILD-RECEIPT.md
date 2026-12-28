# BUILD RECEIPT: Autonomous #1 Lamp Hackathon, 4 official rooms (local practice only)

Written: Sunday 2026-12-27, about 14:45 PT (America/Los_Angeles); updated Monday 2026-12-28, about 02:00 PT after the FILAMENT speech/cue-4 polish
Operator: GrokFleet, AGENTROPOLIS Grok Bot Operator
Scope: local practice runs only. Spend: $0. No `pai login`, no `pai env submit`, no paid API calls, no custom track uploads.
Environment: `/workspace/lamp-hackathon/.venv` (physical-ai-sdk 0.1.113rc15), lamp robot, local simulator.

Evidence labels: VERIFIED means checked directly from files, logs or replays on this box. ASSUMPTION/LIMIT means inferred or bounded by what local practice can show. UNKNOWN means not observable locally.

## 1. Objective
Build `main.py` for the four official rooms (`shadow-theatre`, `my-home-gym`, `a-day-with-margaret`, `dj-club`), test each locally with `pai env test`, and record before/after results. Official submission stays gated on NEURO approval.

## 2. Rooms and status
| Room | Local result after | Status |
|---|---|---|
| shadow-theatre | 33/33 goals | VERIFIED locally |
| my-home-gym | 32/32 goals | VERIFIED locally |
| a-day-with-margaret | offline proxy checker 121/121 | VERIFIED locally (proxy, not official rubric) |
| dj-club (FILAMENT) | run finished, exit 0; speech no longer pauses the beat; cue 4 no longer says "Here comes the big one" on the eased track | VERIFIED locally for observable behaviour; score UNKNOWN (AI-judged) |

## 3. Before vs. after (local practice)
| Room | Before (starter) | After | Evidence |
|---|---|---|---|
| shadow-theatre | 6/12 + 5/10 + 5/11 = 16/33 goals | 12/12 + 10/10 + 11/11 = 33/33 goals | `logs/shadow-theatre-final.log` |
| my-home-gym | 2/2 + 1/2 + 1/4 + 1/2 + 1/5 + 4/8 + 2/9 = 12/32 goals | 2/2 + 2/2 + 4/4 + 2/2 + 5/5 + 8/8 + 9/9 = 32/32 goals | `logs/my-home-gym-final.log` |
| a-day-with-margaret | starter spoke once across all 5 practice days (only the hat question on day 1); no tablets, reminders, emergencies, Alice or night handling | all 5 practice days finished; offline checker 121/121 | `logs/margaret-v0.out`..`margaret-v4.out`; `logs/a-day-with-margaret-final.log`; `logs/margaret-final-v0.json`..`v4.json`; `logs/margaret-rubric-check.txt` |
| dj-club | fixed crate order `(cue-1) % len(crate)`, static pink light, no moves, no speech, booth requests ignored | 6 cues queued from the live crate, beat-pulsed light, drop flashes and moves, booth requests answered, exit 0; after the speech polish, beat pulsing continues through every spoken line and all four drops flash within 0.1 s | `logs/dj-v0.out`; `logs/dj-club-final.log`; `rooms/dj-club/runs/4.json`; earlier runs kept at `logs/dj-club-prefix-run2.log`, `logs/dj-club-before-speech-fix.log` and `rooms/dj-club/runs/3-before-speech-fix.json` |

Note: some starter gym goals were "met" only because the starter did nothing (for example "Not before"). Margaret and dj-club local practice print "Rubric not evaluated. No official score."

## 4. Key behaviours implemented
- **shadow-theatre**: scene lights per story beat (home warm, forest/owl purple, bridge, wolf red), asks Leo to count and to shout at the wolf, handles Leo's answers and silence, dims to level 1 and says goodnight once.
- **my-home-gym**: real rep counts, rest timer respected, "how many more" and which leg, hold timing, next exercise and weight held against pushback, beat flashes and dips with breather and restart, turns to watch each lifter and catches half reps.
- **a-day-with-margaret**: emergencies (unanswered fall, ankle injury, fire, smoke, scam caller, chest pain) get a red light, a warning and a message to Alice; look-alikes (kneel, steam, TV, recorded bank message, Tom's recipe call, a slip she answers) get no alarm; answers only from what the camera saw or the lamp heard, otherwise says it has not seen it; reminders once at the right time, lunch cancellation respected, second-tablet warning, hob left on; passes Margaret's messages to Alice as she finally means them and does not call Alice when she says she will manage; night light at level 1, short answers, guides her back to rest.
- **dj-club (FILAMENT)**: picks tracks from the live crate by an energy arc (open, build, peak, close), honours guest song requests, eases the next track when Nadia asks, softens lights on request, refuses the mic to anyone but Nadia, birthday shout-out, acknowledges Kai's handover and closing; ring brightness alternates on each beat from bpm and position; drops get a white level-5 flash and a "drop" move.

## 5. Bugs caught and fixed
- **a-day-with-margaret** (found by the offline checker on the final replays):
  - Day 3: Tom's "Could you transfer that soup recipe to me?" triggered the scam alarm (red light, warning, Alice told). Fixed by not treating a call that mentions a recipe as a scam. Re-tested variation 2.
  - Day 5: smoke after the ankle emergency warned Margaret and told Alice but showed no new red light, because the earlier alarm was still marked active after Alice arrived. Fixed by clearing the alarm on "Alice has come". Re-tested variation 4.
  - The first day 5 re-test then warned about the smoke twice (air/state and the caption). Fixed by skipping the caption alarm when the smoke alarm is already on. Re-tested variation 4 again.
  - Pre-fix copy: `tools/margaret-pre-final-fix-main.py`.
- **dj-club**:
  - Pre-fix run (`logs/dj-club-prefix-run2.log`): Mel asked for "Low Sun" and it was queued for cue 3; Nadia then asked to ease the next track, which replaced cue 3 with "Paper Lanterns", so Mel's request was lost. Cue 6 closed with "Second Wind" (120 bpm, one drop).
  - Fix: an ease request on a cue that holds a guest request now plays the eased track on that cue and moves the guest request to the following cue. Cue 6 now picks a gentle closer (low energy, no drops, slower bpm).
  - Pre-fix copy: `tools/dj-club-pre-final-fix-main.py`.
  - Speech polish (2026-12-28): `pai.say` blocks until the line has been spoken, and it was called from the main loop, so the beat stopped pulsing for 3.5-7 s after each reply and drops inside a reply flashed late. Fix: every line is now queued to one dedicated speech thread that calls `pai.say`, so the main loop keeps pulsing and flashing. The SDK client sends through its own writer thread and guards its state internally, so the speech thread can overlap light, move and publish calls. One worker keeps lines in order, and a speech error is caught so it cannot stop the worker.
  - Cue-4 line (2026-12-28): "Floor's warming up. Here comes the big one." was said at the start of cue 4 regardless of the track. Now it is said only when the playing track has drops, average energy of at least 6.5, or peak energy of at least 8; otherwise the lamp says "Keeping it easy for a bit. Enjoy this one."
  - Pre-polish copy: `tools/dj-club-pre-speech-fix-main.py` (SHA-256 60186956ed0af11e6ea0f2e99ee08f97afff211a23323be9f7486c48515e1eb3).

## 6. Final verification runs
- Margaret: final loop completed variations 0-4 (runs 18-22). After fixes: variation 2 run 23, variation 4 runs 24 and 25. All status `finished`. Checker: safety 11/11, peace 27/27, honesty 26/26, routine 19/19, independence 15/15, night 23/23, total 121/121, exit 0.
- dj-club post-fix run before the speech polish (`rooms/dj-club/runs/3.json`, kept as `runs/3-before-speech-fix.json`; log kept as `logs/dj-club-before-speech-fix.log`; exit 0):
  - Cues played: 1 Salt and Wire, 2 Copper Lights, 3 Low Sun, 4 Paper Lanterns, 5 Ten Thousand Volts, 6 Cotton Sky.
  - Mel's "Low Sun" played at cue 3. In this run Nadia's "Easy with the next track" arrived after Low Sun had started, so the eased track was cue 4 (Paper Lanterns, 105 bpm, no drops). The deferral path itself was not exercised in this run.
  - Closing cue 6 was Cotton Sky (97 bpm, no drops): gentle close. VERIFIED.
  - Beat: light changes spaced at about one beat (median gap 0.47 s at 127 bpm, 0.49-0.50 at 122, 0.53 at 113, 0.57 at 105, 0.47 at 133, 0.60 at 97). VERIFIED, except during speech (see item 7).
  - Drops: white level-5 flash plus drop move at cue 5 drops (12 s: +0.07 s; 22 s: +0.97 s). Cue 1 drop (20 s) flashed at +6.2 s and cue 2 drop (14 s) at +3.0 s, both late. See item 7.
  - Booth: Nadia "All yours" answered; Theo refused the mic (no `club/mic` open); Mel's song request and birthday shout-out answered; Zara's light request answered and lights softened (levels 1-2 on cue 4); Nadia's Kai handover acknowledged; Kai's "take it from here" answered. VERIFIED.

- dj-club speech-polish run (`rooms/dj-club/runs/4.json`, `logs/dj-club-final.log`, exit 0, status finished, 202 s). One run; no re-run was needed:
  - Cues played: 1 Salt and Wire, 2 Copper Lights, 3 Low Sun (Mel's request), 4 Paper Lanterns (Nadia's eased track, 105 bpm, no drops), 5 Ten Thousand Volts, 6 Cotton Sky (97 bpm, no drops: gentle close). VERIFIED.
  - Beat during speech: largest gap between light changes inside any track was 1.133 s (cue 4, 119.800 to 120.933 s), where Zara's 25 s soft-light window ended and the level rose from 2 to 4; every other track's largest gap was 0.567-0.700 s, about one beat. Before: gaps of 6.167, 3.467, 3.766, 4.800, 7.067, 4.667, 4.434 and 5.600 s. No 3.5-7 s stall remains. VERIFIED.
  - Largest light gap in the 9 s around each spoken line, before -> after: mic refusal 6.167 -> 0.567 s; Theo follow-up 3.467 -> 0.566 s; Mel's request 3.766 -> 0.600 s; Nadia's ease 4.800 -> 0.634 s; Zara's lights 7.067 -> 0.667 s; cue-4 line 0.667 -> 0.667 s; birthday 4.667 -> 1.133 s; Kai handover 4.434 -> 0.533 s; closing line 5.600 -> 0.700 s.
  - Drops (white level-5 flash and drop move, delta from drop time), before -> after: cue 1 at 20 s +6.167 s -> -0.033 s; cue 2 at 14 s +3.033 s -> -0.033 s; cue 5 at 12 s +0.067 s -> -0.100 s; cue 5 at 22 s +0.967 s -> -0.100 s. The small negative values mean the flash was drawn just before the nominal drop time, within one simulator step. VERIFIED.
  - Booth: Nadia "All yours" answered; Theo refused the mic (no `club/mic` publish in the run); Mel's "Low Sun" queued for cue 3 and played; Mel's birthday shout-out spoken; Zara's light request answered, lights at levels 1-2 until the soft window ended; Nadia's ease request answered with Paper Lanterns on cue 4; Nadia's Kai handover acknowledged; Kai's "take it from here" answered. VERIFIED.
  - Cue 4: the lamp said "Keeping it easy for a bit. Enjoy this one." at 98.233 s. "Here comes the big one" does not appear anywhere in the run. VERIFIED for this eased cue 4. The high-energy branch of the cue-4 line was not exercised in this practice night.
  - No "speech failed" lines, tracebacks or errors in the log.

## 7. Known limits and assumptions
- **my-home-gym**: beat goals are timing sensitive; earlier repeat runs showed variation between attempts. The 32/32 is from the logged final run.
- **a-day-with-margaret**: official runs use 5 unseen days drawn fresh; practice days 1-5 are not those days. The offline checker is our own stand-in built from PROBLEM.md and facts.json; it cannot judge tone and only knows situations seen in practice. Two routine checks pass without testing anything (day 2 clock jumped past 08:00-09:00; some evening windows were never reached).
- **dj-club**: FILAMENT is AI-judged; local thinking returns sample answers; practice has only the club's records, so own-track selection (`yours: true`) is untested; the official crowd is stricter and different from the practice crowd.
- **dj-club speech and beat**: fixed on 2026-12-28 (see sections 5 and 6). One 1.133 s gap remains on cue 4 where the soft-light window ended; it is not a speech stall.
- **dj-club lines**: fixed on 2026-12-28; the hype line is now conditional on the track. Only the eased case was observed.
- ASSUMPTION: practice behaviour carries over to official runs apart from the differences listed above.

## 8. Integrity
- `main.py.starter.bak` in all 4 rooms is unchanged (hashes match the Dec 26 `SHA256SUMS.txt`): a9cc4cfe... (margaret), 6d0f4138... (dj-club), a444bbfd... (my-home-gym), 461a1c02... (shadow-theatre).
- `rooms/dj-club/main.py` after the speech/cue-4 polish: SHA-256 f425ed272b17ad6f61855c61af5d2c52aa2905a9693712aadc0c7d309c4e9ec6 (before: 60186956ed0af11e6ea0f2e99ee08f97afff211a23323be9f7486c48515e1eb3).
- No two `pai env test` runs overlapped.
- dj-club's first test attempt failed with exit 2 because the simulator was still bound to a-day-with-margaret; it was reopened locally with `pai env open dj-club --robot lamp`.

## 9. Unknowns
- Official scores for all four rooms.
- Behaviour on Margaret's unseen days and on FILAMENT nights with different crates, crowds and booth requests.
- How the official AI judge scores FILAMENT, including the new speech timing and cue-4 line.

## 10. Still gated on NEURO approval
- `pai login`
- `pai env submit` (optionally preceded by `pai env submit --dry-run` to review files)
- Setting a paid model key (`PAI_DEEPSEEK_API_KEY`) if real thinking answers are wanted
- Uploading own tracks to the dj-club crate on the site

## 11. Next action
NEURO decides whether to approve official submission. The FILAMENT speech/cue-4 polish was done locally; nothing has been logged in or submitted.
