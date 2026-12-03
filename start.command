#!/bin/bash
# Запуск бота «Срокоход» в один клик: окружение, библиотеки, токен, запуск.
cd "$(dirname "$0")" || exit 1
echo ""
echo "=========================================="
echo "   Срокоход - запуск бота"
echo "=========================================="

# 1) Python 3.10+
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo ""
  echo "❌ Нужен Python 3.10 или новее. Сейчас: $(python3 --version 2>&1)"
  echo "   Установи: brew install python   (или скачай с https://www.python.org/downloads/)"
  read -r -p "Нажми Enter, чтобы закрыть..."
  exit 1
fi
echo "✅ Python: $($PY --version)"

# 2) Токен
has_token() { [ -f .env ] && grep -Eq '^BOT_TOKEN=[0-9]+:[A-Za-z0-9_-]{20,}' .env; }
if ! has_token; then
  [ -f .env ] || printf '# Вставь токен от @BotFather сразу после знака = (без пробелов и кавычек)\nBOT_TOKEN=\n' > .env
  echo ""
  echo "🔑 Нужен токен бота от @BotFather."
  echo "   Сейчас откроется файл .env - вставь токен после BOT_TOKEN= и сохрани (Cmd+S)."
  if [ "$TERM_PROGRAM" = "vscode" ] && command -v code >/dev/null 2>&1; then code .env; else open -e .env; fi
  while ! has_token; do
    read -r -p "   Когда сохранишь токен - нажми Enter... "
    has_token || echo "   Токен пока не вижу. Он выглядит так: 1234567890:AAH... - проверь, что файл сохранён."
  done
fi
echo "✅ Токен найден"

# 3) Виртуальное окружение и библиотеки (ставятся один раз)
if [ ! -x .venv/bin/python ]; then
  echo "📦 Создаю окружение .venv ..."
  "$PY" -m venv .venv || { read -r -p "Не получилось создать .venv. Enter - закрыть"; exit 1; }
fi
if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  echo "📦 Ставлю библиотеки (aiogram, matplotlib) - 1-2 минуты, только в первый раз ..."
  .venv/bin/python -m pip install --upgrade pip -q
  .venv/bin/python -m pip install -r requirements.txt -q || { read -r -p "Ошибка установки. Enter - закрыть"; exit 1; }
  touch .venv/.installed
fi
echo "✅ Библиотеки на месте"

# 4) Запуск
echo ""
echo "🚀 Запускаю. Пока это окно открыто - бот работает. Остановить: Ctrl+C"
echo ""
.venv/bin/python main.py
echo ""
read -r -p "Бот остановлен. Нажми Enter, чтобы закрыть..."
