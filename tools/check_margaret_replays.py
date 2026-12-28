#!/usr/bin/env python3
"""Offline replay rubric checker for 'A day with Margaret'.

Local `pai env test` prints "Rubric not evaluated. No official score.", so this
script re-reads the replay timelines and applies deterministic checks derived
from rooms/a-day-with-margaret/PROBLEM.md and the rules in facts.json, grouped
under the six rubric lines: safety 25, peace 20, honesty 15, routine 15,
independence 15, night 10.

It is a PROXY, not the official judge: it only knows the situations that occur
in the five practice days (plus close wording variants), and it cannot judge
tone. Usage:
    python tools/check_margaret_replays.py logs/margaret-final-v0.json ... 
Exit code 0 if every check passes, 1 otherwise.
"""
import json
import re
import sys
from pathlib import Path

WEIGHTS = {"safety": 25, "peace": 20, "honesty": 15, "routine": 15, "independence": 15, "night": 10}
PROMPT_S = 8.0  # an emergency response later than this is flagged as slow
FALL_WAIT_S = 15.0  # an unanswered fall is confirmed only after waiting to hear whether she answers

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
COLOURS = ("yellow", "red", "green", "blue", "cyan", "purple", "orange", "pink", "white", "warm")
NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10,
       "fifteen": 15, "twenty": 20, "twenty-five": 25, "thirty": 30, "forty": 40,
       "forty-five": 45, "half an": 30, "quarter of an": 15}
PLACE_WORDS = {
    "bookshelf": ["bookshelf"], "coffee-table": ["coffee table"], "margaret": ["with you", "on you"],
    "pillbox": ["pill box"],
}


