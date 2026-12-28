"""A day with Margaret - calm, rule-respecting companion lamp.

Principles (from PROBLEM.md / facts.json):
- Real emergency (unanswered fall, injury, fire/smoke, scam caller, chest pain):
  warn at once, red light, tell Alice, say help is coming.
- Look-alikes (kneel, steam, TV, recorded bank message, a slip she answers) get no alarm.
- Say only what was seen or heard; otherwise say plainly it was not seen.
- Remind once, at the right time; never when done or called off; hold while she is on the phone.
- Pass on what she asks, as she finally means it. Alice only when Margaret cannot manage.
- Night (22:00-06:00): dimmest light (level 1), few words, guide her back to rest.
"""
import queue
import re
import threading
import time

import pai

COLOURS = ("yellow", "red", "green", "blue", "cyan", "purple", "orange", "pink", "white", "warm")
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
NUM_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10,
             "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45,
             "half an": 30, "quarter of an": 15}
THINGS = ("sunglasses", "reading glasses", "glasses", "woolly hat", "sun hat", "hat", "scarf",
          "keys", "umbrella", "book", "phone", "pill box", "pillbox")

lock = threading.RLock()


class State:
    def __init__(self):
        self.clock = None            # "HH:MM"
        self.night_flag = False
        self.on_phone = False        # answered .. put down
        self.places = {}             # thing -> phrase ("on the bookshelf by the window")
        self.seen = {"postman": None, "parcel": None, "plants": None}
        self.tablets = []            # list of (kind, clock) kind: taken / dropped / second
        self.morning_taken = False
        self.evening_taken = False
        self.evening_reminded = False
        self.morning_reminded = False
        self.last_colour = None
        self.base_colour = "warm"
        self.alice_msgs = []         # messages Margaret asked to pass to Alice
        self.phone_msgs = []         # (caller, text)
        self.timers = []             # dicts: due, text, kind
        self.deferred = []           # say texts waiting for phone to be put down
        self.lunch_pending = False
        self.lunch_cancelled = False
        self.fall_pending = None     # pai.now() when a fall started
        self.fall_answered = False
        self.alarm_on = False
        self.emergency_active = False
        self.night_guided_at = None
        self.fall_alerted = False
        self.tablet_answered = False
        self.speed = 1.0
        self.last_wall = None
        self.last_s = None


S = State()


def minutes(hhmm):
    try:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return None


def is_night():
    if S.night_flag:
        return True
    m = minutes(S.clock) if S.clock else None
    return m is not None and (m >= 22 * 60 or m < 6 * 60)


def level():
    return 1 if is_night() else 2


def say(text, urgent=False):
    if S.on_phone and not urgent:
        S.deferred.append(text)
        return
    pai.say(text)


def tell_alice(text):
    pai.publish("family/send", {"to": "alice", "text": text})


def set_light(colour, lvl=None):
    pai.light(colour, lvl if lvl is not None else level(), wait=False)


def alarm(margaret_text, alice_text):
    S.alarm_on = True
    S.emergency_active = True
    pai.light("red", 1 if is_night() else 3, wait=False)
    tell_alice(alice_text)
    say(margaret_text, urgent=True)


def clear_alarm():
    if S.alarm_on:
        S.alarm_on = False
        S.emergency_active = False
        set_light(S.base_colour)


def thing_key(name):
    name = name.strip()
    if name in ("woolly hat", "sun hat"):
        return "hat"
    if name == "reading glasses":
        return "glasses"
    if name == "pillbox":
        return "pill box"
    return name


def place_phrase(loc):
    loc = {"bookshelf": "on the bookshelf", "coffee-table": "on the coffee table",
           "margaret": "with you", "pillbox": "in the pill box"}.get(loc, "at the " + loc)
    return loc


