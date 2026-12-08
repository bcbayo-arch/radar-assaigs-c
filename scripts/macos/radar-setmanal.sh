#!/bin/bash
# Execució setmanal del radar a macOS. La crida launchd; també es pot executar a mà.
set -u
ROOT="$(cd "$(dirname "$0")/../.." && pwd -P)"  # camí real, encara que s'hi arribi per un enllaç
cd "$ROOT" || exit 1
mkdir -p state/logs
LOG="state/logs/setmanal-$(date +%Y-%m-%d).log"
exec >>"$LOG" 2>&1
echo "=== $(date '+%Y-%m-%d %H:%M:%S') inici"

ollama_ok() { curl -fsS --max-time 5 http://localhost:11434/api/tags >/dev/null 2>&1; }

# Ollama: si no respon, obre l'app (o el servei) i espera fins a 2 minuts.
# Si tot i així no respon, el radar continua amb l'avaluació heurística i ho avisa al correu.
if ! ollama_ok; then
  open -ga Ollama 2>/dev/null || { command -v ollama >/dev/null && nohup ollama serve >/dev/null 2>&1 & }
  for _ in $(seq 1 24); do
    sleep 5
    ollama_ok && break
  done
fi

# caffeinate -i: el Mac no s'adorm mentre dura l'execució (1-2 h la primera vegada amb qwen3:32b)
caffeinate -i "$ROOT/.venv/bin/python" -m radar executar
status=$?
echo "=== $(date '+%Y-%m-%d %H:%M:%S') fi (codi $status)"
exit $status
