"""python3 -m unittest discover tests"""
import contextlib, datetime as dt, io, json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills/running-coach/scripts"))
import coach as c

T = dt.date(2027, 1, 4)  # a Monday
def iso(weeks, wd=6): return (T + dt.timedelta(weeks=weeks, days=wd)).isoformat()
BASE = lambda n, km, long, weeks=8: {"can_run_30min": True, "runs_per_week": n, "weekly_km": km, "longest_km": long, "weeks": weeks}
PEOPLE = {
    "new, chat only": dict(days=["tue", "thu", "sat"], baseline={"can_run_30min": False}),
    "new, aims for 5k": dict(days=["mon", "wed", "sat"], baseline={"can_run_30min": False}, goal={"distance": "5k", "date": iso(15), "target": None}),
    "slow 8:00/km": dict(days=["tue", "thu", "sun"], easy_pace="8:00", baseline=BASE(3, 15, 6), goal={"distance": "10k", "date": iso(15), "target": None}),
    "two days, 5k": dict(days=["wed", "sun"], easy_pace="6:30", baseline=BASE(2, 11, 6), goal={"distance": "5k", "date": iso(11, 5), "target": None}),
    "weekend only": dict(days=["sat", "sun"], easy_pace="6:30", baseline=BASE(2, 14, 8)),
    "three days, half": dict(days=["tue", "thu", "sun"], easy_pace="6:15", max_hr=180, baseline=BASE(3, 25, 11), goal={"distance": "half", "date": iso(15), "target": "1:55:00"}, strength_days=["mon", "tue"]),
    "five days, marathon": dict(days=["mon", "tue", "thu", "fri", "sun"], easy_pace="5:40", baseline=BASE(5, 48, 18), goal={"distance": "marathon", "date": iso(19), "target": None}, race_result={"km": 10, "time": "45:00", "date": "2026-12-01"}),
    "six days, 10k": dict(days=["mon", "tue", "wed", "thu", "sat", "sun"], easy_pace="5:20", baseline=BASE(6, 55, 16), goal={"distance": "10k", "date": iso(23), "target": None}),
    "shin injury": dict(days=["mon", "thu", "sat"], easy_pace="6:15", baseline=BASE(3, 25, 11), injuries=[{"what": "shin", "since": "2027-01-01", "blocks": ["hard", "hills", "long"]}]),
    "weekdays 45 min": dict(days=["tue", "thu", "sun"], easy_pace="6:00", max_min_weekday=45, baseline=BASE(3, 26, 11)),
    "flat, no race": dict(days=["mon", "wed", "fri", "sun"], easy_pace="5:45", hills=False, baseline=BASE(4, 36, 13)),
}


class Case(unittest.TestCase):
    def setUp(self): self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name) / "d"
    def tearDown(self): self.tmp.cleanup()
    def run_(self, *a, today=T):
        o = io.StringIO()
        with contextlib.redirect_stdout(o): c.main(["--data", str(self.root), "--today", str(today), *map(str, a)])
        return o.getvalue()
    def make(self, today=T, **kw):
        if not self.root.exists(): self.run_("init", today=today)
        f = self.root / "profile.json"; p = json.loads(f.read_text()); p.update(kw); f.write_text(json.dumps(p)); return c.Data(self.root)
    def simulate(self, weeks, **kw):
        R = c.Runner(self.make(**kw), T); out = []
        for i in range(weeks):
            W = c.plan_week(R, T + dt.timedelta(weeks=i)); out.append(W); c.add_planned(R, W)
        return R, out


