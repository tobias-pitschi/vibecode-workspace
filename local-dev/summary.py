#!/usr/bin/env python3
"""One status line for the VibeCode window: {"text", "level"}. Reads the same file as launcher.zsh."""
import json
import os
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAMES = {'mlx': 'MLX', 'ollama': 'Ollama', 'magnitude': 'Magnitude', 'lmstudio': 'LM Studio', 'mlx-lm': 'MLX-LM', 'vllm': 'vLLM'}


def summary():
    path = Path(os.environ.get('LOCAL_DEV_CONFIG_FILE') or HERE / 'local-ai.json')
    if not path.exists():
        return {'text': 'Noch nicht eingerichtet', 'level': 'off'}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        provider, model, framework = data['provider'], data['model'], data['framework']
        if not all(isinstance(value, str) and value for value in (provider, model, framework)):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return {'text': 'Konfiguration unlesbar: Local Dev öffnen und neu einrichten', 'level': 'warn'}
    try:
        session = subprocess.run(['/bin/zsh', str(HERE / 'launcher.zsh'), '--active-session'],
                                 capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
        if session.returncode == 10:                                     # the saved preselection is not shown: starting asks for everything
            return {'text': 'Läuft nicht · Starten fragt nach Repository, Runtime, Modell und CLI', 'level': 'off', 'running': False}
        if session.returncode:
            raise ValueError
        provider, model, framework = session.stdout.rstrip('\n').split('\t')
    except (OSError, ValueError, subprocess.SubprocessError):
        return {'text': 'Sitzungsstatus nicht lesbar', 'level': 'warn'}
    return {'text': f'{NAMES.get(provider, provider)} · {model.rsplit("/", 1)[-1]} → {framework}',
            'level': 'ok', 'running': True}


if __name__ == '__main__':
    print(json.dumps(summary(), ensure_ascii=False))
