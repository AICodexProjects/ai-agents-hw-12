"""CLI для AI-агента-аналитика сделок."""
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

from db import init_db, reset_data, get_deals, get_deal
from tools import validate_plan, apply_plan, verify_plan
from agent import run_agent
from scheduler import DelayedRunner

STATE = {
    "pending_plan": None,
    "max_steps": 10,
    "run_count": 0,
    "runner": None,
}

DEFAULT_PROMPT = (
    "Проверь сделки по заданным правилам. Найди открытые сделки, требующие внимания, "
    "и объясни причины. Подготовь изменения приоритета и следующего шага. "
    "Покажи, что именно изменится, и дождись моего подтверждения. "
    "После применения проверь сохранённые данные и подготовь отчёт."
)

SCHEDULE_PROMPT = (
    "Проверь сделки по заданным правилам (плановый анализ). "
    "Найди открытые сделки, требующие внимания, и подготовь план изменений. "
    "Не применяй изменения — дождись подтверждения."
)


def print_plan(plan):
    print("\n" + "=" * 64)
    print("ПЛАН ИЗМЕНЕНИЙ — требуется подтверждение")
    print("=" * 64)
    if not plan or not plan.get("changes"):
        print("  (изменений нет)")
        print("=" * 64)
        return
    for c in plan["changes"]:
        d = get_deal(c["id"])
        if d is None:
            print(f"\n  Сделка id={c['id']}: НЕ НАЙДЕНА")
            continue
        print(f"\n  Сделка: {d['name']} (id={d['id']})")
        if c.get("reason"):
            print(f"  Причина: {c['reason']}")
        before = {"priority": d["priority"], "next_step": d["next_step"]}
        after = c.get("after", {})
        for field in ("priority", "next_step"):
            if field in after:
                mark = "→" if before[field] != after[field] else "="
                print(f"    {field}: {before[field]!r} {mark} {after[field]!r}")
    print("=" * 64)


def confirm_pending():
    plan = STATE["pending_plan"]
    if plan is None:
        print("Нет плана для подтверждения.")
        return
    errors = validate_plan(plan)
    if errors:
        print("❌ План не прошёл валидацию — применение невозможно:")
        for e in errors:
            print("   -", e)
        STATE["pending_plan"] = None
        return

    before_snapshot = {d["id"]: d for d in get_deals()}
    applied = apply_plan(plan)
    verify_errors = verify_plan(plan, before_snapshot)

    print(f"\n✅ Применено изменений: {applied}")
    if verify_errors:
        print("❌ ОШИБКИ ПРОВЕРКИ ПОСЛЕ ЗАПИСИ:")
        for e in verify_errors:
            print("   -", e)
    else:
        print("✅ Проверка пройдена: сохранённые данные соответствуют плану.")

    print("\nОтчёт агента:")
    print(f"  Изменено сделок: {applied}")
    print("  Сделки, затронутые планом:")
    for c in plan["changes"]:
        d = get_deal(c["id"])
        print(f"    - {d['name']} (id={d['id']}): "
              f"priority={d['priority']!r}, next_step={d['next_step']!r}")
    print("  Полное состояние БД после записи:")
    for d in get_deals():
        print(f"    id={d['id']} {d['name']:8s} status={d['status']:7s} "
              f"days={d['days_since_contact']:2d} "
              f"next={d['next_step']!r} priority={d['priority']!r}")
    STATE["pending_plan"] = None


def reject_pending():
    if STATE["pending_plan"] is None:
        print("Нет плана для отклонения.")
        return
    STATE["pending_plan"] = None
    print("❌ План отклонён. Изменения не применены.")


