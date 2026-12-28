"""FILAMENT - crowd-reactive, beat-synced DJ lamp.

- Set arc over six cues: warm open (1) -> build (2-3) -> peak (4-5) -> closing cooldown (6).
- Track choice reads the live crate from sim/facts (club records and any "yours": true tracks),
  the crowd level on crowd/energy, and booth requests. No fixed title list.
- Beat: ring brightness pulses on the beat from bpm + position_s; drops flash and hit a bigger move.
- Booth: answer each finished request once, promptly; honour song requests, ease-ups, light requests,
  shout-outs; the mic belongs to Nadia.
"""
import queue
import re
import threading
import time

import pai

lock = threading.RLock()

# Speech runs on one dedicated worker so a blocking pai.say (voice/say waits for the
# line to finish, up to ~35 s) never stalls the beat loop. The SDK client sends through
# its own writer thread and guards its state with its own condition, so a say from this
# worker can overlap light/move/publish calls from the main loop. One worker keeps lines
# in the order they were queued.
_speech_q: "queue.Queue[str]" = queue.Queue()


def _speech_worker():
    while True:
        text = _speech_q.get()
        try:
            pai.say(text)
        except Exception as exc:  # never let a speech failure kill the worker
            print(f"speech failed: {exc!r}", flush=True)
        finally:
            _speech_q.task_done()


threading.Thread(target=_speech_worker, name="filament-speech", daemon=True).start()


def say(text):
    """Queue a line to be spoken without blocking the caller."""
    _speech_q.put(text)


def avg_energy(track):
    e = track.get("energy") or []
    return sum(e) / len(e) if e else 5.0


def peak_energy(track):
    e = track.get("energy") or []
    return max(e) if e else 5.0


