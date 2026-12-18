import json
from llm import call_llm
from tools import TOOLS_SCHEMA, dispatch_tool

SYSTEM_PROMPT = """Ты AI-агент планирования дня.

Время в минутах от полуночи: 540=09:00, 1080=18:00.
Рабочие часы: 540..1080.
Фиксированные события (events с fixed=1) двигать нельзя, задачи на них не ставятся.
Каждая задача — один непрерывный интервал. Длительность менять нельзя.
Срок (deadline) — верхняя граница end. Если end > deadline, задача не размещается.

Жадный порядок (рекомендуется):
1. Отсортируй задачи: приоритет (Высокий→Средний→Низкий), затем ранний срок, затем id.
2. Для каждой — самый ранний свободный интервал, куда помещается целиком.
3. Если нигде не помещается — в unplaced с причиной.

Инструменты: get_tasks, get_events, get_free_slots, submit_plan.
Вызови get_tasks + get_events (или get_free_slots), построй план, вызови submit_plan один раз.
Сам изменения НЕ применяй.

Формат: {"placements":[{"task_id":1,"start":660,"end":750,"reason":"..."}],"unplaced":[]}.
Все задачи должны быть либо в placements, либо в unplaced.
Если все задачи уже запланированы корректно и изменений нет — не вызывай submit_plan,
ответь текстом: "План актуален, перепланирование не требуется".
"""

def run_agent(user_prompt, max_steps=10, verbose=True):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]
    log, steps = [], 0

    while steps < max_steps:
        steps += 1
        try:
            msg = call_llm(messages, TOOLS_SCHEMA)
        except Exception as e:
            return {"status": "error", "error": f"API: {e}", "steps": steps, "log": log}

        am = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            am["tool_calls"] = [{"id": tc.id, "type": "function",
                                 "function": {"name": tc.function.name,
                                              "arguments": tc.function.arguments}}
                                for tc in msg.tool_calls]
        messages.append(am)

        if not msg.tool_calls:
            return {"status": "completed", "text": msg.content or "", "steps": steps, "log": log}

        submit_plan = None
        for tc in msg.tool_calls:
            name = tc.function.name
            raw = tc.function.arguments or "{}"
            try:
                args = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError as e:
                err = f"JSON: {e}"
                log.append({"step": steps, "tool": name, "error": err})
                messages.append({"role": "tool", "tool_call_id": tc.id,
                                 "content": json.dumps({"error": err}, ensure_ascii=False)})
                continue

            if name == "submit_plan":
                if not isinstance(args, dict) or "placements" not in args \
                        or not isinstance(args["placements"], list):
                    err = "submit_plan: нужен объект с 'placements' (список)"
                    log.append({"step": steps, "tool": name, "args": args, "error": err})
                    messages.append({"role": "tool", "tool_call_id": tc.id,
                                     "content": json.dumps({"error": err}, ensure_ascii=False)})
                    continue
                submit_plan = args
                log.append({"step": steps, "tool": name, "args": args, "result": "на подтверждение"})
                messages.append({"role": "tool", "tool_call_id": tc.id,
                                 "content": json.dumps({"status": "awaiting_confirmation"}, ensure_ascii=False)})
                continue

            try:
                result = dispatch_tool(name, args)
                log.append({"step": steps, "tool": name, "args": args, "result": result})
                messages.append({"role": "tool", "tool_call_id": tc.id,
                                 "content": json.dumps(result, ensure_ascii=False)})
            except Exception as e:
                log.append({"step": steps, "tool": name, "args": args, "error": str(e)})
                messages.append({"role": "tool", "tool_call_id": tc.id,
                                 "content": json.dumps({"error": str(e)}, ensure_ascii=False)})

        if submit_plan is not None:
            return {"status": "awaiting_confirmation", "plan": submit_plan,
                    "steps": steps, "log": log}

    return {"status": "limit_reached", "steps": steps, "log": log}