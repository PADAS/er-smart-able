"""The load job: run er-smart-sync's SMART patrol migration for one load,
in plan mode (dry run, writes the plan) or run mode (writes to EarthRanger,
stops where the site needs a human, continues itself past the job's soft
deadline).

Runs as Cloud Run Job smart-able-load (LOAD_ID and MODE in the environment)
or, with BACKEND=local, as a subprocess started by the service. Lives in
the job image's load venv (/opt/load), which has er-smart-sync and the
Google client libraries; it imports only store.py, findings.py and er_site.py
from this checkout.

Usage: load_job.py [load_id] [plan|run]
"""
import codecs
import json
import logging
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import findings as F  # noqa: E402
from er_site import TokenRejected, check_token as default_check_token  # noqa: E402
from store import get_store, now  # noqa: E402

STAGES = ("datamodel", "patrol_datamodel", "preflight", "import")
LOG_TAIL = 60
RANGERS_CAP = 500   # rows kept on the load document; rangers.json has them all
TAIL_LINE = 500   # characters per tail line: the tail lives on the load doc (Firestore: 1 MiB a document)
FILE_BASED_CA_UUID = F.FILE_BASED_CA_UUID
QUIET_LOGGERS = ("httpx", "httpcore", "urllib3")


ca_identifier = F.ca_identifier   # the default event category of a load; findings.py holds it for the service too


def stages_of(options: dict) -> tuple:
    """The stages a load runs: a load of a model dataset (data model files alone, no patrols) runs the
    data model stage and nothing else; every other load runs them all (a backup's data model load stops
    after patrol setup, as before)."""
    return ("datamodel",) if options.get("model_only") is True else STAGES


class _RunLogHandler(logging.Handler):
    """Sends library log records (er-smart-sync's logging calls) to the run's
    log: log.txt and the tail on the load doc."""

    def __init__(self, runner):
        super().__init__(level=logging.INFO)
        self.runner = runner
        self.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))

    def emit(self, record):
        try:
            self.runner._log(self.format(record))
        except Exception:  # noqa: BLE001
            self.handleError(record)


def bound_http_timeouts(seconds: float) -> None:
    """Bound every HTTP request this process makes without a timeout of its own.

    erclient sends with requests and no timeout. requests turns that into an
    explicit unlimited timeout, which overrides socket.setdefaulttimeout, so a
    site that accepts a request and never answers would stall the job until
    its hold lapses. Wrapping HTTPAdapter.send covers erclient's session and
    its module-level requests.post for files; callers that pass their own
    timeout (the Google clients) keep it. The socket default stays as a floor
    for anything that bypasses requests."""
    import requests.adapters

    socket.setdefaulttimeout(seconds)
    adapter = requests.adapters.HTTPAdapter
    send = getattr(adapter.send, "_unbounded", adapter.send)   # a second call replaces the wrapper, never stacks one

    def bounded(self, request, *args, timeout=None, **kwargs):
        return send(self, request, *args, timeout=seconds if timeout is None else timeout, **kwargs)

    bounded._unbounded = send
    adapter.send = bounded


