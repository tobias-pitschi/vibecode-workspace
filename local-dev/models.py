#!/usr/bin/env python3
"""Ollama for hosts.py: where its program is, which models are on disk, download and remove them.

    models.py executable     resolve the default ollama executable for the launcher

Models come from the manifests Ollama keeps on disk (${OLLAMA_MODELS:-~/.ollama/models}/manifests), so listing them needs no `ollama`
call and no network.

Standard library only (Python 3.9 is enough). Reads the same local-ai.json as launcher.zsh (LOCAL_DEV_CONFIG_FILE overrides it).
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SYSTEM_ROOT = os.environ.get('LOCAL_DEV_SYSTEM_ROOT', '')      # tests point it at an empty folder, so they never see or remove real programs
OLLAMA_APP_DIR = SYSTEM_ROOT + '/Applications/Ollama.app/Contents/Resources'
EXTRA_BIN_DIRS = (SYSTEM_ROOT + '/opt/homebrew/bin', SYSTEM_ROOT + '/usr/local/bin', OLLAMA_APP_DIR)
# registry/namespace/model:tag. No leading "-" (it would be read as an option), no "..", no spaces or control characters.
MODEL_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,150}(?::[A-Za-z0-9][A-Za-z0-9._-]{0,60})?')
DEFAULT_ENDPOINT = ('127.0.0.1', 11434)
REMOVE_TIMEOUT = 60


def config_path():
    configured = os.environ.get('LOCAL_DEV_CONFIG_FILE')
    if configured:
        return Path(configured).expanduser()
    own = HERE / 'local-ai.json'
    return own if own.exists() else HERE / 'local-ai.example.json'


def read_json(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def ollama_provider():
    """(id, profile) of the first configured provider of type ollama, or (None, {})."""
    providers = (read_json(config_path()) or {}).get('providers')
    for provider_id, profile in (providers.items() if isinstance(providers, dict) else []):
        if isinstance(profile, dict) and profile.get('type') == 'ollama':
            return provider_id, profile
    return None, {}


def resolve_executable(command):
    expanded = os.path.expanduser(command or 'ollama')
    if '/' in expanded:
        return expanded if os.access(expanded, os.X_OK) and os.path.isfile(expanded) else None
    # A separate CLI on PATH can serve /api/tags but lack the app's MLX libraries.
    if expanded == 'ollama':
        bundled = shutil.which(expanded, path=OLLAMA_APP_DIR)
        if bundled:
            return bundled
    return shutil.which(expanded) or shutil.which(expanded, path=os.pathsep.join(EXTRA_BIN_DIRS))


def manifest_root():
    return Path(os.environ.get('OLLAMA_MODELS') or Path.home() / '.ollama' / 'models').expanduser() / 'manifests'


def model_name(parts):
    """Manifest path below manifests/ (host, namespace, model, tag) -> the name you type: qwen2.5-coder:7b."""
    host, namespace, model, tag = parts
    if host == 'registry.ollama.ai':
        return f'{model}:{tag}' if namespace == 'library' else f'{namespace}/{model}:{tag}'
    return f'{host}/{namespace}/{model}:{tag}'


def manifest_size(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        layers = data.get('layers') if isinstance(data, dict) else None
        total = sum(layer['size'] for layer in (layers or []) if isinstance(layer, dict) and isinstance(layer.get('size'), int))
        config = data.get('config') if isinstance(data, dict) else None
        if isinstance(config, dict) and isinstance(config.get('size'), int):
            total += config['size']
        return total
    except (OSError, ValueError, TypeError):
        return 0


def installed_models():
    """{name: manifest file}"""
    root = manifest_root()
    found = {model_name(path.relative_to(root).parts): path for path in root.glob('*/*/*/*') if path.is_file()}
    return {name: path for name, path in found.items() if MODEL_NAME.fullmatch(name)}


def program():
    """(executable, environment) for the service the Local Dev profile names; without a profile the usual one."""
    profile = ollama_provider()[1]
    cli = resolve_executable(profile.get('server_command'))
    if cli is None:
        raise ValueError('Ollama wurde nicht gefunden. Installiere Ollama (ollama.com) oder prüfe den Eintrag server_command.')
    host = profile.get('host') if isinstance(profile.get('host'), str) and profile.get('host') else DEFAULT_ENDPOINT[0]
    port = profile.get('port') if type(profile.get('port')) is int else DEFAULT_ENDPOINT[1]
    return cli, dict(os.environ, OLLAMA_HOST=f'{host}:{port}')


def remove(name):
    """Ollama deletes the files itself, because models share them."""
    cli, env = program()
    try:
        result = subprocess.run([cli, 'rm', name], capture_output=True, text=True, timeout=REMOVE_TIMEOUT, stdin=subprocess.DEVNULL, env=env)
    except subprocess.TimeoutExpired:
        raise ValueError('Ollama antwortet nicht. Läuft der Ollama-Dienst?') from None
    if result.returncode:
        reason = (result.stderr or result.stdout).strip().splitlines()
        raise ValueError(f'Ollama konnte „{name}“ nicht entfernen: {reason[-1] if reason else f"Status {result.returncode}"}')


def pull(name):
    """Replaces this process, so the Terminal shows Ollama's own progress."""
    cli, env = program()
    os.execve(cli, [cli, 'pull', name], env)


def main(argv):
    if argv != ['executable']:
        print('Aufruf: models.py executable', file=sys.stderr)
        return 2
    found = resolve_executable(None)
    if found is None:
        print('× Ollama wurde nicht gefunden.', file=sys.stderr)
        return 1
    print(found)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
