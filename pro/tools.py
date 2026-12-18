from db import WORK_START, WORK_END, get_events, get_tasks, connect

def get_free_slots():
    blocked = sorted((e["start"], e["end"]) for e in get_events() if e["fixed"])
    free, cur = [], WORK_START
    for s, e in blocked:
        if s > cur:
            free.append({"start": cur, "end": s})
        cur = max(cur, e)
    if cur < WORK_END:
        free.append({"start": cur, "end": WORK_END})
    return free

def validate_plan(plan):
    if not isinstance(plan, dict) or "placements" not in plan:
        return ["план должен содержать 'placements'"]
    placements = plan.get("placements")
    unplaced = plan.get("unplaced", [])
    if not isinstance(placements, list): return ["'placements' должно быть списком"]
    if not isinstance(unplaced, list):   return ["'unplaced' должно быть списком"]

    tasks = {t["id"]: t for t in get_tasks()}
    fixed = [(e["start"], e["end"]) for e in get_events() if e["fixed"]]
    errors, placed, intervals = [], set(), []

    for i, p in enumerate(placements):
        tid = p.get("task_id")
        if tid not in tasks:
            errors.append(f"placement #{i}: задачи id={tid} нет"); continue
        if tid in placed:
            errors.append(f"id={tid} указан дважды"); continue
        placed.add(tid); t = tasks[tid]
        s, e = p.get("start"), p.get("end")
        if not isinstance(s, int) or not isinstance(e, int):
            errors.append(f"{t['name']}: start/end должны быть int"); continue
        if e - s != t["duration"]:
            errors.append(f"{t['name']}: длительность {e-s}, требуется {t['duration']}")
        if s < WORK_START or e > WORK_END:
            errors.append(f"{t['name']}: вне рабочих часов")
        if e > t["deadline"]:
            errors.append(f"{t['name']}: end={e} > deadline={t['deadline']}")
        for fs, fe in fixed:
            if s < fe and e > fs:
                errors.append(f"{t['name']}: пересечение с фикс. {fs}-{fe}"); break
        intervals.append((s, e, t["name"]))

    intervals.sort()
    for i in range(1, len(intervals)):
        if intervals[i-1][1] > intervals[i][0]:
            errors.append(f"пересечение: {intervals[i-1][2]} и {intervals[i][2]}")

    unplaced_ids = set()
    for u in unplaced:
        tid = u.get("task_id")
        if tid not in tasks:
            errors.append(f"unplaced: задачи id={tid} нет"); continue
        if tid in placed:
            errors.append(f"id={tid} и в placements, и в unplaced"); continue
        unplaced_ids.add(tid)

    missing = set(tasks) - placed - unplaced_ids
    if missing:
        errors.append(f"не учтены задачи: {sorted(missing)}")
    return errors

def apply_plan(plan):
    errs = validate_plan(plan)
    if errs: raise ValueError("; ".join(errs))
    c = connect()
    try:
        c.execute("UPDATE tasks SET scheduled_start=NULL, scheduled_end=NULL")
        for p in plan["placements"]:
            c.execute("UPDATE tasks SET scheduled_start=?, scheduled_end=? WHERE id=?",
                      (p["start"], p["end"], p["task_id"]))
        c.commit()
    finally:
        c.close()

def verify_plan(plan):
    errors = []
    tasks = {t["id"]: t for t in get_tasks()}
    for p in plan["placements"]:
        t = tasks.get(p["task_id"])
        if not t: errors.append(f"id={p['task_id']} исчезла"); continue
        if t["scheduled_start"] != p["start"] or t["scheduled_end"] != p["end"]:
            errors.append(f"{t['name']}: записано ({t['scheduled_start']}-{t['scheduled_end']}), "
                          f"ожидалось ({p['start']}-{p['end']})")
    for u in plan.get("unplaced", []):
        t = tasks.get(u["task_id"])
        if t and t["scheduled_start"] is not None:
            errors.append(f"{t['name']}: должна быть не запланирована, но записана")
    return errors

def fmt_minutes(m):
    return f"{m//60:02d}:{m%60:02d}"

TOOLS_SCHEMA = [
    {"type": "function", "function": {"name": "get_tasks", "description": "Все задачи.", "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {"name": "get_events", "description": "Все события календаря.", "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {"name": "get_free_slots", "description": "Свободные интервалы рабочих часов за вычетом фиксированных событий.", "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "submit_plan",
        "description": ("Передать план на подтверждение. НЕ применяет. Один вызов. "
                        "Формат: {\"placements\":[{\"task_id\":int,\"start\":int,\"end\":int,\"reason\":str}], "
                        "\"unplaced\":[{\"task_id\":int,\"reason\":str}]}. Все задачи — в placements или unplaced."),
        "parameters": {"type": "object", "properties": {
            "placements": {"type": "array", "items": {"type": "object", "properties": {
                "task_id": {"type": "integer"}, "start": {"type": "integer"},
                "end": {"type": "integer"}, "reason": {"type": "string"},
            }, "required": ["task_id", "start", "end"]}},
            "unplaced": {"type": "array", "items": {"type": "object", "properties": {
                "task_id": {"type": "integer"}, "reason": {"type": "string"},
            }, "required": ["task_id"]}},
        }, "required": ["placements"]},
    }},
]

def dispatch_tool(name, args):
    if name == "get_tasks":      return {"tasks": get_tasks()}
    if name == "get_events":     return {"events": get_events()}
    if name == "get_free_slots": return {"free": get_free_slots()}
    raise ValueError(f"неизвестный инструмент: {name}")