def handle_awaiting(result, prefix=""):
    if result["status"] == "awaiting_confirmation":
        STATE["pending_plan"] = result["plan"]
        print_plan(result["plan"])
        print(f"{prefix}План ожидает подтверждения. "
              f"Введите 'confirm' для применения или 'reject' для отказа.")
    elif result["status"] == "completed":
        print(f"{prefix}Агент завершил работу без плана на подтверждение:")
        print(result.get("text", "(пустой ответ)"))
    elif result["status"] == "limit_reached":
        print(f"{prefix}⚠ Достигнут лимит шагов ({result['steps']}). "
              f"Работа остановлена. Изменения не применялись.")
    elif result["status"] == "error":
        print(f"{prefix}❌ Ошибка: {result['error']}")


def cmd_run(prompt):
    STATE["run_count"] += 1
    print(f"\n=== Запуск поручения #{STATE['run_count']} ===")
    result = run_agent(prompt, max_steps=STATE["max_steps"])
    handle_awaiting(result)


def cmd_schedule(seconds):
    if STATE["runner"] is None:
        STATE["runner"] = DelayedRunner()
    runner = STATE["runner"]

    def callback():
        result = run_agent(SCHEDULE_PROMPT, max_steps=STATE["max_steps"])
        if result["status"] == "awaiting_confirmation":
            STATE["pending_plan"] = result["plan"]
            runner.status = "awaiting_confirmation"
            print_plan(result["plan"])
            print("[scheduler] План ожидает подтверждения. "
                  "Введите 'confirm' или 'reject'.")
        else:
            handle_awaiting(result, prefix="[scheduler] ")

    ok, info = runner.schedule(seconds, callback, label=f"через {seconds} с")
    if ok:
        print(f"⏰ Запуск назначен на {info.strftime('%H:%M:%S')} "
              f"(через {seconds} с).")
    else:
        print(f"Не удалось назначить запуск: {info}")


def cmd_status():
    print("\n--- Статус ---")
    r = STATE["runner"]
    if r is not None:
        print(f"  Планировщик: {r.status}")
        if r.scheduled_at:
            print(f"  Назначен на: {r.scheduled_at.strftime('%H:%M:%S')}")
    print(f"  Лимит шагов: {STATE['max_steps']}")
    print(f"  Ожидает подтверждения: {'да' if STATE['pending_plan'] else 'нет'}")
    print(f"  Запусков поручений: {STATE['run_count']}")


def interactive():
    init_db()
    if not get_deals():
        reset_data()
    print("=== AI-агент: мини-CRM (SQLite) ===")
    print("Команды:")
    print("  run [поручение]   — выполнить поручение (без текста — стандартное)")
    print("  schedule <сек>    — отложенный анализ через N секунд")
    print("  confirm / reject  — подтвердить / отклонить план")
    print("  limit <N>         — установить лимит шагов агента")
    print("  status            — состояние")
    print("  reset             — вернуть исходные данные")
    print("  deals             — показать все сделки")
    print("  quit              — выход")

    while True:
        try:
            line = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        parts = line.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else ""

        try:
            if cmd == "quit":
                break
            elif cmd == "reset":
                reset_data()
                STATE["pending_plan"] = None
                print("✅ Исходные данные восстановлены.")
            elif cmd == "deals":
                for d in get_deals():
                    print(f"  id={d['id']} {d['name']:8s} status={d['status']:7s} "
                          f"days={d['days_since_contact']:2d} "
                          f"next={d['next_step']!r} priority={d['priority']!r}")
            elif cmd == "confirm":
                confirm_pending()
            elif cmd == "reject":
                reject_pending()
            elif cmd == "status":
                cmd_status()
            elif cmd == "limit":
                if not arg.isdigit():
                    print("Использование: limit <N>")
                else:
                    STATE["max_steps"] = int(arg)
                    print(f"Лимит шагов агента: {STATE['max_steps']}")
            elif cmd == "run":
                cmd_run(arg if arg else DEFAULT_PROMPT)
            elif cmd == "schedule":
                if not arg.isdigit():
                    print("Использование: schedule <секунды>")
                else:
                    cmd_schedule(int(arg))
            else:
                print(f"Неизвестная команда: {cmd!r}")
        except Exception as e:
            print(f"❌ Ошибка: {e}")


if __name__ == "__main__":
    interactive()