class Runner:
    def __init__(self, store, load_id, mode, *, work: Path, migration_factory=None, check_token=None,
                 clock=time.monotonic, env=None):
        self.store, self.load_id, self.mode = store, load_id, mode
        self.work = Path(work)
        self.migration_factory = migration_factory or make_migration
        self.check_token = check_token or default_check_token
        self.clock = clock
        self.env = os.environ if env is None else env
        self.soft_deadline = int(self.env.get("LOAD_SOFT_DEADLINE_SECONDS", 79200))
        self.max_continuations = int(self.env.get("LOAD_MAX_CONTINUATIONS", 10))
        # erclient sets no timeout of its own: without this a hung request stalls the job until its hold lapses
        self.network_timeout = float(self.env.get("LOAD_NETWORK_TIMEOUT_SECONDS", 600))
        self.workers = int(self.env.get("LOAD_WORKERS", 1))   # for experiments: more is slower on today's EarthRanger
        self.log_lines: list = []
        self.load_dir: Path | None = None
        self.dataset_id = None
        self.findings: list = []  # the latest findings, for whichever exit records them
        self.stages: dict = {}    # this execution's rows: status, started_at, finished_at, metrics
        self.rangers: list = []   # the people behind the subjects, for whoever creates their accounts
        self._log_lock = threading.Lock()
        self.started = self.clock()

    # ---- bookkeeping
    def _update(self, **fields):
        self.store.update_load(self.load_id, **fields)

    def _log(self, line: str):
        with self._log_lock:
            print(line, flush=True)
            self.log_lines.append(line)
            if self.load_dir:
                with open(self.load_dir / "log.txt", "a", encoding="utf-8") as f:
                    f.write(line + "\n")

    def _begin(self, stage: str, **fields):
        """A stage starts: its row, the current stage and the tail so far."""
        self.stages[stage] = {"status": "running", "started_at": now(), "finished_at": None, "metrics": {}}
        self._update(stage=stage, stages=self.stages, log_tail=self._tail(), **fields)

    def _end(self, stage: str, metrics: dict | None = None):
        self.stages[stage].update(status="done", finished_at=now(), metrics=metrics or {})
        self._update(stages=self.stages, log_tail=self._tail())

    def _close_stages(self, status: str):
        """The outcome closes a row still running: stopped, failed, or done."""
        for row in self.stages.values():
            if row["status"] == "running":
                row.update(status={"needs_attention": "stopped", "failed": "failed", "continuing": "running"}.get(status, "done"),
                           finished_at=None if status == "continuing" else now())

    def _tail(self) -> str:
        return "\n".join(F.clip(line, TAIL_LINE) for line in self.log_lines[-LOG_TAIL:])

    def _push_files(self):
        """Everything in the load's folder goes back to the store: ledger,
        checklist, run records, plan, findings, log."""
        if not self.load_dir or not self.load_dir.is_dir():
            return
        for p in sorted(self.load_dir.iterdir()):
            if p.is_file():
                self.store.put_load_file(self.dataset_id, self.load_id, p.name, p)

    def _finish(self, status: str, **fields):
        """Record an outcome. The outcome line is logged first, so it reaches
        log.txt and the tail; the files go before the status, so a status that
        ends the execution never points at files the store does not have yet;
        a failure to push them is logged and does not stop the status."""
        self._log(f"load {self.load_id}: {status}")
        self._close_stages(status)
        fields["stages"] = self.stages
        try:
            self._push_files()
        except Exception as e:  # noqa: BLE001
            self._log(f"pushing the load's files failed: {type(e).__name__}: {e}")
        try:
            self._update(status=status, log_tail=self._tail(), **fields)
        except Exception as e:  # noqa: BLE001  e.g. a document over Firestore's limit: the status must still land
            self._log(f"recording the outcome failed: {type(e).__name__}: {e}; retrying without the tail, plan and progress")
            small = {k: v for k, v in fields.items() if k in ("stage", "continuations", "claimed_at", "stages", "findings")}
            self._update(status=status, error=(fields.get("error") or "The full outcome could not be recorded; see log.txt")[:2000],
                         log_tail=None, plan=None, progress=None, rangers=None, rangers_total=None, **small)   # the findings are what the operator acts on; rangers.json keeps the rows
            self._log(f"load {self.load_id}: {status} recorded without the tail, plan and progress")
            try:   # so log.txt has both attempts
                self._push_files()
            except Exception as e2:  # noqa: BLE001
                self._log(f"pushing the load's files failed: {type(e2).__name__}: {e2}")

    # ---- the run
    def run(self) -> int:
        load = self.store.get_load(self.load_id)
        if not load:
            print(f"no load {self.load_id}", file=sys.stderr)
            return 2
        self.dataset_id = load["dataset_id"]
        self.stages = {}
        self._update(status="running", error=None, started_at=now(), stages=self.stages, mode=self.mode,
                     stage=None, progress=None)   # nothing of the previous execution shows as this one's (the rangers list
                                                   # is per site and bundle, so it stays until patrol setup rewrites it)
        self.work.mkdir(parents=True, exist_ok=True)
        findings = self.findings
        stage = None
        root = logging.getLogger()
        handler, old_level = None, root.level
        try:
            site = self.store.get_site(load["site_id"])
            dataset = self.store.get(load["dataset_id"])
            if not site or not dataset:
                raise RuntimeError("the site or the dataset of this load no longer exists")
            entry = next((e for e in dataset.get("export") or [] if e.get("dir") == load["ca_id"]), None)
            if not entry:
                raise RuntimeError("the dataset has no migration bundle for this conservation area; re-extract it")
            token = self.store.read_site_token(site["id"])
            self.load_dir = self.store.fetch_load_dir(self.dataset_id, self.load_id, self.work / "load")
            self.load_dir.mkdir(parents=True, exist_ok=True)
            handler = _RunLogHandler(self)
            root.addHandler(handler)
            root.setLevel(logging.INFO)
            for name in QUIET_LOGGERS:  # one INFO line per HTTP request would bury the log
                logging.getLogger(name).setLevel(logging.WARNING)
            self._log(f"{self.mode}: {entry.get('name')} ({entry.get('ca_id')}) -> {site['url']} "
                      f"(continuation {load.get('continuations', 0)})")
            stage = "datamodel"
            self._begin(stage)
            try:
                who = self.check_token(site["url"], token)
            except TokenRejected as e:
                self._finish("needs_attention", stage=stage, findings=[F.token_rejected(str(e))])
                return 0
            self._log(f"token works as {who}")
            export_dir = Path(self.store.fetch_export(self.dataset_id, load["ca_id"], self.work / "export"))
            dry = self.mode == "plan"
            model_only = load["options"].get("model_only") is True
            bound_http_timeouts(self.network_timeout)
            # a model dataset's export holds the model files alone: no bundle, so nothing of patrols is read
            m = self.migration_factory(workers=self.workers, export_dir=export_dir, bundle_dir=None if model_only else export_dir / "bundle",
                                       load_dir=self.load_dir, host=site["url"],
                                       token=token, options=load["options"], dry_run=dry, attachment_fetcher=self._fetch_attachment,
                                       ca_identifier=load["options"].get("event_category") or ca_identifier(entry.get("ca_id")))
            # the load's other configurable models: each pushes its event types into its own set and category,
            # and nothing else of the load reads them (no bundle: patrols are recorded against the first model)
            others = [(x, self.migration_factory(workers=self.workers, export_dir=export_dir, bundle_dir=None, load_dir=self.load_dir,
                                                 host=site["url"], token=token, dry_run=dry, attachment_fetcher=None,
                                                 options={**load["options"], "more_models": None, "model_only": True,
                                                          "configurable_model": x["configurable_model"], "event_type_set": x.get("event_type_set")},
                                                 ca_identifier=x.get("event_category") or ca_identifier(entry.get("ca_id"))))
                      for x in load["options"].get("more_models") or []]
            del token

            self._log(f"setup took {self.clock() - self.started:.0f} s")
            self.stages[stage]["started_at"] = now()   # the row times the push, not the export download
            self._update(stages=self.stages)
            # which event types this load shares with other areas' loads into the site (a read, so a plan makes it too)
            event_set = dict(m.resolve_set())
            self._log(f"event type set: {event_set}")
            dm_stats = m.push_datamodel()
            self._log(f"datamodel: {dm_stats}")
            event_set["category"] = dm_stats.get("event_category") or None
            self._update(event_type_set=event_set)
            if dry:
                findings += self._datamodel_findings(m, dm_stats)
            labels = {c.get("uuid"): c.get("label") for c in entry.get("configurable_models") or []}
            more_plans, more_sets, all_stats = [], [], dm_stats
            for x, other in others:
                # no configurable model: the whole data model, which has no name of its own (the pages give it one)
                label = (labels.get(x["configurable_model"]) or x["configurable_model"]) if x["configurable_model"] else None
                other_set = dict(other.resolve_set())
                self._log(f"event type set of {label or 'the whole data model'}: {other_set}")
                stats = other.push_datamodel()
                self._log(f"datamodel of {label or 'the whole data model'}: {stats}")
                other_set.update(category=stats.get("event_category") or None, configurable_model=x["configurable_model"], label=label)
                more_sets.append(other_set)
                all_stats = F.sum_stats(all_stats, stats)
                if dry:
                    findings += [dict(f, **({"model": label} if label else {"whole_model": True})) for f in self._datamodel_findings(other, stats)]
                    more_plans.append(F.model_plan(datamodel_stats=stats, dry_calls=other.dry_calls, differences=getattr(other, "differences", []),
                                                   event_type_set=other_set, existing=getattr(other, "existing", "update")))
            if more_sets:
                self._update(more_event_type_sets=more_sets)

            def with_models(plan: dict) -> dict:
                plan["event_type_set"] = event_set
                if more_plans:
                    plan["more_models"] = more_plans
                return plan
            self._end(stage, all_stats)

            if model_only:
                # event types, their choices and the event category: everything such a load writes
                if dry:
                    plan = F.build_plan(datamodel_stats=dm_stats, dry_calls=m.dry_calls, pd_changes=[], pd_stats={},
                                        roster_group=None, patrols=None, ledger_done=set(), counts={},
                                        differences=getattr(m, "differences", []), existing=getattr(m, "existing", "update"))
                    with_models(plan)
                    (self.load_dir / "plan.json").write_text(json.dumps(plan, indent=1))
                    (self.load_dir / "findings.json").write_text(json.dumps(findings, indent=1))
                    self._finish("planned", stage=stage, findings=findings, plan=plan)
                    return 0
                self._finish("needs_attention" if F.has_blocking(findings) else "done", stage=stage, findings=findings)
                return 0

            stage = "patrol_datamodel"
            self._begin(stage)
            checklist, pd_stats, pd_changes = m.patrol_datamodel(self.load_dir)
            try:   # advisory: its failure must not fail a load whose patrol setup succeeded
                self.rangers = m.rangers()
                (self.load_dir / "rangers.json").write_text(json.dumps(self.rangers, indent=1))
                self._update(rangers=self.rangers[:RANGERS_CAP], rangers_total=len(self.rangers))
            except Exception as e:  # noqa: BLE001
                self._log(f"the rangers list could not be made or recorded: {type(e).__name__}: {e}")
            (self.load_dir / "checklist.json").write_text(json.dumps(checklist, indent=1))
            # the data model alone is for patrolling, so it always counts as having patrols; a history load
            # counts the patrols its window selects
            has_patrols = load["options"].get("scope") == "datamodel" or bool(m.patrols())
            findings += F.from_checklist(checklist, has_patrols=has_patrols)
            self._log(f"patrol-datamodel: {len(checklist)} checklist item(s)")
            if not dry and F.has_blocking(findings):
                self._finish("needs_attention", stage=stage, findings=findings)
                return 0
            self._end(stage, pd_stats)

            if load["options"].get("scope") == "datamodel":
                # the data model only: everything a team needs to patrol and record in EarthRanger, no history
                if dry:
                    plan = F.build_plan(datamodel_stats=dm_stats, dry_calls=m.dry_calls, pd_changes=pd_changes, pd_stats=pd_stats,
                                        roster_group=load["options"].get("roster_group"), patrols=None,
                                        ledger_done=set(), counts={},
                                        differences=getattr(m, "differences", []), existing=getattr(m, "existing", "update"))
                    with_models(plan)
                    (self.load_dir / "plan.json").write_text(json.dumps(plan, indent=1))
                    (self.load_dir / "findings.json").write_text(json.dumps(findings, indent=1))
                    self._finish("planned", stage=stage, findings=findings, plan=plan)
                    return 0
                self._finish("needs_attention" if F.has_blocking(findings) else "done", stage=stage, findings=findings)
                return 0

            # history by model: each observation goes to the event types of the model it belongs to, across the
            # sets the pushes above wrote, and the load leaves out what its owner chose not to take
            by_model = load["options"].get("history") == "by_model"
            if by_model:
                o = load["options"]
                sets = [{"model": o.get("configurable_model"), "prefix": event_set["prefix"], "skip_categories": list(o.get("skip_categories") or [])}]
                sets += [{"model": x["configurable_model"], "prefix": s["prefix"], "skip_categories": list(x.get("skip_categories") or [])}
                         for (x, _), s in zip(others, more_sets)]
                taken = {s["model"] for s in sets}
                m.route_history(sets=sets, skip_models=[u for u in labels if u not in taken],
                                patrols_without_observations=o.get("patrols_without_observations") is not False,
                                # a plan wrote nothing: preflight is shown the event types every push would create
                                planned_event_types=F.planned_event_types(list(m.dry_calls) + [c for _, other in others for c in other.dry_calls])
                                if dry else None)
                if not m.waypoint_models():
                    findings.append(F.export_without_waypoint_models())

            stage = "preflight"
            self._begin(stage, findings=findings)
            report = m.preflight()
            routing = F.label_routing(report.get("routing"), labels) if by_model else None
            if routing:
                self._update(routing=routing)
                self._log(f"routing: {routing}")
            pre = F.from_preflight(F.name_models(report, labels) if by_model else report)
            # a plan wrote nothing, so what stages 1-2 create is reported missing; the run preflights again
            findings += F.plan_mode_adjust(pre) if dry else pre
            self._log(f"preflight: {len(report.get('blocking') or [])} blocking, {len(report.get('warnings') or [])} warning(s)")
            if not dry and F.has_blocking(findings):
                self._finish("needs_attention", stage=stage, findings=findings)
                return 0
            patrols = m.patrols()
            self._end(stage, {"blocking": len(report.get("blocking") or []), "warnings": len(report.get("warnings") or []),
                              "patrols": len(patrols)})

            stage = "import"
            self._begin(stage, findings=findings)
            if dry:
                plan = F.build_plan(datamodel_stats=dm_stats, dry_calls=m.dry_calls, pd_changes=pd_changes, pd_stats=pd_stats,
                                    roster_group=load["options"].get("roster_group"), patrols=patrols,
                                    ledger_done=m.ledger_done(), counts=m.counts(),
                                    differences=getattr(m, "differences", []), existing=getattr(m, "existing", "update"))
                if routing:
                    plan["routing"] = routing
                with_models(plan)
                planned_incidents = m.incidents()
                if planned_incidents:   # only when the area has some: a plan for patrols alone is as it was
                    plan["incidents"] = {"total": len(planned_incidents), "already_done": len(m.incidents_done()),
                                         "events": m.counts().get("incident_observations", 0)}
                (self.load_dir / "plan.json").write_text(json.dumps(plan, indent=1))
                (self.load_dir / "findings.json").write_text(json.dumps(findings, indent=1))
                self.stages[stage]["metrics"] = {"planned": len(patrols), "already_done": plan["patrols"]["already_done"],
                                                 **({"incidents_planned": len(planned_incidents), "incidents_already_done": plan["incidents"]["already_done"]}
                                                    if planned_incidents else {})}
                self._finish("planned", stage=stage, findings=findings, plan=plan)
                return 0
            return self._import(m, load, findings, patrols)
        except Exception as e:  # noqa: BLE001
            logging.exception("load %s failed", self.load_id)
            self._log(f"error: {type(e).__name__}: {e}")
            self._finish("failed", stage=stage, error=f"{type(e).__name__}: {e}", findings=self.findings)
            return 0
        finally:
            if handler is not None:
                root.removeHandler(handler)
                root.setLevel(old_level)
            if not self.env.get("JOB_KEEP_WORK"):
                shutil.rmtree(self.work, ignore_errors=True)

    @staticmethod
    def _datamodel_findings(m, dm_stats: dict) -> list:
        """A plan's warnings about one model's push: the site's event types that differ from it, and the
        dropdown options it adds to lists the site already has."""
        differ = getattr(m, "differences", [])
        return [f for f in (F.event_types_overwritten(differ) if getattr(m, "existing", "update") == "update" else F.event_types_missing_fields(differ),
                            F.shared_set_changes(datamodel_stats=dm_stats)) if f]

    def _fetch_attachment(self, a: dict):
        """A copy of a file the bundle lists and does not hold, for er-smart-sync to send and remove:
        an incident's attachment, which the extraction stored with the site (job.store_incident_files)
        because a backup's can be far more than fits beside a bundle. Named as the attachment is, since
        EarthRanger takes the file's name from it. None when the site has no such file."""
        m = re.fullmatch(r"attachments/([0-9a-fA-F-]{36})/([^/\\]+)", a.get("path") or "")
        ca = (getattr(self, "ca_uuid", None) or "").replace("-", "").lower()
        if not m or not ca or m.group(2) in (".", ".."):
            return None
        waypoint = m.group(1).replace("-", "").lower()
        dest = self.work / "fetched" / (a.get("uuid") or waypoint) / m.group(2)
        return self.store.fetch_site_file(self.dataset_id, f"attachments/{ca}/incidents/{waypoint}/{m.group(2)}", dest)

    def _import(self, m, load, findings, patrols) -> int:
        counts = m.counts()
        total = len(patrols)
        incidents = m.incidents()
        self.ca_uuid = m.ca_uuid()   # where _fetch_attachment looks
        stop, deleted = threading.Event(), threading.Event()
        last_push = {"t": self.clock(), "n": 0}
        last: dict = {}
        current = {"phase": None, "started_at": None}
        last_live: dict = {}

        def progress(p: dict):
            """Called by er-smart-sync after each patrol. It must never raise:
            an exception here would abort the whole import."""
            try:
                if self.clock() - self.started >= self.soft_deadline:
                    stop.set()
            except Exception as e:  # noqa: BLE001
                self._log(f"progress update failed: {type(e).__name__}: {e}")
            if deleted.is_set():
                return
            try:
                last.update(p)
                phase = p.get("phase")
                if phase != current["phase"]:   # done restarts at 0 with each phase
                    current.update(phase=phase, started_at=now())
                    last_push["n"] = 0
                periodic = p["done"] - last_push["n"] >= 10 or self.clock() - last_push["t"] >= 30
                if periodic and self.store.get_load(self.load_id) is None:
                    # the load (or its dataset) was deleted: stop writing to the site; there is nothing to record to
                    deleted.set()
                    stop.set()
                    self._log("load deleted; stopping")
                    return
                live = {"patrols_total": total, "done": p["done"], "failed": p["failed"],
                        "skipped": p.get("already_imported", 0), "events": counts.get("observations", 0) + counts.get("incident_observations", 0),
                        "track_points": counts.get("track_points", 0)}
                if phase:
                    live.update(phase=phase, phase_started_at=current["started_at"],
                                phase_skipped=p.get("phase_skipped", 0))
                if p.get("points_total") is not None:   # the tracks phase: its work goes by track points, which the time left is told from
                    live.update(points_total=p["points_total"], points_done=p.get("points_done", 0))
                if incidents:
                    live["incidents_total"] = len(incidents)
                if phase == "incidents":   # done and failed then count incidents, of this many
                    live["phase_total"] = p.get("total", len(incidents))
                last_live.clear(); last_live.update(live)
                self._update(progress=live,
                             **({"log_tail": self._tail()} if periodic else {}))
                if periodic:
                    self._push_files()  # the ledger above all: what a continuation resumes from
                    last_push.update(t=self.clock(), n=p["done"])
            except Exception as e:  # noqa: BLE001
                self._log(f"progress update failed: {type(e).__name__}: {e}")

        watcher = threading.Thread(target=self._watch_deadline, args=(stop,), daemon=True)
        watcher.start()
        try:
            result = m.import_patrols(progress, stop)
        finally:
            stop.set()
        if deleted.is_set():
            self._log(f"import: {len(result.get('imported') or [])} imported before the load was deleted")
            return 0
        ids = {p["uuid"]: p.get("id") or p["uuid"] for p in patrols}
        failed = result.get("failed") or {}
        for u, err in failed.items():
            self._log(f"failed {ids.get(u, u)}: {err}")
        incident_ids = {w["uuid"]: w.get("id") or w["uuid"] for w in incidents}
        incidents_failed = result.get("incidents_failed") or {}
        for u, err in incidents_failed.items():
            self._log(f"failed incident {incident_ids.get(u, u)}: {err}")
        findings = self.findings = (findings + F.from_failed_patrols(failed, ids)
                                    + F.from_failed_incidents(incidents_failed, incident_ids))
        imported = len(result.get("imported") or [])
        incidents_imported = len(result.get("incidents_imported") or [])
        # one write records the outcome, the final counts and the import row (closed by the outcome:
        # done or needs_attention end it, failed patrols are findings, a continuation keeps it running)
        progress = {"patrols_total": total, "done": imported + len(failed), "failed": len(failed),
                    "skipped": last.get("already_imported", 0), "events": counts.get("observations", 0) + counts.get("incident_observations", 0),
                    "track_points": counts.get("track_points", 0)}
        if incidents:
            progress.update(incidents_total=len(incidents), incidents_done=incidents_imported + len(incidents_failed),
                            incidents_failed=len(incidents_failed))
        # er-smart-sync's counts are this execution's work (a continuation re-walks a patrol it retries, so
        # they cannot be summed into a load-wide figure); the row says what this execution did
        c = result.get("counts") or {}
        self.stages["import"]["metrics"] = {"imported": imported, "failed": len(failed), "skipped": progress["skipped"],
                                            "events_written": c.get("events_created", 0),
                                            # who the events say reported them: the observer's subject, else the leg's leader
                                            "events_reported_by": c.get("events_reported_by", 0),
                                            "events_reported_by_backfilled": c.get("events_reported_by_backfilled", 0)}
        if incidents:
            self.stages["import"]["metrics"].update(incidents_imported=incidents_imported, incidents_failed=len(incidents_failed),
                                                    attachments_posted=c.get("attachments_posted", 0),
                                                    attachments_missing=c.get("attachments_missing", 0))
        if not result.get("stopped_early"):
            self.stages["import"].update(status="done", finished_at=now())   # it ran to its end; failed patrols are findings
        self._log(f"import: {imported} imported, {len(failed)} failed"
                  + (f"; incidents: {incidents_imported} of {len(incidents)} imported, {len(incidents_failed)} failed" if incidents else "")
                  + (", stopped at the soft deadline" if result.get("stopped_early") else ""))
        if result.get("stopped_early"):
            n = load.get("continuations", 0) + 1
            if n > self.max_continuations:
                self._finish("failed", stage="import", findings=findings, progress=progress,
                             error=f"the import is not finishing after {self.max_continuations} continuations")
                return 0
            if last_live.get("phase"):
                # still live: keep the phase it stopped in, so the bar does not drop to the whole run's count
                progress = dict(last_live)
            self._finish("continuing", stage="import", findings=findings, progress=progress, continuations=n, claimed_at=now())
            execution = self.store.start_load(self.load_id, "run")
            try:
                self._update(execution=execution)
            except Exception as e:  # noqa: BLE001  the continuation may already be running
                self._log(f"recording the continuation's execution failed: {type(e).__name__}: {e}")
            return 0
        self._finish("needs_attention" if F.has_blocking(findings) else "done", stage="import", findings=findings, progress=progress)
        return 0

    def _watch_deadline(self, stop: threading.Event):
        """Set the stop event at the soft deadline even while a patrol is in
        flight, so a slow one cannot push the run past the hard cap."""
        while not stop.is_set():
            if self.clock() - self.started >= self.soft_deadline:
                stop.set()
                return
            stop.wait(5)


