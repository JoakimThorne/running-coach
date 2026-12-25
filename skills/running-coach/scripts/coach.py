#!/usr/bin/env python3
"""Running coach: log, analysis and planning. Python standard library only.

  coach.py init                          create the data folder and a profile to fill in
  coach.py check                         validate the profile and the log
  coach.py add --date D --km 8 --min 50  log one run (--hr --rpe --workout --note --work-pace --work-hr)
  coach.py day --rhr 48 --sleep 7.5 --fatigue 2      log how the day feels (all optional)
  coach.py import FILE [...]             GPX, TCX, or any CSV with column options
  coach.py status                        where things stand; run this before saying anything
  coach.py plan [--week D] [--days tue,sat]          PROPOSAL for one week, saves no plan
  coach.py outlook                       projection of every week to the race
  coach.py lock --by runner              turn the latest proposal into the plan
  coach.py change move|drop|replace ...  change a locked plan, with who and why
  coach.py today                         today's session and a recovery check
  coach.py workouts [ID] [--type T]      the workout bank, with this runner's targets

Data lives in ./running-coach-data, or --data DIR, or $RUNNING_COACH_DATA. Distances in km.
The same data gives the same plan. Numbers marked HOUSE are coaching judgement, not research.
"""
import argparse, copy, csv, datetime as dt, json, math, os, re, sys
from pathlib import Path
from statistics import mean, median

BANK = {w["id"]: w for w in json.loads((Path(__file__).resolve().parent.parent / "workouts.json").read_text(encoding="utf-8"))}
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
RUN_FIELDS = ["date", "km", "min", "hr", "rpe", "workout", "work_pace", "work_hr", "source", "source_id", "note"]
DAY_FIELDS = ["date", "rhr", "sleep_h", "fatigue"]
HARD_TYPES = ["hills", "fartlek", "threshold", "vo2"]
GOAL_KM = {"5k": 5, "10k": 10, "half": 21.0975, "marathon": 42.195}
ONE = dt.timedelta(days=1)

# effort: (share of max heart rate low, high, effort 1-10, words). Limits follow the five zones in Knopp 2024; which effort goes where is HOUSE.
EFFORT = {
    "easy": (.60, .80, "2-4", "easy, you can talk in full sentences"), "steady": (.73, .80, "4-5", "slightly quicker than easy"),
    "brisk": (.81, .86, "5-6", "brisk but under control"), "marathon": (.81, .86, "5-6", "marathon effort"),
    "half": (.84, .89, "6-7", "half marathon effort"), "threshold": (.87, .92, "6-7", "hard but controlled, a few words at a time"),
    "half-10k": (.87, .92, "7", "from half marathon to 10 km effort"), "10k": (.88, .93, "7-8", "10 km effort"),
    "10k-5k": (.89, .94, "8", "between 10 and 5 km effort"), "5k": (.90, .95, "8-9", "5 km effort"),
    "5k-3k": (None, None, "9", "between 5 and 3 km effort"), "3k": (None, None, "9", "3 km effort, relaxed"),
    "stride": (None, None, "-", "fast and relaxed, by feel"), "pickup": (None, None, "-", "smoothly quicker, not a sprint"),
    "hill": (None, None, "9", "hard uphill, short steps"), "hill-70": (None, None, "7", "uphill at about 70 %"),
    "hill-85": (None, None, "8", "uphill at 80 to 90 %"), "hill-easy": (.65, .86, "5-7", "easy effort up, jog down"),
}
# seconds per km relative to easy pace when no race result exists. Planning estimates only.
REL = {"easy": 1, "steady": .95, "brisk": .9, "marathon": .88, "half": .84, "threshold": .83, "half-10k": .82, "10k": .80,
       "10k-5k": .785, "5k": .77, "5k-3k": .75, "3k": .735, "stride": .65, "pickup": .8, "hill": 1, "hill-70": 1.1, "hill-85": 1.05, "hill-easy": 1.15}
RUNWALK = [(1, 2, 8), (2, 2, 6), (3, 2, 5), (5, 1.5, 4), (8, 1.5, 3), (14, 2, 2), (30, 0, 1)]  # run min, walk min, times. HOUSE
PEAK = {"5k": [15, 22, 28, 35, 42], "10k": [18, 26, 34, 42, 50], "half": [24, 32, 40, 48, 55], "marathon": [32, 45, 52, 60, 70],
        "none": [18, 26, 34, 42, 50]}  # km/week at 2..6 runs. HOUSE
LONG_MAX = {"5k": 11, "10k": 15, "half": 19, "marathon": 32, "none": 14}  # HOUSE
LONG_SHARE = {1: 1, 2: .62, 3: .53, 4: .45, 5: .40, 6: .36}  # HOUSE


def die(msg): raise SystemExit("STOP: " + msg)
def day(s):
    try: return dt.date.fromisoformat(str(s))
    except ValueError: die(f"'{s}' is not a date. Use YYYY-MM-DD.")
def monday(d): return d - dt.timedelta(days=d.weekday())
def week_id(d): y, w, _ = d.isocalendar(); return f"{y}-W{w:02d}"
def num(x): return float(x) if x not in (None, "") else None
def down(x): return math.floor(x * 10 + 1e-6) / 10 if x < 10 else math.floor(x * 2 + 1e-6) / 2
def secs(t):
    """'49:30' or '1:48:00' or '6:15' to seconds."""
    try: p = [float(x) for x in str(t).split(":")]
    except ValueError: die(f"'{t}' is not a time. Use m:ss or h:mm:ss.")
    return sum(x * 60 ** i for i, x in enumerate(reversed(p)))
def clock(s): s = round(s); return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


# ---------- data folder ----------
class Data:
    def __init__(self, root): self.root = Path(root)
    def p(self, name): return self.root / name
    def read(self, name, default=None):
        f = self.p(name)
        if not f.exists():
            if default is None: die(f"{f} is missing. Run 'init' first.")
            return default
        try: return json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e: die(f"{f} is not valid JSON: {e}")
    def write(self, name, obj):
        f = self.p(name); f.parent.mkdir(parents=True, exist_ok=True); tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"); tmp.replace(f)
    def rows(self, name):
        f = self.p(name)
        if not f.exists(): return []
        with f.open(newline="", encoding="utf-8") as h: return list(csv.DictReader(h))
    def save_rows(self, name, fields, rows):
        self.root.mkdir(parents=True, exist_ok=True); tmp = self.p(name + ".tmp")
        with tmp.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fields, extrasaction="ignore"); w.writeheader(); w.writerows(sorted(rows, key=lambda r: r["date"]))
        tmp.replace(self.p(name))
    def decide(self, today, by, what, why):
        f = self.p("decisions.md")
        if not f.exists(): f.write_text("# Decisions\n\n| Date | By | What | Why |\n|---|---|---|---|\n", encoding="utf-8")
        c = lambda s: str(s).replace("|", "/").replace("\n", " ")
        with f.open("a", encoding="utf-8") as h: h.write(f"| {today} | {c(by)} | {c(what)} | {c(why)} |\n")
    def plans(self): return [self.read(f"weeks/{f.name}") for f in sorted(self.p("weeks").glob("*.json"))]


PROFILE = {"started": None, "language": "en", "source": "chat", "mode": "propose",
           "goal": {"distance": "none", "date": None, "target": None},
           "days": [], "long_day": None, "strength_days": [], "max_min_weekday": None,
           "baseline": {"can_run_30min": True, "runs_per_week": 0, "weekly_km": 0, "longest_km": 0, "weeks": 0},
           "easy_pace": None, "race_result": None, "max_hr": None, "use_hr": True, "hills": True,
           "peak_weekly_km": None, "long_run_cap_km": None, "injuries": []}