class Limits(Case):
    def test_every_runner_every_week(self):
        for name, kw in PEOPLE.items():
            self.root = Path(self.tmp.name) / name.replace(" ", "")
            R, weeks = self.simulate(28 if not kw.get("goal") else (c.day(kw["goal"]["date"]) - T).days // 7 + 5, **kw)
            S = [s for W in weeks for s in W["sessions"]]; race = (kw.get("goal") or {}).get("date")
            for W in weeks:
                with self.subTest(name, week=W["week"]):
                    self.assertTrue(W["sessions"], "empty week") if W["phase"] != "recovery" else None
                    self.assertAlmostEqual(W["km"], sum(s["km"] for s in W["sessions"]), 0)
                    for s in W["sessions"]:
                        d = c.day(s["date"])
                        if s["type"] == "race": continue
                        self.assertIn(c.DAYS[d.weekday()], kw["days"]); self.assertGreater(s["km"], 0)
                        L = max((r["km"] for r in R.runs if 0 < (d - r["d"]).days <= 30 and r["type"] != "race"), default=0)
                        if L: self.assertLessEqual(s["km"], L * 1.1 + .051, s)
                        km = c.measure(R, s["steps"], s["km"])[0]
                        if s["type"] != "runwalk": self.assertLessEqual(km, s["km"] + .15, s)
                        self.assertTrue(c.text(R, s["steps"], s["km"]))
                        if kw.get("max_min_weekday") and d.weekday() < 5: self.assertLessEqual(s["min"], kw["max_min_weekday"] + 3, s)
            with self.subTest(name):
                heavy = [c.day(s["date"]) for s in S if s["hard"] or s["type"] == "long"]
                self.assertTrue(all((b - a).days >= 2 for a, b in zip(heavy, heavy[1:])), "hard or long on neighbouring days")
                types = [s["type"] for s in S if s["type"] in c.HARD_TYPES]
                self.assertTrue(all(a != b for a, b in zip(types, types[1:])), types)
                self.assertEqual(len({s["date"] for s in S}), len(S))
                first = next((s for W in weeks if W["phase"] == "recovery" for s in W["sessions"]), None)
                if first: self.assertLessEqual(first["min"], 61, "the first run after a race is short")
                rw = [c.day(s["date"]) for s in S if s["type"] == "runwalk"]
                if rw: self.assertFalse([s for s in S if s["hard"] and s["type"] != "race" and (c.day(s["date"]) - rw[-1]).days < 28], "hard too soon after run/walk")
                if "injury" in name: self.assertGreater(weeks[-1]["km"], weeks[0]["km"] * .75); self.assertLessEqual(max(W["km"] for W in weeks), 25.1)
                if "injury" in name: self.assertFalse([s for s in S if s["hard"] or s["type"] == "long"])
                if race:
                    vol = {W["phase"]: 0 for W in weeks}; free = lambda W: sum(s["km"] for s in W["sessions"] if s["type"] != "race")
                    i = next(i for i, W in enumerate(weeks) if W["phase"] == "race"); self.assertEqual(sum(s["type"] == "race" for s in S), 1)
                    self.assertLess(free(weeks[i]), max(map(free, weeks[:i])) * .75)
                    after = [W for W in weeks if W["phase"] == "recovery"]; self.assertTrue(after); self.assertFalse([s for W in after for s in W["sessions"] if s["hard"]])

    def test_progress(self):
        _, w = self.simulate(16, **PEOPLE["new, chat only"]); self.assertEqual(w[0]["sessions"][0]["workout"], "run-walk-1"); self.assertIn("easy", {s["type"] for s in w[-1]["sessions"]})
        self.root = Path(self.tmp.name) / "b"; _, w = self.simulate(16, **PEOPLE["slow 8:00/km"]); L = [max(s["km"] for s in W["sessions"] if s["type"] != "race") for W in w]; self.assertGreater(max(L), 8.5)
        self.root = Path(self.tmp.name) / "m"; _, w = self.simulate(20, **PEOPLE["five days, marathon"]); L = [max(s["km"] for s in W["sessions"] if s["type"] != "race") for W in w]; self.assertGreaterEqual(max(L), 28)

    def test_every_workout_is_used(self):
        seen = set(); extra = [dict(days=["mon", "tue", "thu", "sat"], easy_pace="5:00", baseline=BASE(4, 55, 20), goal={"distance": g, "date": iso(60), "target": None}) for g in ("10k", "half", "marathon")] + [dict(days=["mon", "tue", "thu", "sat"], easy_pace="5:00", baseline=BASE(4, 55, 20))]
        for i, kw in enumerate([*PEOPLE.values(), *extra]):
            self.root = Path(self.tmp.name) / f"u{i}"; _, w = self.simulate(200 if not kw.get("goal") and i >= len(PEOPLE) else 62 if i >= len(PEOPLE) else 28, **kw); seen |= {s["workout"] for W in w for s in W["sessions"]}
        self.assertEqual({"run-walk" if x.startswith("run-walk") else x for x in seen} - {"race"}, set(c.BANK))

    def test_setup_in_the_middle_of_a_week(self):
        fri = T + dt.timedelta(days=4); self.make(today=fri, **{**PEOPLE["three days, half"], "race_result": {"km": 10, "time": "55:00", "date": "2027-01-01"}})
        out = self.run_("plan", today=fri); self.assertIn("uphill", out); self.assertNotIn("Lighter week", out)

    def test_imported_runs_without_type(self):
        fri = T + dt.timedelta(days=4); self.make(today=fri, days=["tue", "thu", "sat"], started=T.isoformat())
        rows = [dict(date=(T - dt.timedelta(weeks=w) + dt.timedelta(days=d)).isoformat(), km=k, min=k * 6.5, source="csv") for w in range(1, 7) for d, k in ((1, 7), (3, 7), (5, 13))]
        rows.append(dict(date=(T + dt.timedelta(days=1)).isoformat(), km=7, min=45.5, source="csv"))
        with contextlib.redirect_stdout(io.StringIO()): c.store_runs(c.Data(self.root), rows)
        R = c.Runner(c.Data(self.root), fri); self.assertAlmostEqual(R.easy, 390, delta=1); self.assertEqual(sum(r["type"] == "long" for r in R.runs), 6)
        W = c.plan_week(R, T + dt.timedelta(weeks=1)); self.assertTrue([s for s in W["sessions"] if s["hard"]], "a week in progress is not a missed week")
        ids = [s["workout"] for s in W["sessions"]]; self.assertLessEqual(ids.count("easy-long-pickups"), 1)

    def test_volume_grows_without_room_for_hard_sessions(self):
        for i, goal in enumerate(({"distance": "none", "date": None}, {"distance": "10k", "date": iso(15)})):
            self.root = Path(self.tmp.name) / f"w{i}"; _, w = self.simulate(12, **{**PEOPLE["weekend only"], "goal": goal})
            self.assertGreater(max(W["km"] for W in w), 17); self.assertFalse([n for W in w for n in W["notes"] if "new hard session" in n])

    def test_cannot_run_30_minutes_is_believed(self):
        base = {"can_run_30min": False, "runs_per_week": 2, "weekly_km": 7, "longest_km": 4, "weeks": 6}
        self.make(days=["tue", "sat"], baseline=base); self.assertIn("stage 1", self.run_("plan", "--week", T))
        self.run_("add", "--date", T - dt.timedelta(days=3), "--km", 4, "--min", 32); self.assertIn("stage 1", self.run_("plan", "--week", T))

    def test_break_and_tired(self):
        self.make(**PEOPLE["three days, half"]); late = T + dt.timedelta(weeks=7)
        self.assertIn("More than 30 days", self.run_("plan", today=late))
        for i in range(12): self.run_("day", "--date", T - dt.timedelta(days=1 + i), "--rhr", 56 if i < 3 else 48)
        self.assertIn("resting heart rate is up", self.run_("plan", "--week", T, today=T - c.ONE))


class Flow(Case):
    def test_plan_lock_change(self):
        self.make(**PEOPLE["three days, half"]); out = self.run_("plan", "--week", T); self.assertIn("PROPOSAL - not decided", out); self.assertIn("no locked week", self.run_("status"))
        with self.assertRaises(SystemExit): self.run_("lock", "--by", "coach")
        self.run_("lock", "--by", "runner"); W = json.loads((self.root / "weeks/2027-W01.json").read_text()); s = W["sessions"][0]
        with self.assertRaises(SystemExit): self.run_("change", "drop", s["date"], "--by", "coach", "--why", "x")
        self.assertIn("still applies", self.run_("plan", "--week", T))
        self.run_("add", "--date", s["date"], "--km", s["km"], "--min", s["min"]); self.assertIn("done", self.run_("status"))
        last = W["sessions"][-1]; out = self.run_("change", "move", last["date"], "2027-01-06", "--by", "runner", "--why", "travel | family"); self.assertIn("WARNING", out)
        self.assertIn("travel / family", (self.root / "decisions.md").read_text()); self.run_("today"); self.run_("outlook"); self.run_("workouts", "vo2-4x4")
        out = self.run_("change", "replace", "2027-01-06", "easy", "--by", "runner", "--why", "tired"); self.assertIn("Easy run", out)

    def test_plan_ahead_then_skip_the_long_run(self):
        self.make(**PEOPLE["three days, half"]); sat = T + dt.timedelta(days=5); W2 = T + dt.timedelta(weeks=1)
        self.run_("plan", "--week", T); self.run_("lock", "--by", "runner"); s = json.loads((self.root / "weeks/2027-W01.json").read_text())["sessions"]
        for x in s[:-1]: self.run_("add", "--date", x["date"], "--km", x["km"], "--min", x["min"])
        self.run_("plan", "--week", W2, today=sat); self.run_("lock", "--by", "runner", today=sat)
        self.assertNotIn("WARNING", self.run_("status", today=sat))
        f = self.root / "weeks/2027-W02.json"; W = json.loads(f.read_text()); W["sessions"][-1]["km"] = 12.4; f.write_text(json.dumps(W))
        self.assertIn("WARNING", self.run_("status", today=W2)); self.assertIn("WARNING", self.run_("today", today=c.day(W["sessions"][-1]["date"])))

    def test_days_must_be_chosen(self):
        self.run_("init")
        with self.assertRaises(SystemExit): self.run_("check")

    def test_bad_input(self):
        for bad in (dict(days=["sun"]), dict(goal={"distance": "ultra"}), dict(race_result={"km": 10, "time": "0:45", "date": "2026-12-01"}), dict(easy_pace="abc")):
            self.make(**{**PEOPLE["two days, 5k"], "race_result": None, **bad})
            with self.assertRaises(SystemExit, msg=str(bad)): self.run_("check")
        self.make(**{**PEOPLE["two days, 5k"], "race_result": None}); self.assertIn("does not look like a run", self.run_("add", "--km", 10, "--min", 5))

    def test_targets(self):
        R = c.Runner(self.make(**PEOPLE["five days, marathon"]), T); self.assertEqual(c.clock(R.pace("10k")), "4:30"); self.assertLess(R.pace("5k"), R.pace("10k")); self.assertLess(R.pace("10k"), R.pace("threshold")); self.assertLess(R.pace("threshold"), R.pace("half"))
        self.assertIsNone(R.hr("5k", 240)); R.p["max_hr"] = 190; self.assertEqual(R.hr("threshold", 240), (165, 175)); self.assertIsNone(R.hr("5k", 60))


class Import(Case):
    def test_files(self):
        self.make(**PEOPLE["three days, half"]); f = Path(self.tmp.name)
        pts = "".join(f'<trkpt lat="{50 + i / 1000}" lon="10"><time>2027-01-02T10:{i // 2:02d}:{i % 2 * 30:02d}Z</time><extensions><x:hr>150</x:hr></extensions></trkpt>' for i in range(51))
        (f / "a.gpx").write_text(f'<gpx xmlns="http://www.topografix.com/GPX/1/1" xmlns:x="urn:x"><trk><trkseg>{pts}</trkseg></trk></gpx>')
        lap = lambda s, m, h: f"<Lap><TotalTimeSeconds>{s}</TotalTimeSeconds><DistanceMeters>{m}</DistanceMeters><AverageHeartRateBpm><Value>{h}</Value></AverageHeartRateBpm></Lap>"
        (f / "b.tcx").write_text(f'<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2"><Activities><Activity Sport="Running"><Id>2027-01-01T10:00:00Z</Id>{lap(600, 2000, 140)}{lap(1200, 4000, 155)}</Activity><Activity Sport="Biking"><Id>2027-01-01T12:00:00Z</Id></Activity></Activities></TrainingCenterDatabase>')
        (f / "c.csv").write_text('When,Type,Dist,Dist,Time,Pulse\n"Dec 30, 2026, 5:00:00 PM",Run,8.0,8000,2880,148\n"Dec 29, 2026, 5:00:00 PM",Ride,30,30000,3600,130\n')
        self.assertIn("2 new runs", self.run_("import", f / "a.gpx", f / "b.tcx")); csvargs = ("import", f / "c.csv", "--date-col", "When", "--km-col", 3, "--unit", "m", "--time-col", "Time", "--hr-col", "Pulse", "--date-format", "%b %d, %Y, %I:%M:%S %p", "--only", "Type=Run")
        self.assertIn("1 new runs", self.run_(*csvargs)); self.assertIn("0 new runs", self.run_(*csvargs)); self.assertIn("0 new runs", self.run_("import", f / "a.gpx"))
        r = {x["date"]: x for x in c.Data(self.root).rows("runs.csv")}; self.assertAlmostEqual(float(r["2027-01-02"]["km"]), 5.56, 1); self.assertEqual((r["2027-01-01"]["km"], r["2027-01-01"]["min"], r["2027-01-01"]["hr"]), ("6.0", "30.0", "150")); self.assertEqual((r["2026-12-30"]["km"], r["2026-12-30"]["min"]), ("8.0", "48.0"))
        with self.assertRaises(SystemExit): self.run_("import", f / "c.csv")


    def test_doctype_is_refused_in_any_encoding(self):
        bad = '<!DOCTYPE gpx [<!ENTITY a "x"><!ENTITY b "&a;&a;">]><gpx>&b;</gpx>'; f = Path(self.tmp.name) / "bad.gpx"
        for enc in ("utf-8", "utf-16"):
            f.write_bytes(f'<?xml version="1.0" encoding="{enc}"?>{bad}'.encode(enc))
            with self.assertRaisesRegex(SystemExit, "DOCTYPE", msg=enc): c.read_xml(f)
        f.write_text("<gpx><trk>")
        with self.assertRaisesRegex(SystemExit, "not readable XML"): c.read_xml(f)


if __name__ == "__main__": unittest.main()