_XML_DECLARED = re.compile(rb'^\s*<\?xml[^>]*?encoding\s*=\s*["\']([A-Za-z0-9._-]+)["\']')
_XML_DECLARATION = re.compile(r'^(\s*<\?xml[^>]*?encoding\s*=\s*["\'])[^"\']+')


def xml_encoding(data: bytes) -> str:
    """The text encoding of an XML file, as an XML parser works it out: a byte order mark, the shape of
    its first two bytes, its declaration, or UTF-8."""
    if data.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    if data.startswith(b"<\x00"):
        return "utf-16-le"
    if data.startswith(b"\x00<"):
        return "utf-16-be"
    declared = _XML_DECLARED.match(data[:300])
    return declared.group(1).decode("ascii") if declared else "utf-8"


def as_utf8_file(path: Path, into: Path) -> Path:
    """A file er-smart-sync can read. The library opens model files as UTF-8 text. A model dataset holds
    its files as they were uploaded, in whatever encoding the XML parser reads, so a file in another one
    (UTF-16 from a Windows tool, Latin-1) is given to the library as the same text in UTF-8, written
    under `into`. The dataset's own file is not touched, and a file already in UTF-8 is used as it is."""
    data = Path(path).read_bytes()
    try:
        codec = codecs.lookup(xml_encoding(data)).name
    except LookupError:
        raise RuntimeError(f"{Path(path).name} is in a text encoding the load cannot read; save it as UTF-8 and upload it again")
    if codec in ("utf-8", "utf-8-sig", "ascii") or (codec not in ("utf-16", "utf-16-le", "utf-16-be") and data.isascii()):
        return Path(path)   # UTF-8 already, or bytes that read the same in it
    try:
        text = data.decode(codec)
    except UnicodeDecodeError:
        raise RuntimeError(f"{Path(path).name} is not valid {codec} text; save it as UTF-8 and upload it again")
    twin = Path(into) / Path(path).name
    twin.parent.mkdir(parents=True, exist_ok=True)
    twin.write_text(_XML_DECLARATION.sub(r"\1UTF-8", text.lstrip("\ufeff"), count=1), encoding="utf-8")
    return twin


