# Investigation retention cleanup

The repository establishes local Python CLI and HTTP execution, not a production
deployment environment. These systemd units are **Linux deployment examples only**;
no timer is installed or active. No request hook, startup cleanup, or application
background thread runs this job.

## Manual execution

From the project directory with its virtual environment active:

```sh
python -B -m src.cleanup_investigations
python -B -m src.cleanup_investigations --database /absolute/path/to/investigations.db
```

On Windows the same command can use `.venv\Scripts\python.exe`. The command loads
the existing project `.env` and `DATABASE_URL` configuration unless `--database`
is supplied. `DATABASE_URL` accepts the existing SQLite path or `sqlite:///` path
convention. Relative database paths resolve against the project root, independent
of the current directory. A missing file is an error; cleanup never silently
creates an empty database. It does not initialize the API, LLM or embedding store.

Cleanup delegates to `SqliteInvestigationStore.cleanup_expired()` with its current
UTC clock. It deletes only provably expired investigations, including those with
reuse consent, from their original persisted `created_at`. Invalid and naive
legacy timestamps remain stored. Deletion and ID-only tombstones remain atomic;
ordinary saves cannot recreate protected IDs. Repeated execution is safe.

## Daily Linux example

Use **one systemd timer and its matching oneshot service**. Do not also configure
cron, another timer, or an application scheduler for this database. The sample
fires daily at **02:00 UTC**, within the configured one-minute accuracy window.
Change `OnCalendar` in the timer to configure the daily time while keeping UTC.
systemd will not start a second instance of the same service while it is active.
For operational manual execution, start that same service rather than launching
another Python process; independent direct commands do not share this scheduler
guard. SQLite's existing write transaction still serializes database changes.

Before deploying, adapt `/opt/truthlens`, its virtual environment, and the
`truthlens` service account to the actual host. Give that single trusted account
read access to the configured database and private `.env`, and write access to
the database and its containing directory (SQLite needs journal-file permissions).
Use the same live database as the application; do not schedule a copied database.
Keep `.env` and database files private. The service uses `UMask=0077` and logs to
the system journal. Default permissions govern who can view the journal.

After review and explicit deployment authorization, copy the `.service` and
`.timer` examples to `/etc/systemd/system/`, then validate and activate:

```sh
systemd-analyze verify /etc/systemd/system/truthlens-retention-cleanup.service /etc/systemd/system/truthlens-retention-cleanup.timer
systemd-analyze calendar '*-*-* 02:00:00 UTC'
sudo systemctl daemon-reload
sudo systemctl enable --now truthlens-retention-cleanup.timer
systemctl list-timers truthlens-retention-cleanup.timer
```

No deployment or activation is performed by repository tests. Local tests validate
the unit structure and expected directives; native systemd validation must also
run on the intended deployment host.

## Verification and failure handling

```sh
sudo systemctl start truthlens-retention-cleanup.service
systemctl status truthlens-retention-cleanup.service
journalctl -u truthlens-retention-cleanup.service
```

Look for `cleanup_started` and `cleanup_completed` with UTC timestamps,
`status=success`, and `deleted_count=N`. The CLI returns 0 on success, 1 on
cleanup/configuration/resource failure, and 2 on invalid command arguments.
Failures log `status=failure` without exception text, record IDs or investigation
content. `deleted_count=unknown` means deletion did not report a count; a close
failure after successful committed cleanup can report a known count with failure
status. Inspect account permissions, paths, free disk space and SQLite contention
privately, then rerun; there is no automatic retry loop. Connect journal/service
failure monitoring to the host's operational alerting before production use.

The command exits after each run and works independently of the API being online.
If the host or timer is offline, cleanup pauses. `Persistent=true` requests one
catch-up execution after a missed timer event when the timer becomes active again,
rather than one execution for every missed day. A failed run otherwise waits for
manual retry or the next daily event. Memory retrieval still excludes expired
cases immediately at lookup time, even before physical cleanup has run.

Cleanup removes live SQLite rows, not backups, exports, checkpointed context or
previously copied files. SQLite deletion does not guarantee forensic erasure of
disk pages or journal remnants. Manage backup/export retention separately; restoring
an old backup may also restore old investigations and an older tombstone state.
