# Running coach

A running coach for [Claude Code](https://code.claude.com). It asks about your goal, your days and how you want to share your data. Then it plans one week at a time from what you have actually run.

The sessions come from running coaches' programmes, rewritten in general terms. The rules for avoiding injury come from published studies where there are any, and are marked as judgement where there are none.

## Install

In Claude Code:

```
/plugin marketplace add JoakimThorne/running-coach
/plugin install running-coach@running-coach
```

Or install only the skill with the [skills CLI](https://skills.sh), which needs Node.js:

```
npx skills add JoakimThorne/running-coach
```

Then write something like *"Be my running coach"*. The first conversation is the setup. You need Python 3.11 or later.

## How do you want to give it your data?

| | What you do | What you get |
|---|---|---|
| **Chat only** | Write "8 km, 50 min, felt easy" | Everything below. Nothing to install |
| **Files** | Export GPX, TCX or CSV from your app | The same, with less typing |
| **Garmin** | Install one package and log in, in your own terminal | Runs, sleep and resting heart rate, and sessions on your watch |

## What it does

- Plans two to six runs a week for a 5k, 10k, half, marathon, or no race at all. New runners start with run/walk.
- Mixes 45 workouts: easy, long, threshold, VO2max, fartlek, hills and tests. They are scaled to your level, and it never picks the same type of hard session twice in a row.
- Keeps every run within 10 % of your longest in the last 30 days, and hard days apart.
- Adapts to your data: what stands still gets more attention, and tired days get easier.
- Never changes an agreed week without your yes, unless you have let it decide. It writes down who decided what.
- Tells you what is research and what is judgement. See [the evidence](skills/running-coach/references/evidence.md).

## Your data

Everything is in the folder `running-coach-data` where you start Claude Code: plain CSV, JSON and Markdown. Git ignores it. What the coach reads is also sent to Claude, like the rest of the conversation. Garmin login tokens are in `~/.running-coach`, and your password is not stored.

## Limits

- It is not medical advice. If you have a heart condition, chest pain or an injury, talk to a doctor first.
- Garmin support uses the unofficial package [garminconnect](https://github.com/cyberjunky/python-garminconnect), and can break when Garmin changes something.
- It gives advice on strength training, but does not build gym sessions.
- FIT files are not read.

## For developers

```bash
python3 -m unittest discover tests
```

The tests simulate months of training for eleven different runners and check the limits every week. The workouts are in [workouts.json](skills/running-coach/workouts.json).

## License

[MIT](LICENSE)