class ErSmartSyncMigration:
    """er-smart-sync, called as a library, for one export against one site.

    With a bundle (a backup dataset's export) it does everything a load does. Without one (bundle_dir=None:
    a model dataset's export, which holds the model files alone) it resolves the set and pushes the data
    model, and every method about patrols, preflight or the import raises."""

    def __init__(self, *, load_dir, host, token, options, dry_run, ca_identifier, bundle_dir=None, export_dir=None,
                 er_client=None, workers=1, attachment_fetcher=None):
        from er_smart_sync.defaults import DryRunERClient
        from er_smart_sync.er_patrol_api import ERPatrolAPI
        from erclient import ERClient

        if bundle_dir is None and export_dir is None:
            raise ValueError("a migration needs the export folder, or the bundle inside it")
        self.bundle_dir = Path(bundle_dir) if bundle_dir is not None else None
        # the model's XML and datamodel.json: beside the bundle, or all a model dataset's export holds
        self.export_dir = Path(export_dir) if export_dir is not None else self.bundle_dir.parent
        self.load_dir, self.options = Path(load_dir), options
        self.endpoint = f"https://{host}/api/v1.0"
        self.ca_identifier = ca_identifier
        self.language = options.get("language")
        self.cm_uuid = options.get("configurable_model")
        self.bundle = None
        if self.bundle_dir is not None:
            from er_smart_sync.bundle import load_bundle
            self.bundle = load_bundle(self.bundle_dir, language=self.language)
            self.bundle.attachment_fetcher = attachment_fetcher   # for the files a bundle lists and does not hold
        client = er_client or ERClient(service_root=self.endpoint, username="", password="", token=token,
                                       client_id="das_web_client")
        self.workers = max(1, int(workers))
        # one client per worker thread; the client already holds the token, so this keeps no more of it
        self.api_factory = (lambda: ERPatrolAPI(ERClient(service_root=self.endpoint, username="", password="", token=token,
                                                         client_id="das_web_client"))) if self.workers > 1 else None
        self.dry = dry_run
        self.client = DryRunERClient(client) if dry_run else client
        self.dry_calls = self.client.calls if dry_run else []
        self.api = ERPatrolAPI(self.client)
        self.ledger = self.ns = None   # a model-only load imports nothing: no ledger, no patrol ids
        if self.bundle is not None:
            from er_smart_sync.import_ledger import ImportLedger
            from er_smart_sync.patrol_ids import namespace
            self.ledger = ImportLedger(self.load_dir / "import-ledger.json",
                                       f"{host}|{self.bundle.ca_uuid}", read_only=dry_run)
            self.ns = namespace(self.endpoint, self.bundle.ca_uuid, None)
        self.set_name = (options.get("event_type_set") or (self._model_label() or "").strip() or self.cm_uuid) if self.cm_uuid else None
        self._set = None
        # event types and options the site already has: "keep" leaves them as they are; a load made before
        # the choice existed has no option and updates them from SMART, as its plan showed
        self.existing = options.get("existing_event_types") or "update"
        self.differences: list = []   # the site's event types that differ from this load's model, after push_datamodel

    def _needs_bundle(self):
        """What a model-only load never calls fails loudly rather than finding nothing to do."""
        if self.bundle is None:
            raise RuntimeError("a model-only load has no patrols")

    def _model_label(self):
        """The chosen configurable model's name, as the export's datamodel.json has it: the set name of a
        load made before set names existed."""
        try:
            models = json.loads((self.export_dir / "datamodel.json").read_text(encoding="utf-8")).get("configurable_models") or []
        except (OSError, ValueError):
            return None
        return next((m.get("label") for m in models if m.get("uuid") == self.cm_uuid), None)

    def resolve_set(self) -> dict:
        """Which set of event types and choice lists this load writes: {"name", "prefix", "old"}.

        A load with a configurable model shares the set of its set name with every other load of that name
        into the site. A site loaded before sets were shared has this area's event types under the model's
        own uuid; if it does, the load stays with them (old), so what it imported stays valid."""
        if self._set is None:
            if not self.cm_uuid:
                self._set_key, self._set = None, {"name": None, "prefix": FILE_BASED_CA_UUID, "old": False}
            else:
                old_prefix = f"{FILE_BASED_CA_UUID}_{self.cm_uuid}".lower()
                on_site = self.client.get_event_types(include_inactive=True, version="v2") or []   # values only: no schemas
                old = any(str(t.get("value") or "").lower().startswith(old_prefix + "_") for t in on_site if isinstance(t, dict))
                self._set_key = self.cm_uuid if old else F.set_key(self.set_name)
                self._set = {"name": None if old else self.set_name, "prefix": old_prefix if old else F.set_prefix(self.set_name), "old": old}
        return self._set

    @property
    def event_type_prefix(self) -> str:
        return self.resolve_set()["prefix"]

    def _cm_file(self):
        """The configurable model's XML in the export folder (named as smart-able's
        export writes it, beside the bundle when there is one). A configured model without its file is an error:
        push_datamodel_files needs both."""
        if not self.cm_uuid:
            return None
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", self.cm_uuid)
        f = self.export_dir / f"configurable_model_{safe}.xml"
        if not f.is_file():
            raise RuntimeError(f"the export has no {f.name} for the chosen configurable model; re-extract the dataset")
        return str(f)

    def push_datamodel(self) -> dict:
        from er_smart_sync.datamodel_push import push_datamodel_files
        cm_file = self._cm_file()
        with tempfile.TemporaryDirectory(prefix="smart-able-xml-") as readable:   # UTF-8 twins, for this push only
            return self._push(push_datamodel_files, str(as_utf8_file(self.export_dir / "datamodel.xml", readable)),
                              str(as_utf8_file(cm_file, readable)) if cm_file else None)

    def _push(self, push_datamodel_files, datamodel_file, cm_file) -> dict:
        stats = push_datamodel_files(self.client, endpoint=self.endpoint, datamodel_file=datamodel_file,
                                     ca_identifier=self.ca_identifier, cm_file=cm_file,
                                     cm_uuid=self._set_key if self.resolve_set() and self.cm_uuid else None,   # the set's key, not the model's own uuid
                                     language=self.language or "en", additive=True,
                                     # the bundle adds inactive event types for retired categories its observations use
                                     bundle_dir=str(self.bundle_dir) if self.bundle_dir is not None else None,
                                     # create-only: what the site has is not written, only what it lacks is created
                                     mode="create-only" if self.existing == "keep" else "both")
        # the differences are the plan's to show: taken out, so the stage's stored stats and the log stay counters
        self.differences = list(stats.pop("event_type_differences", None) or [])
        return stats

    def patrol_datamodel(self, out_dir):
        self._needs_bundle()
        from er_smart_sync.patrol_datamodel import render_checklist, run_patrol_datamodel, write_run_record
        result = run_patrol_datamodel(self.api, self.client, self.bundle, roster_group=self.options.get("roster_group"),
                                      schema_backup_dir=Path(out_dir))
        (Path(out_dir) / "checklist.md").write_text(render_checklist(result, self.bundle), encoding="utf-8")
        if not self.dry:
            write_run_record(result, self.bundle, self.endpoint, Path(out_dir))
        if result.stats.errors:
            raise RuntimeError("patrol-datamodel: " + "; ".join(str(e) for e in result.stats.errors))
        stats = {k: getattr(result.stats, k) for k in (
            "schema_written", "schema_skipped", "types_created", "types_updated", "types_unchanged",
            "subjects_created", "subjects_updated", "subjects_unchanged", "subjects_deactivated", "subjects_grouped")}
        self._subject_ids = dict(result.subject_ids)
        return result.checklist_dicts(), stats, list(result.stats.changes)

    def rangers(self) -> list:
        """One row per subject patrol setup plans (every employee on a patrol or
        still employed), named exactly as it names them, with how many patrols
        each appears on: for whoever creates their EarthRanger accounts and
        links each to its subject. Most-patrolled first."""
        self._needs_bundle()
        def patrols_per_member(patrols) -> dict:
            out: dict = {}
            for p in patrols:
                for uuid in {m["employee_uuid"] for leg in p.get("legs") or [] for m in leg.get("members") or []}:
                    out[uuid] = out.get(uuid, 0) + 1
            return out
        in_load = patrols_per_member(self._selected())      # what the subject will hold after this load
        in_all = patrols_per_member(self.bundle.patrols)     # the person's whole history in the dataset
        ids = getattr(self, "_subject_ids", {})
        known = {e.uuid for e in self.bundle.reference.employees}
        out = []
        for plan in self._subject_plans():
            subject = ids.get(plan.smart_member_id)
            out.append({"name": plan.name, "smart_employee_id": plan.smart_employee_id, "smart_member_id": plan.smart_member_id,
                        "active": plan.is_active, "patrols": in_load.get(plan.smart_member_id, 0),
                        "patrols_total": in_all.get(plan.smart_member_id, 0),
                        # a leg member whose employee record SMART no longer has: a subject named by its uuid
                        "deleted": plan.smart_member_id not in known,
                        "subject_id": None if subject in (None, "dry-run") else subject})
        return sorted(out, key=lambda r: (-r["patrols"], -r["patrols_total"], r["name"]))

    def _subject_plans(self) -> list:
        """The subjects patrol setup plans for this bundle, computed once."""
        if not hasattr(self, "_plans"):
            from er_smart_sync.smart_to_er_patrol_schema import build_subjects
            self._plans = build_subjects(self.bundle)
        return self._plans

    def route_history(self, *, sets: list, skip_models: list, patrols_without_observations: bool, planned_event_types=None):
        """History by model: record each observation against the event types of the model it belongs to.
        sets: every model of the load as {"model": configurable model uuid or None for the base data
        model, "prefix": its event types' prefix, "skip_categories": the categories whose history is not
        loaded}; skip_models: the area's models the load does not take, whose observations are left out;
        planned_event_types: in a plan, the event types the pushes would create."""
        self._routing = {"sets": sets, "skip_models": list(skip_models), "skip_empty": not patrols_without_observations,
                         "planned": planned_event_types}

    def waypoint_models(self) -> bool:
        """Whether the export could name the configurable model of a waypoint (an older one has no such count)."""
        self._needs_bundle()
        return "waypoints_with_model" in (self.bundle.manifest.counts or {})

    def _route_options(self) -> dict:
        """The routing as er-smart-sync takes it, for preflight and for the import alike; the one prefix without."""
        r = getattr(self, "_routing", None)
        if not r:
            return {"event_type_prefix": self.event_type_prefix}
        try:
            from er_smart_sync.event_type_routes import EventTypeSet
        except ImportError as e:   # an er-smart-sync from before it routed history
            raise RuntimeError("History by model needs a newer er-smart-sync than this service has. Record the patrols and incidents against one model, or ask for the service to be updated.") from e
        return {"event_type_sets": tuple(EventTypeSet(x["model"], x["prefix"], frozenset(x.get("skip_categories") or ())) for x in r["sets"]),
                "skip_models": tuple(r["skip_models"])}

    def preflight(self) -> dict:
        self._needs_bundle()
        from er_smart_sync.preflight import ALL_CHECKS, check_observers, render_json, run_preflight
        # a plan's site has none of the subjects setup will create, so its observers check runs apart, after setup
        checks = [c for c in ALL_CHECKS if c is not check_observers] if self.dry else None
        routing = getattr(self, "_routing", None)
        api = PlannedEventTypes(self.api, routing["planned"]) if routing and routing.get("planned") else self.api
        report = run_preflight(api, self._window_bundle(), timezone=self.bundle.manifest.timezone.get("name"),
                               event_type_version="v2", checks=checks, **self._route_options())
        self._report = report
        out = json.loads(render_json(report))
        if routing:
            # what the choice of history leaves out whole: a patrol or an incident none of whose observations is
            # loaded, and, when asked, the patrols with no observation. The plan and the import leave them out.
            from er_smart_sync import patrol_import
            seen = self._window_bundle()
            self._gone = patrol_import.left_out_patrols(seen, report.event_type_routes, routing["skip_empty"])
            self._gone_incidents = patrol_import.left_out_incidents(seen, report.event_type_routes)
            out.setdefault("routing", {}).update(patrols_left_out=len(self._gone), incidents_left_out=len(self._gone_incidents))
        if self.dry:
            for f in self._observers_after_setup():
                out["blocking" if f.get("level") == "blocking" else "warnings"].append(f)
        return out

    def _observers_after_setup(self) -> list:
        """Preflight's observers check against the subjects the site has plus
        the ones setup plans: what is left is what the run cannot resolve
        either, and that alone is worth a warning. A failure becomes a
        check_failed finding, as a failed check inside run_preflight does."""
        from er_smart_sync.preflight import BLOCKING, Finding, PreflightContext, check_observers, subjects_by_member

        bundle = self._window_bundle()
        try:
            on_site = subjects_by_member(PreflightContext(api=self.api, bundle=bundle))   # from an earlier load, say
            planned = {s.smart_member_id: True for s in self._subject_plans()}
            ctx = PreflightContext(api=self.api, bundle=bundle, cache={"subjects": {**on_site, **planned}})
            return [f.to_dict() for f in check_observers(ctx)]
        except Exception as e:  # noqa: BLE001
            return [Finding.of("check_failed", BLOCKING, f"check_observers (after setup) could not run: {type(e).__name__}: {e}",
                               "Fix the cause (often access or connectivity) and plan again.", [],
                               affected=[p["uuid"] for p in bundle.patrols]).to_dict()]

    def _window(self) -> dict:
        """The load's date window as er-smart-sync's ImportOptions fields: patrols that
        start on or between these days (the bundle's dates are the area's own)."""
        from datetime import date
        o = self.options
        return {"since": date.fromisoformat(o["since"]) if o.get("since") else None,
                "until": date.fromisoformat(o["until"]) if o.get("until") else None}

    def _selected(self) -> list:
        if not hasattr(self, "_selection"):   # the window's patrols, chosen once per execution
            self._selection = self._select()
        return self._selection

    def _loaded(self) -> list:
        """The window's patrols without those the choice of history leaves out (known once preflight has run)."""
        gone = getattr(self, "_gone", None)
        return [p for p in self._selected() if p["uuid"] not in gone] if gone else self._selected()

    def _loaded_incidents(self) -> list:
        gone = getattr(self, "_gone_incidents", None)
        return [w for w in self._selected_incidents() if w["uuid"] not in gone] if gone else self._selected_incidents()

    def _loaded_observations(self, waypoints) -> int:
        """How many of these waypoints' observations the load takes: all of them, unless history is routed and some are left out."""
        routes = getattr(getattr(self, "_report", None), "event_type_routes", None) or {}
        if not routes:
            return sum(len(g.get("observations") or []) for w in waypoints for g in w.get("observation_groups") or [])
        from er_smart_sync.event_type_routes import norm_model
        n = 0
        for w in waypoints:
            model = norm_model(w.get("configurable_model_uuid"))
            for g in w.get("observation_groups") or []:
                for o in g.get("observations") or []:
                    r = routes.get((model, o.get("category_hkey")))
                    n += not (r is not None and r.left_out)
        return n

    def _select(self) -> list:
        """What this load imports: nothing for a data-model-only load, else the window's patrols."""
        if self.options.get("scope") == "datamodel":
            return []
        from er_smart_sync import patrol_import
        return patrol_import.select_patrols(self.bundle, patrol_import.ImportOptions(**self._window()))

    def _selected_incidents(self) -> list:
        """The independent incidents this load imports: the window's, by each incident's own day; none
        for a data-model-only load."""
        if not hasattr(self, "_incident_selection"):
            if self.options.get("scope") == "datamodel":
                self._incident_selection = []
            else:
                from er_smart_sync import patrol_import
                self._incident_selection = patrol_import.select_incidents(self.bundle, patrol_import.ImportOptions(**self._window()))
        return self._incident_selection

    def incidents(self) -> list:
        self._needs_bundle()
        return [{"uuid": w["uuid"], "id": w.get("id")} for w in self._loaded_incidents()]

    def ca_uuid(self) -> str:
        self._needs_bundle()
        return self.bundle.ca_uuid

    def incidents_done(self) -> set:
        self._needs_bundle()
        done = self.ledger.incidents_done()
        return {w["uuid"] for w in self._loaded_incidents() if w["uuid"] in done}

    def _window_bundle(self):
        """The bundle as the import will see it: only the window's patrols and incidents.
        Readiness is about what this load imports, so a patrol outside the window must not
        block it; the patrol setup still runs on the whole bundle (the full data model)."""
        w = self._window()
        if not (w["since"] or w["until"]):
            return self.bundle
        from dataclasses import replace
        # the tracks are not filtered: they are read a patrol at a time, so those of a patrol left out are never read
        return replace(self.bundle, patrols=self._selected(), incidents=self._selected_incidents())

    def patrols(self) -> list:
        self._needs_bundle()
        return [{"uuid": p["uuid"], "id": p.get("id"), "start_date": p.get("start_date")} for p in self._loaded()]

    def counts(self) -> dict:
        self._needs_bundle()
        w = self._window()
        if not (w["since"] or w["until"]) and not getattr(self, "_routing", None):
            return dict(self.bundle.manifest.counts)
        selected = {p["uuid"] for p in self._loaded()}
        obs = self._loaded_observations(wp for p in self.bundle.patrols if p["uuid"] in selected
                                        for leg in p["legs"] for wp in leg.get("waypoints") or [])
        points = sum(self.bundle.tracks.points(u) for u in selected)   # from the bundle's index: no track is read to count
        inc = self._loaded_incidents()
        return {"observations": obs, "track_points": points, "incidents": len(inc), "incident_observations": self._loaded_observations(inc)}

    def ledger_done(self) -> set:
        self._needs_bundle()
        from er_smart_sync.import_ledger import STAGES   # the library's own list, so a stage it adds (0.15.0: locations) counts here too
        done = set(STAGES)
        return {p["uuid"] for p in self._loaded() if done <= self.ledger.stages(p["uuid"])}

    def import_patrols(self, progress, stop) -> dict:
        self._needs_bundle()
        from importlib.metadata import version as pkg_version
        from er_smart_sync import patrol_import
        workers = 1 if self.dry else self.workers   # a plan's writes read in order
        routing = getattr(self, "_routing", None)
        # the routing's own option only with routing: a load without it asks the library for nothing new
        empty = {"skip_patrols_without_observations": bool(routing["skip_empty"])} if routing else {}
        opts = patrol_import.ImportOptions(event_type_version="v2", timezone=self.bundle.manifest.timezone.get("name"), workers=workers,
                                           **empty, **self._route_options(), **self._window())
        extra = {"api_factory": self.api_factory} if workers > 1 else {}
        result = patrol_import.run_import(self.api, self.bundle, endpoint=self.endpoint, ledger=self.ledger, opts=opts,
                                          ns=self.ns, importer_version=pkg_version("er-smart-sync"),
                                          report=getattr(self, "_report", None), progress=progress, stop=stop, **extra)
        return {"imported": list(result.imported), "failed": dict(result.failed), "stopped_early": result.stopped_early,
                "counts": dict(result.counts), "incidents_imported": list(result.incidents_imported),
                "incidents_failed": dict(result.incidents_failed)}