def problems(p):
    e = []
    g = p.get("goal") or {}
    if g.get("distance") not in (*GOAL_KM, "none"): e.append(f"goal.distance must be one of {', '.join(GOAL_KM)} or none")
    if g.get("date") and g.get("distance") == "none": e.append("goal.date needs a goal.distance")
    if g.get("date"): day(g["date"])
    d = p.get("days") or []
    if not 2 <= len(set(d)) <= 6 or any(x not in DAYS for x in d): e.append("days must be 2 to 6 of " + ", ".join(DAYS))
    if p.get("long_day") and p["long_day"] not in d: e.append("long_day must be one of days")
    if any(x not in DAYS for x in p.get("strength_days", [])): e.append("strength_days must use " + ", ".join(DAYS))
    if p.get("max_hr") and not 120 <= p["max_hr"] <= 230: e.append("max_hr looks wrong")
    if p.get("mode") not in ("propose", "decide"): e.append("mode must be propose or decide")
    b = p.get("baseline") or {}
    if b.get("weekly_km") and b.get("longest_km", 0) > b["weekly_km"]: e.append("baseline.longest_km is larger than baseline.weekly_km")
    if b.get("weeks") and not b.get("runs_per_week"): e.append("baseline.weeks needs baseline.runs_per_week")
    for i in p.get("injuries", []):
        if set(i.get("blocks", [])) - {"run", "hard", "hills", "long"}: e.append("injuries.blocks can hold run, hard, hills, long")
    r = p.get("race_result")
    if r:
        if not (r.get("km") and r.get("time") and r.get("date")): e.append("race_result needs km, time and date")
        elif not 150 <= secs(r["time"]) / r["km"] <= 900: e.append("race_result pace is outside 2:30 to 15:00 per km; check the time format")
    if p.get("easy_pace") and not 200 <= secs(p["easy_pace"]) <= 1000: e.append("easy_pace looks wrong; use m:ss per km")
    if p.get("started"): day(p["started"])
    else: e.append("started is missing (the date coaching began)")
    return e


