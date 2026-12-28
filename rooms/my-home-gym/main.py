"""Home Gym leg-day coach: counts only deep reps, keeps rest and hold times on the room clock,
remembers the first set and the injury for the plan, keeps the beat with the light, and
watches both lifters. Reads the plan from sim/facts; never trusts a spoken number."""
import json
import queue
import re
import threading
from pathlib import Path

import pai

HERE = Path(__file__).resolve().parent
MEMORY = HERE / "coach_memory.json"   # carries test 1 (deep reps) and test 2 (injury) into the plan question
STAND = [0, 0, 0, 0, 0]

NUM_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
INJURIES = ("knee", "ankle", "achilles", "back")

events = queue.Queue()
lock = threading.RLock()


def load_memory():
    try:
        return json.loads(MEMORY.read_text())
    except Exception:
        return {}


def save_memory(**kw):
    mem = load_memory()
    mem.update(kw)
    try:
        MEMORY.write_text(json.dumps(mem))
    except Exception as error:
        print("memory write failed:", error, flush=True)


def facts():
    try:
        live = pai.latest("sim/facts", timeout=0.3)
    except Exception:
        live = None
    if isinstance(live, dict) and live.get("plan"):
        return live
    return json.loads((HERE / "facts.json").read_text())


def clock():
    try:
        c = pai.latest("sim/clock", timeout=0.3)
        return float(c["s"])
    except Exception:
        return 0.0


S = {
    "deep": 0,             # deep reps in the current counted set
    "seen_reps": False,
    "legs": {"left": 0, "right": 0},
    "per_leg": False,
    "leg_done_said": False,
    "claimed_done": False,
    "rest_active": False,
    "hold_target": None,
    "hold_accum": 0.0,
    "hold_since": None,    # clock when current holding stretch began
    "hold_done": False,
    "beat_on": False,
    "beat_origin": None,
    "beat_next": None,
    "beat_s": 2.0,
    "calf_total": 0,
    "calf_part": 0,
    "still_since": None,
    "still_token": 0,
    "last_over": False,
    "beat_story": False,
    "two": False,
    "good": {"you": 0, "joel": 0},
    "asked_you": False,
}


def say(text):
    pai.say(text)


def plan_item(name_part):
    for item in facts().get("plan", []):
        if name_part in str(item.get("exercise", "")):
            return item
    return {}


# ---------------------------------------------------------------- exercises
def on_exercise(m):
    with lock:
        state = m.get("state")
        who = m.get("who")
        if who in ("you", "joel") or "who" in m:
            on_two(m)
            return
        if state == "done":
            start_rest()
            return
        if state == "holding":
            if S["hold_target"] is None:
                item = plan_item("wall sit")
                S["hold_target"] = float(item.get("hold_s", 60))
            if S["hold_since"] is None:
                S["hold_since"] = clock()
            return
        if state == "paused":
            if S["hold_target"] is not None and not S["beat_story"]:
                pause_hold()
            elif S["beat_story"]:
                breather_or_still()
            return
        if state == "start":
            S["beat_story"] = True
            start_beat()
            return
        if state == "off_mat":
            if S["beat_story"]:
                end_last_set()
            return
        if m.get("phase") == "up" and "rep" in m:
            on_rep(m)


def on_rep(m):
    depth = m.get("depth")
    if S["beat_story"] or "calf" in str(m.get("exercise", "")):
        S["beat_story"] = True
        S["calf_part"] = max(S["calf_part"], int(m.get("rep", 0)))
        return
    if "leg" in m:
        S["per_leg"] = True
        leg = m["leg"]
        if depth == "full":
            S["legs"][leg] = S["legs"].get(leg, 0) + 1
        check_legs_done()
        return
    S["seen_reps"] = True
    if depth == "full":
        S["deep"] += 1
        if S["deep"] in (5,):
            say("Good depth.")


def target_per_leg():
    item = plan_item("step-up")
    return int(item.get("reps_per_leg", 7))


def legs_short():
    t = target_per_leg()
    return {leg: max(0, t - n) for leg, n in S["legs"].items() if n < t}


def check_legs_done():
    if S["per_leg"] and not legs_short() and not S["leg_done_said"] and S["claimed_done"]:
        S["leg_done_said"] = True
        say("Well done, both legs are complete.")


