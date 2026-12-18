# AI-агент аналитик сделок — мини-CRM на SQLite (ДЗ Lite, Вариант 3)

## Что реализовано
- 5 учебных сделок в SQLite, сброс через `reset`.
- Агент обращается к LLM через OpenAI-совместимый API и вызывает инструменты:
  `get_deals`, `find_attention_deals`, `submit_plan`.
- Правила внимания и валидация — в коде (`tools.validate_plan`).
- Подтверждение привязано к конкретному плану: `confirm` применяет ровно тот план,
  который был показан.
- После записи выполняется программная сверка (`tools.verify_plan`).
- Лимит шагов агента (`limit N`), при достижении — остановка с сообщением.
- Отложенный запуск (`schedule N`) — таймер в фоне, поручение не дублируется,
  план ожидает подтверждения.

## Запуск
```powershell
cd D:\Codex\13\lite
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# отредактировать .env: ключ, base_url, модель
python main.py