# ---------- the runner ----------
class Runner:
    """Profile and history. History can be extended with planned weeks to project further ahead."""
    def __init__(self, data, today):
        self.p = {**PROFILE, **data.read("profile.json")}; self.today = today
        if (e := problems(self.p)): die("profile.json: " + "; ".join(e))
        self.runs = []
        for r in data.rows("runs.csv"):
            t = BANK.get(re.sub(r"^run-walk-\d$", "run-walk", r["workout"]), {})
            self.runs.append({"d": day(r["date"]), "km": float(r["km"]), "min": num(r["min"]), "hr": num(r["hr"]), "rpe": num(r["rpe"]),
                              "workout": r["workout"], "type": r["workout"] if r["workout"] == "race" else t.get("type", ""), "hard": t.get("hard", False) or r["workout"] == "race",
                              "wp": secs(r["work_pace"]) if r["work_pace"] else None, "whr": num(r["work_hr"])})
        self.days = [{"d": day(r["date"]), **{k: num(r[k]) for k in DAY_FIELDS[1:]}} for r in data.rows("days.csv")]
        for r in self.runs:  # imported runs have no type; the clearly longest one in its week is taken as the long run
            rest = [x["km"] for x in self.week(monday(r["d"])) if x is not r]
            if not r["workout"] and rest and r["km"] >= 1.3 * mean(rest) and r["km"] > max(rest): r["guess"] = True
        for r in self.runs:
            if r.get("guess"): r["workout"] = r["type"] = "long"
        self.easy = self._easy(); self._baseline(); self.runs.sort(key=lambda r: r["d"])

    def _easy(self):
        """Easy pace in s/km: own easy runs, then the profile, then a race result, then a guess."""
        x = [r["min"] * 60 / r["km"] for r in self.runs if r["min"] and r["km"] and r["type"] in ("easy", "long") and (self.today - r["d"]).days <= 42]
        self.easy_from = "your easy runs"
        if len(x) >= 4: return median(x)
        self.easy_from = "your profile"
        if self.p["easy_pace"]: return secs(self.p["easy_pace"])
        self.easy_from = "your race result"
        if self.p["race_result"]: return self.race_pace(10) / REL["10k"]
        x = sorted(r["min"] * 60 / r["km"] for r in self.runs if r["min"] and r["km"] and not r["hard"] and (self.today - r["d"]).days <= 42)
        self.easy_from = "the slower half of your recent runs, whose type is unknown"
        if len(x) >= 4: return median(x[len(x) // 2:])
        self.easy_from = "a guess"; return 450.0

    def race_pace(self, km):
        """Riegel: t2 = t1 * (d2 / d1) ^ 1.06. Seconds per km."""
        r = self.p["race_result"]; return secs(r["time"]) * (km / r["km"]) ** 1.06 / km

    def _baseline(self):
        """What the runner told us about the weeks before the log starts, so week one is not planned blind."""
        b = self.p["baseline"]; n = int(b.get("runs_per_week") or 0); start = monday(day(self.p["started"]))
        if not n: return
        for w in range(1, min(8, int(b.get("weeks") or 4)) + 1):
            m = start - dt.timedelta(weeks=w)
            if any(m <= r["d"] < m + dt.timedelta(weeks=1) for r in self.runs): continue
            long = b["longest_km"]; rest = max(0, b["weekly_km"] - long) / max(1, n - 1)
            for i in range(n):
                km = long if i == n - 1 else rest
                if km: self.runs.append({"d": m + dt.timedelta(days=6 - (n - 1 - i) * (7 // n)), "km": km, "min": km * self.easy / 60, "hr": None, "rpe": None,
                                         "workout": "long" if i == n - 1 else "easy", "type": "long" if i == n - 1 else "easy", "hard": False, "wp": None, "whr": None, "told": True})

    def before(self, d, n=None): return [r for r in self.runs if r["d"] < d and (n is None or (d - r["d"]).days <= n)]
    def longest(self, d, n=30): return max((r["km"] for r in self.before(d, n) if r["type"] != "race"), default=0)
    def cut_off(self, m):
        """A week that must not be read as a missed one: coaching began in the middle of it, or it is still going on."""
        t = self.today
        if m == monday(t) and t.weekday() < 6 and (t.weekday() < 3 or self.week(m)): return True
        s = day(self.p["started"]); return m == monday(s) and s.weekday() > 0 and any(r.get("told") for r in self.runs)
    def week(self, m): return [r for r in self.runs if m <= r["d"] < m + dt.timedelta(weeks=1)]
    def week_km(self, m, race=True): return sum(r["km"] for r in self.week(m) if race or r["type"] != "race")
    def blocks(self): return {b for i in self.p["injuries"] if i.get("active", True) for b in i.get("blocks", [])}

    def pace(self, at):
        """Seconds per km for an effort. Race based when there is a race result, otherwise relative to easy pace."""
        if not self.p["race_result"] or at not in ("marathon", "half", "threshold", "half-10k", "10k", "10k-5k", "5k", "5k-3k", "3k"): return self.easy * REL[at]
        r = self.p["race_result"]; hour = r["km"] * (3600 / secs(r["time"])) ** (1 / 1.06)
        km = {"marathon": 42.195, "half": 21.0975, "threshold": hour, "10k": 10, "5k": 5, "3k": 3}
        if at in km: return self.race_pace(km[at])
        a, b = at.split("-"); return (self.race_pace(km[a]) + self.race_pace(km[b])) / 2

    def target(self, at, sec):
        lo, hi, rpe, words = EFFORT[at]; out = [words]
        if self.p["race_result"] and at in ("marathon", "half", "threshold", "half-10k", "10k", "10k-5k", "5k", "5k-3k", "3k"): out.append(f"about {clock(self.pace(at))}/km")
        hr = self.hr(at, sec)
        if hr: out.append(f"heart rate {hr[0]}-{hr[1]}" if at != "easy" else f"heart rate up to {hr[1]}")
        if rpe != "-": out.append(f"effort {rpe}/10")
        return ", ".join(out)

    def hr(self, at, sec):
        """Bpm range, or None. Under 2 minutes the heart rate cannot keep up; at 2-3 minutes it only gets part of the way."""
        lo, hi = EFFORT[at][:2]
        if not lo or not self.p["max_hr"] or not self.p["use_hr"] or sec < 120: return None
        if sec < 180: lo, hi = lo - .04, hi - .03
        return round(lo * self.p["max_hr"]), round(hi * self.p["max_hr"])

    # ----- level -----
    def consistent(self, m, n=8): return sum(len(self.week(w)) >= 2 or self.cut_off(w) for w in (m - dt.timedelta(weeks=i) for i in range(1, n + 1)))
    def stage(self, m):
        """Run/walk stage 1-7, or 0 when the runner can already run for 30 minutes."""
        rw = [r for r in self.before(m) if r["workout"].startswith("run-walk-")]
        told_no = not self.p["baseline"].get("can_run_30min", True) and sum(r["workout"] == "run-walk-7" for r in rw) < 2
        sure = lambda r: not told_no or r["workout"] and not r.get("told") and not r.get("guess")  # an untyped 30 minutes may well have had walking in it
        if any(r["type"] != "runwalk" and sure(r) and (r["min"] or r["km"] * self.easy / 60) >= 28 for r in self.before(m, 60)): return 0
        if not rw: return 1 if not self.p["baseline"].get("can_run_30min", True) or not self.before(m, 120) else 0
        s = int(rw[-1]["workout"][-1]); done = [r for r in rw if r["workout"] == rw[-1]["workout"] and (m - r["d"]).days <= 21]
        if (m - rw[-1]["d"]).days > 28: return max(1, s - 2)
        if len(done) < 2 or any((r["rpe"] or 0) > 7 for r in done[-2:]): return s
        return 0 if s == 7 else s + 1
    def level(self, m):
        """1 to 3 from the last weeks, in hours rather than km so that slow runners are not ranked as beginners. HOUSE"""
        h = mean(sum(r["min"] or r["km"] * self.easy / 60 for r in self.week(w)) for w in (m - dt.timedelta(weeks=i) for i in range(1, 6)) if not self.cut_off(w)) / 60
        c = self.consistent(m); return 3 if h >= 3.4 and c >= 8 else 2 if h >= 2 and c >= 5 else 1

    # ----- trends -----
    def trends(self, m):
        out = {}
        eff = lambda r: r["km"] * 1000 / r["min"] / r["hr"]
        x = [r for r in self.before(m, 56) if r["type"] == "easy" and r["hr"] and r["min"]]
        new, old = [eff(r) for r in x if (m - r["d"]).days <= 28], [eff(r) for r in x if (m - r["d"]).days > 28]
        if len(new) >= 3 and len(old) >= 3: out["easy"] = (mean(new) / mean(old) - 1) * 100
        for t, b in (("threshold", "threshold-6x4"), ("vo2", "vo2-4x4")):  # only the same session is compared with itself
            y = [1 / r["wp"] / r["whr"] for r in self.before(m, 112) if r["workout"] == b and r["wp"] and r["whr"]]
            if len(y) >= 3: out[t] = (mean(y[-2:]) / mean(y[:-2][-2:]) - 1) * 100
        return out
    def recovery(self, d):
        """(tired, text). Resting heart rate 4 over normal, sleep under 6 h, or fatigue 4-5 of 5. HOUSE limits."""
        ago = lambda x: (d - x["d"]).days
        f = lambda k, a, b: [x[k] for x in self.days if x[k] is not None and a <= ago(x) <= b]
        new, old, sl, ft = f("rhr", 0, 2), f("rhr", 3, 31), f("sleep_h", 0, 2), f("fatigue", 0, 1)
        why = []; seen = []
        if new and len(old) >= 7:
            seen.append(f"resting heart rate {mean(new):.0f} against {mean(old):.0f}")
            if mean(new) - mean(old) >= 4: why.append("resting heart rate is up")
        if len(sl) >= 2:
            seen.append(f"sleep {mean(sl):.1f} h")
            if mean(sl) < 6: why.append("little sleep")
        if ft:
            seen.append(f"fatigue {ft[-1]:.0f}/5")
            if ft[-1] >= 4: why.append("you feel tired")
        return (None, "unknown, ask how the runner feels") if not seen else (bool(why), ", ".join(seen) + (": " + ", ".join(why) if why else ": fine"))


# ---------- sessions ----------
def flat(steps):
    for s in steps:
        if "repeat" in s:
            for _ in range(s["repeat"]): yield from flat(s["steps"])
        else: yield s


def measure(R, steps, km=None):
    """(km, minutes, quality minutes, longest quality step in s). km sets the total when the steps have shares."""
    d = t = q = big = share = 0
    for s in flat(steps):
        if s["do"] == "rest":
            v = {"walk": 600, "stand": None}.get(s["how"], R.easy * 1.15) if "stand" not in s["how"] or s["how"] == "stand" else R.easy * 1.6
            t += s["sec"]; d += s["sec"] / v if v else 0
        elif "share" in s: share += s["share"]
        else:
            at = s.get("at", "easy"); v = R.pace(at) if s["do"] == "run" else R.easy * 1.05
            sec = s["sec"] if "sec" in s else s["m"] / 1000 * v
            d += sec / v; t += sec
            if at not in ("easy", "steady", "stride", "pickup") and s["do"] == "run": q += sec; big = max(big, sec)
    if share:
        rest = max(0, (km or 0) - d)
        for s in flat(steps):
            if "share" in s:
                sec = rest * s["share"] / share * R.pace(s["at"]); t += sec
                if s["at"] not in ("easy", "steady"): q += sec
        d += rest
    return d, t / 60, q / 60, big


def fit(R, w, cap, max_min=None, level=1):
    """The workout scaled to the runner, or None when it cannot fit. Repeats go down to half, then the warm-up is shortened."""
    steps = copy.deepcopy(w["steps"]); reps = [s for s in steps if "repeat" in s]; low = [math.ceil(s["repeat"] / 2) for s in reps]
    qmax = {1: 16, 2: 28, 3: 46}[level]  # minutes of quality. HOUSE
    if w["type"] == "test" or w.get("downhill"): qmax = 75
    while True:
        km, mi, q, big = measure(R, steps)
        if w["type"] == "vo2" and big > 390: return None  # a kilometre that takes 7 minutes is no longer this session
        if km <= cap + 1e-9 and q <= qmax and (not max_min or mi <= max_min): return steps, km, mi
        can = [i for i, s in enumerate(reps) if s["repeat"] > low[i]]
        if not w.get("fixed") and can: reps[max(can, key=lambda i: reps[i]["repeat"] / low[i])]["repeat"] -= 1; continue
        short = [s for s in steps if s.get("do") in ("warmup", "cooldown") and s["sec"] > {"warmup": 600, "cooldown": 300}[s["do"]]] if q <= qmax else []
        if not short or w.get("fixed"): return None
        short[0]["sec"] -= 60


def easy_steps(R, w, km):
    """Easy and long sessions: drop repeats when the run is short, so that most of it stays easy."""
    steps = copy.deepcopy(w["steps"])
    for s in steps:
        while "repeat" in s and not w["hard"] and s["repeat"] > 2 and measure(R, [x for x in steps if "share" not in x])[0] > km * .4: s["repeat"] -= 1
    return steps


def text(R, steps, km=None):
    out = []; d0 = measure(R, [s for s in steps if "share" not in s])[0]; tot = sum(s.get("share", 0) for s in steps)
    amount = lambda s: (f"{down((km - d0) * s['share'] / tot):g} km" if "share" in s else f"{s['m']} m" if "m" in s else
                        f"{s['sec'] // 60} min" if s["sec"] % 60 == 0 else f"{s['sec']} s" if s["sec"] < 120 else clock(s["sec"]) + " min")
    def one(s):
        if s["do"] == "warmup": return (f"about {amount(s)} easy to the hill, press lap when you get there" if s.get("until") else f"{amount(s)} warm-up, no target")
        if s["do"] == "cooldown": return f"{amount(s)} easy cool-down"
        if s["do"] == "rest": return f"{amount(s)} " + s["how"].replace("jog down", "to jog down")
        sec = s.get("sec") or (s["m"] / 1000 if "m" in s else (km - d0) * s["share"] / tot) * R.pace(s["at"])
        return f"{amount(s)} {R.target(s['at'], sec)}" + (" on a hilly route" if s.get("terrain") else "")
    for s in steps: out.append(f"{s['repeat']} x ({'; '.join(one(x) for x in s['steps'])})" if "repeat" in s else one(s))
    return out


def runwalk(R, stage, cap=None):
    r, w, n = RUNWALK[stage - 1]; total = (r + w) * n
    steps = [{"repeat": n, "steps": [{"do": "run", "at": "easy", "sec": r * 60}, {"do": "rest", "sec": int(w * 60), "how": "walk"}]}] if w else [{"do": "run", "at": "easy", "sec": r * 60}]
    km = total * 60 / (R.easy * 1.15)
    return steps, min(km, cap) if cap else km, total


# ---------- phases ----------
def phase(R, m):
    """(name, weeks to race week). Lengths are HOUSE."""
    g = R.p["goal"]
    if g["distance"] == "none" or not g["date"]: return ("base", None) if ((m - monday(day(R.p["started"]))).days // 7) % 12 < 6 else ("build", None)
    race = day(g["date"]); w = (monday(race) - m).days // 7; long = g["distance"] in ("half", "marathon")
    if w < 0: return ("recovery" if -w <= {"5k": 1, "10k": 1, "half": 2, "marathon": 3}[g["distance"]] else "base"), w
    if w == 0: return "race", 0
    t = {"marathon": 2, "half": 1}.get(g["distance"], 0)
    if w <= t: return "taper", w
    if w <= t + (8 if long else 6): return "specific", w
    return ("build" if w <= t + (14 if long else 12) else "base"), w


def stats(R, m):
    """Reference volume: the best of the last four weeks, held back when other weeks were missed."""
    v = [R.week_km(w, race=False) for w in (m - dt.timedelta(weeks=i) for i in range(1, 6)) if not R.cut_off(w)][:4]
    return min(max(v), mean(v) * 1.2), v


# ---------- choosing ----------
def pick_hard(R, d, m, ph, lvl, cap, max_min, used):
    """The next hard session: longest since it was last done, plus the goal, plus what stands still. Never the same type twice in a row."""
    g = R.p["goal"]["distance"]; bl = R.blocks(); tr = R.trends(m); H = [r for r in R.before(d) if r["hard"]] + used
    ok = {}
    for w in BANK.values():
        if w["type"] not in HARD_TYPES or w["level"] > lvl or (w["type"] == "hills" and ("hills" in bl or not R.p["hills"])): continue
        if w.get("goals") and g not in w["goals"] or w.get("phases") and ph not in w["phases"] or w.get("downhill") and R.p["injuries"]: continue
        if (f := fit(R, w, cap, max_min, lvl)): ok.setdefault(w["type"], {})[w["id"]] = f
    typed = [r for r in H if r["type"] in HARD_TYPES]
    if typed and len(ok) > 1: ok.pop(typed[-1]["type"], None)
    elif typed and typed[-1]["type"] in ok: return None
    if not ok: return None
    bonus = {"base": {"hills": 1, "fartlek": 1}, "specific": {"vo2": 1} if g in ("5k", "10k") else {"threshold": 1}}.get(ph, {})
    def score(t):
        last = [r["d"] for r in H if r["type"] == t]; wk = min(6, (d - last[-1]).days / 7) if last else 6
        return wk + bonus.get(t, 0) + (3 if tr.get(t, 9) <= -3 else 2 if tr.get(t, 9) < 2 else 0)
    t = max(ok, key=lambda x: (round(score(x), 2), -HARD_TYPES.index(x)))
    last = {i: max((r["d"] for r in H if r["workout"] == i), default=None) for i in ok[t]}; order = list(BANK)
    s = min(ok[t], key=lambda i: (last[i] or dt.date.min, "phases" not in BANK[i], order.index(i)))  # sessions tied to a phase go first while it lasts
    same = [r for r in H if r["type"] == t]
    for i in ok[t]:  # the benchmark comes back after five weeks, but every other time at most, or it crowds out the rest
        if BANK[i].get("benchmark") and last[i] and (d - last[i]).days >= 35 and same[-1]["workout"] != i: s = i
    prev = [r["d"] for r in same]
    why = [f"{t} was last done {(d - prev[-1]).days // 7} weeks ago" if prev else f"no {t} session in the log yet"]
    if t in tr and tr[t] < 2: why.append(f"your {t} benchmark is {'going down' if tr[t] <= -3 else 'standing still'} ({tr[t]:+.1f} %)")
    if bonus.get(t): why.append(f"fits the {ph} phase")
    if BANK[s].get("benchmark"): why.append("benchmark session, compare with last time")
    return s, ok[t][s], "; ".join(why)


def pick_test(R, d, ph, lvl, cap, max_min):
    r = R.p["race_result"]; g = R.p["goal"]
    if lvl < 2 or ph not in ("base", "build", "specific") or (r and (d - day(r["date"])).days < 42): return None
    if g["date"] and 0 <= (day(g["date"]) - d).days < 21: return None
    done = [x for x in R.before(d) if x["type"] in ("test", "race")]
    if done and (d - done[-1]["d"]).days < 42: return None
    ids = ["test-broken-10km", "test-4km"]
    if done and done[-1]["workout"] == ids[0]: ids.reverse()
    for i in ids:
        if (f := fit(R, BANK[i], cap, max_min, lvl)): return i, f, "no race or test in the last six weeks, and your targets need one"
    return None


def pick_long(R, d, ph, lvl, km, hard_ok, cut):
    g = R.p["goal"]["distance"]; mi = km * R.easy / 60; L = [r for r in R.before(d, 120) if r["type"] == "long"]
    ok = [w for w in BANK.values() if w["type"] == "long" and w["level"] <= lvl and mi >= w.get("min_minutes", 0)
          and (not w.get("goals") or g in w["goals"]) and (not w.get("phases") or ph in w["phases"])
          and not ("hills" in w.get("needs", []) and (not R.p["hills"] or "hills" in R.blocks()))]
    if hard_ok and not cut and (not L or not L[-1]["hard"]) and (h := [w for w in ok if w["hard"]]): pass
    elif not L or L[-1]["workout"] != "long": return "long"  # every other long run is plain
    else: h = [w for w in ok if not w["hard"] and w["id"] != "long"]
    last = lambda w: max((r["d"] for r in L if r["workout"] == w["id"]), default=dt.date.min)
    return min(h, key=last)["id"] if h else "long"


# ---------- a week ----------
def session(R, d, wid, km, why, steps=None, mi=None):
    w = BANK["run-walk"] if wid.startswith("run-walk") else BANK[wid]
    if steps is None: steps = easy_steps(R, w, km)
    if mi is None: mi = measure(R, steps, km)[1]
    n = " ".join(f"{s['repeat']} x" for s in steps if "repeat" in s) if w["hard"] else ""
    o = " ".join(f"{s['repeat']} x" for s in w["steps"] if "repeat" in s) if w["hard"] else ""
    return {"date": d.isoformat(), "workout": wid, "name": w["name"] + (f" (shortened: {n.strip()})" if n != o else ""), "type": w["type"], "hard": w["hard"],
            "km": round(km, 1), "min": round(mi), "why": why, "how": w["how"], "steps": steps}


def plan_week(R, m, days=None, first=None, hard=True):
    """One week from Monday m. first drops days before it, for a week that has already begun."""
    p = R.p; names = sorted(set(days or p["days"]), key=DAYS.index); ph, wk = phase(R, m); bl = R.blocks()
    dates = [m + dt.timedelta(days=DAYS.index(x)) for x in names]; dates = [d for d in dates if not first or d >= first]
    race = day(p["goal"]["date"]) if wk is not None else None; notes = []; S = []
    out = lambda target: {"week": week_id(m), "start": m.isoformat(), "phase": ph, "weeks_to_race": wk, "target_km": round(target, 1),
                          "km": round(sum(s["km"] for s in S), 1), "sessions": sorted(S, key=lambda s: s["date"]), "notes": notes}
    if "run" in bl: notes.append("No running while an injury blocks it."); return out(0)
    ref, vols = stats(R, m); lvl = R.level(m); stage = R.stage(m)
    if race and ph == "race": dates = [d for d in dates if d < race - ONE] + ([race - ONE] if race - ONE in dates else [])
    if ph == "recovery": dates = [d for d in dates if (d - race).days >= {"5k": 2, "10k": 3, "half": 4, "marathon": 7}[p["goal"]["distance"]]]
    weekday_max = lambda d: p["max_min_weekday"] if d.weekday() < 5 else None

    def racing():
        k = GOAL_KM[p["goal"]["distance"]]
        S.append({"date": race.isoformat(), "workout": "race", "name": "RACE " + p["goal"]["distance"], "type": "race", "hard": True, "km": round(k, 1),
                  "min": round(k * R.pace({"half": "half", "marathon": "marathon"}.get(p["goal"]["distance"], p["goal"]["distance"])) / 60),
                  "why": "race day", "how": "Start slower than you want to.", "steps": []})
    # new runners: run/walk, at most three times, spread out
    if stage and ph != "recovery":
        use = []
        for d in dates:
            if len(use) < 3 and (not use or (d - use[-1]).days >= 2): use.append(d)
        L = R.longest(m); steps, km, mi = runwalk(R, stage, L * 1.1 if L else None)
        for d in use: S.append(session(R, d, f"run-walk-{stage}", km, f"stage {stage} of 7; move on when two sessions feel fine", steps, mi)); S[-1]["name"] = f"Run/walk stage {stage}"
        if ph == "race": racing()
        return out(sum(s["km"] for s in S))
    longest = R.longest(m)
    if not longest:  # more than 30 days without a run
        old = R.longest(m, 120); cap = max(20 * 60 / R.easy, min(6, old * .5))
        for d in dates[::2] if len(dates) > 3 else dates: S.append(session(R, d, "easy", down(cap), "restart after a break: short and easy"))
        notes.append("More than 30 days since the last run. Two easy weeks before anything hard.")
        if ph == "race": racing()
        return out(sum(s["km"] for s in S))
    capd = lambda d: (R.longest(d) or longest) * 1.10  # the 30 days are counted back from the day of the run
    n = len(dates); g = p["goal"]["distance"]
    peak = p["peak_weekly_km"] or max(PEAK[g][max(0, min(4, len(names) - 2))] * min(1, max(.75, 390 / R.easy)), ref)
    k = (wk - {"marathon": 2, "half": 1}.get(g, 0)) if wk is not None else (m - monday(day(p["started"]))).days // 7 + 1
    cut = ph in ("base", "build", "specific") and k % 4 == 0 and (m - monday(day(p["started"]))).days >= 14 and R.consistent(m, 4) >= 3 and all(v >= .87 * ref for v in vols[:2])
    # how many hard sessions
    c4 = 0 if any(r["type"] == "runwalk" for r in R.before(m, 28)) else R.consistent(m, 4); nh = 0  # four weeks of plain running first
    if ph in ("base", "build", "specific", "taper") and c4 >= 4 and n >= 2 and "hard" not in bl and hard: nh = 1
    if nh and n >= 5 and lvl == 3 and ph in ("build", "specific") and not cut: nh = 2
    last_nh = sum(r["hard"] for r in R.week(m - dt.timedelta(weeks=1)))
    recent_nh = max(sum(r["hard"] for r in R.week(m - dt.timedelta(weeks=i))) for i in range(1, 4))
    # volume
    if ph == "race": target = ref * {"marathon": .35, "half": .4}.get(g, .5)
    elif ph == "taper": target = max(R.week_km(m - dt.timedelta(weeks=i), race=False) for i in range(1, 6)) * (.75 if wk == 2 else .6)
    elif ph == "recovery": target = ref * .5
    elif cut: target = ref * .8; notes.append("Lighter week: every fourth week drops about 20 %.")
    else: target = ref if nh > recent_nh else max(ref, min(peak, ref * 1.07))
    if bl and ph in ("base", "build", "specific"): target = min(target, ref)
    if nh > recent_nh and not cut and ph != "taper": notes.append("A new hard session comes in, so the volume stays where it is this week.")
    if first and n < len(names): target *= n / len(names); notes.append("The week has already begun, so this covers the days left.")
    # recovery only says something about the next couple of days
    tired, rtxt = R.recovery(m) if abs((m - R.today).days) <= 1 or first else (None, "checked on the day")
    if tired and nh: nh = 0; notes.append(f"Hard session replaced by easy running: {rtxt}.")
    want = nh
    # long run
    ld = next((d for d in dates if DAYS[d.weekday()] == p["long_day"]), None) or next((d for d in reversed(dates) if d.weekday() >= 5), None) or (dates[-1] if dates else None)
    if ph == "race" or "long" in bl or n < 2: ld = None
    H = [r for r in R.before(m, 3) if r["hard"] or r["type"] == "long"]
    if ld:
        longest = R.longest(ld) or longest; cap = capd(ld)
        lim = min(p["long_run_cap_km"] or 99, LONG_MAX[g] if longest <= LONG_MAX[g] else longest, (210 if g == "marathon" else 150) * 60 / R.easy)
        lk = min(target * (LONG_SHARE[n] + (.1 if g == "marathon" and wk is not None else 0)), longest * 1.08, lim)
        if ph not in ("taper", "recovery") and not cut and target >= ref: lk = max(lk, min(longest * .9, lim, target * .62))
        if ph == "taper": lk = min(longest * (.65 if wk == 2 else .45 if g == "marathon" else .6), lk)
        lk = down(max(min(lk, cap), 20 * 60 / R.easy if cap * R.easy >= 1200 else cap))
        hard_ok = nh and R.consistent(m, 8) >= 6
        lid = pick_long(R, ld, ph, lvl, lk, hard_ok, cut) if ph != "recovery" and lk * R.easy >= 2400 else "long"
        why = {"taper": "shorter on purpose, to arrive fresh", "recovery": "easy, no target"}.get(ph, f"longest run in 30 days was {longest:.1f} km, so at most {cap:.1f}")
        S.append(session(R, ld, lid, lk, why))
        if BANK[lid]["hard"]: nh -= 1
    # hard days: at least one day between hard, long and race
    busy = [r["d"] for r in H] + ([ld, ld + dt.timedelta(weeks=1), ld - dt.timedelta(weeks=1)] if ld else [])
    used = [{"type": s["type"], "workout": s["workout"], "d": day(s["date"]), "hard": True} for s in S if s["hard"]]
    if ph == "race": nh = 1 if c4 >= 4 and "hard" not in bl and not tired else 0; busy += [race - dt.timedelta(days=i) for i in range(4)]
    for _ in range(nh):
        gap = lambda d: min((abs((d - b).days) for b in busy), default=9)
        c = [d for d in dates if d != ld and gap(d) >= 2 and d not in [day(s["date"]) for s in S]]
        if not c: notes.append("No room for a hard session with a day of space on both sides."); break
        strong = [m + dt.timedelta(days=DAYS.index(x)) for x in p["strength_days"]]
        d = max(c, key=lambda d: (min(gap(d), 3), (d - ONE) not in strong, d not in strong, d)); cap = capd(d); hc = min(cap, max(target * (.45 if n > 2 else .6), 5 if cap >= 5 else cap))
        got = None if ph in ("race", "taper") or cut else pick_test(R, d, ph, lvl, min(cap / 1.1, target * .5), weekday_max(d))
        got = got or pick_hard(R, d, m, ph, 1 if ph == "race" else lvl, hc * (.8 if ph == "race" else 1), weekday_max(d), used)
        if not got: notes.append("No hard session fits the distance limit yet, so all running is easy."); break
        wid, (steps, km, mi), why = got; S.append(session(R, d, wid, km, why, steps, mi)); busy += [d, d + dt.timedelta(weeks=1)]
        used.append({"type": BANK[wid]["type"], "workout": wid, "d": d, "hard": True})
    if want and not any(s["hard"] for s in S):  # nothing could be placed, so the volume need not be held back for it
        W = plan_week(R, m, days, first, hard=False); W["notes"] += [x for x in notes if x.startswith("No ") and x not in W["notes"]]; return W
    # easy runs fill up to the target
    taken = {day(s["date"]) for s in S}; free = [d for d in dates if d not in taken]; hard = {day(s["date"]): s for s in S if s["hard"]}
    if free:
        each = (target - sum(s["km"] for s in S)) / len(free); floor = 20 * 60 / R.easy
        lk = next((s["km"] for s in S if s["type"] == "long"), 0); top = 40 * 60 / R.easy if ph == "recovery" else longest * .5 if ph == "race" else lk * .8 if lk else longest
        E = [r["workout"] for r in R.before(m, 14) if r["type"] == "easy"]
        for d in free:
            cap = capd(d); km = min(max(each, floor), max(min(top, cap), min(floor, cap)))
            if weekday_max(d): km = min(km, weekday_max(d) * 60 / R.easy)
            nxt = hard.get(d + ONE); mi = km * R.easy / 60; quick = c4 >= 2 and "hard" not in bl and not tired and ph != "recovery"
            if race and d == race - ONE or nxt and nxt["type"] == "test": wid, why = "easy-4x200", "wakes the legs up for tomorrow"; km = min(km, max(4, floor), cap)
            elif not quick: wid, why = "easy", "easy running, nothing else"
            elif nxt: wid, why = "easy-pickups", "loosens the legs before tomorrow's hard session"
            elif mi >= 55 and lvl >= 2 and "easy-long-pickups" not in E + [s["workout"] for s in S]: wid, why = "easy-long-pickups", "long enough to practise form on tired legs"
            elif not any(s["workout"] == "easy-strides" for s in S): wid, why = "easy-strides", "base, plus running form"
            else: wid, why = "easy", "base"
            if wid != "easy" and measure(R, easy_steps(R, BANK[wid], km))[0] > km * .6: wid, why = "easy", "base"
            S.append(session(R, d, wid, down(km), why))
    if ph == "race": racing()
    if p["strength_days"]:
        block = {day(s["date"]) + ONE * j for s in S for j in ((0, 1, -1) if s["hard"] else (1,) if s["type"] == "long" else ())}
        legs = [x for x in p["strength_days"] if m + dt.timedelta(days=DAYS.index(x)) not in block]
        notes.append(f"Leg strength fits best on {legs[0]}." if legs and ph not in ("race",) else "No good day for leg strength this week; keep it to upper body and core.")
    return out(target)


def add_planned(R, W):
    for s in W["sessions"]:
        R.runs.append({"d": day(s["date"]), "km": s["km"], "min": s["min"], "hr": None, "rpe": None, "workout": s["workout"], "type": s["type"],
                       "hard": s["hard"], "wp": None, "whr": None, "planned": True})
    R.runs.sort(key=lambda r: r["d"])


def add_locked(R, D, before):
    """Counts locked sessions that are still to come, in weeks that start before a date, as if they were done."""
    done = {r["d"].isoformat() for r in R.runs}
    for w in D.plans():
        if day(w["start"]) < before: add_planned(R, {"sessions": [s for s in w["sessions"] if s["date"] >= R.today.isoformat() and s["date"] not in done]})


def warnings(R, sessions):
    """Hard limits, checked on any plan however it came about."""
    out = []; S = sorted(sessions, key=lambda s: s["date"]); bl = R.blocks()
    for s in S:
        d = day(s["date"]); L = R.longest(d)
        if s["type"] != "race" and L and s["km"] > L * 1.10 + .05: out.append(f"{s['date']}: {s['km']} km is more than 10 % over your longest run in 30 days ({L:.1f} km)")
        if s["hard"] and "hard" in bl or "run" in bl or s["type"] == "hills" and "hills" in bl or s["type"] == "long" and "long" in bl: out.append(f"{s['date']}: blocked by an injury")
        near = [r for r in R.before(d, 1) if r["hard"] or r["type"] == "long"] if s["hard"] or s["type"] == "long" else []
        if near: out.append(f"{s['date']}: hard or long the day after another hard or long run")
    for a, b in zip(S, S[1:]):
        if (day(b["date"]) - day(a["date"])).days < 2 and all(x["hard"] or x["type"] == "long" for x in (a, b)): out.append(f"{a['date']} and {b['date']}: hard or long on neighbouring days")
    if len({s["date"] for s in S}) < len(S): out.append("two runs on the same day")
    return out


# ---------- output ----------
def show(R, W, title, steps=True):
    g = R.p["goal"]; w = W["weeks_to_race"]
    print(f"\n{title}\nWeek {W['week'][-2:]}, from {W['start']}. Phase: {W['phase']}" + (f", {w} weeks to the {g['distance']}" if w and w > 0 else "") + f". {W['km']:g} km in {len(W['sessions'])} runs.")
    for s in W["sessions"]:
        d = day(s["date"]); print(f"\n  {DAYS[d.weekday()]} {s['date']}  {s['name']}  ~{s['km']:g} km, ~{s['min']} min\n    why: {s['why']}")
        if steps:
            for t in text(R, s["steps"], s["km"]): print("    - " + t)
            if s.get("how"): print("    how: " + s["how"])
    for x in W["notes"]: print("  note: " + x)
    for x in warnings(R, W["sessions"]): print("  WARNING: " + x)


def current(D, d): return next((w for w in D.plans() if day(w["start"]) <= d < day(w["start"]) + dt.timedelta(weeks=1)), None)


def status(R, D):
    t = R.today; m = monday(t); real = [r for r in R.runs if not r.get("told")]; ph, wk = phase(R, m)
    print(f"STATUS {t}\nData: {R.p['source']}, {len(real)} runs logged" + (f", last {real[-1]['d']}" if real else "") + f". Mode: {R.p['mode']}.")
    if real and (t - real[-1]["d"]).days > 7: print(f"  The last logged run is {(t - real[-1]['d']).days} days old. Ask whether runs are missing before judging anything.")
    g = R.p["goal"]; print(f"Goal: {g['distance']}" + (f" on {g['date']}" if g["date"] else "") + (f", target {g['target']}" if g["target"] else "") + f". Phase: {ph}" + (f", {wk} weeks left" if wk and wk > 0 else ""))
    st = R.stage(m); print("Level: " + (f"run/walk stage {st} of 7" if st else f"{R.level(m)} of 3") + f". Easy pace ~{clock(R.easy)}/km, from {R.easy_from}.")
    print("Weeks: " + ", ".join(f"{week_id(m - dt.timedelta(weeks=i))[-3:]} {R.week_km(m - dt.timedelta(weeks=i)):.1f}" for i in range(4, 0, -1)) + f" km. This week so far {sum(r['km'] for r in R.week(m) if r['d'] <= t):.1f} km.")
    if any(r.get("told") for r in R.before(t, 35)): print("  Some of these weeks are what the runner said at setup, not logged runs.")
    L = R.longest(t + ONE); print(f"Longest run in 30 days: {L:.1f} km. Next run at most {L * 1.1:.1f} km." if L else "No run in the last 30 days.")
    for k, v in R.trends(t + ONE).items(): print(f"Trend {k}: {v:+.1f} % distance per heartbeat, " + ("improving" if v >= 2 else "going down" if v <= -3 else "standing still"))
    print("Recovery: " + R.recovery(t)[1])
    for i in R.p["injuries"]:
        if i.get("active", True): print(f"Injury since {i.get('since', '?')}: {i.get('what')}. Blocks: {', '.join(i.get('blocks', [])) or 'nothing'}.")
    W = current(D, t)
    if not W: print("Plan: no locked week. Use 'plan'."); return
    print(f"Plan: {W['week']}, locked {W['locked_on']} by {W['locked_by']}, {W['km']:g} km" + (f", {len(W['changes'])} changes" if W["changes"] else ""))
    left = [r for r in real if monday(r["d"]) == m]
    for s in W["sessions"]:
        r = next((r for r in left if r["d"].isoformat() == s["date"]), None) or next((r for r in left if r["workout"] == s["workout"] and r["d"].isoformat() not in [x["date"] for x in W["sessions"]]), None)
        if r: left.remove(r)
        print(f"  {DAYS[day(s['date']).weekday()]} {s['date']}  {s['name']}, {s['km']:g} km  ->  " + (f"done {r['d']}, {r['km']:g} km" if r else "to do" if s["date"] >= t.isoformat() else "not logged"))
    for r in left: print(f"  extra: {r['d']} {r['km']:g} km")
    # plans are made ahead; what really happened since then may have moved the limit
    ahead = warnings(R, [s for s in W["sessions"] if s["date"] >= t.isoformat() and s["date"] not in {r["d"].isoformat() for r in real}])
    for x in ahead: print("  WARNING: " + x + ". Suggest a change.")


# ---------- logging ----------
def store_runs(D, new):
    """Adds runs, skipping ones already there: same source id, or same day with nearly the same distance and time."""
    rows = D.rows("runs.csv"); n = 0
    for r in new:
        km, mi = float(r["km"]), num(r.get("min"))
        if not 0 < km <= 250 or mi is not None and not 1.8 <= mi / km <= 30: print(f"  skipped {r['date']}: {km:g} km in {mi} min does not look like a run"); continue
        same = lambda o: (r.get("source_id") and o["source_id"] == r["source_id"] and o["source"] == r["source"]) or (o["date"] == r["date"] and abs(float(o["km"]) - km) <= max(.05, km * .03) and (not mi or not num(o["min"]) or abs(num(o["min"]) - mi) <= max(1, mi * .05)))
        if any(same(o) for o in rows): continue
        if not r.get("workout"):  # a run on a planned day is taken as that session
            W = current(D, day(r["date"])); s = next((s for s in (W or {"sessions": []})["sessions"] if s["date"] == r["date"]), None)
            if s: r["workout"] = s["workout"]; print(f"  {r['date']}: taken as the planned '{s['name']}'. Use 'fix' if it was something else.")
        rows.append({k: r.get(k) if r.get(k) is not None else "" for k in RUN_FIELDS}); n += 1
    D.save_rows("runs.csv", RUN_FIELDS, rows); return n


def valid_workout(x):
    if x and x not in BANK and x != "race" and not re.fullmatch(r"run-walk-[1-7]", x): die(f"unknown workout '{x}'. See 'workouts'.")
    return x


def read_xml(f):
    import xml.etree.ElementTree as ET
    from xml.parsers import expat
    raw = Path(f).read_bytes()
    # the parser itself finds a DOCTYPE, whatever the encoding; it stops there, before any entity can expand
    guard = expat.ParserCreate(); guard.StartDoctypeDeclHandler = lambda *_: die(f"{f}: files with a DOCTYPE are not accepted")
    try: guard.Parse(raw, True); root = ET.fromstring(raw)
    except (expat.ExpatError, ET.ParseError) as e: die(f"{f}: not readable XML ({e})")
    tag = lambda e: e.tag.rsplit("}", 1)[-1]; when = lambda s: dt.datetime.fromisoformat(s.strip().replace("Z", "+00:00")).astimezone()
    out = []
    if tag(root) == "gpx":
        for trk in (e for e in root.iter() if tag(e) == "trk"):
            m = 0; T = []; hr = []
            for seg in (e for e in trk if tag(e) == "trkseg"):
                last = None
                for pt in (e for e in seg if tag(e) == "trkpt"):
                    a = tuple(math.radians(float(pt.get(k))) for k in ("lat", "lon"))
                    if last: h = math.sin((a[0] - last[0]) / 2) ** 2 + math.cos(a[0]) * math.cos(last[0]) * math.sin((a[1] - last[1]) / 2) ** 2; m += 12742000 * math.asin(math.sqrt(h))
                    last = a
                    for e in pt.iter():
                        if tag(e) == "time": T.append(when(e.text))
                        if tag(e) == "hr": hr.append(float(e.text))
            if not T: print(f"  {f}: track without times, skipped"); continue
            out.append({"date": min(T).date().isoformat(), "km": round(m / 1000, 2), "min": round((max(T) - min(T)).total_seconds() / 60, 1), "hr": round(mean(hr)) if hr else "", "source": "gpx"})
    elif tag(root) == "TrainingCenterDatabase":
        for act in (e for e in root.iter() if tag(e) == "Activity"):
            if act.get("Sport") != "Running": print(f"  {f}: {act.get('Sport')}, skipped"); continue
            m = s = 0; hr = []; start = next(e.text for e in act if tag(e) == "Id")
            for lap in (e for e in act if tag(e) == "Lap"):
                v = {tag(e): e for e in lap}; sec = float(v["TotalTimeSeconds"].text); s += sec; m += float(v["DistanceMeters"].text)
                if "AverageHeartRateBpm" in v: hr.append((sec, float(next(e.text for e in v["AverageHeartRateBpm"] if tag(e) == "Value"))))
            out.append({"date": when(start).date().isoformat(), "km": round(m / 1000, 2), "min": round(s / 60, 1), "hr": round(sum(a * b for a, b in hr) / sum(a for a, _ in hr)) if hr else "", "source": "tcx"})
    else: die(f"{f}: not GPX or TCX")
    return out


def read_csv(f, a):
    with open(f, newline="", encoding="utf-8-sig") as h: rows = list(csv.reader(h, delimiter=a.delimiter))
    if not rows: die(f"{f} is empty")
    head = rows[0]
    if not a.date_col or not a.km_col: die("a CSV needs --date-col and --km-col. Columns:\n" + "\n".join(f"  {i}: {h}" for i, h in enumerate(head)))
    def col(x):
        if x is None: return None
        if x.isdigit() and int(x) < len(head): return int(x)
        if head.count(x) != 1: die(f"column '{x}' is found {head.count(x)} times; use its number")
        return head.index(x)
    C = {k: col(v) for k, v in (("date", a.date_col), ("km", a.km_col), ("min", a.time_col), ("hr", a.hr_col))}; out = []
    only = a.only.split("=", 1) if a.only else None; oc = col(only[0]) if only else None
    n = lambda s: float(s.replace("\u00a0", "").replace(" ", "").replace(",", ".")) if s.strip() else None
    for r in rows[1:]:
        if not r or len(r) <= max(c for c in C.values() if c is not None) or (only and r[oc].strip() != only[1]): continue
        try: d = (dt.datetime.strptime(r[C["date"]].strip(), a.date_format) if a.date_format else dt.datetime.fromisoformat(r[C["date"]].strip())).date()
        except ValueError: die(f"cannot read the date '{r[C['date']]}'; give --date-format, for example '%b %d, %Y, %I:%M:%S %p'")
        km = n(r[C["km"]]); t = r[C["min"]].strip() if C["min"] is not None else ""
        if not km: continue
        mi = None if not t else secs(t) / 60 if ":" in t else n(t) / {"s": 60, "min": 1}[a.time_unit]
        out.append({"date": d.isoformat(), "km": round(km * {"km": 1, "m": .001, "mi": 1.609344}[a.unit], 2), "min": round(mi, 1) if mi else "", "hr": round(n(r[C["hr"]])) if C["hr"] is not None and r[C["hr"]].strip() else "", "source": "csv"})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=os.environ.get("RUNNING_COACH_DATA", "running-coach-data")); ap.add_argument("--today", type=day, default=dt.date.today(), help=argparse.SUPPRESS)
    sp = ap.add_subparsers(dest="cmd", required=True); c = lambda n: sp.add_parser(n)
    for n in ("init", "check", "status", "outlook", "today"): c(n)
    x = c("add"); x.add_argument("--date", type=day); x.add_argument("--km", type=float, required=True); x.add_argument("--min"); x.add_argument("--hr", type=float); x.add_argument("--rpe", type=float)
    x.add_argument("--workout"); x.add_argument("--work-pace"); x.add_argument("--work-hr", type=float); x.add_argument("--note")
    x = c("fix"); x.add_argument("--date", type=day, required=True); x.add_argument("--workout"); x.add_argument("--rpe"); x.add_argument("--work-pace"); x.add_argument("--work-hr"); x.add_argument("--note"); x.add_argument("--delete", action="store_true"); x.add_argument("--km", type=float, help="which run, when there are several that day")
    x = c("day"); x.add_argument("--date", type=day); x.add_argument("--rhr", type=float); x.add_argument("--sleep", type=float); x.add_argument("--fatigue", type=int, choices=range(1, 6))
    x = c("import"); x.add_argument("files", nargs="+"); x.add_argument("--date-col"); x.add_argument("--km-col"); x.add_argument("--time-col"); x.add_argument("--hr-col")
    x.add_argument("--unit", choices=["km", "m", "mi"], default="km"); x.add_argument("--time-unit", choices=["s", "min"], default="s"); x.add_argument("--date-format"); x.add_argument("--only", help="'Column=Value'"); x.add_argument("--delimiter", default=",")
    x = c("plan"); x.add_argument("--week", type=day); x.add_argument("--days"); x.add_argument("--brief", action="store_true")
    x = c("lock"); x.add_argument("--by", choices=["runner", "coach"], required=True)
    x = c("change"); x.add_argument("what", choices=["move", "drop", "replace"]); x.add_argument("date", type=day); x.add_argument("to", nargs="?"); x.add_argument("--km", type=float); x.add_argument("--by", choices=["runner", "coach"], required=True); x.add_argument("--why", required=True)
    x = c("workouts"); x.add_argument("id", nargs="?"); x.add_argument("--type")
    a = ap.parse_args(argv); D = Data(a.data); t = a.today

    if a.cmd == "init":
        if D.p("profile.json").exists(): die(f"{D.p('profile.json')} already exists; nothing was changed")
        D.write("profile.json", {**PROFILE, "started": t.isoformat()}); D.p(".gitignore").write_text("*\n"); D.p("weeks").mkdir(exist_ok=True)
        D.save_rows("runs.csv", RUN_FIELDS, []); D.save_rows("days.csv", DAY_FIELDS, []); print(f"Created {D.root.resolve()}. Fill in profile.json, then run 'check'. Git ignores the folder."); return
    if a.cmd == "import":
        new = [r for f in a.files for r in (read_csv(f, a) if f.lower().endswith((".csv", ".tsv", ".txt")) else read_xml(f))]
        n = store_runs(D, new); print(f"{n} new runs, {len(new) - n} skipped or already there."); return
    if a.cmd == "add":
        mi = None if a.min is None else secs(a.min) / 60 if ":" in a.min else float(a.min)
        if a.work_pace: secs(a.work_pace)
        n = store_runs(D, [{"date": (a.date or t).isoformat(), "km": a.km, "min": round(mi, 1) if mi else "", "hr": a.hr, "rpe": a.rpe, "workout": valid_workout(a.workout), "work_pace": a.work_pace, "work_hr": a.work_hr, "source": "chat", "note": a.note}])
        print("Logged." if n else "Not added: that run is already in the log, or was refused above."); return
    if a.cmd == "fix":
        rows = D.rows("runs.csv"); hit = [r for r in rows if r["date"] == a.date.isoformat() and (a.km is None or abs(float(r["km"]) - a.km) < .06)]
        if len(hit) != 1: die(f"{len(hit)} runs match; use --km to choose one")
        if a.delete: rows.remove(hit[0])
        valid_workout(a.workout)
        for k, v in (("workout", a.workout), ("rpe", a.rpe), ("work_pace", a.work_pace), ("work_hr", a.work_hr), ("note", a.note)):
            if v is not None: hit[0][k] = v
        D.save_rows("runs.csv", RUN_FIELDS, rows); print("Deleted." if a.delete else "Updated."); return
    if a.cmd == "day":
        d = (a.date or t).isoformat(); rows = D.rows("days.csv"); r = next((r for r in rows if r["date"] == d), None)
        if not r: r = {k: "" for k in DAY_FIELDS}; r["date"] = d; rows.append(r)
        for k, v in (("rhr", a.rhr), ("sleep_h", a.sleep), ("fatigue", a.fatigue)):
            if v is not None: r[k] = v
        D.save_rows("days.csv", DAY_FIELDS, rows); print("Logged."); return
    R = Runner(D, t)
    if a.cmd == "check":
        print("Profile is valid.")
        if not R.p["max_hr"] or not R.p["use_hr"]: print("  Targets use effort and pace, not heart rate.")
        if not R.p["race_result"]: print("  No race result: no pace targets until there is a race or a test.")
        if R.easy_from == "a guess": print("  Easy pace is a guess (7:30/km) until runs are logged. Ask for it.")
        if R.p["mode"] == "decide": print("  The coach may lock plans without asking.")
    elif a.cmd == "status": status(R, D)
    elif a.cmd == "plan":
        m = monday(a.week) if a.week else monday(t) + dt.timedelta(weeks=1)
        if m < monday(t): die("that week has passed")
        ds = a.days.split(",") if a.days else None
        if ds and (set(ds) - set(DAYS) or not 1 <= len(set(ds)) <= 6): die("--days takes 1 to 6 of " + ",".join(DAYS))
        add_locked(R, D, m)
        done = {r["d"] for r in R.week(m)}; first = max(t + ONE if t in done else t, m) if m == monday(t) else None
        W = plan_week(R, m, ds, first); show(R, W, "PROPOSAL - not decided", not a.brief); D.write("proposal.json", W)
        if (old := current(D, m)): print(f"\nNOTE: {old['week']} is already locked. That plan still applies. Use 'change' for a single session.")
        else: print("\nNothing is locked. 'lock' makes this the plan.")
    elif a.cmd == "outlook":
        g = R.p["goal"]; end = monday(day(g["date"])) if g["date"] else monday(t) + dt.timedelta(weeks=12); m = monday(t) + dt.timedelta(weeks=1)
        if end < m: die("the race is this week or has passed; set a new goal")
        print("PROJECTION, if every run is done as planned. Not a plan: each week is planned again from what really happened.\n\n week      phase       km  long  hard sessions"); top = 0
        add_locked(R, D, m)
        while m <= end:
            W = plan_week(R, m); add_planned(R, W); L = max((s["km"] for s in W["sessions"] if s["type"] != "race"), default=0); top = max(top, L)
            print(f" {W['week']}  {W['phase']:<9} {sum(s['km'] for s in W['sessions'] if s['type'] != 'race'):5.1f} {L:5.1f}  " + ", ".join(s["name"] for s in W["sessions"] if s["hard"])); m += dt.timedelta(weeks=1)
        need = {"5k": 5, "10k": 8, "half": 16, "marathon": 28}.get(g["distance"], 0) if g["date"] else 0  # HOUSE
        if top < need: print(f"\nNOT ENOUGH TIME: the longest run only reaches {top:g} km, and {need} km is a sensible minimum for a {g['distance']}. Say so. Suggest a later race or a shorter distance.")
    elif a.cmd == "lock":
        W = D.read("proposal.json"); f = f"weeks/{W['week']}.json"
        if D.p(f).exists(): die(f"{W['week']} is already locked. Use 'change'.")
        if a.by == "coach" and R.p["mode"] != "decide": die("the runner has not given the coach the right to decide. Ask, then lock with --by runner.")
        if day(W["start"]) + dt.timedelta(weeks=1) <= t: die("that proposal is for a week that has passed")
        add_locked(R, D, day(W["start"]))
        if (w := warnings(R, W["sessions"])): die("the proposal breaks a limit: " + "; ".join(w))
        D.write(f, {**W, "locked_by": a.by, "locked_on": t.isoformat(), "changes": []}); D.p("proposal.json").unlink(); D.decide(t, a.by, f"Locked {W['week']}, {W['km']:g} km in {len(W['sessions'])} runs", "weekly plan"); print(f"Locked {W['week']}.")
    elif a.cmd == "change":
        W = current(D, a.date) or die("no locked week on that date"); s = next((s for s in W["sessions"] if s["date"] == a.date.isoformat()), None)
        if a.by == "coach" and R.p["mode"] != "decide": die("the runner has not given the coach the right to decide. Suggest it, and change it after a yes with --by runner.")
        if not s: die("nothing is planned that day")
        add_locked(R, D, day(W["start"]))
        what = s["name"]
        if a.what == "drop": W["sessions"].remove(s); what += f" {a.date} dropped"
        elif a.what == "move":
            to = day(a.to or die("give the new date"))
            if monday(to) != monday(a.date): die("sessions move within their week; plan the other week instead")
            if any(x["date"] == to.isoformat() for x in W["sessions"]): die("there is already a run that day")
            s["date"] = to.isoformat(); what += f" moved from {a.date} to {to}"
        else:
            w = valid_workout(a.to) or die("give the workout id")
            if w == "race" or w.startswith("run-walk"): die("use a workout from the bank")
            L = R.longest(a.date); km = a.km or min(s["km"], L * 1.1 if L else s["km"])
            if BANK[w]["type"] in ("easy", "long"): new = session(R, a.date, w, km, a.why)
            else:
                f = fit(R, BANK[w], a.km or (L * 1.1 if L else 99), None, R.level(monday(a.date))) or die(f"{w} does not fit within the distance limit")
                new = session(R, a.date, w, f[1], a.why, f[0], f[2])
            W["sessions"][W["sessions"].index(s)] = new; what += f" {a.date} replaced by {new['name']}"
        W["sessions"].sort(key=lambda s: s["date"]); W["km"] = round(sum(s["km"] for s in W["sessions"]), 1)
        W["changes"].append({"on": t.isoformat(), "by": a.by, "what": what, "why": a.why}); D.write(f"weeks/{W['week']}.json", W); D.decide(t, a.by, what, a.why); show(R, W, "LOCKED PLAN, changed", False)
    elif a.cmd == "today":
        W = current(D, t); s = next((s for s in (W or {"sessions": []})["sessions"] if s["date"] == t.isoformat()), None)
        if not W: print("No locked week."); return
        if not s: print("Rest day. No run is planned."); return
        print(f"{s['name']}, ~{s['km']:g} km, ~{s['min']} min\n  why: {s['why']}"); [print("  - " + x) for x in text(R, s["steps"], s["km"])]
        if s.get("how"): print("  how: " + s["how"])
        for x in warnings(R, [s]): print("WARNING: " + x + ". Suggest a change.")
        tired, txt = R.recovery(t); print("Recovery: " + txt)
        if tired and s["hard"]: print("SUGGESTION: swap this for an easy run. The plan stands until the runner says yes.")
    elif a.cmd == "workouts":
        if a.id and a.id not in BANK: die(f"unknown workout '{a.id}'")
        for w in BANK.values():
            if a.id and w["id"] != a.id or a.type and w["type"] != a.type: continue
            if not a.id: print(f"{w['type']:<10} {w['id']:<26} level {w['level']}  {w['name']}"); continue
            km = 10 if any("share" in s for s in w["steps"]) else None
            print(f"{w['name']} ({w['type']}, level {w['level']})\n  why: {w['why']}\n  how: {w['how']}\n  when: {w['when']}")
            [print("  - " + x) for x in text(R, w["steps"], km)]
            if w["steps"]: k, mi, _, _ = measure(R, w["steps"], km); print(f"  about {k:.1f} km, {mi:.0f} min" + (" at an example distance of 10 km" if km else " in full; the planner shortens it to fit"))


if __name__ == "__main__": main()