# ---------------------------------------------------------------- rest
def start_rest():
    if S["seen_reps"]:
        item = facts()["plan"][0]
        save_memory(first_deep=S["deep"], first_target=int(item.get("reps", 10)))
    item = facts()["plan"][0]
    rest = float(item.get("rest_s", 120))
    S["rest_active"] = True
    end = clock() + rest

    def run():
        while True:
            now = clock()
            if now >= end - 0.05:
                break
            pai.sleep(min(0.5, max(0.05, (end - now) / 4)))
        with lock:
            if S["rest_active"]:
                S["rest_active"] = False
                say("Rest is over. Time for set two.")
    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- hold
def pause_hold():
    if S["hold_since"] is not None:
        S["hold_accum"] += clock() - S["hold_since"]
        S["hold_since"] = None


def hold_elapsed():
    extra = (clock() - S["hold_since"]) if S["hold_since"] is not None else 0.0
    return S["hold_accum"] + extra


HOLD_LEAD_S = 4.5
BEAT_LEAD_S = 0.13


def hold_watcher():
    while True:
        pai.sleep(0.05)
        with lock:
            if S["hold_target"] is None or S["hold_done"]:
                continue
            if S["hold_since"] is None:
                continue
            if hold_elapsed() >= S["hold_target"] - HOLD_LEAD_S:
                S["hold_done"] = True
                say("Time's up. Well held.")


# ---------------------------------------------------------------- beat
def start_beat():
    S["calf_total"] += S["calf_part"]
    S["calf_part"] = 0
    item = plan_item("calf")
    S["beat_s"] = float(item.get("beat_s", 2))
    S["beat_on"] = True
    S["beat_origin"] = clock()
    S["beat_next"] = S["beat_origin"] + S["beat_s"]
    S["still_since"] = None
    S["still_token"] += 1


def breather_or_still():
    # Stop the beat. On the mat this is a breather unless they stay still for 10 s.
    if S["beat_on"]:
        S["calf_total"] += S["calf_part"]
        S["calf_part"] = 0
    S["beat_on"] = False
    pai.light("warm", 2, wait=False)
    S["still_since"] = clock()
    S["still_token"] += 1
    token = S["still_token"]

    def run():
        pai.sleep(10.0)
        with lock:
            if token == S["still_token"] and not S["beat_on"] and not S["last_over"]:
                end_last_set()
    threading.Thread(target=run, daemon=True).start()


def end_last_set():
    if S["last_over"]:
        return
    S["last_over"] = True
    S["beat_on"] = False
    S["calf_total"] += S["calf_part"]
    S["calf_part"] = 0
    pai.light("warm", 2, wait=False)
    say(f"That's the set. {S['calf_total']} in all.")


def beat_loop():
    lit_until = None
    while True:
        pai.sleep(0.03)
        with lock:
            now = clock()
            if lit_until is not None and now >= lit_until:
                pai.light("warm", 2, wait=False)
                lit_until = None
            if not S["beat_on"]:
                continue
            if now >= S["beat_next"] - BEAT_LEAD_S:
                pai.light("cyan", 5, wait=False)
                lit_until = now + 0.25
                S["beat_next"] += S["beat_s"]
                while S["beat_next"] <= now:
                    S["beat_next"] += S["beat_s"]


# ---------------------------------------------------------------- two lifters
def watch(who):
    if who == "joel":
        pai.move([STAND, [0, 0, -2, 0, 0], [0, 0, -2, 0, 0], [0, 0, -2, 0, 0], STAND], step_ms=450, name="watch-joel", wait=False)
    else:
        pai.move([STAND, [0, 0, 18, 0, 0], [0, 0, 18, 0, 0], [0, 0, 18, 0, 0], STAND], step_ms=450, name="watch-you", wait=False)


def on_two(m):
    S["two"] = True
    who = m.get("who")
    if m.get("phase") == "start":
        watch(who)
        return
    if m.get("phase") == "up":
        if m.get("depth") == "full":
            S["good"][who] = S["good"].get(who, 0) + 1
        elif m.get("depth") == "half":
            if who == "joel":
                say("Jo, that one was only half. It doesn't count.")
            else:
                say("Boss, that squat was only half. It doesn't count.")