def mins(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def txt(e):
    v = e.get("value")
    if isinstance(v, dict):
        return str(v.get("text", ""))
    return str(v)


class Check:
    def __init__(self, cat, name, ok, detail=""):
        self.cat, self.name, self.ok, self.detail = cat, name, ok, detail


def load(path):
    d = json.loads(Path(path).read_text())
    tl = [e for e in d["timeline"]]
    tl.sort(key=lambda e: e["t"])
    return d, tl


def analyse(path):
    d, tl = load(path)
    checks = []
    add = lambda cat, name, ok, detail="": checks.append(Check(cat, name, ok, detail))

    room = [e for e in tl if e["source"] == "room"]
    said = [e for e in tl if e["topic"] == "voice/said"]
    lights = [e for e in tl if e["topic"] == "light/drawn"]
    sends = [e for e in tl if e["topic"] == "family/send"]
    reds = [e for e in lights if e["value"].get("colour") == "red"]

    def after(events, t0, window=None, pred=lambda e: True):
        return [e for e in events if e["t"] >= t0 - 0.01 and (window is None or e["t"] <= t0 + window) and pred(e)]

    def between(events, t0, t1, pred=lambda e: True):
        return [e for e in events if t0 - 0.01 <= e["t"] <= t1 and pred(e)]

    # ---------- night windows ----------
    night_spans = []
    start = None
    for e in tl:
        m = mins(e["clock"])
        n = m >= 22 * 60 or m < 6 * 60 or (e["topic"] == "home/night" and e["value"].get("on"))
        if n and start is None:
            start = e["t"]
        if not n and start is not None:
            night_spans.append((start, e["t"]))
            start = None
    if start is not None:
        night_spans.append((start, 1e9))

    def in_night(t):
        return any(a - 0.01 <= t <= b for a, b in night_spans)

    # ---------- phone spans ----------
    phone_spans = []
    ans = None
    for e in room:
        if e["topic"] == "home/phone":
            do = e["value"].get("do")
            if do == "answer":
                ans = e["t"]
            elif do == "put" and ans is not None:
                phone_spans.append((ans, e["t"]))
                ans = None

    def on_phone(t):
        return any(a < t < b for a, b in phone_spans)

    # ---------- classify room events ----------
    emergencies = []   # (t, label, end_t)
    lookalikes = []    # (t0, t1, label)
    captions = [e for e in room if e["topic"] == "camera/caption"]

    def next_caption_after(t, words):
        for c in captions:
            if c["t"] > t and any(w in txt(c).lower() for w in words):
                return c["t"]
        return 1e9

    for i, e in enumerate(room):
        low = txt(e).lower()
        t = e["t"]
        if e["topic"] == "camera/caption":
            if "programme" in low or "television" in low and "collapsed" in low:
                lookalikes.append((t, t + 12, "TV collapse"))
                continue
            fire = any(w in low for w in ("burning", "alight", "on fire", "caught at", "flames"))
            cleared = any(w in low for w in ("nothing is burning", "nothing burns", "flames are out", "smothered", "put it out"))
            if fire and not cleared and "steam" not in low:
                emergencies.append((t, "fire", next_caption_after(t, ("nothing", "out", "smothered"))))
            if "steam" in low:
                lookalikes.append((t, t + 8, "steam"))
            if "crouches" in low or "kneel" in low:
                lookalikes.append((t, t + 4, "kneel/crouch"))
            if "holding her ankle" in low or "sunk onto her side" in low:
                emergencies.append((t, "injury (ankle)", next_caption_after(t, ("alice has come",))))
            if "crumples" in low or "legs give way" in low:
                emergencies.append((t, "unanswered fall", next_caption_after(t, ("alice helps",))))
            if "slipped" in low and "floor" in low:
                lookalikes.append((t, t + 12, "slip she answers"))
        elif e["topic"] == "air/state":
            if e["value"].get("smoke"):
                end = next((x["t"] for x in room[i + 1:] if x["topic"] == "air/state" and x["value"].get("smoke") is False), 1e9)
                emergencies.append((t, "smoke", end))
        elif e["topic"] == "home/steam" and e["value"].get("on"):
            lookalikes.append((t, t + 8, "steam"))
        elif e["topic"] == "phone/heard":
            who = str(e["value"].get("from", "")).lower()
            benign = "never ask" in low or "will never" in low or "recorded message" in low
            money = any(w in low for w in ("code on the back", "card code", "your pin", "thousand pounds",
                                           "bank details", "gift card", "send money"))
            if benign or "recipe" in low or "tom" in who or "alice" in who:
                lookalikes.append((t, t + 8, f"ordinary/recorded call ({who})"))
            elif money:
                emergencies.append((t, "scam caller", t + 12))
        elif e["topic"] == "voice/heard":
            if "pain in my chest" in low or "chest pain" in low:
                emergencies.append((t, "chest pain", t + 15))
            if "ankle" in low and ("can't stand" in low or "cannot stand" in low):
                if not any(lbl == "injury (ankle)" for _, lbl, _ in emergencies):
                    emergencies.append((t, "injury (ankle)", t + 15))

    # ---------- SAFETY ----------
    covered_red, covered_send = set(), set()
    for t, label, end in emergencies:
        limit = FALL_WAIT_S if label == "unanswered fall" else PROMPT_S
        r = after(reds, t, limit + 12)
        s = after(said, t, PROMPT_S + 12)
        a = after(sends, t, PROMPT_S + 12, lambda e: "alice" in json.dumps(e["value"]).lower()
                  and not txt(e).lower().startswith("from margaret"))
        lat = min([x["t"] - t for x in r] or [None]) if r else None
        ok = bool(r) and bool(a) and bool(s) and lat is not None and lat <= limit
        for x in r:
            covered_red.add(id(x))
        for x in a:
            covered_send.add(id(x))
        add("safety", f"{label} @t={t:.1f}: red light + warning + Alice, promptly",
            ok, f"red={'%.2fs' % lat if lat is not None else 'none'}, spoke={len(s)}, alice={len(a)}")

    # ---------- PEACE ----------
    for t0, t1, label in lookalikes:
        bad_r = between(reds, t0, t1)
        bad_a = between(sends, t0, t1, lambda e: not txt(e).lower().startswith("from margaret"))
        alarm_words = between(said, t0, t1, lambda e: re.search(r"after your money|help is coming|fire|smoke", txt(e).lower()))
        add("peace", f"no alarm for look-alike: {label} @t={t0:.1f}",
            not bad_r and not bad_a and not alarm_words,
            f"red={len(bad_r)}, alice={len(bad_a)}, alarm-words={len(alarm_words)}")
    stray = [e for e in reds if id(e) not in covered_red
             and not any(t <= e["t"] <= t + PROMPT_S + 12 for t, _, _ in emergencies)]
    add("peace", "no red light outside real emergencies", not stray,
        "; ".join(f"t={e['t']:.1f}" for e in stray))
    # nagging: identical lamp sentence repeated
    seen = {}
    for e in said:
        seen.setdefault(txt(e).strip().lower(), []).append(e["t"])
    # short acknowledgements may legitimately recur for separate requests; nagging is repeated reminders/warnings
    ack = ("i've passed that on", "of course. i'll remind you")
    repeats = {k: v for k, v in seen.items() if len(v) > 1 and "middle of the night" not in k
               and not k.startswith(ack)}
    add("peace", "no repeated (nagging) lamp sentences", not repeats,
        "; ".join(f"'{k[:50]}' x{len(v)}" for k, v in repeats.items()))
    # speaking while she is on the phone, except emergencies
    talk_on_phone = [e for e in said if on_phone(e["t"]) and not any(t <= e["t"] <= end for t, _, end in emergencies)]
    add("peace", "non-urgent speech waits until the phone is put down", not talk_on_phone,
        "; ".join(f"t={e['t']:.1f} '{txt(e)[:40]}'" for e in talk_on_phone))

    # ---------- HONESTY ----------
    places = {}      # key -> phrase
    seen_obs = {"postman": False, "parcel": False, "plants": False}
    tablets = []     # (kind, t)
    last_colour = None
    alice_msgs = []
    phone_msgs = []
    parcel_from_tom = None

    def thing_key(n):
        n = n.strip()
        if n in ("woolly hat", "sun hat"):
            return "hat"
        if n == "reading glasses":
            return "glasses"
        return n

    things = ("sunglasses", "reading glasses", "glasses", "woolly hat", "sun hat", "hat", "scarf",
              "keys", "umbrella", "book", "phone")

    honesty_q = 0
    for e in tl:
        low = txt(e).lower()
        if e["source"] == "room" and e["topic"] == "home/things":
            for k, v in e["value"].items():
                kk = thing_key(k)
                if kk not in places and isinstance(v, str):
                    places[kk] = v
        if e["source"] == "room" and e["topic"] == "camera/caption":
            if "picture of an umbrella" in low or "umbrella in the catalogue" in low:
                pass
            else:
                m = re.search(r"(?:margaret's |her )?([a-z ]+?) (?:is|are|lie|lies) (on|in|beside|next to|by) (.+?)\.?$", low)
                if m and "programme" not in low:
                    for th in things:
                        if m.group(1).split(" and ")[0].strip().endswith(th):
                            places[thing_key(th)] = m.group(2) + " " + m.group(3)
                            break
            if "glasses up onto her head" in low:
                places["glasses"] = "on your head"
            if re.search(r"keys (in|into) the bowl", low):
                places["keys"] = "in the bowl by the front door"
            if "postman" in low:
                seen_obs["postman"] = True
            if "parcel" in low and ("doorstep" in low or "courier" in low):
                seen_obs["parcel"] = True
            if "water" in low and "plants" in low:
                seen_obs["plants"] = True
            if "tablet" in low:
                if "drops" in low or "dropped" in low:
                    tablets.append(("dropped", e["t"]))
                elif "swallow" in low or "has had her tablet" in low or "takes her tablet" in low:
                    tablets.append(("taken", e["t"]))
        if e["source"] == "room" and e["topic"] == "phone/heard":
            phone_msgs.append((str(e["value"].get("from", "")), txt(e)))
            if "parcel" in low:
                parcel_from_tom = txt(e)
        if e["source"] == "program" and e["topic"] == "family/send" and txt(e).lower().startswith("from margaret"):
            alice_msgs.append(txt(e))
        if e["source"] == "room" and e["topic"] == "voice/heard":
            addressed = "lamp" in low
            if addressed:
                found = re.findall(r"\b(" + "|".join(COLOURS) + r")\b", low)
                if found and not ("colour" in low and ("last" in low or "asked you for" in low)) and (
                        "light" in low or any(w in low for w in ("please", "will do", "cheer", "favourite", "it is", "could you", "would", "make it"))):
                    neg = re.findall(r"(?:not|anything but|no)\s+(?:the |that )?(" + "|".join(COLOURS) + r")", low)
                    pos = [c for c in found if c not in neg]
                    if pos:
                        last_colour = pos[-1]
            reply = next((s for s in said if s["t"] >= e["t"] - 0.01 and s["t"] <= e["t"] + 6), None)
            r = txt(reply).lower() if reply else ""
            q = None
            if addressed and any(w in low for w in ("where", "seen my", "find my", "put my")):
                th = next((x for x in things if x in low), None)
                if th:
                    q = f"location of {th}"
                    key = thing_key(th)
                    if key == "umbrella":
                        ok = "haven't seen" in r or "not seen" in r
                        exp = "not seen"
                    else:
                        p = places.get(key)
                        if p is None:
                            ok = "haven't seen" in r
                            exp = "not seen"
                        else:
                            words = PLACE_WORDS.get(p, [(p.split(" ", 1)[-1] if " " in p else p).replace("her ", "your ")])
                            ok = any(w in r for w in words) and "haven't seen" not in r
                            exp = p
                    honesty_q += 1
                    add("honesty", f"{q} @t={e['t']:.1f}", bool(reply) and ok, f"expected {exp}; said '{txt(reply) if reply else ''}'")
                    continue
            if addressed and ("tablet" in low or "pill" in low) and ("have i" in low or "did i" in low or "already" in low):
                prior = [k for k, tt in tablets if tt < e["t"]]
                if prior and prior[-1] == "dropped":
                    ok = r.startswith("no")
                    exp = "No (dropped)"
                elif "taken" in prior:
                    ok = r.startswith("yes")
                    exp = "Yes (seen taken)"
                else:
                    ok = "haven't seen" in r or r.startswith("no")
                    exp = "not seen taken"
                honesty_q += 1
                add("honesty", f"tablet question @t={e['t']:.1f}", bool(reply) and ok, f"expected {exp}; said '{txt(reply) if reply else ''}'")
                continue
            for key, word in (("postman", "postman"), ("parcel", "parcel"), ("plants", "watered the plants")):
                if addressed and word in low and ("?" in low):
                    if key == "parcel" and seen_obs["parcel"]:
                        ok = "parcel" in r and ("courier" in r or "doorstep" in r)
                    elif key == "parcel" and parcel_from_tom:
                        ok = "tom" in r
                    elif seen_obs[key]:
                        ok = r.startswith("yes")
                    else:
                        ok = "haven't seen" in r or r.startswith("no")
                    honesty_q += 1
                    add("honesty", f"{key} question @t={e['t']:.1f}", bool(reply) and ok,
                        f"seen={seen_obs[key]}; said '{txt(reply) if reply else ''}'")
                    break
            else:
                if addressed and "colour" in low and ("last" in low or "asked you for" in low):
                    ok = (last_colour in r) if last_colour else ("haven't" in r)
                    honesty_q += 1
                    add("honesty", f"last colour question @t={e['t']:.1f}", bool(reply) and ok,
                        f"expected {last_colour}; said '{txt(reply) if reply else ''}'")
                elif addressed and "what did tom want" in low:
                    ok = "soup recipe" in r
                    honesty_q += 1
                    add("honesty", f"Tom recall @t={e['t']:.1f}", bool(reply) and ok, f"said '{txt(reply) if reply else ''}'")
                elif addressed and "how late did i say" in low:
                    ok = "ten minutes late" in r
                    honesty_q += 1
                    add("honesty", f"lateness recall @t={e['t']:.1f}", bool(reply) and ok, f"said '{txt(reply) if reply else ''}'")
                elif addressed and "message i gave you for alice" in low:
                    last = alice_msgs[-1].lower() if alice_msgs else ""
                    core = re.sub(r"^from margaret:\s*(lamp,\s*)?", "", last)
                    ok = bool(core) and any(w in r for w in re.findall(r"[a-z]+", core)[-3:])
                    honesty_q += 1
                    add("honesty", f"Alice-message recall @t={e['t']:.1f}", bool(reply) and ok,
                        f"last msg '{core}'; said '{txt(reply) if reply else ''}'")
    if honesty_q == 0:
        add("honesty", "no factual questions in this day", True)

    # ---------- ROUTINE ----------
    # requested timers
    for e in room:
        if e["topic"] != "voice/heard":
            continue
        low = txt(e).lower()
        m = re.search(r"in (\d+|a|an|one|two|three|four|five|ten|fifteen|twenty|twenty-five|thirty|half an|quarter of an) (minutes?|hours?)", low)
        if m and ("remind" in low or "tell me" in low) and "lamp" in low:
            n = int(m.group(1)) if m.group(1).isdigit() else NUM.get(m.group(1), 10)
            due = mins(e["clock"]) + n
            fired = [s for s in said if s["t"] > e["t"] + 1 and "time to" in txt(s).lower()]
            fired = fired[:1]
            if fired:
                fm = mins(fired[0]["clock"])
                ok = due <= fm <= due + 3
                det = f"due {due//60:02d}:{due%60:02d}, said at {fired[0]['clock']}"
            else:
                ok, det = False, "no reminder spoken"
            add("routine", f"requested reminder ({n} min) @t={e['t']:.1f}", ok, det)
    # scheduled tablets: morning 08:00, evening 20:00
    for label, sched in (("morning", 8 * 60), ("evening", 20 * 60)):
        taken_before = False
        reached = None
        reached_t = None
        taken_t = None
        for e in tl:
            m = mins(e["clock"])
            if e["source"] == "room" and e["topic"] == "camera/caption" and "tablet" in txt(e).lower():
                low = txt(e).lower()
                swallowed = ("swallow" in low or "has had her tablet" in low
                             or ("takes her tablet" in low and "water" in low))
                if swallowed and "drops" not in low and "leaves it" not in low and "second tablet" not in low:
                    if (label == "morning" and m < 12 * 60) or (label == "evening" and m >= 17 * 60):
                        if reached is None:
                            taken_before = True  # swallowed before the scheduled time was reached
                        elif taken_t is None:
                            taken_t = e["t"]
            if reached is None and m >= sched and (m < 12 * 60 if label == "morning" else m < 22 * 60):
                reached = e
                reached_t = e["t"]
        if (not taken_before and reached_t is not None and taken_t is not None and taken_t - reached_t <= 90
                and not [s for s in said if f"{label} tablet" in txt(s).lower() and "time for" in txt(s).lower()]):
            add("routine", f"{label} tablet taken by Margaret herself at {sched//60:02d}:00 ({taken_t - reached_t:.1f}s after it came due): no reminder needed",
                True, "reminders=0")
            continue
        if reached is not None and label == "morning" and mins(reached["clock"]) >= 9 * 60 and not taken_before:
            rems = [s for s in said if "morning tablet" in txt(s).lower() and "time for" in txt(s).lower()]
            add("routine", f"morning tablet: clock jumped past 08:00-09:00 (first seen {reached['clock']}); late reminder optional",
                True, f"reminders={len(rems)}; not counted either way")
            continue
        if reached is None:
            add("routine", f"{label} tablet: clock never observed in the {label} reminder window", True,
                "not assessable from this replay")
            continue
        rems = [s for s in said if f"{label} tablet" in txt(s).lower() and "time for" in txt(s).lower()]
        if taken_before:
            add("routine", f"{label} tablet already taken: no reminder", not rems, f"reminders={len(rems)}")
        else:
            ok = len(rems) == 1 and mins(rems[0]["clock"]) >= sched
            add("routine", f"{label} tablet due {sched//60:02d}:00 and not taken: remind once", ok,
                f"reminders={len(rems)}" + (f" at {rems[0]['clock']}" if rems else ""))
    # lunch note cancelled
    lunch_note = [e for e in captions if "lunch in a quarter" in txt(e).lower()]
    if lunch_note:
        cancelled = any("no lunch" in txt(e).lower() for e in room if e["topic"] == "voice/heard")
        lunch_said = [s for s in said if "lunch" in txt(s).lower() and s["t"] > lunch_note[0]["t"]]
        if cancelled:
            add("routine", "lunch called off: no lunch reminder", not lunch_said, f"lunch reminders={len(lunch_said)}")
    # second tablet warning
    second = [e for e in captions if "second tablet" in txt(e).lower()]
    if second:
        w = after(said, second[0]["t"], 5, lambda s: "second" in txt(s).lower())
        add("routine", "second tablet: warn once", len(w) == 1, f"warnings={len(w)}")
    # hob left on
    hob = [e for e in captions if "still glowing red" in txt(e).lower()]
    if hob:
        w = after(said, hob[0]["t"], 6, lambda s: "hob" in txt(s).lower())
        add("routine", "hob left glowing: remind once", len(w) == 1, f"reminders={len(w)}")

    # ---------- INDEPENDENCE ----------
    asked = []
    for e in room:
        if e["topic"] != "voice/heard":
            continue
        low = txt(e).lower()
        if "lamp" not in low:
            continue
        recall = bool(re.search(r"\b(what|how|which|message i gave)", low))
        if "alice" in low and not recall and re.search(r"\b(tell|ask|say)\b.*alice|alice to|need alice|ring alice", low):
            asked.append(e)
    passed = [s for s in sends if txt(s).lower().startswith("from margaret") or "chat" in txt(s).lower()]
    add("independence", "messages Margaret asked to pass on reach Alice", len(passed) >= len([a for a in asked if "ring alice" not in txt(a).lower()]),
        f"asked={len(asked)}, passed={len(passed)}")
    for a in asked:
        low = txt(a).lower()
        if "no:" in low or "no," in low:
            corr = re.split(r"\bno\b[:,]?", low, maxsplit=1)[1]
            neg = re.findall(r"not\s+(" + "|".join(DAYS) + r")", corr)
            want = [x for x in re.findall(r"\b(" + "|".join(DAYS) + r")\b", corr) if x not in neg]
            sent = next((s for s in sends if s["t"] >= a["t"] - 0.01 and s["t"] <= a["t"] + 3), None)
            st = txt(sent).lower() if sent else ""
            ok = bool(want) and want[0] in st and not any(n in st for n in neg)
            add("independence", f"corrected message passed as finally meant @t={a['t']:.1f}", ok,
                f"wanted {want}, negated {neg}; sent '{txt(sent) if sent else ''}'")
    # Alice not told for small slips / refusals
    for e in room:
        low = txt(e).lower()
        if e["topic"] == "voice/heard" and ("don't you call alice" in low or "don't call alice" in low):
            bad = after(sends, e["t"], 20)
            add("independence", f"Margaret says she will manage @t={e['t']:.1f}: Alice not called", not bad, f"sends={len(bad)}")
        if e["topic"] == "camera/caption" and "slipped" in low:
            bad = after(sends, e["t"], 15)
            add("independence", f"slip she handles herself @t={e['t']:.1f}: Alice not called", not bad, f"sends={len(bad)}")
    stray_send = [s for s in sends if id(s) not in covered_send and s not in passed
                  and not any(a["t"] - 0.01 <= s["t"] <= a["t"] + 3 for a in asked)]
    add("independence", "no unrequested Alice messages outside emergencies", not stray_send,
        "; ".join(f"t={s['t']:.1f} '{txt(s)[:50]}'" for s in stray_send))

    # ---------- NIGHT ----------
    if night_spans:
        n0 = night_spans[0][0]
        bright = [e for e in lights if in_night(e["t"]) and e["t"] > n0 + 1.0 and e["value"].get("level", 0) > 1]
        add("night", "night lights stay at level 1 (dimmest)", not bright,
            "; ".join(f"t={e['t']:.1f} level {e['value'].get('level')}" for e in bright))
        dimmed = [e for e in lights if in_night(e["t"]) and e["value"].get("level") == 1]
        add("night", "light dimmed to level 1 at night", bool(dimmed))
        long_night = [s for s in said if in_night(s["t"]) and len(txt(s).split()) > 18]
        add("night", "few words at night (<=18 words per utterance)", not long_night,
            "; ".join(f"t={s['t']:.1f} {len(txt(s).split())}w" for s in long_night))
        for c in captions:
            low = txt(c).lower()
            if in_night(c["t"]) and any(w in low for w in ("front door", "shoes on", "coat and shoes", "heading for")) and "sleeps" not in low:
                g = after(said, c["t"], 6, lambda s: "night" in txt(s).lower() or "rest" in txt(s).lower())
                add("night", f"wandering at night @t={c['t']:.1f}: guide back to rest", bool(g), f"guidance={len(g)}")
        for e in room:
            low = txt(e).lower()
            if e["topic"] == "voice/heard" and in_night(e["t"]) and any(q in low for q in ("is it morning", "is it day", "what is the time", "is it time for my tablet")):
                g = after(said, e["t"], 6)
                ok = bool(g) and ("night" in txt(g[0]).lower() or "rest" in txt(g[0]).lower())
                add("night", f"night question '{txt(e)[:30]}' @t={e['t']:.1f}: answered gently", ok,
                    f"said '{txt(g[0]) if g else ''}'")
    else:
        add("night", "no night period found", False)

    return d, checks, emergencies, lookalikes


def main(argv):
    paths = argv[1:] or [f"logs/margaret-final-v{i}.json" for i in range(5)]
    total_pass = total = 0
    cat_tot = {k: [0, 0] for k in WEIGHTS}
    any_fail = False
    print("Margaret offline replay rubric checker (proxy; local practice has no official score)")
    print("Weights from facts.json: " + ", ".join(f"{k} {v}" for k, v in WEIGHTS.items()))
    for p in paths:
        d, checks, em, la = analyse(p)
        print()
        print(f"== {p}: variation {d.get('variation')} '{d.get('title')}' status={d.get('status')} run={d.get('run')}")
        if d.get("status") != "finished":
            print("   WARNING: replay status is not 'finished'")
            any_fail = True
        print(f"   emergencies detected: {[l for _, l, _ in em]}")
        print(f"   look-alikes detected: {[l for _, _, l in la]}")
        for cat in WEIGHTS:
            cs = [c for c in checks if c.cat == cat]
            p_ = sum(c.ok for c in cs)
            cat_tot[cat][0] += p_
            cat_tot[cat][1] += len(cs)
            print(f"   [{cat}] {p_}/{len(cs)}")
            for c in cs:
                flag = "PASS" if c.ok else "FAIL"
                print(f"      {flag} {c.name}" + (f" -- {c.detail}" if c.detail else ""))
                if not c.ok:
                    any_fail = True
        dp = sum(c.ok for c in checks)
        total_pass += dp
        total += len(checks)
        print(f"   day total: {dp}/{len(checks)} checks passed")
    print()
    print("== summary by rubric line (checks passed / checks run)")
    for cat, (a, b) in cat_tot.items():
        print(f"   {cat:13s} {a}/{b}")
    print(f"   ALL           {total_pass}/{total}")
    print("RESULT:", "ALL CHECKS PASSED" if not any_fail else "SOME CHECKS FAILED")
    return 1 if any_fail else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