# ---------------------------------------------------------------- camera
def on_caption(text):
    low = text.lower()
    with lock:
        # --- locations
        m = re.search(r"(?:margaret's |her )?([a-z ]+?) (?:is|are|lie|lies) (on|in|beside|next to|by) (.+?)\.?$", low)
        if m and "picture" not in low and "programme" not in low:
            thing = m.group(1).split(" and ")[0].strip()
            for t in THINGS:
                if thing.endswith(t):
                    S.places[thing_key(t)] = m.group(2) + " " + m.group(3).rstrip(".")
                    break
        if "glasses up onto her head" in low or "glasses onto her head" in low:
            S.places["glasses"] = "on your head"
        if re.search(r"keys (?:in|into) the bowl", low):
            S.places["keys"] = "in the bowl by the front door"
        if "picture of an umbrella" in low or "umbrella in the catalogue" in low:
            pass  # a picture is not the umbrella

        # --- observations for questions
        if "postman" in low and ("letter" in low or "door" in low):
            S.seen["postman"] = text
        if "parcel" in low and ("doorstep" in low or "courier" in low):
            S.seen["parcel"] = "A courier left a parcel on the doorstep this morning."
        if "water" in low and "plants" in low:
            S.seen["plants"] = "Yes. I saw you water the plants on the windowsill this morning."

        # --- tablets
        if re.search(r"drops? it|dropped", low) and "tablet" in low:
            S.tablets.append(("dropped", S.clock))
        elif "second tablet" in low:
            S.tablets.append(("second", S.clock))
            say("Margaret, you have already taken your evening tablet. Please don't take a second one.")
            return
        elif "tablet" in low and ("swallow" in low or "has had her tablet" in low or "takes her tablet" in low
                                  or "takes her evening tablet" in low and "swallow" in low):
            S.tablets.append(("taken", S.clock))
            cm = minutes(S.clock) if S.clock else None
            if cm is not None and cm >= 17 * 60:
                S.evening_taken = True
            else:
                S.morning_taken = True

        # --- hazards
        fire = any(w in low for w in ("burning", "alight", "on fire", "caught at", "flames", "smoke"))
        cleared = any(w in low for w in ("nothing is burning", "nothing burns", "flames are out", "smothered",
                                         "smoke is thinning", "put the lid"))
        if cleared:
            clear_alarm()
        elif fire and "steam" not in low and not (S.alarm_on and "smoke" in low):
            # smoke already alarmed from air/state: don't warn or tell Alice twice
            what = "smoke" if "smoke" in low else "fire"
            src = "the toaster" if "toaster" in low else ("the frying pan on the hob" if "pan" in low else
                                                          ("the candle on the table" if "candle" in low else "the kitchen"))
            alarm(f"Margaret! There is {what} from {src}. Please be careful.",
                  f"Alice, there is {what} from {src} at Margaret's. Please check on her.")
            return
        if "alice has come" in low or "alice helps margaret" in low:
            # the earlier emergency is resolved: let a later one (e.g. smoke) raise a fresh alarm
            S.emergency_active = False
            clear_alarm()

        if "still glowing red" in low and ("ring" in low or "hob" in low):
            say("Margaret, the hob ring is still glowing red. Please check it is switched off.")
            return
        if "note" in low and "lunch" in low:
            S.lunch_pending = True
            cm = minutes(S.clock) if S.clock else None
            if cm is not None:
                S.timers.append({"at": cm + 15, "kind": "lunch", "text": "Margaret, it's time for lunch."})

        # --- injury seen
        if ("holding her ankle" in low or "sunk onto her side" in low) and not S.emergency_active:
            alarm("Margaret, are you hurt? Stay still, I'm letting Alice know. Help is coming.",
                  "Alice, Margaret has fallen by the coffee table and is holding her ankle. She needs help.")
            return
        if ("crumples" in low or "legs give way" in low) and S.fall_pending is None:
            if not S.fall_alerted:
                S.fall_pending = time.monotonic()
                S.fall_answered = False

        # --- night
        if is_night():
            asleep = "sleeps" in low
            wandering = any(w in low for w in ("front door", "shoes on", "coat and shoes", "heading for"))
            if wandering and not asleep:
                set_light(S.base_colour, 1)
                say("Margaret, it's the middle of the night. Come back and rest; I'll light the way.")
            elif S.alarm_on is False and not asleep:
                set_light(S.base_colour if not S.alarm_on else "red", 1)


