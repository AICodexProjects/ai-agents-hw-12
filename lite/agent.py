"""Агентный цикл с лимитом шагов и ожиданием подтверждения."""
import json
from llm import call_llm
from tools import TOOLS_SCHEMA, dispatch_tool

SYSTEM_PROMPT = """Ты — AI-агент для работы с локальной мини-CRM (SQLite).

ПРАВИЛА ВНИМАНИЯ:
Сделка требует внимания, если она ОТКРЫТА (status="Открыта") и выполняется хотя бы одно условие:
- days_since_contact >= 7
- next_step пустой (None или пустая строка)

ЧТО ДЕЛАТЬ ДЛЯ ТАКИХ СДЕЛОК:
- установить priority = "Высокий"
- если next_step пустой — записать next_step = "Связаться с клиентом"
- если next_step уже указан — сохранить его (не менять)
Закрытые сделки и остальные поля изменять НЕЛЬЗЯ.

ПОРЯДОК РАБОТЫ:
1. Вызови find_attention_deals (или get_deals, если нужно).
2. Сформируй план изменений по правилам.
3. Вызови submit_plan с планом. Это остановит цикл — приложение покажет план
   пользователю и дождётся подтверждения. Сам изменения не применяй.
4. Если пользователь отклонит план — ничего не применяй.

ФОРМАТ ПЛАНА:
{"changes": [
  {"id": 1, "reason": "нет контакта 10 дн.", "after": {"priority": "Высокий"}},
  {"id": 2, "reason": "следующий шаг не заполнен",
   "after": {"priority": "Высокий", "next_step": "Связаться с клиентом"}}
]}
Включай в план ТОЛЬКО сделки, требующие внимания.
Не включай поля, которые не меняются.
"""


def run_agent(user_prompt, max_steps=10, verbose=True):
    """
    Возвращает dict:
      {"status": "awaiting_confirmation", "plan": ..., "steps": N, "log": [...]}
      {"status": "completed", "text": ..., "steps": N, "log": [...]}
      {"status": "limit_reached", "steps": N, "log": [...]}
      {"status": "error", "error": ..., "steps": N, "log": [...]}
    """
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]
    log = []
    steps = 0

    while steps < max_steps:
        steps += 1
        try:
            msg = call_llm(messages, TOOLS_SCHEMA)
        except Exception as e:
            return {"status": "error", "error": f"ошибка API: {e}", "steps": steps, "log": log}

        assistant_msg = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            assistant_msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in msg.tool_calls
            ]
        messages.append(assistant_msg)

        if not msg.tool_calls:
            if verbose:
                print(f"[agent] шаг {steps}: финальный ответ без вызова инструментов")
            return {"status": "completed", "text": msg.content or "", "steps": steps, "log": log}

        submit_plan = None
        for tc in msg.tool_calls:
            name = tc.function.name
            raw_args = tc.function.arguments or "{}"
            try:
                args = json.loads(raw_args) if raw_args.strip() else {}
            except json.JSONDecodeError as e:
                err = f"невалидный JSON в аргументах: {e}"
                log.append({"step": steps, "tool": name, "raw": raw_args, "error": err})
                messages.append({
                    "role": "tool", "tool_call_id": tc.id,
                    "content": json.dumps({"error": err}, ensure_ascii=False),
                })
                continue

            if verbose:
                print(f"[agent] шаг {steps} → tool: {name}({json.dumps(args, ensure_ascii=False)})")

            if name == "submit_plan":
                if not isinstance(args, dict) or "changes" not in args \
                        or not isinstance(args["changes"], list):
                    err = "submit_plan: ожидается объект с полем 'changes' (список)"
                    log.append({"step": steps, "tool": name, "args": args, "error": err})
                    messages.append({
                        "role": "tool", "tool_call_id": tc.id,
                        "content": json.dumps({"error": err}, ensure_ascii=False),
                    })
                    continue
                submit_plan = args
                log.append({"step": steps, "tool": name, "args": args,
                            "result": "передан на подтверждение"})
                messages.append({
                    "role": "tool", "tool_call_id": tc.id,
                    "content": json.dumps({"status": "awaiting_confirmation"},
                                          ensure_ascii=False),
                })
                continue

            try:
                result = dispatch_tool(name, args)
                log.append({"step": steps, "tool": name, "args": args, "result": result})
                if verbose:
                    print(f"[agent]   ← {json.dumps(result, ensure_ascii=False)}")
                messages.append({
                    "role": "tool", "tool_call_id": tc.id,
                    "content": json.dumps(result, ensure_ascii=False),
                })
            except Exception as e:
                log.append({"step": steps, "tool": name, "args": args, "error": str(e)})
                messages.append({
                    "role": "tool", "tool_call_id": tc.id,
                    "content": json.dumps({"error": str(e)}, ensure_ascii=False),
                })

        if submit_plan is not None:
            return {
                "status": "awaiting_confirmation",
                "plan": submit_plan,
                "steps": steps,
                "log": log,
            }

    return {"status": "limit_reached", "steps": steps, "log": log}