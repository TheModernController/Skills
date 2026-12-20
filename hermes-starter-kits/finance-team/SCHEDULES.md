# Schedules

**Every schedule in this kit is off by default.** Nothing runs on its own until you switch it on.

## The weekly forecast refresh (the keeper)

`schedules/weekly-refresh.toml` defines a weekly refresh: validate the newest data drop, roll the forecast forward and publish it. The keeper runs it, with no AI and no cost.

```toml
enabled = false
day = "monday"
time = "07:00"
timezone = "America/Chicago"
```

- **To switch it on:** set `enabled = true`, then run `bash setup/team.sh start`.
- **A missed slot:** if the PC or distro was off at the time, the keeper runs it **once** when it next starts (a *catch-up*), not once for each missed week.
- **The briefing is separate:** writing it uses the AI model, so ask the analyst ("brief me on the latest forecast") after a scheduled refresh. The dashboard shows "Briefing pending" until then.

## Hermes jobs inside a worker

The analyst's own scheduled-jobs tool is switched off (`hermes-config/config.analyst.yaml`). The Junior Auditor's Friday review and the Personal Assistant's daily agenda come with Parts 2 and 3. They'll be created **paused**, with the timezone set, delivering to a local file until you choose otherwise.

## When schedules can run

Only while the PC, the distro and the team are running. WSL stops an idle distro, so on a laptop treat schedules as running only while you're working. Unattended running isn't part of this release.