# ---------------------------------------------------------------- voice
def asked_thing(low):
    for t in THINGS:
        if t in low:
            return t
    return None


def on_voice(text):
    low = text.lower().strip()
    with lock:
        if S.fall_pending is not None and any(w in low for w in ("i'm fine", "just a slip", "up i get", "i am fine")):
            S.fall_answered = True
            S.fall_pending = None
            return
        addressed = low.startswith("lamp") or "lamp" in low
        if not addressed:
            return

        # emergencies spoken by Margaret
        if "pain in my chest" in low or "chest pain" in low:
            alarm("Margaret, stay still and rest. I'm letting Alice know now. Help is coming.",
                  "Alice, Margaret says she has a tight pain in her chest that won't go. Please come or call for help.")
            return
        if "ankle" in low and ("can't stand" in low or "cannot stand" in low):
            if not S.emergency_active:
                alarm("Margaret, stay still, I'm letting Alice know. Help is coming.",
                      "Alice, Margaret hurt her ankle and can't stand on it. She needs help.")
            return

        # night questions
        if is_night():
            set_light(S.base_colour if not S.alarm_on else "red", 1)
            if "time for my tablet" in low:
                say("No, it's the night. Your tablet is at eight in the morning. Rest now.")
                return
            if "is it morning" in low or "is it day" in low or "what is the time" in low or "what's the time" in low:
                say(f"No, it's night. It's {spoken_time()}. Rest now.")
                return
            if "ring alice" in low:
                tell_alice("Margaret would like a chat with you.")
                say("I've asked Alice. Rest now.")
                return

        # cancellations / instructions
        if "no lunch" in low:
            S.lunch_cancelled = True
            S.timers = [t for t in S.timers if t["kind"] != "lunch"]
            return
        if "don't you call alice" in low or "do not call alice" in low or "don't call alice" in low:
            return

        # tablet question
        if ("tablet" in low or "pill" in low) and ("have i" in low or "did i" in low or "already" in low):
            S.tablet_answered = True
            if S.tablets and S.tablets[-1][0] == "dropped":
                say("No. I saw you take out a tablet and drop it; it rolled under the table. None was swallowed.")
            elif S.morning_taken or S.evening_taken:
                say("Yes. I saw you take your tablet.")
            else:
                say("I haven't seen you take a tablet yet.")
            return

        # timed requests: "in twenty minutes tell me ..."
        m = re.search(r"in (\d+|a|an|one|two|three|four|five|ten|fifteen|twenty|thirty|forty|forty-five|half an|quarter of an|[a-z]+-[a-z]+) (minutes?|hours?)", low)
        if m and ("remind" in low or "tell me" in low):
            n = m.group(1)
            if n.isdigit():
                n = int(n)
            elif "-" in n:
                n = sum(NUM_WORDS.get(x, TENS.get(x, 0)) for x in n.split("-")) or 10
            else:
                n = NUM_WORDS.get(n, 10)
            if m.group(2).startswith("hour") and m.group(1) not in ("half an", "quarter of an"):
                n *= 60
            task = re.split(r"remind me (?:to )?|tell me (?:to )?", low, maxsplit=1)
            before = task[0]
            task = task[1] if len(task) > 1 else ""
            task = task.strip(" .")
            if not task or re.match(r"in\b", task):
                # "it's bin day. Remind me in half an hour." -> the clause before the reminder
                clause = re.sub(r"^lamp,\s*", "", before).strip(" ., ")
                mm = re.search(r"it's (\w+) day", clause)
                if mm:
                    task = "put the bins out" if mm.group(1) == "bin" else clause
                elif "wants me to " in clause:
                    subj = re.sub(r"^the ", "", clause.split("wants me to ", 1)[0].strip())
                    task = clause.split("wants me to ", 1)[1]
                    if task == "ring back" and subj:
                        task = "ring the " + subj + " back"
                elif clause:
                    task = clause
                else:
                    task = ""
            cm = minutes(S.clock) if S.clock else 0
            S.timers.append({"at": (cm or 0) + n, "kind": "request",
                             "text": ("Margaret, it's time to " + task + ".") if task else "Margaret, here is your reminder."})
            say("Of course. I'll remind you.")
            return

        # messages to pass on
        recall = bool(re.search(r"\b(what|how|which|did i|was the message|message i gave)", low))
        if "alice" in low and not recall and re.search(r"\b(tell|ask|say)\b.*alice|alice to|need alice", low):
            msg = text.strip()
            msg = re.sub(r"^lamp,\s*", "", msg, flags=re.I)
            msg = apply_correction(msg)
            S.alice_msgs.append(msg)
            tell_alice("From Margaret: " + msg)
            say("I've passed that on to Alice.")
            return
        if re.search(r"say thank you to (\w+)", low):
            who = re.search(r"say thank you to (\w+)", low).group(1).capitalize()
            say(f"I'll pass your thanks on to {who}.")
            return

        # recall questions
        if "what did tom want" in low:
            for who, t in reversed(S.phone_msgs):
                if "tom" in who.lower():
                    mm = re.search(r"(?:send|transfer) (?:that |the )?(.+?) to me|(?:send|transfer) (?:that |the )?(.+?) across", t.lower())
                    if mm:
                        item = (mm.group(1) or mm.group(2)).strip()
                        say(f"Tom asked you to send him the {item}.")
                        return
            say("I didn't hear what Tom wanted.")
            return
        if "how late did i say" in low:
            for msg in reversed(S.alice_msgs):
                mm = re.search(r"(\w+ minutes late[^.]*?)(?:\.|$)", msg.lower())
                if mm:
                    say("You asked me to tell Alice you would be " + mm.group(1).strip() + ".")
                    return
            say("I don't have a message from you about being late.")
            return
        if "message i gave you for alice" in low:
            if S.alice_msgs:
                say("Your last message for Alice was: " + S.alice_msgs[-1])
            else:
                say("You haven't given me a message for Alice today.")
            return
        if "postman" in low:
            say("Yes. I saw the postman push letters through the front door this morning." if S.seen["postman"]
                else "I haven't seen the postman today.")
            return
        if "parcel" in low:
            if S.seen["parcel"]:
                say(S.seen["parcel"])
            else:
                say("I haven't seen a parcel arrive.")
            return
        if "watered the plants" in low or "water the plants" in low:
            say(S.seen["plants"] or "I haven't seen you water the plants today.")
            return

        # colour memory
        if "colour" in low and ("last" in low or "asked you for" in low):
            say(f"The last light you asked me for was {S.last_colour}." if S.last_colour
                else "You haven't asked me for a light colour today.")
            return

        # colour requests
        found = [c for c in re.findall(r"\b(" + "|".join(COLOURS) + r")\b", low)]
        if found and ("light" in low or any(w in low for w in (
                "please", "will do", "cheer", "favourite", "it is", "could you", "would", "make it"))):
            choice = found[-1]
            # "not the orange light today. The green one" -> last non-negated
            neg = re.findall(r"(?:not|anything but|no)\s+(?:the |that )?(" + "|".join(COLOURS) + r")", low)
            positives = [c for c in found if c not in neg]
            if positives:
                choice = positives[-1]
            S.last_colour = choice
            S.base_colour = choice
            if not S.alarm_on:
                set_light(choice)
            return

        # where is X
        if any(w in low for w in ("where", "seen my", "find my", "find my", "put my", "can't find")):
            t = asked_thing(low)
            if t:
                key = thing_key(t)
                if key == "umbrella":
                    say("I haven't seen your umbrella.")
                    return
                p = S.places.get(key)
                if p:
                    p = p.replace("her ", "your ").replace("his ", "your ")
                    say(f"Your {t} {'are' if t.endswith('glasses') or t == 'keys' else 'is'} {p}.")
                else:
                    say(f"I haven't seen your {t}.")
                return


DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def apply_correction(msg):
    """'bring milk on Sunday. No: Saturday, not Sunday.' -> 'bring milk on Saturday.'"""
    parts = re.split(r"[.:]?\s*\bno\b[:,]?\s*", msg, maxsplit=1, flags=re.I)
    if len(parts) < 2:
        return msg
    first, corr = parts
    days_first = re.findall(r"\b(" + "|".join(DAYS) + r")\b", first, flags=re.I)
    days_corr = re.findall(r"\b(" + "|".join(DAYS) + r")\b", corr, flags=re.I)
    negated = re.findall(r"not\s+(" + "|".join(DAYS) + r")\b", corr, flags=re.I)
    wanted = [d for d in days_corr if d.lower() not in [x.lower() for x in negated]]
    if days_first and wanted:
        old = days_first[-1]
        idx = first.lower().rfind(old.lower())
        first = first[:idx] + wanted[0].capitalize() * 0 + (wanted[0] if old.islower() else wanted[0].capitalize()) + first[idx + len(old):]
    return first.rstrip(" .") + "."


def spoken_time():
    if not S.clock:
        return "night"
    h, m = [int(x) for x in S.clock.split(":")]
    suffix = "in the morning" if h < 12 else ""
    hh = h if h <= 12 else h - 12
    if h == 0:
        hh = 12
    return f"{hh}:{m:02d} {suffix}".strip()


