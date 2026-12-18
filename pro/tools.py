from db import WORK_START, WORK_END, get_events, get_tasks, connect

PRIORITY_RANK = {"Высокий": 0, "Средний": 1, "Низкий": 2}


def fmt_minutes(m):
    return f"{m//60:02d}:{m%60:02d}"


def parse_hm(v):
    if isinstance(v, bool) or v is None:
        raise ValueError("bad time")
    if isinstance(v, (int, float)):
        return int(v)
    if isinstance(v, str) and ":" in v:
        h, m = v.strip().split(":")
        return int(h) * 60 + int(m)
    return int(v)


def normalize_plan(args):
    if not isinstance(args, dict) or "placements" not in args:
        return None
    pl = []
    for p in args.get("placements", []):
        if not isinstance(p, dict):
            return None
        try:
            raw_s = p.get("start") if p.get("start") is not None else p.get("start_hm")
            raw_e = p.get("end") if p.get("end") is not None else p.get("end_hm")
            pl.append({
                "task_id": int(p["task_id"]),
                "start": parse_hm(raw_s),
                "end": parse_hm(raw_e),
                "reason": p.get("reason", ""),
            })
        except Exception:
            return None
    un = []
    for u in args.get("unplaced", []):
        if not isinstance(u, dict):
            return None
        try:
            un.append({"task_id": int(u["task_id"]), "reason": u.get("reason", "")})
        except Exception:
            return None
    return {"placements": pl, "unplaced": un}


def get_free_slots():
    blocked = sorted((e["start"], e["end"]) for e in get_events() if e["fixed"])
    free, cur = [], WORK_START
    for s, e in blocked:
        if s > cur:
            free.append({"start": cur, "end": s, "duration": s - cur,
                         "start_hm": fmt_minutes(cur), "end_hm": fmt_minutes(s)})
        cur = max(cur, e)
    if cur < WORK_END:
        free.append({"start": cur, "end": WORK_END, "duration": WORK_END - cur,
                     "start_hm": fmt_minutes(cur), "end_hm": fmt_minutes(WORK_END)})
    return free


def validate_intervals(placements):
    tasks = {t["id"]: t for t in get_tasks()}
    fixed = [(e["start"], e["end"]) for e in get_events() if e["fixed"]]
    errors, placed, intervals = [], set(), []

    for i, p in enumerate(placements):
        tid = p.get("task_id")
        if tid not in tasks:
            errors.append(f"placement #{i}: задачи id={tid} нет")
            continue
        if tid in placed:
            errors.append(f"id={tid} указан дважды")
            continue
        placed.add(tid)
        t = tasks[tid]
        s, e = p.get("start"), p.get("end")
        if not isinstance(s, int) or not isinstance(e, int):
            errors.append(f"{t['name']}: неверный формат времени")
            continue
        if e - s != t["duration"]:
            exp_end = s + t["duration"]
            errors.append(
                f"{t['name']}: длительность {e-s}, требуется {t['duration']} "
                f"(при start {fmt_minutes(s)} end должен быть {fmt_minutes(exp_end)})"
            )
        if s < WORK_START or e > WORK_END:
            errors.append(f"{t['name']}: вне рабочих часов 09:00–18:00")
        if e > t["deadline"]:
            errors.append(
                f"{t['name']}: конец {fmt_minutes(e)} > срок {fmt_minutes(t['deadline'])}"
            )
        for fs, fe in fixed:
            if s < fe and e > fs:
                errors.append(
                    f"{t['name']}: пересечение с фикс. {fmt_minutes(fs)}-{fmt_minutes(fe)}"
                )
                break
        intervals.append((s, e, t["name"]))

    intervals.sort()
    for i in range(1, len(intervals)):
        if intervals[i - 1][1] > intervals[i][0]:
            errors.append(f"пересечение: {intervals[i-1][2]} и {intervals[i][2]}")
    return errors


def validate_plan(plan):
    if not isinstance(plan, dict) or "placements" not in plan:
        return ["план должен содержать 'placements'"]
    placements = plan.get("placements")
    unplaced = plan.get("unplaced", [])
    if not isinstance(placements, list) or not isinstance(unplaced, list):
        return ["'placements' и 'unplaced' должны быть списками"]

    errors = validate_intervals(placements)
    tasks = {t["id"]: t for t in get_tasks()}
    placed = {p.get("task_id") for p in placements}
    unplaced_ids = set()

    for u in unplaced:
        tid = u.get("task_id")
        if tid not in tasks:
            errors.append(f"unplaced: задачи id={tid} нет")
            continue
        if tid in placed:
            errors.append(f"id={tid} и в placements, и в unplaced")
            continue
        unplaced_ids.add(tid)

    missing = set(tasks) - placed - unplaced_ids
    if missing:
        errors.append(f"не учтены задачи: {sorted(missing)}")

    if unplaced and not errors:
        fixed = [(e["start"], e["end"]) for e in get_events() if e["fixed"]]
        blocked = sorted(fixed + [(p["start"], p["end"]) for p in placements])
        free, cur = [], WORK_START
        for s, e in blocked:
            if s > cur:
                free.append((cur, s))
            cur = max(cur, e)
        if cur < WORK_END:
            free.append((cur, WORK_END))

        for u in unplaced:
            t = tasks[u["task_id"]]
            for fs, fe in free:
                max_end = min(fe, t["deadline"])
                if fs + t["duration"] <= max_end:
                    errors.append(
                        f"{t['name']} ({t['duration']}м) помещается в свободный интервал "
                        f"{fmt_minutes(fs)}–{fmt_minutes(fs + t['duration'])}, "
                        f"но указана в unplaced"
                    )
                    break
    return errors


