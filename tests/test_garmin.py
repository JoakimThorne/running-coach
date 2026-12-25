"""Garmin is tested against a stand-in, never against a real account."""
import datetime as dt, json, unittest
from test_coach import Case, PEOPLE, T
import coach as c, garmin as g

class Fake:
    def __init__(self): self.sent = []; self.when = []
    def get_activities_by_date(self, a, b, kind):
        return [{"activityId": 1, "startTimeLocal": "2027-01-02 09:00:00", "distance": 9000.0, "duration": 3000.0, "averageHR": 158.0, "activityName": "Town - Threshold 6 x 4 min"},
                {"activityId": 2, "startTimeLocal": "2027-01-03 09:00:00", "distance": 2500.0, "duration": 1500.0, "activityName": "Running"}]
    def get_activity_splits(self, i): return {"lapDTOs": [{"intensityType": "WARMUP", "duration": 900}] + [{"intensityType": "INTERVAL", "duration": 240, "averageHR": h, "averageSpeed": 3.5} for h in (150, 160, 164)]}
    def get_stats(self, d): return {"restingHeartRate": 48}
    def get_sleep_data(self, d):
        if d == "2027-01-01": raise RuntimeError
        return {"dailySleepDTO": {"sleepTimeSeconds": 27000}}
    def upload_workout(self, w): json.dumps(w); self.sent.append(w); return {"workoutId": 77}
    def schedule_workout(self, i, d): self.when.append((i, d))

class Garmin(Case):
    def test_sync(self):
        D = self.make(**PEOPLE["three days, half"]); g.sync(Fake(), D, T, 5); g.sync(Fake(), D, T, 5); r = D.rows("runs.csv"); self.assertEqual(len(r), 2)  # slow and short runs are kept
        self.assertEqual((r[0]["workout"], r[0]["work_pace"], r[0]["work_hr"]), ("threshold-6x4", "4:46", "162")); self.assertEqual(len(D.rows("days.csv")), 5)
    def test_send(self):
        D = self.make(**PEOPLE["three days, half"]); self.run_("plan", "--week", T); self.run_("lock", "--by", "runner"); R = c.Runner(D, T); f = Fake(); s = json.loads((self.root / "weeks/2027-W01.json").read_text())["sessions"]
        d = c.day(s[0]["date"]); g.send(D, R, d, False, lambda: f); self.assertFalse(f.sent); g.send(D, R, d, True, lambda: f); self.assertEqual(f.when, [(77, s[0]["date"])])
        with self.assertRaises(SystemExit): g.send(D, R, d, True, lambda: f)
    def test_every_workout_converts(self):
        R = c.Runner(self.make(**PEOPLE["three days, half"]), T)
        for w in c.BANK.values():
            if not w["steps"]: continue
            km = 14 if any("share" in s for s in w["steps"]) else round(c.measure(R, w["steps"])[0], 1); s = c.session(R, T, w["id"], km, "x", w["steps"]); p = g.payload(R, s); top = p["workoutSegments"][0]["workoutSteps"]
            f = [y for x in top for y in x.get("workoutSteps", [x])]; self.assertTrue(all(y["endCondition"]["conditionTypeKey"] == "lap.button" or y["endConditionValue"] > 0 for y in f), w["id"])
            self.assertEqual([x["stepOrder"] for x in top], list(range(1, len(top) + 1)))
            if km == 14: m = sum(y["endConditionValue"] for y in f if y["endCondition"]["conditionTypeKey"] == "distance"); self.assertLess(m, 14001)

if __name__ == "__main__": unittest.main()
