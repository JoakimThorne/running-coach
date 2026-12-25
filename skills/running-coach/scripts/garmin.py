#!/usr/bin/env python3
"""Garmin Connect for the running coach. Unofficial: uses the open source package garminconnect.

  garmin.py login                    the RUNNER does this, in their own terminal
  garmin.py sync [--days 28]         read runs, resting heart rate and sleep into the coach's log
  garmin.py send DATE [--yes]        show the locked session for that day; with --yes, put it in Garmin's calendar

Login tokens are kept in ~/.running-coach/garmin, outside any repository. The password is never stored.
Install once:  python3 -m venv ~/.running-coach/venv && ~/.running-coach/venv/bin/pip install garminconnect
Run with:      ~/.running-coach/venv/bin/python garmin.py ...
"""
import argparse, datetime as dt, getpass, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import coach as c

TOKENS = Path(os.environ.get("RUNNING_COACH_GARMIN", Path.home() / ".running-coach/garmin"))


def connect(ask=False):
    try: from garminconnect import Garmin
    except ImportError: c.die("the package garminconnect is missing. See the top of garmin.py for the install line.")
    if ask:
        if not sys.stdin.isatty(): c.die("login has to be run by the runner in their own terminal, never through the coach")
        TOKENS.mkdir(parents=True, exist_ok=True); TOKENS.chmod(0o700)
        api = Garmin(email=input("Garmin Connect email: ").strip(), password=getpass.getpass("Password (not stored): "), prompt_mfa=lambda: input("Code from Garmin: ").strip())
    elif not TOKENS.is_dir() or not any(TOKENS.iterdir()): c.die("not logged in to Garmin. The runner runs 'garmin.py login' in their own terminal.")
    else: api = Garmin()
    try: api.login(str(TOKENS))
    except Exception as e: c.die(f"Garmin login failed ({type(e).__name__}). Wait a few minutes and run 'garmin.py login' again.")
    try: api.client.dump(str(TOKENS))  # the token may have been renewed; losing that would end the session
    except Exception as e: print(f"  warning: could not save the renewed token ({type(e).__name__})")
    return api


def workout_of(name, laps):
    """Bank id from the activity name, when the coach made the session."""
    n = (name or "").lower()
    if (i := n.find("run/walk stage ")) >= 0 and n[i + 15:i + 16] in "1234567": return "run-walk-" + n[i + 15]
    return next((w["id"] for w in sorted(c.BANK.values(), key=lambda w: -len(w["name"])) if w["name"].lower() in n), None)


def work(laps):
    """Mean pace and heart rate of the work intervals of 2.5 to 6 min. The first is left out: the heart rate is still climbing."""
    v = [l for l in laps if l.get("intensityType") in ("ACTIVE", "INTERVAL") and 150 <= (l.get("duration") or 0) <= 360 and l.get("averageHR") and l.get("averageSpeed")][1:]
    if len(v) < 2: return None, None
    return c.clock(1000 / (sum(l["averageSpeed"] for l in v) / len(v))), round(sum(l["averageHR"] for l in v) / len(v))


def sync(api, D, today, days):
    since = today - dt.timedelta(days=days); have = {r["source_id"] for r in D.rows("runs.csv") if r["source"] == "garmin"}; new = []
    for a in api.get_activities_by_date(since.isoformat(), today.isoformat(), "running") or []:
        i = str(a["activityId"])
        if i in have or not a.get("distance") or not a.get("duration"): continue
        wid = workout_of(a.get("activityName"), None); wp = wh = None
        if wid and c.BANK.get(wid, {}).get("benchmark"): wp, wh = work((api.get_activity_splits(i) or {}).get("lapDTOs") or [])
        new.append({"date": a["startTimeLocal"][:10], "km": round(a["distance"] / 1000, 2), "min": round(a["duration"] / 60, 1), "hr": round(a["averageHR"]) if a.get("averageHR") else "",
                    "workout": wid, "work_pace": wp, "work_hr": wh, "source": "garmin", "source_id": i})
    n = c.store_runs(D, new); rows = {r["date"]: r for r in D.rows("days.csv")}; bad = 0
    for k in range(days + 1):
        d = (since + dt.timedelta(days=k)).isoformat(); r = rows.get(d) or {**{f: "" for f in c.DAY_FIELDS}, "date": d}
        if r["rhr"] and r["sleep_h"]: continue
        try:
            r["rhr"] = (api.get_stats(d) or {}).get("restingHeartRate") or r["rhr"]
            s = ((api.get_sleep_data(d) or {}).get("dailySleepDTO") or {}).get("sleepTimeSeconds"); r["sleep_h"] = round(s / 3600, 1) if s else r["sleep_h"]
        except Exception: bad += 1; continue
        if r["rhr"] or r["sleep_h"]: rows[d] = r
    D.save_rows("days.csv", c.DAY_FIELDS, list(rows.values()))
    print(f"{n} new runs since {since}." + (f" Resting heart rate or sleep could not be read for {bad} days." if bad else ""))


