"""Инструменты агента, бизнес-правила и валидация плана."""
from db import get_deals, get_deal, connect

ATTENTION_DAYS = 7
TARGET_PRIORITY = "Высокий"
DEFAULT_NEXT_STEP = "Связаться с клиентом"
ALLOWED_FIELDS = {"priority", "next_step"}


# ---------- бизнес-логика ----------

def find_attention_deals():
    """Вернуть открытые сделки, требующие внимания, с причинами и предложениями."""
    result = []
    for d in get_deals():
        if d["status"] != "Открыта":
            continue
        reasons = []
        if d["days_since_contact"] >= ATTENTION_DAYS:
            reasons.append(f"нет контакта {d['days_since_contact']} дн. (порог {ATTENTION_DAYS})")
        if not d["next_step"]:
            reasons.append("следующий шаг не заполнен")
        if not reasons:
            continue
        after = {"priority": TARGET_PRIORITY}
        if not d["next_step"]:
            after["next_step"] = DEFAULT_NEXT_STEP
        result.append({
            "id": d["id"],
            "name": d["name"],
            "reasons": reasons,
            "before": {"priority": d["priority"], "next_step": d["next_step"]},
            "suggested_after": after,
        })
    return result


def validate_plan(plan):
    """Кодовая проверка: только разрешённые сделки и только разрешённые поля."""
    errors = []
    if not isinstance(plan, dict) or "changes" not in plan:
        return ["план должен содержать поле 'changes'"]
    if not isinstance(plan["changes"], list):
        return ["поле 'changes' должно быть списком"]

    all_deals = {d["id"]: d for d in get_deals()}
    attention_ids = {d["id"] for d in find_attention_deals()}
    seen = set()

    for i, c in enumerate(plan["changes"]):
        if not isinstance(c, dict):
            errors.append(f"изменение #{i}: должно быть объектом")
            continue
        deal_id = c.get("id")
        if deal_id not in all_deals:
            errors.append(f"изменение #{i}: сделка id={deal_id} не существует")
            continue
        if deal_id in seen:
            errors.append(f"изменение #{i}: сделка id={deal_id} указана дважды")
            continue
        seen.add(deal_id)

        d = all_deals[deal_id]
        if d["status"] != "Открыта":
            errors.append(f"сделка {d['name']} закрыта — изменение запрещено")
        if deal_id not in attention_ids:
            errors.append(f"сделка {d['name']} не требует внимания — изменение запрещено")

        after = c.get("after")
        if not isinstance(after, dict):
            errors.append(f"сделка {d['name']}: поле 'after' должно быть объектом")
            continue
        bad = set(after.keys()) - ALLOWED_FIELDS
        if bad:
            errors.append(f"сделка {d['name']}: недопустимые поля {sorted(bad)}")

    return errors


def apply_plan(plan):
    """Применить валидный план. Возвращает число применённых записей."""
    errors = validate_plan(plan)
    if errors:
        raise ValueError("план не прошёл валидацию: " + "; ".join(errors))

    conn = connect()
    applied = 0
    try:
        for c in plan["changes"]:
            after = c["after"]
            sets, vals = [], []
            if "priority" in after:
                sets.append("priority=?"); vals.append(after["priority"])
            if "next_step" in after:
                sets.append("next_step=?"); vals.append(after["next_step"])
            if not sets:
                continue
            vals.append(c["id"])
            conn.execute(f"UPDATE deals SET {', '.join(sets)} WHERE id=?", vals)
            applied += 1
        conn.commit()
    finally:
        conn.close()
    return applied


def verify_plan(plan, before_snapshot=None):
    """Прочитать БД заново и сверить: план выполнен, остальные сделки не тронуты."""
    errors = []
    plan_ids = {c["id"] for c in plan["changes"]}

    for c in plan["changes"]:
        d = get_deal(c["id"])
        if d is None:
            errors.append(f"сделка id={c['id']} не найдена после записи")
            continue
        for field, expected in c["after"].items():
            actual = d.get(field)
            if actual != expected:
                errors.append(f"{d['name']}.{field} = {actual!r}, ожидалось {expected!r}")

    if before_snapshot:
        for deal_id, before in before_snapshot.items():
            if deal_id in plan_ids:
                continue
            after = get_deal(deal_id)
            if after is None:
                errors.append(f"сделка id={deal_id} исчезла после записи")
                continue
            for f in ("name", "status", "days_since_contact", "next_step", "priority"):
                if before[f] != after[f]:
                    errors.append(
                        f"сделка {after['name']}: неожиданное изменение {f}: "
                        f"{before[f]!r} → {after[f]!r}"
                    )
    return errors


# ---------- схемы инструментов для LLM ----------

TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "get_deals",
            "description": "Вернуть все сделки из CRM.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_attention_deals",
            "description": (
                "Найти открытые сделки, требующие внимания "
                "(days_since_contact >= 7 ИЛИ next_step пустой). "
                "Возвращает причины и предлагаемые изменения."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "submit_plan",
            "description": (
                "Передать план изменений на подтверждение. НЕ применяет изменения. "
                "Вызывается один раз в конце. Формат: "
                '{"changes": [{"id": int, "reason": str, '
                '"after": {"priority": str, "next_step": str}}]}. '
                "Включай только поля, которые меняются."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "changes": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "integer"},
                                "reason": {"type": "string"},
                                "after": {
                                    "type": "object",
                                    "properties": {
                                        "priority": {"type": "string"},
                                        "next_step": {"type": "string"},
                                    },
                                },
                            },
                            "required": ["id", "after"],
                        },
                    },
                },
                "required": ["changes"],
            },
        },
    },
]


def dispatch_tool(name, args):
    if name == "get_deals":
        return {"deals": get_deals()}
    if name == "find_attention_deals":
        return {"attention": find_attention_deals()}
    raise ValueError(f"неизвестный инструмент: {name}")