class PlannedEventTypes:
    """A site's API as a plan's preflight reads it: the event types the site has, as the plan's pushes
    would leave them, and those the pushes would create. A plan writes nothing, so without this a check
    that routes observations across the load's event type sets would find none of the new ones, and
    would read a type the load turns on again as still off. Everything else is the site's own."""

    def __init__(self, api, planned: list):
        self._api = api
        # by value, a later call over an earlier one (a type created and then changed in one plan)
        self._planned: dict = {}
        for e in planned or []:
            if e.get("value"):
                key = str(e["value"]).lower()
                self._planned[key] = {**self._planned.get(key, {}), **e}

    def __getattr__(self, name):
        return getattr(self._api, name)

    def list_event_types(self, version: str = "v2") -> list:
        listed = lambda e: {k: v for k, v in e.items() if k not in ("schema", "patch", "value") and v is not None}
        on_site = list(self._api.list_event_types(version))
        have = {str(e.get("value") or "").lower() for e in on_site}
        # a type the site has keeps its own value and whatever the change does not speak of
        changed = [{**e, **listed(self._planned.get(str(e.get("value") or "").lower(), {}))} for e in on_site]
        return changed + [{"value": e["value"], **listed(e)} for k, e in self._planned.items() if k not in have]

    def event_type_schema(self, value: str, version: str = "v2"):
        planned = self._planned.get(str(value).lower())
        if planned is None or "schema" not in planned:
            return self._api.event_type_schema(value, version)
        schema = planned.get("schema")
        schema = schema.get("json", schema) if isinstance(schema, dict) else None
        return schema if isinstance(schema, dict) else None


def make_migration(**kw):
    return ErSmartSyncMigration(**kw)


def main(load_id: str, mode: str) -> int:
    # Runner.run sends INFO and above to the run's log (stdout, log.txt, the
    # tail); a basicConfig stream handler here would print every line twice.
    work = Path(os.environ.get("JOB_WORK_DIR") or tempfile.mkdtemp(prefix="smart-able-load-"))
    return Runner(get_store(), load_id, mode, work=work / load_id).run()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else os.environ["LOAD_ID"],
                  sys.argv[2] if len(sys.argv) > 2 else os.environ.get("MODE", "run")))