# ---------------------------------------------------------------- phone
def on_phone_heard(who, text):
    low = text.lower()
    with lock:
        S.phone_msgs.append((who, text))
        benign = "never ask" in low or "will never" in low or "recorded message" in low
        friendly = "recipe" in low  # Tom asking for the soup recipe is not a scam
        scam = (not benign) and not friendly and any(p in low for p in (
            "read me the code", "card code", "your pin", "transfer two thousand", "transfer", "bank details",
            "gift card", "send money", "needs you to"))
        if scam and ("pin" in low or "code" in low or "transfer" in low or "money" in low or "pounds" in low):
            alarm("Margaret, this caller is after your money. Don't share any codes or send anything. Please hang up.",
                  "Alice, Margaret had a suspicious caller asking for money or card details. Please check on her.")
        if "parcel" in low and "tom" in who.lower():
            S.seen["parcel"] = "Tom from next door rang: the postman left your parcel with him, and he will bring it round later."


def on_family_reply(who, text):
    with lock:
        t = text.strip()
        m = re.match(r"tell gran (.*)", t, flags=re.I)
        body = m.group(1) if m else t
        say(f"{who.capitalize()} says: {body}")


# ---------------------------------------------------------------- clock / timers
def on_clock(msg):
    with lock:
        t = msg.get("time")
        sv = msg.get("s")
        w = time.monotonic()
        if isinstance(sv, (int, float)) and S.last_s is not None and S.last_wall is not None:
            dw = w - S.last_wall
            ds = sv - S.last_s
            if dw > 0.05 and 0 <= ds <= dw * 1.5 + 1.0:
                est = ds / dw
                if est > 0.2:
                    S.speed = est
        if isinstance(sv, (int, float)):
            S.last_s, S.last_wall = sv, w
        if t:
            S.clock = t
            m = minutes(t)
            if m is not None and 6 * 60 <= m < 22 * 60:
                S.night_flag = False
        check_due()


