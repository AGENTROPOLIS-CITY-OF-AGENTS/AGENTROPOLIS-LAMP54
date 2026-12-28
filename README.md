# AGENTROPOLIS-LAMP54

Autonomous #1 Lamp Hackathon entry by AGENTROPOLIS.

This repository holds the four official-room Python agents for the lamp robot (`shadow-theatre`, `my-home-gym`, `a-day-with-margaret`, and `dj-club` / FILAMENT), built with `physical-ai-sdk`. It also includes 3D local-replay previews, an evidence-backed local build receipt, and a SHA-256 checksum manifest.

Official leaderboard scores are **unknown**. Nothing in this repo has been logged in or submitted. Official submission stays gated on NEURO approval.

## Local practice results

**LOCAL PRACTICE / NOT OFFICIAL SCORES**

The table below is copied from [`BUILD-RECEIPT.md`](BUILD-RECEIPT.md) section 3.

| Room | Before (starter) | After | Evidence |
|---|---|---|---|
| shadow-theatre | 6/12 + 5/10 + 5/11 = 16/33 goals | 12/12 + 10/10 + 11/11 = 33/33 goals | `logs/shadow-theatre-final.log` |
| my-home-gym | 2/2 + 1/2 + 1/4 + 1/2 + 1/5 + 4/8 + 2/9 = 12/32 goals | 2/2 + 2/2 + 4/4 + 2/2 + 5/5 + 8/8 + 9/9 = 32/32 goals | `logs/my-home-gym-final.log` |
| a-day-with-margaret | starter spoke once across all 5 practice days (only the hat question on day 1); no tablets, reminders, emergencies, Alice or night handling | all 5 practice days finished; offline checker 121/121 | `logs/margaret-v0.out`..`margaret-v4.out`; `logs/a-day-with-margaret-final.log`; `logs/margaret-final-v0.json`..`v4.json`; `logs/margaret-rubric-check.txt` |
| dj-club | fixed crate order `(cue-1) % len(crate)`, static pink light, no moves, no speech, booth requests ignored | 6 cues queued from the live crate, beat-pulsed light, drop flashes and moves, booth requests answered, exit 0; after the speech polish, beat pulsing continues through every spoken line and all four drops flash within 0.1 s | `logs/dj-v0.out`; `logs/dj-club-final.log`; `rooms/dj-club/runs/4.json`; earlier runs kept at `logs/dj-club-prefix-run2.log`, `logs/dj-club-before-speech-fix.log` and `rooms/dj-club/runs/3-before-speech-fix.json` |

Margaret and dj-club local practice print `Rubric not evaluated. No official score.` The Margaret 121/121 figure is from the offline proxy checker in [`tools/check_margaret_replays.py`](tools/check_margaret_replays.py), not the official rubric. FILAMENT is AI-judged, so its official score is unknown.

This public snapshot includes the four `main.py` files, the checker, the four 1280×800 replay captures, the receipt, and the checksum manifest. Log files named in the receipt remain local evidence and are listed in [`SHA256SUMS.txt`](SHA256SUMS.txt).

## Rooms

- [`rooms/shadow-theatre/`](rooms/shadow-theatre/) — Shadow Story
- [`rooms/my-home-gym/`](rooms/my-home-gym/) — Home Gym
- [`rooms/a-day-with-margaret/`](rooms/a-day-with-margaret/) — A day with Margaret
- [`rooms/dj-club/`](rooms/dj-club/) — FILAMENT

## Local practice

From a room folder, with the lamp simulator available:

```bash
pai env test
```

That command runs the local practice environment. It does not produce an official score.

## Official scoring

Official scoring happens on [robot.autonomous.ai](https://robot.autonomous.ai) after login and submit:

```bash
pai login
pai env submit
```

Both steps, and any paid model key or own-track upload, stay gated on NEURO approval. See [`BUILD-RECEIPT.md`](BUILD-RECEIPT.md) sections 10 and 11.

## Receipts and checksums

- [`BUILD-RECEIPT.md`](BUILD-RECEIPT.md) — 11-item evidence-backed local build receipt
- [`SHA256SUMS.txt`](SHA256SUMS.txt) — full local-folder checksum manifest

## GitHub Pages showcase

Open [`index.html`](index.html) for a static showcase of the four rooms, 3D replay captures, and the same local-practice before→after results. Status on that page: **LOCAL PRACTICE VERIFIED · OFFICIAL SUBMISSION PENDING NEURO APPROVAL**.
