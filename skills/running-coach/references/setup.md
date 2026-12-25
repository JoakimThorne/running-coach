# Setting up the coach

Ask in small rounds, two to four questions at a time. Use the question tool if there is one. Skip what the runner has already said. Do not ask for body weight or other things the planner does not use.

## Round 1: goal and health

1. **What do you want?** Start running, get fitter with no race, or run a 5k, 10k, half or marathon. If there is a race: which date, and is there a target time?
2. **Can you run for 30 minutes without walking today?** If not, the plan starts with run/walk.
3. **Anything I should know about your health?** Pain or injury now, heart or lung disease, chest pain or fainting during exercise, pregnancy or recent birth, or medicine that affects the heart rate, such as beta blockers.

If they have chest pain or fainting during exercise, or a heart or lung condition no doctor has cleared for running, do not make a plan yet. Ask them to see a doctor first. With medicine that affects the heart rate, set `use_hr` to false. After a birth, or in pregnancy, ask them to follow their midwife or doctor's advice.

## Round 2: where you are now

4. **The last weeks:** how many runs a week, how many km in total, how long was the longest run in the last 30 days, and for how many weeks has it been like that? If a file or Garmin will supply this, skip it.
5. **A race or an all-out test in the last six months?** Distance, time and date. Without one, targets are by effort until there is a test.
6. **Pace on a really easy run**, where you can talk in full sentences.

## Round 3: everyday life

7. **Which days can you run?** Two to six. Which suits the long run? Is there a time limit on weekdays?
8. **Strength training?** Which days?
9. **Hills nearby, or a treadmill with incline?**

## Round 4: how you give me your data

Ask this one plainly and let the runner choose:

| Choice | Good when | What it takes |
|---|---|---|
| **Chat only** | They want to start now, or have no watch | They write "8 km, 50 min, felt easy" after each run |
| **Files** | They use Strava, Apple Watch, Polar, Coros, Suunto or another app that can export | GPX, TCX or CSV now and then |
| **Garmin** | They have a Garmin watch and a terminal | A one-time install and login that they do themselves. Also gives sleep and resting heart rate, and can put sessions on the watch |

The choice can change later, and they can be mixed. Garmin goes through an unofficial package that can stop working if Garmin changes something: say so. How each one works is in `data.md`.

## Round 5: who decides

10. **Should I propose each week and wait for your yes, or decide and tell you?** Propose is the default. Never choose `decide` for them.

## Write the profile

`coach.py init` creates the folder. Tell the runner where it is, and that it holds their health data. Git ignores it. Then edit `running-coach-data/profile.json`:

| Field | Value |
|---|---|
| `started` | today; already filled in |
| `language`, `source`, `mode` | such as `en`; `chat`, `file` or `garmin`; `propose` or `decide` |
| `goal` | `{"distance": "5k", "date": "2027-09-12", "target": "28:00"}`. Distance is `5k`, `10k`, `half`, `marathon` or `none` |
| `days` (must be filled in), `long_day`, `strength_days` | `["tue", "thu", "sun"]`, `"sun"`, `["mon"]` |
| `max_min_weekday` | minutes, or null |
| `baseline` | what they said in question 2 and 4: `can_run_30min`, `runs_per_week`, `weekly_km`, `longest_km`, `weeks`. Leave the numbers at 0 if they have not run |
| `easy_pace` | `"6:30"` per km, or null |
| `race_result` | `{"km": 10, "time": "52:00", "date": "2026-11-02"}`, or null |
| `max_hr` | only a measured value or the watch's own; otherwise null. Do not work it out from age |
| `use_hr`, `hills` | true or false |
| `peak_weekly_km`, `long_run_cap_km` | the runner's own limits, or null |
| `injuries` | see `coaching.md` |

Then:

1. `check`. Fix what it reports. A new profile fails until `days` is filled in.
2. Bring in old runs if there are any, then `status`. Ask if it looks right.
3. If there is a race date: `outlook`. If it says there is not enough time, tell the runner now and suggest another distance or date.
4. `plan --week TODAY` for the days left this week, or `plan` for next week. Show the proposal and wait for the answer.

Read the profile back in a few lines before you lock the first week.
