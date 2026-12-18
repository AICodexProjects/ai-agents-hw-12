import sys
if hasattr(sys.stdout, "reconfigure"):
    try: sys.stdout.reconfigure(encoding="utf-8")
    except Exception: pass

from db import (init_db, reset_data, get_tasks, get_events,
                add_task, DATE, WORK_START, WORK_END)
from tools import validate_plan, apply_plan, verify_plan, fmt_minutes
from agent import run_agent
from scheduler import DelayedRunner

STATE = {"pending_plan": None, "max_steps": 10, "run_count": 0, "runner": None}

DEFAULT_PROMPT = ("Разбери задачи на выбранную дату и проверь календарь. "
    "Предложи план дня с учётом длительности, приоритетов и сроков. "
    "Фиксированные события не переноси. Если всё не помещается, объясни проблему "
    "и предложи решение. До моего подтверждения календарь не изменяй.")

RESCHEDULE_PROMPT = ("Проверь актуальные задачи и календарь на выбранную дату. "
    "Определи, появились ли новые задачи или изменения, из-за которых нужно "
    "пересмотреть сохранённый план. Если изменения нужны, предложи обновлённое "
    "расписание и объясни причины. Фиксированные события сохраняй. "
    "Изменения подготовь для подтверждения пользователем. "
    "Если изменений нет, ответь текстом: План актуален, перепланирование не требуется.")

def print_plan(plan):
    print("\n" + "=" * 64)
    print(f"ПЛАН на {DATE} (рабочие {fmt_minutes(WORK_START)}–{fmt_minutes(WORK_END)})")
    print("=" * 64)
    print("Фиксированные события (не двигаются):")
    for e in get_events():
        print(f"  {fmt_minutes(e['start'])}–{fmt_minutes(e['end'])}  {e['name']}")

    tasks = {t["id"]: t for t in get_tasks()}
    placements = plan.get("placements", [])
    unplaced = plan.get("unplaced", [])

    print("\nПредложения по задачам:")
    if not placements:
        print("  (нет размещённых задач)")
    for p in placements:
        t = tasks.get(p["task_id"])
        if not t: continue
        s, e = p["start"], p["end"]
        ps, pe = t["scheduled_start"], t["scheduled_end"]
        if ps is not None and pe is not None:
            tag = "сохраняется" if (ps == s and pe == e) else \
                  f"переносится: {fmt_minutes(ps)}–{fmt_minutes(pe)} → {fmt_minutes(s)}–{fmt_minutes(e)}"
        else:
            tag = "новое размещение"
        print(f"  [{t['priority']:7s}] {t['name']} (id={t['id']}, {t['duration']}м, срок {fmt_minutes(t['deadline'])})")
        print(f"      {fmt_minutes(s)}–{fmt_minutes(e)} — {tag}")
        if p.get("reason"): print(f"      причина: {p['reason']}")

    if unplaced:
        print("\nНе удалось разместить:")
        for u in unplaced:
            t = tasks.get(u["task_id"])
            if not t: continue
            extra = ""
            if t["scheduled_start"] is not None:
                extra = f" (было: {fmt_minutes(t['scheduled_start'])}–{fmt_minutes(t['scheduled_end'])})"
            print(f"  [{t['priority']:7s}] {t['name']} (id={t['id']}, {t['duration']}м, срок {fmt_minutes(t['deadline'])}){extra}")
            print(f"      причина: {u.get('reason', '')}")
    print("=" * 64)

def confirm_pending():
    plan = STATE["pending_plan"]
    if plan is None: print("Нет плана."); return
    errs = validate_plan(plan)
    if errs:
        print("❌ План не прошёл валидацию:")
        for e in errs: print("  -", e)
        STATE["pending_plan"] = None; return
    apply_plan(plan)
    ver = verify_plan(plan)
    print("\n✅ План применён.")
    if ver:
        print("❌ Ошибки проверки после записи:")
        for e in ver: print("  -", e)
    else:
        print("✅ Повторное чтение: сохранено как в плане.")
    print("\nИтоговое расписание:")
    for t in get_tasks():
        if t["scheduled_start"] is not None:
            print(f"  {fmt_minutes(t['scheduled_start'])}–{fmt_minutes(t['scheduled_end'])}  {t['name']}")
        else:
            print(f"  НЕ ЗАПЛАНИРОВАНА  {t['name']} ({t['priority']}, срок {fmt_minutes(t['deadline'])})")
    STATE["pending_plan"] = None