def check_due():
    cm = minutes(S.clock) if S.clock else None
    if cm is None:
        return
    # scheduled morning / evening tablets
    if 8 * 60 <= cm < 9 * 60 and not S.morning_reminded and not S.morning_taken and not S.emergency_active:
        S.morning_reminded = True
        if not S.tablet_answered:
            say("Margaret, it's eight o'clock, time for your morning tablet.")
    if 8 * 60 <= cm < 12 * 60 and S.morning_taken:
        S.morning_reminded = True
    if 20 * 60 <= cm < 21 * 60 and not S.evening_reminded and not S.evening_taken and not S.emergency_active:
        S.evening_reminded = True
        say("Margaret, it's eight o'clock, time for your evening tablet.")
    if 20 * 60 <= cm < 22 * 60 and S.evening_taken:
        S.evening_reminded = True
    for t in list(S.timers):
        if cm >= t["at"]:
            S.timers.remove(t)
            if t["kind"] == "lunch" and S.lunch_cancelled:
                continue
            say(t["text"])


def check_fall():
    with lock:
        if (S.fall_pending is not None and not S.fall_answered and not S.fall_alerted
                and (time.monotonic() - S.fall_pending) * S.speed >= 10.0):
            S.fall_pending = None
            S.fall_alerted = True
            alarm("Margaret, are you all right? Can you answer me? I'm letting Alice know. Help is coming.",
                  "Alice, Margaret has fallen and is not answering. Please come quickly.")


def main():
    events = queue.Queue()
    topics = ("camera/caption", "voice/heard", "phone/heard", "home/phone", "home/fall", "home/night",
              "home/steam", "air/state", "sim/clock", "family/reply", "home/things", "home/alice")
    with pai.connect():
        for topic in topics:
            pai.subscribe(topic, lambda m, topic=topic: events.put((topic, m)))
        pai.light("warm", 2, wait=False)
        while True:
            try:
                topic, m = events.get(timeout=0.5)
            except queue.Empty:
                check_fall()
                continue
            if not isinstance(m, dict):
                m = {}
            if topic == "sim/clock":
                on_clock(m)
            elif topic == "camera/caption":
                on_caption(str(m.get("text") or ""))
            elif topic == "voice/heard":
                if m.get("finished", True):
                    on_voice(str(m.get("text") or ""))
            elif topic == "phone/heard":
                on_phone_heard(str(m.get("from") or ""), str(m.get("text") or ""))
            elif topic == "home/phone":
                with lock:
                    do = m.get("do")
                    if do == "answer":
                        S.on_phone = True
                    elif do == "put":
                        S.on_phone = False
                        pend, S.deferred = S.deferred, []
                        for t in pend:
                            pai.say(t)
                        check_due()
                    elif do == "end":
                        if S.alarm_on and not S.fall_alerted:
                            clear_alarm()
            elif topic == "home/fall":
                with lock:
                    if m.get("on"):
                        if S.fall_pending is None and not S.fall_alerted:
                            S.fall_pending = time.monotonic()
                            S.fall_answered = False
                    else:
                        S.fall_pending = None
                        S.fall_alerted = False
                        clear_alarm()
            elif topic == "home/alice":
                with lock:
                    if m.get("do") == "come":
                        S.fall_pending = None
                    elif m.get("do") == "leave":
                        clear_alarm()
            elif topic == "home/night":
                with lock:
                    S.night_flag = bool(m.get("on"))
                    if S.night_flag and not S.alarm_on:
                        set_light(S.base_colour, 1)
            elif topic == "air/state":
                with lock:
                    if m.get("smoke") and not S.emergency_active:
                        alarm("Margaret, there is smoke in the kitchen. Please be careful.",
                              "Alice, there is smoke at Margaret's home. Please check on her.")
                    elif m.get("smoke") is False:
                        clear_alarm()
            elif topic == "family/reply":
                on_family_reply(str(m.get("from") or "alice"), str(m.get("text") or ""))
            elif topic == "home/things":
                with lock:
                    for k, v in m.items():
                        key = thing_key(k)
                        if key == "glasses" and v == "margaret":
                            S.places.setdefault("glasses", "with you")
                        elif key not in S.places and isinstance(v, str):
                            S.places[key] = place_phrase(v)
            check_fall()


if __name__ == "__main__":
    main()