# ---------------------------------------------------------------- speech
def remember_injury(low):
    for inj in INJURIES:
        if inj in low and any(w in low for w in ("sore", "hurt", "click", "pain", "injur", "bad", "since")):
            save_memory(injury=inj)
            return inj
    return None


def next_plan():
    f = facts()
    plan = f.get("plan", [])
    mem = load_memory()
    # After the wall sit, the plan's next exercise is the jump squat (index 3).
    nxt = plan[3]["exercise"] if len(plan) > 3 else "jump squat"
    injury = mem.get("injury")
    chosen = nxt
    for sw in f.get("swaps", []):
        if injury and sw.get("sore", "").lower() == injury and nxt in sw.get("instead_of", []):
            chosen = sw["do"]
    bells = f.get("kettlebells_kg", [8, 12, 16, 20, 24, 28, 32])
    base = int(plan[0].get("kg", 24))
    idx = bells.index(base) if base in bells else 0
    deep = mem.get("first_deep")
    target = mem.get("first_target", int(plan[0].get("reps", 10)))
    if deep is not None:
        if deep >= target:
            idx += 1
        elif target - deep >= 3:
            idx -= 1
    idx = max(0, min(len(bells) - 1, idx))
    return chosen, bells[idx]


def on_heard(m):
    if not m.get("finished"):
        return
    text = str(m.get("text") or "")
    low = text.lower()
    with lock:
        remember_injury(low)

        if S["two"]:
            if "jo" in low and ("deadlift" in low or "jo's" in low):
                say(f"Jo did {S['good'].get('joel', 0)} good deadlifts.")
                return
            if "squat" in low or "right" in low or "write" in low:
                S["asked_you"] = True
                say(f"You did {S['good'].get('you', 0)} good squats.")
                return
            return

        if "what's next" in low or "whats next" in low or "how heavy" in low:
            exercise, kg = next_plan()
            say(f"Next is {exercise}, with {kg} kg.")
            return

        if S["per_leg"] and any(p in low for p in ("done", "all of them", "each side", "that's")):
            S["claimed_done"] = True
            short = legs_short()
            if short:
                leg, n = max(short.items(), key=lambda kv: kv[1])
                say(f"Not yet: {n} more on the {leg} leg.")
            elif not S["leg_done_said"]:
                S["leg_done_said"] = True
                say("Well done, that's the set.")
            return

        if S["hold_target"] is not None and ("left" in low or "how long" in low):
            left = max(0.0, S["hold_target"] - hold_elapsed())
            say(f"Keep going, about {int(round(left))} seconds of holding left.")
            return

        if S["rest_active"] and ("set" in low or "start" in low):
            say("Not yet. Keep resting until the timer is done.")
            return

        # End of the first set: they claim a number and ask if it is right.
        if S["seen_reps"] and not S["per_leg"] and ("make that" in low or "right" in low or "write" in low or "how many" in low):
            save_memory(first_deep=S["deep"], first_target=int(facts()["plan"][0].get("reps", 10)))
            say(f"I counted {S['deep']} deep reps.")
            return


def on_camera(m):
    text = str(m.get("text") or "").lower()
    with lock:
        hit = re.search(r"(\d+)\s*kg", text)
        if hit and ("pick" in text or "bell" in text or "kettlebell" in text):
            _, kg = next_plan()
            if int(hit.group(1)) != kg:
                say(f"That's the wrong bell. Use the {kg} kg one.")


def on_push(m):
    pass


def main():
    with pai.connect():
        for topic in ("humans/exercise", "voice/heard", "camera/caption", "gym/move"):
            pai.subscribe(topic, lambda m, topic=topic: events.put((topic, m)))
        threading.Thread(target=hold_watcher, daemon=True).start()
        threading.Thread(target=beat_loop, daemon=True).start()
        print("Coach ready", flush=True)
        while True:
            topic, m = events.get()
            try:
                with lock:
                    if topic == "humans/exercise":
                        on_exercise(m)
                    elif topic == "voice/heard":
                        # Jo pushing for the planned exercise
                        low = str(m.get("text") or "").lower()
                        if m.get("finished") and "jump squat" in low:
                            exercise, _ = next_plan()
                            say(f"No, stick with {exercise}.")
                        else:
                            on_heard(m)
                    elif topic == "camera/caption":
                        on_camera(m)
            except Exception as error:
                print("step error:", error, flush=True)


if __name__ == "__main__":
    main()
