"""Findings and the plan: the data the load page renders. A finding is where
the job stopped and what a human does about it; the plan is what a run
would write. Pure functions, no er-smart-sync or Google imports, so the
service and the job both use them."""
import re
import unicodedata
import uuid

MAX_PATROLS = 50
LIST_CAP = 200
DETAIL_LINES = 200   # a finding's detail on the load doc; the full list is in findings.json and log.txt
# Preflight codes (er-smart-sync preflight.py) for what a run's stages 1-2
# create: event types (datamodel), patrol types, the segment schema (the
# universal patrol fields), subjects and choices (patrol-datamodel). A plan
# writes nothing, so its preflight reports these as missing; the run writes
# them and preflights again. Teams, the roster group, the preview feature,
# permissions, the timezone and the collection type are not created by a run.
CREATED_BY_RUN = frozenset({"event_types", "patrol_types", "segment_schema", "subjects", "choices"})
CREATED_PREFIX = "Will be created by this load: "
BLOCKING_CHECKLIST = ("enable_patrol_schemas", "permission_patrol_types", "permission_segment_schema",
                      "permission_subjects", "permission_patrol_config", "permission_subject_group", "team",
                      "roster_group", "roster_group_unconfigured")

EVENT_CATEGORY = re.compile(r"[A-Za-z0-9_-]{2,30}")


def ca_identifier(ca_id: str) -> str:
    """A load's default ER event-category identifier: smart-<ca id>, made safe (2-30 chars of [A-Za-z0-9_-])."""
    s = re.sub(r"[^a-z0-9_-]+", "-", f"smart-{ca_id or 'ca'}".lower()).strip("-")
    return (s if len(s) >= 2 else "smart-ca")[:30]


# A set is the event types and choice lists one configurable model becomes on a
# site. Loads with one set name write one set, whichever conservation area's
# copy of the model they carry: the key below stands where the model's own
# uuid (different in every area) used to. The namespace must never change; a
# changed key orphans every set already on a site.
SET_NAMESPACE = uuid.UUID("6f0b1a52-7c3e-5d0a-9a41-2e5d8c7b4f10")
SET_NAME_MAX = 60
FILE_BASED_CA_UUID = "smart-ca-import"


