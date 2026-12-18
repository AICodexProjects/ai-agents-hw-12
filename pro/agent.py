import json
from llm import call_llm
from tools import (
    TOOLS_SCHEMA, dispatch_tool, normalize_plan,
    validate_plan, fmt_minutes, build_suggested_plan,
)

SYSTEM_PROMPT = """Ты AI-агент планирования дня.
Рабочие часы: 09:00–18:00. Время в HH:MM.
Фиксированные события двигать нельзя, задачи на них не ставятся.
Каждая задача — один непрерывный интервал, длительность менять нельзя.
Срок (deadline_hm) — верхняя граница окончания.

АЛГОРИТМ:
1. Вызови get_free_slots (и get_tasks, если нужно).
2. Построй план по приоритету (Высокий → Средний → Низкий), сроку и id.
3. Проверь через check_intervals.
4. Если check_intervals или submit_plan вернул suggested_plan — скопируй его в submit_plan без изменений.
5. Если изменений не требуется — вызови report_no_changes.
"""


def enrich(result):
    if "tasks" in result:
        for t in result["tasks"]:
            t["deadline_hm"] = fmt_minutes(t["deadline"])
            if t.get("scheduled_start") is not None:
                t["scheduled_hm"] = (
                    f"{fmt_minutes(t['scheduled_start'])}-{fmt_minutes(t['scheduled_end'])}"
                )
    if "events" in result:
        for e in result["events"]:
            e["start_hm"] = fmt_minutes(e["start"])
            e["end_hm"] = fmt_minutes(e["end"])
    return result


def run_agent(user_prompt, max_steps=10, verbose=True):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]
    steps = 0

    while steps < max_steps:
        steps += 1
        try:
            msg = call_llm(messages, TOOLS_SCHEMA)
        except Exception as e:
            return {"status": "error", "error": f"API: {e}", "steps": steps}

        am = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            am["tool_calls"] = [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in msg.tool_calls
            ]
        messages.append(am)

        if not msg.tool_calls:
            return {"status": "completed", "text": msg.content or "", "steps": steps}

        for tc in msg.tool_calls:
            name = tc.function.name
            raw = tc.function.arguments or "{}"
            try:
                args = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError as e:
                messages.append({"role": "tool", "tool_call_id": tc.id,
                                 "content": json.dumps({"error": f"JSON: {e}"}, ensure_ascii=False)})
                continue

            if verbose:
                print(f"[agent] шаг {steps} → tool: {name}({json.dumps(args, ensure_ascii=False)})")

            if name == "report_no_changes":
                report = args.get("report", "План актуален, перепланирование не требуется")
                return {"status": "completed", "text": report, "steps": steps}

            if name == "submit_plan":
                norm = normalize_plan(args)
                if norm is None:
                    errs = ["submit_plan: неверный формат (нужны placements со start/end HH:MM)"]
                else:
                    errs = validate_plan(norm)
                if errs:
                    if verbose:
                        print(f"[agent]   ← validation_errors: {errs}")
                    messages.append({
                        "role": "tool", "tool_call_id": tc.id,
                        "content": json.dumps({
                            "validation_errors": errs,
                            "hint": "Скопируй suggested_plan и снова вызови submit_plan",
                            "suggested_plan": build_suggested_plan(),
                        }, ensure_ascii=False),
                    })
                    continue
                if verbose:
                    print("[agent]   ← план валиден, на подтверждение")
                return {"status": "awaiting_confirmation", "plan": norm, "steps": steps}

            try:
                result = enrich(dispatch_tool(name, args))
                if verbose:
                    print(f"[agent]   ← {json.dumps(result, ensure_ascii=False)}")
                messages.append({"role": "tool", "tool_call_id": tc.id,
                                 "content": json.dumps(result, ensure_ascii=False)})
            except Exception as e:
                if verbose:
                    print(f"[agent]   ← ошибка: {e}")
                messages.append({"role": "tool", "tool_call_id": tc.id,
                                 "content": json.dumps({"error": str(e)}, ensure_ascii=False)})

    return {"status": "limit_reached", "steps": steps}