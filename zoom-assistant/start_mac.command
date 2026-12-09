#!/bin/bash
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  echo "Первый запуск: устанавливаю нужные библиотеки, это займёт минуту..."
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install -q -r requirements.txt
python assistant.py