def reject_pending():
    if STATE["pending_plan"] is None: print("Нет плана."); return
    STATE["pending_plan"] = None
    print("❌ План отклонён. Календарь не изменён.")

def handle_awaiting(r):
    st = r["status"]
    if st == "awaiting_confirmation":
        STATE["pending_plan"] = r["plan"]
        print_plan(r["plan"])
        print("Введите 'confirm' или 'reject'.")
    elif st == "completed":
        print("\nАгент завершил:"); print(r.get("text", ""))
    elif st == "limit_reached":
        print(f"⚠ Лимит шагов ({r['steps']}). Остановлено. Изменения не применялись.")
    elif st == "error":
        print(f"❌ Ошибка: {r['error']}")

def cmd_run(prompt):
    STATE["run_count"] += 1
    print(f"\n=== Запуск #{STATE['run_count']} ===")
    handle_awaiting(run_agent(prompt, max_steps=STATE["max_steps"]))

def cmd_schedule(seconds):
    if STATE["runner"] is None:
        STATE["runner"] = DelayedRunner()
    runner = STATE["runner"]
    def cb():
        r = run_agent(RESCHEDULE_PROMPT, max_steps=STATE["max_steps"])
        if r["status"] == "awaiting_confirmation":
            STATE["pending_plan"] = r["plan"]
            runner.status = "awaiting_confirmation"
            print_plan(r["plan"])
            print("[scheduler] План ожидает подтверждения. Введите confirm/reject.")
        else:
            handle_awaiting(r)
    ok, info = runner.schedule(seconds, cb, "пересмотр плана")
    print(f"⏰ Пересмотр на {info.strftime('%H:%M:%S')} (через {seconds} с)" if ok
          else f"Не удалось: {info}")

def interactive():
    init_db()
    print("=== AI-планировщик (ДЗ Pro) ===")
    print("Команды: run | schedule <сек> | confirm | reject | limit <N> | status")
    print("         reset | tasks | events | add <имя>|<мин>|<приоритет>|<HH:MM> | quit")
    while True:
        try: line = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt): print(); break
        if not line: continue
        parts = line.split(maxsplit=1)
        cmd, arg = parts[0].lower(), (parts[1] if len(parts) > 1 else "")
        try:
            if cmd == "quit": break
            elif cmd == "reset":
                reset_data(); STATE["pending_plan"] = None
                print("✅ Исходные данные восстановлены.")
            elif cmd == "tasks":
                for t in get_tasks():
                    sc = (f"{fmt_minutes(t['scheduled_start'])}–{fmt_minutes(t['scheduled_end'])}"
                          if t["scheduled_start"] is not None else "—")
                    print(f"  id={t['id']} {t['name']} | {t['duration']}м | "
                          f"{t['priority']} | срок {fmt_minutes(t['deadline'])} | {sc}")
            elif cmd == "events":
                for e in get_events():
                    print(f"  {fmt_minutes(e['start'])}–{fmt_minutes(e['end'])}  {e['name']}")
            elif cmd == "add":
                try:
                    name, dur, prio, dls = arg.split("|")
                    hh, mm = dls.strip().split(":")
                    tid = add_task(name.strip(), int(dur), prio.strip(), int(hh)*60+int(mm))
                    print(f"✅ Добавлена задача id={tid}")
                except Exception as e:
                    print(f"Формат: add Имя|60|Высокий|13:00 ({e})")
            elif cmd == "confirm": confirm_pending()
            elif cmd == "reject":  reject_pending()
            elif cmd == "status":
                print(f"  лимит={STATE['max_steps']}, запусков={STATE['run_count']}, "
                      f"ожидает={'да' if STATE['pending_plan'] else 'нет'}")
                if STATE["runner"]: print(f"  scheduler={STATE['runner'].status}")
            elif cmd == "limit":
                if arg.isdigit(): STATE["max_steps"] = int(arg); print(f"лимит={arg}")
                else: print("limit <N>")
            elif cmd == "run": cmd_run(arg if arg else DEFAULT_PROMPT)
            elif cmd == "schedule":
                if arg.isdigit(): cmd_schedule(int(arg))
                else: print("schedule <сек>")
            else:
                print(f"? {cmd}")
        except Exception as e:
            print(f"❌ {e}")

if __name__ == "__main__":
    interactive()