# ---------- structured workouts ----------
KIND = {"warmup": 1, "cooldown": 2, "interval": 3, "recovery": 4, "rest": 5}
def payload(R, s):
    """The session as Garmin workout JSON. Heart rate targets only where the coach would give one."""
    d0 = c.measure(R, [x for x in s["steps"] if "share" not in x])[0]; tot = sum(x.get("share", 0) for x in s["steps"])
    def step(x):
        kind = {"warmup": "warmup", "cooldown": "cooldown", "rest": "rest" if x.get("how") == "stand" else "recovery"}.get(x["do"], "interval"); hr = None
        if x["do"] == "run":
            m = x.get("m") or ((s["km"] - d0) * 1000 * x["share"] / tot if "share" in x else None); hr = R.hr(x["at"], x.get("sec") or m / 1000 * R.pace(x["at"])); note = R.target(x["at"], x.get("sec") or m / 1000 * R.pace(x["at"]))
        else: m = None; note = x.get("how") or ("Easy to the hill. Press lap when you get there." if x.get("until") else "Easy, no target.")
        end = ("lap.button", 1, None) if x.get("until") else ("distance", 3, float(round(m))) if m else ("time", 2, float(x["sec"]))
        o = {"type": "ExecutableStepDTO", "stepType": {"stepTypeId": KIND[kind], "stepTypeKey": kind}, "endCondition": {"conditionTypeId": end[1], "conditionTypeKey": end[0]},
             "targetType": {"workoutTargetTypeId": 4, "workoutTargetTypeKey": "heart.rate.zone"} if hr else {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target"}, "description": note[:500]}
        if end[2]: o["endConditionValue"] = end[2]
        if hr: o.update(targetValueOne=float(hr[0]), targetValueTwo=float(hr[1]), zoneNumber=None)
        return o
    out = []; steps = s["steps"]
    # the first kilometre of an easy or long run is a warm-up without a target, or the watch complains until the heart rate is up
    if steps and "share" in steps[0] and (s["km"] - d0) * steps[0]["share"] / tot > 2:
        first = {k: v for k, v in steps[0].items() if k != "share"}; km = (s["km"] - d0) * steps[0]["share"] / tot
        out.append({**step({**first, "m": 1000}), "stepType": {"stepTypeId": 1, "stepTypeKey": "warmup"}, "targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target"}, "description": "Warm-up, no target."})
        for k in ("targetValueOne", "targetValueTwo", "zoneNumber"): out[0].pop(k, None)
        out.append(step({**first, "m": (km - 1) * 1000})); steps = steps[1:]
    for x in steps:
        if "repeat" not in x: out.append(step(x)); continue
        g = {"type": "RepeatGroupDTO", "stepType": {"stepTypeId": 6, "stepTypeKey": "repeat"}, "numberOfIterations": x["repeat"], "smartRepeat": False,
                         "endCondition": {"conditionTypeId": 7, "conditionTypeKey": "iterations"}, "endConditionValue": float(x["repeat"])}
        g["workoutSteps"] = [step(y) for y in x["steps"]]; out.append(g)
    for i, x in enumerate(out, 1):  # counted from 1 again inside each repeat
        x["stepOrder"] = i
        for j, y in enumerate(x.get("workoutSteps", []), 1): y["stepOrder"] = j
    sport = {"sportTypeId": 1, "sportTypeKey": "running"}
    return {"sportType": sport, "workoutName": s["name"][:80], "description": s["why"][:500], "estimatedDurationInSecs": s["min"] * 60, "workoutSegments": [{"segmentOrder": 1, "sportType": sport, "workoutSteps": out}]}


def show(w):
    def line(s, pad="  "):
        if s["type"] == "RepeatGroupDTO": print(f"{pad}{s['numberOfIterations']} x"); [line(x, pad + "    ") for x in s["workoutSteps"]]; return
        k, v = s["endCondition"]["conditionTypeKey"], s.get("endConditionValue"); print(pad + ("until lap button" if k == "lap.button" else f"{v:.0f} m" if k == "distance" else c.clock(v)) + "  " + s["description"])
    print(w["workoutName"]); [line(s) for s in w["workoutSegments"][0]["workoutSteps"]]


def send(D, R, d, yes, get_api):
    W = c.current(D, d); s = next((s for s in (W or {"sessions": []})["sessions"] if s["date"] == d.isoformat()), None)
    if not s: c.die("no locked session that day. Only a locked plan is sent.")
    if s["type"] == "race": c.die("a race is not sent as a workout")
    if s.get("garmin_id"): c.die(f"already sent (Garmin workout {s['garmin_id']}). Delete it in Garmin Connect first if it should be replaced.")
    w = payload(R, s); show(w)
    if not yes: print("\nNothing was sent. Ask the runner, then run again with --yes."); return
    api = get_api(); i = api.upload_workout(w)["workoutId"]; s["garmin_id"] = i; D.write(f"weeks/{W['week']}.json", W)
    try: api.schedule_workout(i, d.isoformat())
    except Exception as e: c.die(f"the workout was uploaded (id {i}) but not placed in the calendar ({type(e).__name__}). Schedule it in Garmin Connect.")
    print(f"\nIn the Garmin calendar on {d} (id {i}). Sync the watch.")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=os.environ.get("RUNNING_COACH_DATA", "running-coach-data")); sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("login"); x = sp.add_parser("sync"); x.add_argument("--days", type=int, default=28); x = sp.add_parser("send"); x.add_argument("date", type=c.day); x.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv); D = c.Data(a.data); today = dt.date.today()
    if a.cmd == "login": connect(ask=True); print(f"Logged in. Tokens are in {TOKENS}."); return
    R = c.Runner(D, today)
    if a.cmd == "sync": sync(connect(), D, today, min(a.days, 365))
    else: send(D, R, a.date, a.yes, connect)


if __name__ == "__main__": main()