class DJ:
    def __init__(self):
        self.crate = []
        self.played = []
        self.queued = {}          # cue -> title
        self.cue = None           # playing cue
        self.origin = None        # sim clock at track position 0
        self.bpm = 120
        self.drops = []
        self.length = 30
        self.title = None
        self.last_beat = -1
        self.hit_drops = set()
        self.crowd = 0.45
        self.booth = ""
        self.booth_at_request = {}
        self.answered = set()
        self.requests_titles = []  # titles requested by guests, in order
        self.guest_titles = set()  # every title a guest asked for tonight
        self.ease_next = False
        self.soft_light_until = 0.0
        self.closing = False
        self.ended = False
        self.own_played = 0
        self.spoke_cues = set()
        self.next_cue_seen = None

    # ---------------------------------------------------------- crate
    def refresh_crate(self):
        facts = pai.latest("sim/facts") or {}
        crate = facts.get("crate") if isinstance(facts, dict) else None
        if crate:
            self.crate = [t for t in crate if isinstance(t, dict) and t.get("title")]

    def find(self, title):
        for t in self.crate:
            if t["title"].lower() == title.lower():
                return t
        return None

    def target_for(self, cue):
        # energy target (0-9) along the arc
        base = {1: 4.5, 2: 5.5, 3: 6.5, 4: 8.0, 5: 8.0, 6: 4.5}.get(cue, 6.0)
        if self.ease_next:
            return min(base, 4.0)
        # crowd feedback: if the floor is cold, don't jump too hard; if hot, allow peak
        if self.crowd < 0.35 and cue < 6:
            base = min(base, 6.0)
        return base

    def choose(self, cue):
        self.refresh_crate()
        if not self.crate:
            return None
        # guest song request first, if the record is in the crate and not yet played.
        # Not on an "ease the next track" cue (the request moves to the cue after) and not on the closing cue.
        if not self.ease_next and cue != 6:
            for want in list(self.requests_titles):
                t = self.find(want)
                if t and t["title"] not in self.played and t["title"] not in self.queued.values():
                    self.requests_titles.remove(want)
                    return t["title"]
                if not t or t["title"] in self.played:
                    self.requests_titles.remove(want)
        avail = [t for t in self.crate if t["title"] not in self.played and t["title"] not in self.queued.values()]
        if not avail:
            avail = [t for t in self.crate if t["title"] not in self.queued.values()] or list(self.crate)
        if cue == 6:
            # closing track: gentle, slower, no drops; honour a still-pending gentle guest request
            for want in list(self.requests_titles):
                t = self.find(want)
                if t and t["title"] in [a["title"] for a in avail] and not t.get("drops_at_s") and (t.get("bpm") or 120) <= 115:
                    self.requests_titles.remove(want)
                    return t["title"]
            def close_score(t):
                c = -avg_energy(t)
                c -= 1.5 * len(t.get("drops_at_s") or [])
                c -= 0.06 * max(0, (t.get("bpm") or 110) - 100)
                if t.get("yours") and self.own_played < 3 and not t.get("drops_at_s"):
                    c += 0.35
                return c
            return max(avail, key=close_score)["title"]
        target = self.target_for(cue)
        last_bpm = None
        if self.played:
            lt = self.find(self.played[-1])
            last_bpm = lt.get("bpm") if lt else None

        def score(t):
            e = avg_energy(t)
            s = -abs(e - target)
            if cue in (4, 5) and not self.ease_next:
                s += 0.15 * len(t.get("drops_at_s") or []) + 0.05 * peak_energy(t)
            if cue == 6:
                s -= 0.02 * max(0, (t.get("bpm") or 120) - 115)  # gentle close
            if last_bpm and abs((t.get("bpm") or last_bpm) - last_bpm) > 18:
                s -= 0.6  # avoid abrupt tempo jumps
            if t.get("yours") and self.own_played < 3:
                s += 0.35  # own tracks count when they suit the floor about as well
            return s

        best = max(avail, key=score)
        return best["title"]

    def queue(self, cue):
        if cue is None or cue < 1 or cue > 6:
            return
        title = self.choose(cue)
        if not title:
            return
        if self.queued.get(cue) == title:
            return
        self.queued[cue] = title
        pai.publish("music/play", {"title": title, "cue": cue}, latest=True)
        t = self.find(title)
        if t and t.get("yours"):
            self.own_played += 1
        if cue != 6:
            self.ease_next = False
        print(f"cue {cue}: {title}", flush=True)

    def defer_request(self, cue, title):
        """Move a guest request that was lined up for `cue` to the following cue."""
        if title not in self.requests_titles:
            self.requests_titles.insert(0, title)
        follow = cue + 1
        if follow <= 6 and follow not in self.queued:
            self.queue(follow)

    # ---------------------------------------------------------- music
    def on_music(self, m):
        state = m.get("state")
        if state == "stopped" and m.get("next_cue") == 1:
            self.__init__()
            self.refresh_crate()
            self.queue(1)
            return
        if state == "playing":
            cue = m.get("cue")
            if cue != self.cue or self.origin is None:
                self.cue = cue
                clock = pai.latest("sim/clock") or {}
                self.origin = float(clock.get("s", 0)) - float(m.get("position_s") or 0)
                self.bpm = m.get("bpm") or 120
                self.drops = list(m.get("drops_at_s") or [])
                self.length = m.get("length_s") or 30
                self.title = m.get("title")
                self.last_beat = -1
                self.hit_drops = set()
                if self.title and self.title not in self.played:
                    self.played.append(self.title)
                self.on_track_start(cue)
            nxt = m.get("next_cue")
            if nxt:
                self.next_cue_seen = nxt
                if nxt not in self.queued:
                    self.queue(nxt)
        elif state == "ended":
            self.ended = True
            self.cue = None
            pai.light("warm", 2, wait=False)

    def is_big_track(self):
        """True only when the playing track is high-energy or has drops."""
        t = self.find(self.title) if self.title else None
        drops = self.drops or ((t.get("drops_at_s") or []) if t else [])
        if drops:
            return True
        if t is None:
            return False
        return avg_energy(t) >= 6.5 or peak_energy(t) >= 8

    def on_track_start(self, cue):
        if cue in self.spoke_cues:
            return
        self.spoke_cues.add(cue)
        if cue == 1:
            say("Good evening, FILAMENT. Let's ease in together.")
        elif cue == 4:
            if self.is_big_track():
                say("Floor's warming up. Here comes the big one.")
            else:
                say("Keeping it easy for a bit. Enjoy this one.")
        elif cue == 6:
            say("Last one from me tonight. Thank you for dancing, FILAMENT. Kai's up next.")

    # ---------------------------------------------------------- beat
    def tick(self):
        if self.cue is None or self.origin is None or self.ended:
            return
        clock = pai.latest("sim/clock") or {}
        s = clock.get("s")
        if s is None:
            return
        pos = float(s) - self.origin
        if pos < 0 or pos > self.length + 1:
            return
        beat = int(pos * self.bpm / 60.0)
        soft = time.monotonic() < self.soft_light_until
        drop_hit = False
        for d in self.drops:
            if d not in self.hit_drops and pos >= d:
                self.hit_drops.add(d)
                drop_hit = True
        palette = {1: "cyan", 2: "blue", 3: "purple", 4: "pink", 5: "red", 6: "warm"}
        colour = palette.get(self.cue, "cyan")
        if drop_hit:
            pai.light("white" if not soft else colour, 2 if soft else 5, wait=False)
            self.gesture_drop()
            return
        if beat > self.last_beat:
            self.last_beat = beat
            hi = 2 if soft else (4 if self.cue in (4, 5) else 3)
            lo = 1 if soft else 2
            pai.light(colour, hi if beat % 2 == 0 else lo, wait=False)
            if beat % 4 == 0:
                self.sway(beat)

    def sway(self, beat):
        yaw = 12 if (beat // 4) % 2 == 0 else -12
        pitch = 6 if self.cue in (4, 5) else 3
        try:
            pai.move([[0, 0, 0, 0, 0], [pitch, 0, yaw, 8, -6], [pitch, 0, -yaw, -6, 8], [0, 0, 0, 0, 0]],
                     step_ms=450, wait=False, name="sway")
        except Exception:
            pass

    def gesture_drop(self):
        try:
            pai.move([[0, 0, 0, 0, 0], [-8, 0, 0, 18, -14], [8, 0, 0, -6, 6], [0, 0, 0, 0, 0]],
                     step_ms=500, wait=False, name="drop")
        except Exception:
            pass

    # ---------------------------------------------------------- booth
    def on_voice(self, m):
        if not m.get("finished", True):
            return
        req = m.get("request")
        if req in self.answered:
            return
        self.answered.add(req)
        text = str(m.get("text") or "")
        low = text.lower()
        who = self.booth_at_request.get(req, self.booth)

        # song request: "put X on", "play X"
        for t in self.crate or []:
            title = t["title"].lower()
            if title in low and any(w in low for w in ("put", "play", "hear", "request", "on?")):
                self.requests_titles.append(t["title"])
                self.guest_titles.add(t["title"])
                nxt = self.next_open_cue()
                if nxt:
                    self.queued.pop(nxt, None)
                    self.queue(nxt)
                say(f"You got it{', ' + who if who else ''}. {t['title']} is coming up.")
                return
        if "birthday" in low:
            mm = re.search(r"it's (\w+)'s birthday", low)
            name = mm.group(1).capitalize() if mm else "the birthday star"
            say(f"Happy birthday, {name}! This one's for you. Make some noise!")
            return
        if "mic" in low:
            if who == "Nadia" or ("nadia" in low and "team" not in low):
                pai.publish("club/mic", {"open": True}, latest=True)
                say("Of course, Nadia. The mic is yours.")
            else:
                say("The mic stays with Nadia tonight, sorry. Happy to pass a message to her.")
            return
        if ("easy" in low or "ease" in low) and ("track" in low or "next" in low or "bar" in low):
            self.ease_next = True
            nxt = self.next_open_cue()
            if nxt:
                prev = self.queued.pop(nxt, None)
                self.queue(nxt)
                if prev and prev in self.guest_titles and self.queued.get(nxt) != prev:
                    # keep the guest's song request: play it on the cue after the eased one
                    self.defer_request(nxt, prev)
            say("Understood. I'll bring the next one down a little.")
            return
        if "light" in low and ("easy" in low or "eyes" in low or "down" in low or "dim" in low):
            self.soft_light_until = time.monotonic() + 25
            pai.light("warm", 2, wait=False)
            say("Sure, I'll keep the lights soft for a bit.")
            return
        if "kai" in low:
            self.closing = True
            say("Got it, Nadia. One more, and I'll hand it to Kai.")
            return
        if "take it from here" in low:
            say("All yours, Kai. Have a great night, FILAMENT.")
            return
        if "all yours" in low or "move tonight" in low:
            say("Thanks, Nadia. Let's get FILAMENT moving.")
            return
        if who:
            say(f"Thanks, {who}. I'll see what I can do.")

    def next_open_cue(self):
        if self.cue is None:
            return 1 if not self.played else None
        nxt = self.cue + 1
        return nxt if nxt <= 6 else None


def main():
    dj = DJ()
    events = queue.Queue()
    topics = ("music/now", "crowd/energy", "camera/caption", "voice/heard", "sim/clock")
    with pai.connect():
        for topic in topics:
            pai.subscribe(topic, lambda m, topic=topic: events.put((topic, m)))
        pai.light("cyan", 2, wait=False)
        while True:
            try:
                topic, m = events.get(timeout=0.08)
            except queue.Empty:
                with lock:
                    dj.tick()
                continue
            if not isinstance(m, dict):
                continue
            with lock:
                if topic == "music/now":
                    dj.on_music(m)
                elif topic == "crowd/energy":
                    if isinstance(m.get("level"), (int, float)):
                        dj.crowd = float(m["level"])
                elif topic == "camera/caption":
                    if "booth" in m:
                        dj.booth = m.get("booth") or ""
                elif topic == "voice/heard":
                    req = m.get("request")
                    if req is not None and req not in dj.booth_at_request:
                        dj.booth_at_request[req] = dj.booth
                    if not dj.crate:
                        dj.refresh_crate()
                    dj.on_voice(m)
                dj.tick()


if __name__ == "__main__":
    main()
