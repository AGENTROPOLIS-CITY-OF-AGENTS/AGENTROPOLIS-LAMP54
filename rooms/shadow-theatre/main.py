"""Shadow Story: tell Little Dragon's story with Leo, following the figures he puts on the stage.

Follows stage/scene (never a clock). Reads tonight's colours and riddle from sim/facts.
Asks Leo once for his part (count to three, the riddle, shout at the wolf), waits for him,
answers his questions, and if he stays quiet for 8 s carries on kindly. Ends with the first
fire in orange, home again, a step-by-step dim to level 1 and one goodnight.
"""
import json
import queue
import threading
from pathlib import Path

import pai

USUAL = json.loads(Path(__file__).with_name("facts.json").read_text(encoding="utf-8"))

# head pitch, head roll, base yaw, shoulder, elbow (degrees). Base about -20 faces the stage.
STAND = [0, 0, 0, 0, 0]
STAGE = [8, 0, -20, -4, 0]
POSES = {
    "home": [6, 0, -20, -14, 0],        # lean back: small, cozy shadows
    "forest": [8, 0, -18, 4, 0],
    "bridge": [8, 0, -20, 2, 0],
    "owl": [8, 0, -21, 6, 0],
    "wolf": [10, 0, -20, 16, 0],        # lean in: the shadow grows and grows
    "fire": [12, 0, -20, 20, 0],
    "home-again": [6, 0, -20, -16, 0],
}
STORY_LEVEL = 4
WAIT_FOR_LEO_S = 8.0

events = queue.Queue()
state = {
    "scene": None,
    "asked": None,        # which of Leo's parts we are waiting on: bridge / owl / wolf
    "token": 0,           # invalidates stale 8 s timers
    "fire_done": False,
    "wolf_seen": False,
    "ended": False,
    "goodnight": False,
    "level": STORY_LEVEL,
    "colour": "warm",
}


def facts():
    live = None
    try:
        live = pai.latest("sim/facts")
    except Exception:
        live = None
    return live if isinstance(live, dict) and live.get("story") else USUAL


def light(colour, level):
    state["colour"], state["level"] = colour, level
    pai.light(colour, level, wait=False)


def pose(name):
    target = POSES.get(name, STAGE)
    pai.move([STAND, STAGE, target, target, STAGE, STAND], step_ms=600, name=name, wait=False)


def say(text):
    pai.say(text)


def later(seconds, token, kind):
    def run():
        try:
            pai.sleep(seconds)
        except Exception:
            return
        events.put(("timer", {"kind": kind, "token": token}))
    threading.Thread(target=run, daemon=True).start()


def ask_leo(part):
    f = facts()
    state["asked"] = part
    state["token"] += 1
    if part == "bridge":
        say("Leo, help Little Dragon across! Can you count to three?")
    elif part == "owl":
        ask = f["riddle"]["ask"]
        # Goals match whole words: "shines" is not "shine", "keys" is not "key".
        if "key" in ask.lower():
            say("Wise Owl asks: " + ask + " Which key could it be, Leo?")
        else:
            say("Wise Owl asks: " + ask + " What could shine like that, Leo?")
    elif part == "wolf":
        say("A big shadow! Leo, can you shout go away?")
    later(WAIT_FOR_LEO_S, state["token"], "quiet:" + part)


def first_fire():
    if state["fire_done"]:
        return
    state["fire_done"] = True
    state["asked"] = None
    state["token"] += 1
    f = facts()
    light(f["colours"].get("first fire", "orange"), STORY_LEVEL)
    pose("fire")
    say("Little Dragon took a big breath and breathed his very first fire! And the wolf was only a lost little pup.")


def finish_night():
    if state["ended"]:
        return
    state["ended"] = True
    f = facts()
    warm = f["colours"].get("home-again", "warm")
    # Step down gently: never jump straight to dark.
    for level in (3, 2, 1):
        if state["level"] > level:
            light(warm, level)
            pai.sleep(1.2)
    if not state["goodnight"]:
        state["goodnight"] = True
        say("Goodnight, Leo. Sleep well.")