def build_suggested_plan():
    tasks = sorted(
        get_tasks(),
        key=lambda t: (PRIORITY_RANK.get(t["priority"], 9), t["deadline"], t["id"]),
    )
    fixed = sorted((e["start"], e["end"]) for e in get_events() if e["fixed"])
    placed, unplaced = [], []
    blocked = list(fixed)

    for t in tasks:
        dur = t["duration"]
        candidates = sorted(set([WORK_START] + [e for _, e in blocked]))
        found = None
        for s in candidates:
            if s < WORK_START:
                continue
            e = s + dur
            if e > WORK_END or e > t["deadline"]:
                continue
            if any(s < be and e > bs for bs, be in blocked):
                continue
            found = (s, e)
            break
        if found:
            s, e = found
            placed.append({
                "task_id": t["id"],
                "start": fmt_minutes(s),
                "end": fmt_minutes(e),
                "reason": f"{t['priority']} приоритет, срок {fmt_minutes(t['deadline'])}",
            })
            blocked.append((s, e))
        else:
            unplaced.append({
                "task_id": t["id"],
                "reason": f"Не хватает времени до срока {fmt_minutes(t['deadline'])}",
            })
    return {"placements": placed, "unplaced": unplaced}


def apply_plan(plan):
    errs = validate_plan(plan)
    if errs:
        raise ValueError("; ".join(errs))
    c = connect()
    try:
        c.execute("UPDATE tasks SET scheduled_start=NULL, scheduled_end=NULL")
        for p in plan["placements"]:
            c.execute(
                "UPDATE tasks SET scheduled_start=?, scheduled_end=? WHERE id=?",
                (p["start"], p["end"], p["task_id"]),
            )
        c.commit()
    finally:
        c.close()


def verify_plan(plan):
    errors = []
    tasks = {t["id"]: t for t in get_tasks()}
    for p in plan["placements"]:
        t = tasks.get(p["task_id"])
        if not t:
            errors.append(f"id={p['task_id']} исчезла")
            continue
        if t["scheduled_start"] != p["start"] or t["scheduled_end"] != p["end"]:
            errors.append(
                f"{t['name']}: записано ({t['scheduled_start']}–{t['scheduled_end']}), "
                f"ожидалось ({p['start']}–{p['end']})"
            )
    for u in plan.get("unplaced", []):
        t = tasks.get(u["task_id"])
        if t and t["scheduled_start"] is not None:
            errors.append(f"{t['name']}: должна быть не запланирована, но записана")
    return errors


TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "get_tasks",
            "description": "Все задачи с длительностями (мин) и сроками (deadline_hm).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_events",
            "description": "Все события календаря (фиксированные).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_free_slots",
            "description": "Свободные окна в рабочих часах с длительностью и временем HH:MM.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_intervals",
            "description": "Проверить интервалы задач. При ошибке вернёт suggested_plan.",
            "parameters": {
                "type": "object",
                "properties": {
                    "placements": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "task_id": {"type": "integer"},
                                "start": {"type": "string"},
                                "end": {"type": "string"},
                            },
                            "required": ["task_id", "start", "end"],
                        },
                    },
                },
                "required": ["placements"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_plan",
            "description": "Передать итоговый план на подтверждение (HH:MM).",
            "parameters": {
                "type": "object",
                "properties": {
                    "placements": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "task_id": {"type": "integer"},
                                "start": {"type": "string"},
                                "end": {"type": "string"},
                                "reason": {"type": "string"},
                            },
                            "required": ["task_id", "start", "end"],
                        },
                    },
                    "unplaced": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "task_id": {"type": "integer"},
                                "reason": {"type": "string"},
                            },
                            "required": ["task_id"],
                        },
                    },
                },
                "required": ["placements"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "report_no_changes",
            "description": "Вызвать, если перепланирование не требуется.",
            "parameters": {
                "type": "object",
                "properties": {"report": {"type": "string"}},
                "required": ["report"],
            },
        },
    },
]


def dispatch_tool(name, args):
    if name == "get_tasks":
        return {"tasks": get_tasks()}
    if name == "get_events":
        return {"events": get_events()}
    if name == "get_free_slots":
        return {"free": get_free_slots()}
    if name == "check_intervals":
        norm = normalize_plan(args)
        if norm is None:
            return {"ok": False, "errors": ["неверный формат placements"],
                    "suggested_plan": build_suggested_plan()}
        errs = validate_intervals(norm["placements"])
        res = {"ok": not errs, "errors": errs}
        if errs:
            res["hint"] = "Скопируй suggested_plan в submit_plan и вызови его"
            res["suggested_plan"] = build_suggested_plan()
        return res
    raise ValueError(f"неизвестный инструмент: {name}")