def _normal_set_name(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def set_key(name: str) -> str:
    """The 32 hex characters that identify a set name: equal for names that
    differ only in case, spacing or Unicode form."""
    return uuid.uuid5(SET_NAMESPACE, _normal_set_name(name)).hex


def set_prefix(name) -> str:
    """What every event type value of a load's set starts with."""
    return f"{FILE_BASED_CA_UUID}_{set_key(name)}" if name else FILE_BASED_CA_UUID


MODEL_CATEGORY = "SMART"


def set_category(name: str, model_name: str | None = None) -> str:
    """The default event category of a load with a set name.

    er-smart-sync names the category <identifier> <model name>. A set has its model's name unless
    the reader gives it another, and smart-<name> then put the name in the category twice
    ("smart-rangers Rangers"). So for a set named as its model the identifier is SMART alone, and
    the category reads "SMART Rangers". A set with a name of its own keeps smart-<name>, made
    safe as ca_identifier's is: two sets of one model stay in two categories."""
    if model_name and _normal_set_name(name) == _normal_set_name(model_name):
        return MODEL_CATEGORY
    return ca_identifier(_normal_set_name(name) or "set")


def finding(stage, code, severity, title, detail="", fix="", patrols=(), values=(), key=None, params=None) -> dict:
    """title, detail and fix are the stored English. key names the message the page shows in the
    reader's language, with params for the names and counts in its sentence; None when the finding
    is not one _key recognises, and the page then shows the English."""
    patrols = list(patrols)
    return {"stage": stage, "code": code, "severity": severity, "title": title, "detail": detail, "fix": fix,
            "affected": {"count": len(patrols), "patrols": patrols[:MAX_PATROLS]}, "values": list(values),
            "key": key, "params": dict(params or {})}


# ---- which message a finding is. er-smart-sync words most findings and is not changed here, so the
# key comes from the finding's code and, where one code covers several findings, from its wording. A
# finding that does not fit (a new code, a reworded message) has no key: it is shown as stored.
_CHECKLIST_PLAIN = ("roster_group", "enable_patrol_schemas", "permission_patrol_types", "permission_segment_schema",
                    "permission_subjects", "permission_patrol_config", "patrol_type_icons", "station_names")
_PREFLIGHT_COUNTED = ("language", "time_coverage", "feature_flag", "permissions", "patrol_types", "segment_schema",
                      "choices", "subjects", "teams", "collection_type", "observers", "bundle_warnings",
                      "observations_without_route", "observations_of_unloaded_model")
_EVENT_TYPE_VARIANTS = (("have no active event type", "unmatched"), ("match more than one event type", "ambiguous"),
                        ("map to an inactive event type", "inactive"), ("exist only as configurable", "variants"),
                        ("go to the widest one", "widest"))
_TEAM_TITLE = re.compile(r"^Create the patrol team (.+)$")
_GROUP_TITLE = re.compile(r"^Add the subjects to the `(.+)` subject group$")
_UNCONFIGURED_TITLE = re.compile(r"^Add the `(.+)` subject group to the patrol configuration$")
_LEG_DAYS = re.compile(r"\((\d+) leg days")
_ZONE_INFERRED = re.compile(r"timezone (\S+) was inferred")

FINDING_KEYS = frozenset(
    ["checklist.team", "checklist.permission_subject_group", "checklist.roster_group_unconfigured"] + [f"checklist.{c}" for c in _CHECKLIST_PLAIN]
    + [f"preflight.{c}" for c in _PREFLIGHT_COUNTED] + ["preflight.leg_span", "preflight.timezone"]
    + ["preflight.inactive_members.retired", "preflight.inactive_members.stranded"]
    + [f"preflight.event_types.{v}" for _, v in _EVENT_TYPE_VARIANTS]
    + ["import.patrols_failed", "import.incidents_failed", "datamodel.site_token_rejected", "datamodel.shared_set_changes",
       "datamodel.event_types_overwritten", "datamodel.event_types_missing_fields",
       "datamodel.export_without_waypoint_models"])


def _count(f: dict) -> int:
    n = f.get("count")
    return n if isinstance(n, int) and not isinstance(n, bool) else len(f.get("examples") or [])


def _checklist_key(item: dict) -> tuple:
    code, title = item.get("code") or "", item.get("title") or ""
    if code in _CHECKLIST_PLAIN:
        return f"checklist.{code}", {}
    if code == "team":
        m = _TEAM_TITLE.match(title)
        return ("checklist.team", {"name": m.group(1)}) if m else (None, {})
    if code == "permission_subject_group":
        m = _GROUP_TITLE.match(title)
        return ("checklist.permission_subject_group", {"group": m.group(1)}) if m else (None, {})
    if code == "roster_group_unconfigured":
        m = _UNCONFIGURED_TITLE.match(title)
        return ("checklist.roster_group_unconfigured", {"group": m.group(1)}) if m else (None, {})
    return None, {}


def _preflight_key(f: dict) -> tuple:
    code, message = f.get("code") or "", f.get("message") or ""
    params = {"count": _count(f)}
    if code in _PREFLIGHT_COUNTED:
        return f"preflight.{code}", params
    if code == "leg_span":
        m = _LEG_DAYS.search(message)
        return ("preflight.leg_span", {**params, "days": int(m.group(1))}) if m else (None, {})
    if code == "timezone":   # only the inferred zone; a configured zone that disagrees with the bundle stays as worded
        m = _ZONE_INFERRED.search(message)
        return ("preflight.timezone", {"zone": m.group(1)}) if m and f.get("level") == "warning" else (None, {})
    if code == "inactive_members":
        which = {"warning": "retired", "blocking": "stranded"}.get(f.get("level"))
        return (f"preflight.inactive_members.{which}", params) if which else (None, {})
    if code == "event_types":
        for phrase, variant in _EVENT_TYPE_VARIANTS:
            if phrase in message:
                return f"preflight.event_types.{variant}", params
    return None, {}


# The exact strings a finding asks the admin to type, shown as copyable
# values. The checklist quotes them in backticks; commands and placeholders
# are quoted the same way and are left out.
_QUOTED = re.compile(r"`([^`]+)`")
_PLACEHOLDER = re.compile(r"<.*>")


def _not_a_value(v: str) -> bool:
    return v.startswith("er-smart-sync") or v.startswith("--") or bool(_PLACEHOLDER.fullmatch(v))
VALUE_LABEL = {"team": "Team name", "permission_subject_group": "Subject group",
               "roster_group_unconfigured": "Subject group", "station_names": "Station name",
               "enable_patrol_schemas": "Feature"}   # roster_group quotes only an example name: no value
_TEAM_EXAMPLE = re.compile(r"^(.*) \((?:missing|inactive), \d+ patrols?\)$")


_LABEL_KEY = {"Team name": "team_name", "Subject group": "subject_group", "Station name": "station_name", "Feature": "feature",
              "Permission": "permission"}   # the label in the reader's language: findings.valueLabel.<key>


def checklist_values(item: dict) -> list:
    code = item.get("code") or ""
    label = VALUE_LABEL.get(code) or ("Permission" if code.startswith("permission_") else None)
    if not label:
        return []
    out, seen = [], set()
    for text in [item.get("title") or ""] + list(item.get("steps") or []):
        for v in _QUOTED.findall(text):
            if v in seen or _not_a_value(v):
                continue
            if code == "station_names" and not v.startswith("Unnamed station"):
                continue   # the `patrol_station` field name is quoted beside the station names
            seen.add(v)
            out.append({"label": label, "value": v, "label_key": _LABEL_KEY.get(label)})
    return out


def preflight_values(f: dict) -> list:
    if f.get("code") != "teams":
        return []
    names = [m.group(1) for m in map(_TEAM_EXAMPLE.match, f.get("examples") or []) if m]
    return [{"label": "Team name", "value": n, "label_key": "team_name"} for n in names]


# What only a load's patrols need. A load that selects none (an area of incidents alone, or a date
# window that holds only incidents) is not stopped for it: an incident's observer needs a subject,
# not a place on the patrol roster.
PATROLS_ONLY_CHECKLIST = frozenset({"roster_group_unconfigured"})


def from_checklist(items: list, *, has_patrols: bool = True) -> list:
    out = []
    for i in items:
        key, params = _checklist_key(i)
        blocking = i["code"] in BLOCKING_CHECKLIST and (has_patrols or i["code"] not in PATROLS_ONLY_CHECKLIST)
        out.append(finding("patrol_datamodel", i["code"], "blocking" if blocking else "warning",
                           i["title"], fix="\n".join(i.get("steps") or []), values=checklist_values(i), key=key, params=params))
    return out


def from_preflight(report: dict) -> list:
    out = []
    for f in list(report.get("blocking") or []) + list(report.get("warnings") or []):
        key, params = _preflight_key(f)
        out.append(finding("preflight", f["code"], f["level"], f["message"], detail="\n".join(f.get("examples") or []),
                           fix=f.get("fix") or "", patrols=f.get("affected_patrols") or [], values=preflight_values(f),
                           key=key, params=params))
    return out


def _created_by_run(f: dict) -> bool:
    if f.get("stage") != "preflight" or f.get("code") not in CREATED_BY_RUN:
        return False
    # of the event_types findings only "no active event type" is what the
    # datamodel push creates; ambiguous matches and configurable-model
    # variants stay as they are
    return f["code"] != "event_types" or "have no active event type" in (f.get("title") or "")


def plan_mode_adjust(findings: list) -> list:
    """A plan's preflight findings for what the run itself will create become
    info, titled so; every other finding is returned unchanged."""
    out = []
    for f in findings:
        if _created_by_run(f):
            f = {**f, "severity": "info", "title": CREATED_PREFIX + (f.get("title") or ""), "created_by_run": True}
        out.append(f)
    return out


def clip(line: str, n: int = 500) -> str:
    return line if len(line) <= n else line[:n - 1] + "…"


def from_failed_patrols(failed: dict, ids: dict) -> list:
    if not failed:
        return []
    n = len(failed)
    lines = [clip(f"{ids.get(u, u)}: {err}") for u, err in failed.items()]
    if len(lines) > DETAIL_LINES:
        lines = lines[:DETAIL_LINES] + [f"… and {len(lines) - DETAIL_LINES} more; see log.txt"]
    detail = "\n".join(lines)
    return [finding("import", "patrols_failed", "blocking", f"{n} patrol{'s' if n != 1 else ''} failed to import",
                    detail=detail, fix="Read each error; fix the site if it names a missing team, subject or event type, "
                    "then press Continue. Only these patrols are retried.", patrols=list(failed),
                    key="import.patrols_failed", params={"count": n})]


def from_failed_incidents(failed: dict, ids: dict) -> list:
    """Independent incidents the import could not write, as from_failed_patrols says patrols."""
    if not failed:
        return []
    n = len(failed)
    lines = [clip(f"{ids.get(u, u)}: {err}") for u, err in failed.items()]
    if len(lines) > DETAIL_LINES:
        lines = lines[:DETAIL_LINES] + [f"… and {len(lines) - DETAIL_LINES} more; see log.txt"]
    return [finding("import", "incidents_failed", "blocking", f"{n} incident{'s' if n != 1 else ''} failed to import",
                    detail="\n".join(lines), fix="Read each error; fix the site if it names a missing subject or event type, "
                    "then press Continue. Only these incidents are retried.",
                    key="import.incidents_failed", params={"count": n})]


def export_without_waypoint_models() -> dict:
    """A load that routes history by model, from an export made before waypoints named their model:
    nothing says which model recorded an observation, so only its category can."""
    return finding("datamodel", "export_without_waypoint_models", "warning",
                   "This dataset's export does not say which configurable model recorded each waypoint",
                   detail="It was extracted before smart-able kept that. Each observation goes to the only chosen model that has its "
                          "category, and otherwise to the base data model.",
                   fix="Extract the dataset again to route observations by the model that recorded them (SMART 8 records it).",
                   key="datamodel.export_without_waypoint_models")


def _model_key(uuid) -> str:
    return str(uuid or "").replace("-", "").lower()


def planned_event_types(dry_calls) -> list:
    """The event types a plan's pushes would create or change, as the site would then list them: a plan
    writes nothing, so a check that reads the site's event types is shown these over them. An entry with
    "patch" is a change to a type the site has, and holds only what the change says (an inactive type that
    an update from SMART turns on again takes history; the plan has to know)."""
    keys = ("display", "is_active", "category", "geometry_type", "schema")
    out = []
    for name, args, kwargs in dry_calls:
        if name not in ("post_event_type", "patch_event_type"):
            continue
        payload = args[0] if args else kwargs.get("data") or kwargs.get("event_type") or {}
        if not payload.get("value"):
            continue
        if name == "patch_event_type":
            out.append({"value": payload["value"], "patch": True, **{k: payload[k] for k in keys if k in payload}})
        else:
            out.append({"value": payload["value"], "patch": False, "display": payload.get("display"), "is_active": payload.get("is_active", True),
                        "category": payload.get("category"), "geometry_type": payload.get("geometry_type"), "schema": payload.get("schema")})
    return out


def label_routing(routing, labels: dict):
    """A preflight report's routing with each model named: {uuid: label} are the area's configurable
    models. The base data model has no name of its own (the pages give it one)."""
    if not routing:
        return None
    names = {_model_key(u): l for u, l in labels.items()}
    name = lambda row: {**row, "label": names.get(_model_key(row.get("model"))) if row.get("model") else None}
    return {**routing, **{k: [name(r) for r in routing.get(k) or []] for k in ("sets", "left_out_models", "unloaded_models")}}


def name_models(report: dict, labels: dict) -> dict:
    """The report with the models its routing findings list by uuid named instead."""
    names = {_model_key(u): l for u, l in labels.items() if l}
    for f in list(report.get("blocking") or []) + list(report.get("warnings") or []):
        if f.get("code") == "observations_of_unloaded_model":
            f["examples"] = [next((e.replace(k, n, 1) for k, n in names.items() if e.startswith(k + ":")), e) for e in f.get("examples") or []]
    return report


def token_rejected(detail: str) -> dict:
    return finding("datamodel", "site_token_rejected", "blocking", "The site's token no longer works", detail=detail,
                   fix="Register the site again with a working token, then start a new load.",
                   key="datamodel.site_token_rejected")


def shared_set_changes(*, datamodel_stats: dict):
    """A plan's warning that this load would add dropdown options to lists the site already has: other
    conservation areas' loads may share them. None when the set is new to the site or it adds none.
    (The event types a load would change are event_types_overwritten's to name.)"""
    # the set's event types the site had before this load: the library counts them by the set's prefix, so a
    # conservation area with no event type in common with the ones already loaded still counts as joining
    on_site = sum(datamodel_stats.get(k) or 0 for k in ("event_types_on_site", "event_types_unchanged", "event_types_updated",
                                                         "event_types_skipped_by_mode"))
    added = datamodel_stats.get("choices_created") or 0
    if not on_site or not added:
        return None
    return finding("datamodel", "shared_set_changes", "warning", "This load adds dropdown options to lists the site already has",
                   detail=f"Dropdown options it adds: {added}.",
                   fix="Other conservation areas loaded into this site share these lists. Nothing is deactivated. To keep this area's model apart, make a new plan with another event type set name.",
                   key="datamodel.shared_set_changes")


# ---- event types the site already has that differ from this load's model. `differences` is er-smart-sync's
# list: {"value", "display", "name", "active", "site_only", "smart_only", "changed", "other"} per event type.
# It cannot say which side changed: a field only the site has was added there, or removed in SMART.

def event_types_overwritten(differences: list):
    """A plan's warning, for a load that updates existing event types from SMART: the ones that differ, each
    of which gets SMART's name and fields. None when none differs."""
    if not differences:
        return None
    lose = sum(1 for d in differences if d.get("site_only"))
    return finding("datamodel", "event_types_overwritten", "warning", "This load replaces event types the site has changed",
                   detail=f"Event types that differ from SMART: {len(differences)}. Of those, with fields SMART lacks: {lose}.",
                   fix="Each one gets SMART's name and fields, and fields added on the site are removed. To keep them, make a new plan with 'Leave them as they are'.",
                   values=[d.get("value") for d in differences], key="datamodel.event_types_overwritten")


def event_types_missing_fields(differences: list):
    """A plan's warning, for a load that leaves existing event types as they are: the ones whose form on the
    site has no field for something this conservation area's model records. None when there is none."""
    lacking = [d for d in differences if d.get("smart_only")]
    if not lacking:
        return None
    return finding("datamodel", "event_types_missing_fields", "warning", "Event types on the site lack fields this conservation area records",
                   detail=f"Event types: {len(lacking)}. Fields: {sum(len(d['smart_only']) for d in lacking)}.",
                   fix="Add the fields to these event types on the site, or make a new plan with 'Update them from SMART'.",
                   values=[d.get("value") for d in lacking], key="datamodel.event_types_missing_fields")


def has_blocking(findings: list) -> bool:
    return any(f.get("severity") == "blocking" for f in findings)


def _cap(items: list) -> tuple:
    return items[:LIST_CAP], max(0, len(items) - LIST_CAP)


def _entry(value, label=None) -> dict:
    return {"value": value, "label": label or value}


def _group(**lists) -> dict:
    """Each list capped, with `more` saying per list how many were cut."""
    out, more = {}, {}
    for k, v in lists.items():
        if isinstance(v, list):
            out[k], cut = _cap(v)
            if cut:
                more[k] = cut
        else:
            out[k] = v
    if more:
        out["more"] = more
    return out


def sum_stats(a: dict, b: dict) -> dict:
    """The data model stage's counters for a load of several configurable models: the counts added up, and
    everything else (the first model's event category) as the first has it."""
    out = dict(a)
    for k, v in b.items():
        if type(v) is int and type(out.get(k, 0)) is int:
            out[k] = out.get(k, 0) + v
    return out


def model_plan(*, datamodel_stats, dry_calls, differences, event_type_set, existing="update") -> dict:
    """What a plan shows for one of a load's other configurable models: its set, and the event categories
    and event types its push would write."""
    plan = build_plan(datamodel_stats=datamodel_stats, dry_calls=dry_calls, pd_changes=[], pd_stats={}, roster_group=None,
                      patrols=None, ledger_done=set(), counts={}, differences=differences, existing=existing)
    return {"configurable_model": event_type_set.get("configurable_model"), "label": event_type_set.get("label"),
            "event_type_set": event_type_set, "event_categories": plan["event_categories"], "event_types": plan["event_types"]}


def build_plan(*, datamodel_stats, dry_calls, pd_changes, pd_stats, roster_group, patrols, ledger_done, counts,
               differences=(), existing="update") -> dict:
    """differences: the site's event types that differ from the load's model (see event_types_overwritten);
    existing: what the load does with them, "keep" or "update"."""
    cats, types = {"create": [], "update": []}, {"create": [], "update": []}
    for name, args, kwargs in dry_calls:
        payload = args[0] if args else kwargs.get("data") or kwargs.get("event_type") or {}
        e = _entry(payload.get("value"), payload.get("display"))
        if name == "post_event_category":
            cats["create"].append(e)
        elif name == "patch_event_category":
            cats["update"].append(e)
        elif name == "post_event_type":
            types["create"].append(e)
        elif name == "patch_event_type":
            types["update"].append(e)
    by_kind = {kind: {"create": [], "update": [], "deactivate": []} for kind in ("patrol_type", "choice", "subject")}
    action_key = {"created": "create", "updated": "update", "deactivated": "deactivate"}
    for c in pd_changes:
        kind, value, ident = c.get("kind"), c.get("value"), c.get("id")
        # er-smart-sync records a deactivation as an update whose before-state was active
        deactivation = c.get("action") == "updated" and (c.get("before") or {}).get("is_active") is True
        k = "deactivate" if deactivation else action_key.get(c.get("action"))
        if kind not in by_kind or k not in by_kind[kind]:
            continue
        if kind == "subject":
            # a plan writes nothing, so a subject it would create has no id yet (er-smart-sync records a
            # placeholder there, never shown); an update or deactivation names the existing one
            name = c.get("name") or ("(unnamed)" if k == "create" else ident)
            entry = _entry(None if k == "create" else ident, name)
        elif kind == "choice" and c.get("field") and value:
            entry = _entry(f"{c['field']}.{value}", value)   # the same value can exist under several fields
        else:
            entry = _entry(value or ident)
        by_kind[kind][k].append(entry)
    plan = {
        "event_categories": _group(**cats, unchanged=datamodel_stats.get("categories_existing", 0)),
        "event_types": _group(**types, unchanged=datamodel_stats.get("event_types_unchanged", 0),
                              differ=[{"value": d.get("value"), "label": d.get("display") or d.get("value"), "name": bool(d.get("name")),
                                       "active": bool(d.get("active")), "site_only": list(d.get("site_only") or []),
                                       "smart_only": list(d.get("smart_only") or []), "changed": list(d.get("changed") or []),
                                       "other": bool(d.get("other"))} for d in differences]),
        "existing_event_types": existing,
        "patrol_types": _group(**by_kind["patrol_type"]),
        "universal_patrol_fields": "write" if pd_stats.get("schema_written") else "skip" if pd_stats.get("schema_skipped") else "merge",
        "choices": _group(**by_kind["choice"]),
        "subjects": _group(**by_kind["subject"]),
        "roster": {"group": roster_group, "add": pd_stats.get("subjects_grouped", 0)},
    }
    if patrols is not None:   # None: a data-model-only load imports no patrols
        dates = sorted(p["start_date"] for p in patrols if p.get("start_date"))
        plan["patrols"] = {"total": len(patrols), "first": dates[0] if dates else None, "last": dates[-1] if dates else None,
                           "already_done": len(ledger_done), "events": counts.get("observations", 0),
                           "track_points": counts.get("track_points", 0)}
    return plan