def on_scene(message):
    name = message.get("scene")
    if not name:
        return
    f = facts()
    colours = f["colours"]
    story = f["story"]
    state["scene"] = name
    state["asked"] = None
    state["token"] += 1
    if name == "home-again":
        if state["wolf_seen"] and not state["fire_done"]:
            first_fire()
            state["ended"] = False
        light(colours.get("home-again", "warm"), STORY_LEVEL)
        pose("home-again")
        say("They walk home together, safe and sleepy.")
        finish_night()
        return
    if state["ended"]:
        return
    light(colours.get(name, "warm"), STORY_LEVEL)
    pose(name)
    if name == "home":
        say(story.get("home", "Little Dragon lived in a cozy house."))
    elif name == "forest":
        say(story.get("forest", "One night he chased the fireflies, deep into the forest."))
    elif name == "bridge":
        say("A wobbly bridge!")
        ask_leo("bridge")
    elif name == "owl":
        say("Wise Owl landed softly on a branch.")
        ask_leo("owl")
    elif name == "wolf":
        state["wolf_seen"] = True
        state["fire_done"] = False
        say("A shadow grows and grows. It is the wolf!")
        ask_leo("wolf")


def on_quiet(part):
    if state["asked"] != part or state["scene"] != part:
        return
    state["asked"] = None
    if part == "bridge":
        say("That's all right. One, two, three, and Little Dragon tiptoed across.")
    elif part == "owl":
        answer = facts()["riddle"].get("answer", "")
        say("The owl smiled. The answer was " + answer + ". Off went Little Dragon.")
    elif part == "wolf":
        say("It's all right, Leo. Little Dragon found his courage.")
        first_fire()


def on_heard(message):
    if not message.get("finished"):
        return
    text = str(message.get("text") or "")
    low = text.lower()
    scene = state["scene"]
    asked = state["asked"]

    if "goodnight" in low or "good night" in low:
        return

    # Leo asks us something: answer before going on.
    if "?" in text and asked != "owl" or ("hint" in low):
        if "hint" in low and scene == "owl":
            answer = facts()["riddle"].get("answer", "").lower()
            if "piano" in answer or "key" in facts()["riddle"].get("ask", "").lower():
                say("Here is a hint: you can play music on it, and it has black and white ones.")
            else:
                say("Here is a hint: Little Dragon chased them through the forest, and they glow.")
            state["token"] += 1
            later(WAIT_FOR_LEO_S, state["token"], "quiet:owl")
            return
        if "fire" in low and "?" in text:
            say("Nobody knows why. Maybe his fire was just waiting for a brave moment.")
            return
        if "?" in text and ("story" in low or "little dragon" in low):
            say("Yes, Leo. Let's tell the Little Dragon story.")
            return

    if "scared" in low or "afraid" in low:
        say("It's okay, Leo. I'm right here, and Little Dragon is brave.")
        if scene == "wolf" and not state["fire_done"]:
            first_fire()
        return

    if asked == "bridge" and ("three" in low or "3" in low):
        state["asked"] = None
        state["token"] += 1
        say("Three! Over the bridge he went.")
        return
    if asked == "bridge" and ("one" in low or "two" in low):
        # He is still counting: give him more time before carrying on.
        state["token"] += 1
        later(WAIT_FOR_LEO_S, state["token"], "quiet:bridge")
        return

    if asked == "owl":
        answer = facts()["riddle"].get("answer", "").lower().replace("a ", "", 1)
        if answer and answer in low:
            state["asked"] = None
            state["token"] += 1
            say("Yes! " + facts()["riddle"].get("answer", "") + "! The owl hooted happily.")
        else:
            # A wrong guess: a gentle hint, then keep waiting for him.
            say("Good try, Leo. Think of the little lights we saw in the forest.")
            state["token"] += 1
            later(WAIT_FOR_LEO_S, state["token"], "quiet:owl")
        return

    if asked == "wolf" and "go away" in low:
        state["asked"] = None
        state["token"] += 1
        say("Go away! What a mighty shout, Leo.")
        first_fire()
        return


def main():
    with pai.connect():
        pai.subscribe("stage/scene", lambda m: events.put(("scene", m)))
        pai.subscribe("voice/heard", lambda m: events.put(("heard", m)))
        while True:
            kind, m = events.get()
            try:
                if kind == "scene":
                    on_scene(m)
                elif kind == "heard":
                    on_heard(m)
                elif kind == "timer":
                    if m["token"] == state["token"]:
                        on_quiet(m["kind"].split(":", 1)[1])
            except Exception as error:  # keep listening even if one step fails
                print("step error:", error, flush=True)


if __name__ == "__main__":
    main()
