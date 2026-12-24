import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "local-dev" / "launcher.zsh"
EXAMPLE = ROOT / "local-dev" / "local-ai.example.json"


@unittest.skipUnless(shutil.which("zsh") and shutil.which("jq"), "zsh and jq required")
class LocalDevLauncherTests(unittest.TestCase):
    def run_launcher(
        self,
        config: Path,
        *arguments: str,
        input_text: str = "",
        extra_environment=None,
    ):
        environment = os.environ.copy()
        environment.update(
            {
                "LOCAL_DEV_CONFIG_FILE": str(config),
                "LOCAL_DEV_STATE_DIR": str(config.parent / "state"),
                "LOCAL_DEV_LOG_FILE": str(config.parent / "launcher.log"),
                "LOCAL_DEV_MANAGE_APPS": "0",
                "VIBECODE_WINDOWS_DIR": str(config.parent / "windows"),                       # nie die echten offenen Fenster des Nutzers
                "LOCAL_DEV_WORKSPACE_LAUNCHER": str(config.parent / "no-base-app"),           # nie die echte Projektliste des Nutzers
                "NO_COLOR": "1",
            }
        )
        if extra_environment:
            environment.update(extra_environment)
        return subprocess.run(
            ["zsh", str(LAUNCHER), *arguments],
            cwd=ROOT,
            env=environment,
            input=input_text,
            text=True,
            capture_output=True,
            timeout=10,
        )

    @staticmethod
    def machine_independent(data):
        # --check beendet sich bei jeder Warnung mit 1: RAM dieses Macs und Projektliste des Nutzers gehören nicht zum Test.
        data.pop("hardware_profile")
        data["repository_selection"]["enabled"] = False

    def write_config(self, directory: Path, update=None) -> Path:
        config = json.loads(EXAMPLE.read_text())
        if update:
            update(config)
        target = directory / "local-ai.json"
        target.write_text(json.dumps(config))
        return target

    def test_opencode_config_uses_arbitrary_model_id(self):
        with tempfile.TemporaryDirectory() as temp:
            model = "mlx-community/Qwen-example-4bit"
            config = self.write_config(
                Path(temp), lambda data: data.update(model=model)
            )

            result = self.run_launcher(config, "--render-opencode-config")

            self.assertEqual(result.returncode, 0, result.stderr)
            rendered = json.loads(result.stdout)
            self.assertEqual(rendered["model"], f"mlx/{model}")
            self.assertIn(model, rendered["provider"]["mlx"]["models"])
            self.assertEqual(
                rendered["provider"]["mlx"]["models"][model]["limit"],
                {"context": 32768, "input": 32768, "output": 4096},
            )
            self.assertEqual(
                rendered["compaction"],
                {"auto": True, "prune": True, "reserved": 4096},
            )
            self.assertEqual(rendered["permission"], "allow")
            self.assertNotIn("agent", rendered)
            self.assertNotIn("skills", rendered)

    def test_continue_config_points_at_the_selected_local_endpoint(self):
        with tempfile.TemporaryDirectory() as temp:
            model = "mlx-community/Qwen-example-4bit"
            config = self.write_config(Path(temp), lambda data: data.update(model=model))

            result = self.run_launcher(config, "--render-continue-config")

            self.assertEqual(result.returncode, 0, result.stderr)
            entry = json.loads(result.stdout)["models"][0]
            self.assertEqual((entry["provider"], entry["model"], entry["apiBase"]), ("openai", model, "http://127.0.0.1:8000/v1"))
            self.assertIn("tool_use", entry["capabilities"])                                      # ohne tool_use kein Agent-Modus
            self.assertEqual(entry["defaultCompletionOptions"], {"contextLength": 32768, "maxTokens": 4096})

    def test_capability_tree_and_memory_plan_use_local_model_architecture(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config = self.write_config(directory)
            cache = directory / "huggingface" / "hub" / "models--XHToken--Spark-X2.5-4B" / "snapshots" / "revision"
            cache.mkdir(parents=True)
            (cache / "config.json").write_text(json.dumps({
                "num_hidden_layers": 36,
                "num_key_value_heads": 4,
                "head_dim": 256,
            }))
            manifest = directory / "ollama" / "manifests" / "registry.ollama.ai" / "library" / "deepseek-coder" / "6.7b"
            manifest.parent.mkdir(parents=True)
            manifest.write_text("{}")
            data = json.loads(config.read_text())
            data["providers"]["mlx"]["server_command"] = "/usr/bin/true"
            data["providers"]["ollama"]["server_command"] = "/usr/bin/true"
            data["frameworks"]["opencode"]["command"] = "/usr/bin/true"
            data["frameworks"]["codex"]["command"] = "/usr/bin/true"
            data["frameworks"]["claude"]["command"] = "definitely-missing-local-ai-client"
            config.write_text(json.dumps(data))
            environment = {
                "HF_HOME": str(directory / "huggingface"),
                "OLLAMA_MODELS": str(directory / "ollama"),
            }

            tree = self.run_launcher(config, "--capabilities", extra_environment=environment)
            self.assertEqual(tree.returncode, 0, tree.stderr)
            self.assertIn("Spark-X2.5-4B · lokal", tree.stdout)
            self.assertIn("deepseek-coder:6.7b · lokal", tree.stdout)
            self.assertIn("Codex CLI · installiert, inkompatibel", tree.stdout)
            self.assertIn("Codex CLI · installiert, kompatibel", tree.stdout)
            self.assertIn("Claude Code · nicht installiert", tree.stdout)

            plan = self.run_launcher(config, "--memory-plan", extra_environment=environment)
            self.assertEqual(plan.returncode, 0, plan.stderr)
            self.assertIn("147456 Byte/Token", plan.stdout)
            self.assertIn("32768 → 49152 Tokens", plan.stdout)

            tuned = self.run_launcher(
                config, "--tune-memory", "4", "1", "gruen",
                extra_environment=environment,
            )
            self.assertEqual(tuned.returncode, 0, tuned.stderr)
            self.assertEqual(
                json.loads(config.read_text())["hardware_profiles"]["m2-max-32gb"]["providers"]["mlx"]["memory_budget"]["additional_unified_memory_gb"],
                3,
            )
            before = config.read_text()
            unsafe = self.run_launcher(
                config, "--tune-memory", "5", "0", "gelb",
                extra_environment=environment,
            )
            self.assertNotEqual(unsafe.returncode, 0)
            self.assertEqual(config.read_text(), before)
            oversized = self.run_launcher(
                config, "--tune-memory", "99", "0", "gruen",
                extra_environment=environment,
            )
            self.assertNotEqual(oversized.returncode, 0)
            self.assertEqual(config.read_text(), before)

    def options_fixture(self, directory: Path):
        config = self.write_config(directory)
        cache = directory / "huggingface" / "hub" / "models--XHToken--Spark-X2.5-4B" / "snapshots" / "revision"
        cache.mkdir(parents=True)
        (cache / "config.json").write_text(json.dumps({"num_hidden_layers": 36, "num_key_value_heads": 4, "head_dim": 256}))
        manifest = directory / "ollama" / "manifests" / "registry.ollama.ai" / "library" / "qwen" / "7b"
        manifest.parent.mkdir(parents=True)
        manifest.write_text("{}")
        data = json.loads(config.read_text())
        del data["providers"]["magnitude"]                       # sonst zaehlt, was auf diesem Mac unter ~/.magnitude liegt
        data["providers"]["mlx"]["server_command"] = "/usr/bin/true"
        data["providers"]["ollama"]["server_command"] = "/usr/bin/true"
        data["frameworks"]["opencode"]["command"] = "/usr/bin/true"
        data["frameworks"]["codex"]["command"] = "/usr/bin/true"
        data["frameworks"]["claude"]["command"] = "definitely-missing-local-ai-client"
        data["frameworks"]["continue"]["command"] = "definitely-missing-local-ai-client"
        config.write_text(json.dumps(data))
        return config, {"HF_HOME": str(directory / "huggingface"), "OLLAMA_MODELS": str(directory / "ollama")}

    def test_options_lists_every_startable_combination_with_tabs_and_marks_the_configured_one(self):
        with tempfile.TemporaryDirectory() as temp:
            config, environment = self.options_fixture(Path(temp))
            before = config.read_text()

            result = self.run_launcher(config, "--options", extra_environment=environment)

            self.assertEqual(result.returncode, 0, result.stderr)
            rows = [line.split("\t") for line in result.stdout.splitlines()]
            self.assertTrue(all(len(row) == 9 for row in rows), result.stdout)
            self.assertEqual(rows, [
                # Anbieter, Name, Modell, lokal, CLI, CLI-Name, eingestellt, Anbieter bereit, CLI installiert
                ["mlx", "MLX (lokal)", "XHToken/Spark-X2.5-4B", "1", "opencode", "OpenCode", "1", "1", "1"],   # Codex: mlx spricht nicht Responses
                ["ollama", "Ollama (lokal)", "qwen:7b", "1", "codex", "Codex CLI", "0", "1", "1"],
                ["ollama", "Ollama (lokal)", "qwen:7b", "1", "opencode", "OpenCode", "0", "1", "1"],
            ])
            self.assertFalse(any("claude" in row for row in rows))                              # nicht installiert: nie angeboten
            self.assertEqual(config.read_text(), before)                                       # Lesen ändert die Konfiguration nicht

    def test_options_skips_unavailable_providers_and_providers_without_a_usable_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            config, environment = self.options_fixture(Path(temp))
            data = json.loads(config.read_text())
            data["providers"]["mlx"]["server_command"] = "definitely-missing-server"
            data["frameworks"]["opencode"]["command"] = "definitely-missing-local-ai-client"
            data["frameworks"]["codex"]["command"] = "definitely-missing-local-ai-client"
            config.write_text(json.dumps(data))

            result = self.run_launcher(config, "--options", extra_environment=environment)

            self.assertEqual((result.returncode, result.stdout), (0, ""))                      # nichts startbar: leere Liste, kein Fehler

    def test_options_all_also_lists_what_is_not_installed_but_never_an_incompatible_pair(self):
        with tempfile.TemporaryDirectory() as temp:
            config, environment = self.options_fixture(Path(temp))
            data = json.loads(config.read_text())
            data["providers"]["mlx"]["server_command"] = "definitely-missing-server"          # MLX nicht installiert
            data["frameworks"]["claude"]["command"] = "definitely-missing-local-ai-client"    # Claude nicht installiert
            config.write_text(json.dumps(data))

            startable = self.run_launcher(config, "--options", extra_environment=environment)
            everything = self.run_launcher(config, "--options-all", extra_environment=environment)

            self.assertEqual((startable.returncode, everything.returncode), (0, 0), everything.stderr)
            rows = [line.split("\t") for line in everything.stdout.splitlines()]
            self.assertTrue(all(len(row) == 9 for row in rows))
            summary = {(row[0], row[2], row[4]): (row[7], row[8], row[6]) for row in rows}
            # MLX fehlt nur im Startbaren; zum Einstellen ist es da, mit "Anbieter nicht bereit". Codex passt nicht zu MLX.
            self.assertEqual(summary[("mlx", "XHToken/Spark-X2.5-4B", "opencode")], ("0", "1", "1"))
            self.assertNotIn(("mlx", "XHToken/Spark-X2.5-4B", "codex"), summary)
            self.assertNotIn(("mlx", "XHToken/Spark-X2.5-4B", "claude"), summary)              # Claude braucht eine Anthropic-API
            self.assertEqual(summary[("ollama", "qwen:7b", "codex")], ("1", "1", "0"))
            self.assertEqual(summary[("mlx", "XHToken/Spark-X2.5-4B", "continue")], ("0", "0", "0"))   # Continue spricht Chat Completions
            self.assertEqual(summary[("ollama", "qwen:7b", "continue")], ("1", "0", "0"))
            self.assertEqual({row[2] for row in rows if row[0] == "ollama"}, {"qwen:7b"})
            self.assertFalse(any(row[0] == "mlx" for row in (line.split("\t") for line in startable.stdout.splitlines())))
            self.assertEqual(len(summary), len(rows))                                          # keine doppelten Zeilen

    def test_current_prints_the_saved_selection(self):
        with tempfile.TemporaryDirectory() as temp:
            config, environment = self.options_fixture(Path(temp))
            result = self.run_launcher(config, "--current", extra_environment=environment)
            self.assertEqual(result.stdout, "mlx\tXHToken/Spark-X2.5-4B\topencode\n")

    def test_set_default_saves_like_setup_keeps_the_rest_and_accepts_what_is_not_installed(self):
        with tempfile.TemporaryDirectory() as temp:
            config, environment = self.options_fixture(Path(temp))
            before = json.loads(config.read_text())
            before["providers"]["ollama"]["server_command"] = "definitely-missing-server"      # Ollama nicht installiert: trotzdem einstellbar
            config.write_text(json.dumps(before))
            before = json.loads(config.read_text())

            result = self.run_launcher(config, "--set-default", "ollama", "-odd:model", "codex", extra_environment=environment)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Gespeichert: Ollama (lokal) → -odd:model → Codex CLI", result.stdout)    # Modell mit führendem Minus
            after = json.loads(config.read_text())
            self.assertEqual((after["provider"], after["model"], after["framework"]), ("ollama", "-odd:model", "codex"))
            self.assertEqual(after["providers"]["ollama"]["default_model"], "-odd:model")             # wie --setup
            expected = json.loads(json.dumps(before))
            expected.update(provider="ollama", model="-odd:model", framework="codex")
            expected["providers"]["ollama"]["default_model"] = "-odd:model"
            self.assertEqual(after, expected)                                                         # alles andere unverändert
            current = self.run_launcher(config, "--current", extra_environment=environment)
            self.assertEqual(current.stdout, "ollama\t-odd:model\tcodex\n")
            self.assertEqual(list(config.parent.glob("local-ai.json.*")), [])                         # keine Temp-Reste

    def test_set_default_rejects_bad_input_and_leaves_the_configuration_untouched(self):
        with tempfile.TemporaryDirectory() as temp:
            config, environment = self.options_fixture(Path(temp))
            before = config.read_text()
            cases = [
                (("nope", "m", "opencode"), "Unbekannter Provider"),
                (("mlx", "m", "nope"), "Unbekannte CLI"),
                (("mlx", "m", "codex"), "nicht direkt kompatibel"),                             # Codex braucht Ollama/Responses
                (("mlx", "m", "claude"), "nicht direkt kompatibel"),
                (("mlx", "a\x07b", "opencode"), "Steuerzeichen"),
                (("mlx", "a\tb", "opencode"), "Steuerzeichen"),
                (("mlx", "", "opencode"), "Anbieter, Modell und CLI"),
                (("", "m", "opencode"), "Anbieter, Modell und CLI"),
            ]
            for arguments, message in cases:
                result = self.run_launcher(config, "--set-default", *arguments, extra_environment=environment)
                self.assertNotEqual(result.returncode, 0, arguments)
                self.assertIn(message, result.stderr, arguments)
                self.assertEqual(config.read_text(), before, arguments)

    def test_ollama_starts_opencode_with_explicit_or_only_installed_model_without_asking(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, environment = self.options_fixture(directory)
            repo = directory / "repo"
            repo.mkdir()
            data = json.loads(config.read_text())
            fake = directory / "agent"
            fake.write_text('#!/bin/sh\n[ "$1" = --help ] && { [ -n "$FAKE_STANDALONE" ] && echo "--standalone"; exit 0; }\n'
                            'printf "%s|%s|%s|%s\\n%s\\n" "$PWD" "$*" "$LOCAL_AI_MODEL" '
                            '"$OPENCODE_DISABLE_EXTERNAL_SKILLS" "$OPENCODE_CONFIG_CONTENT"\n')
            fake.chmod(0o755)
            data["frameworks"]["opencode"]["command"] = str(fake)
            data["frameworks"]["continue"]["command"] = str(fake)
            config.write_text(json.dumps(data))
            environment.update({
                "LOCAL_DEV_PROVIDER": "ollama", "LOCAL_DEV_FRAMEWORK": "opencode",
                "LOCAL_DEV_REPOSITORY_PATH": str(repo), "LOCAL_DEV_OSASCRIPT_BIN": "/definitely/missing/osascript",
            })
            # Der Server gilt als schon bereit; es geht nur darum, dass keine Auswahl mehr erscheint und der Agent im Repository startet.
            server = ThreadingHTTPServer(("127.0.0.1", 0), type("Ready", (BaseHTTPRequestHandler,), {
                "do_GET": lambda self: (self.send_response(200), self.end_headers(), self.wfile.write(b"{}")),
                "log_message": lambda *args: None}))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)                      # läuft vor server_close: erst stoppen, dann Socket schließen
            data["providers"]["ollama"]["port"] = server.server_address[1]
            config.write_text(json.dumps(data))

            for framework in ("opencode", "continue"):
                environment["LOCAL_DEV_FRAMEWORK"] = framework
                result = self.run_launcher(config, "start", extra_environment=environment)

                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(f"{repo.resolve()}|", result.stdout)
                self.assertIn("|qwen:7b", result.stdout)
            generated = config.parent / "state" / "continue-config.yaml"
            self.assertIn(f"--config {generated}", result.stdout)                                 # Continue bekommt die erzeugte Datei
            self.assertEqual(json.loads(generated.read_text())["models"][0]["model"], "qwen:7b")

            environment["LOCAL_DEV_FRAMEWORK"] = "opencode"
            # OpenCode 2.x: kein --model am TUI (das Modell steckt in der Konfiguration), dafuer --standalone, sofern vorhanden.
            for requested, skills, standalone in [("qwen:7b", [], ""), ("", [".agents/skills", ".claude/skills"], "1")]:
                with self.subTest(requested=requested):
                    for folder in skills:
                        (repo / folder).mkdir(parents=True)
                    environment["LOCAL_DEV_MODEL"] = requested
                    environment["FAKE_STANDALONE"] = standalone
                    result = self.run_launcher(config, "start", extra_environment=environment)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn(f"{repo.resolve()}|{'--standalone' if standalone else ''}|qwen:7b|1", result.stdout)
                    self.assertNotIn("--model", result.stdout.splitlines()[0])
                    self.assertNotIn("deepseek-coder", result.stdout)
                    rendered = json.loads(result.stdout.splitlines()[-1])
                    self.assertEqual(rendered["model"], "ollama/qwen:7b")
                    self.assertTrue(rendered["agent"]["title"]["disable"])
                    self.assertEqual(rendered["skills"]["paths"], skills)

    # Minimaler Ollama: beantwortet die nativen Endpunkte, aus denen der Launcher Kontext und Ausgabe ableitet.
    FAKE_OLLAMA_SERVER = (
        "import http.server, json, os\n"
        "INFO = {'x.block_count': 32, 'x.embedding_length': 4096, 'x.attention.head_count': 32,\n"
        "        'x.attention.head_count_kv': 8, 'x.context_length': 131072}\n"
        "ANSWERS = {'/api/show': {'model_info': INFO}, '/api/tags': {'models': [{'name': 'qwen:7b', 'size': 4000000000}]},\n"
        "           '/api/ps': {'models': [{'name': 'qwen:7b', 'context_length': 65536, 'size': 4000000000, 'size_vram': 3000000000}]}}\n"
        "class H(http.server.BaseHTTPRequestHandler):\n"
        "    def respond(self):\n"
        "        self.rfile.read(int(self.headers.get('Content-Length') or 0))\n"
        "        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(ANSWERS.get(self.path, {})).encode())\n"
        "    do_GET = do_POST = respond\n"
        "    log_message = lambda *args: None\n"
        "http.server.HTTPServer(('127.0.0.1', int(os.environ['OLLAMA_HOST'].rsplit(':', 1)[1])), H).serve_forever()\n")

    def ollama_start_fixture(self, directory: Path):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        config, environment = self.options_fixture(directory)
        repo = directory / "repo"
        repo.mkdir()
        (directory / "ready.py").write_text(self.FAKE_OLLAMA_SERVER)
        fake_ollama = directory / "fake-ollama"
        fake_ollama.write_text(f'#!/bin/sh\n[ "$1" = serve ] || exit 0\n'
                               f'env | grep "^OLLAMA_" | sort > "{directory}/serve-env.txt"\n'
                               f'exec "{sys.executable}" "{directory}/ready.py"\n')
        fake_ollama.chmod(0o755)
        agent = directory / "agent"
        agent.write_text('#!/bin/sh\n[ "$1" = --help ] && exit 0\nprintf "%s\\n" "$OPENCODE_CONFIG_CONTENT"\n')
        agent.chmod(0o755)
        data = json.loads(config.read_text())
        data["provider"] = "ollama"
        data["providers"]["ollama"].update(server_command=str(fake_ollama), port=port)
        data["frameworks"]["opencode"]["command"] = str(agent)
        data["start_timeout_seconds"] = 8
        config.write_text(json.dumps(data))
        environment.update({
            "LOCAL_DEV_PROVIDER": "ollama", "LOCAL_DEV_FRAMEWORK": "opencode", "LOCAL_DEV_MODEL": "qwen:7b",
            "LOCAL_DEV_REPOSITORY_PATH": str(repo), "LOCAL_DEV_OSASCRIPT_BIN": "/definitely/missing/osascript",
        })
        return config, data, environment, directory / "state" / "ollama.pid"

    @staticmethod
    def stop_started_server(pid_file: Path, pid: int = 0):
        pid = pid or (int(pid_file.read_text()) if pid_file.exists() else 0)
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def test_ollama_server_gets_configured_context_and_server_env_and_a_reused_server_is_called_out(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, data, environment, pid_file = self.ollama_start_fixture(directory)
            data["hardware_profiles"]["m2-max-32gb"]["providers"]["ollama"] = {
                "model_limits": {"context": 32768, "input": 32768, "output": 4096},
                "server_env": {"OLLAMA_NUM_PARALLEL": "2"},
            }
            config.write_text(json.dumps(data))
            environment["OLLAMA_CONTEXT_LENGTH"] = "262144"               # Umgebung des Nutzers darf die Konfiguration nicht aushebeln
            warning = "Ollama lief schon vor dem Start"
            server_pid = 0

            try:
                first = self.run_launcher(config, "start", extra_environment=environment)
                self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
                server_pid = int(pid_file.read_text())
                recorded = (directory / "serve-env.txt").read_text().splitlines()
                self.assertIn("OLLAMA_CONTEXT_LENGTH=32768", recorded)                            # = model_limits.context
                self.assertNotIn("OLLAMA_CONTEXT_LENGTH=262144", recorded)
                self.assertIn("OLLAMA_NUM_PARALLEL=2", recorded)                                  # server_env schlaegt den Standard (1)
                self.assertIn("OLLAMA_MAX_LOADED_MODELS=1", recorded)
                self.assertTrue(any(line.startswith("OLLAMA_HOST=127.0.0.1:") for line in recorded))
                rendered = json.loads(first.stdout.splitlines()[-1])
                self.assertEqual(rendered["provider"]["ollama"]["models"]["qwen:7b"]["limit"],
                                 {"context": 32768, "input": 32768, "output": 4096})
                self.assertNotIn(warning, first.stdout)
                self.assertNotIn("liegen auf der GPU", first.stdout)                              # die Pruefung gilt nur dem berechneten Kontext

                again = self.run_launcher(config, "start", extra_environment=environment)         # eigener Prozess laeuft: kein Hinweis
                self.assertNotIn(warning, again.stdout)
                pid_file.unlink()                                                                 # jetzt gilt der Server als fremd (z. B. die App)
                reused = self.run_launcher(config, "start", extra_environment=environment)
                self.assertEqual(reused.returncode, 0, reused.stdout + reused.stderr)
                self.assertIn(warning, reused.stdout)
            finally:
                self.stop_started_server(pid_file, server_pid)

    def test_ollama_limits_follow_memory_and_model_without_any_configured_numbers(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, data, environment, pid_file = self.ollama_start_fixture(directory)
            self.assertNotIn("ollama", data["hardware_profiles"]["m2-max-32gb"]["providers"])   # nichts Mac-spezifisches hinterlegt
            environment.pop("OLLAMA_CONTEXT_LENGTH", None)
            # 32 Layer, 8 KV-Koepfe, Head-Dimension 128: 131072 Byte je Token; Modell 4 GB; der Server haelt 65536.
            # Budget = (Speicher * 0,7 - 4 GB) / 131072 Byte, auf 1024 abgerundet; Ausgabe = Kontext / 8 in 1024er-Schritten.
            expected = {8 * 2**30: (14336, 1024),         # startet den Server (Budget < 65536 des Fakes)
                        16 * 2**30: (60416, 7168)}        # laeuft schon, wird nicht neu gestartet

            try:
                for memory, (context, output) in expected.items():
                    with self.subTest(memory_gib=memory // 2**30):
                        environment["LOCAL_DEV_MEMORY_BYTES"] = str(memory)
                        result = self.run_launcher(config, "start", extra_environment=environment)
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                        limit = json.loads(result.stdout.splitlines()[-1])["provider"]["ollama"]["models"]["qwen:7b"]["limit"]
                        self.assertEqual((limit["context"], limit["output"]), (context, output))
                        self.assertNotIn("Ollama lief schon vor dem Start", result.stdout)        # nichts Konfiguriertes, das ignoriert wuerde
                        if memory == 8 * 2**30:
                            self.assertIn("Nur 2.8 von 3.7 GiB liegen auf der GPU", result.stdout)   # Fake meldet size_vram < size
                recorded = (directory / "serve-env.txt").read_text().splitlines()
                self.assertIn("OLLAMA_CONTEXT_LENGTH=14336", recorded)                            # Budget des ersten Laufs (8 GiB), nicht Ollamas Standard
                self.assertIn("OLLAMA_NUM_PARALLEL=1", recorded)
                self.assertIn("OLLAMA_MAX_LOADED_MODELS=1", recorded)
            finally:
                self.stop_started_server(pid_file)

    def test_a_context_the_user_set_is_never_replaced_by_the_memory_budget(self):
        restart = "starte den Server damit neu"
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, data, environment, pid_file = self.ollama_start_fixture(directory)
            environment["LOCAL_DEV_MEMORY_BYTES"] = str(16 * 2**30)
            data["providers"]["ollama"]["server_env"] = {"OLLAMA_CONTEXT_LENGTH": "40960"}
            config.write_text(json.dumps(data))
            try:
                from_server_env = self.run_launcher(config, "start", extra_environment=environment)
                self.assertEqual(from_server_env.returncode, 0, from_server_env.stdout + from_server_env.stderr)
                self.assertNotIn(restart, from_server_env.stdout)
                self.assertIn("OLLAMA_CONTEXT_LENGTH=40960", (directory / "serve-env.txt").read_text().splitlines())
                self.stop_started_server(pid_file)
                pid_file.unlink(missing_ok=True)

                del data["providers"]["ollama"]["server_env"]
                config.write_text(json.dumps(data))
                from_environment = self.run_launcher(config, "start", extra_environment={**environment, "OLLAMA_CONTEXT_LENGTH": "12288"})
                self.assertEqual(from_environment.returncode, 0, from_environment.stdout + from_environment.stderr)
                self.assertNotIn(restart, from_environment.stdout)
                self.assertIn("OLLAMA_CONTEXT_LENGTH=12288", (directory / "serve-env.txt").read_text().splitlines())
            finally:
                self.stop_started_server(pid_file)

    def test_codex_runs_without_connector_tools_and_knows_the_servers_context_limit(self):
        # Ohne das schickte Codex alle ChatGPT-Connectors mit (~325k Token) an einen Server mit 32k Kontext.
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, data, environment, pid_file = self.ollama_start_fixture(directory)
            codex = directory / "codex"
            codex.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            codex.chmod(0o755)
            data["frameworks"]["codex"]["command"] = str(codex)
            config.write_text(json.dumps(data))
            environment.update(LOCAL_DEV_FRAMEWORK="codex", LOCAL_DEV_MEMORY_BYTES=str(16 * 2**30))   # 16 GiB: Kontext 60416
            try:
                result = self.run_launcher(config, "start", extra_environment=environment)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                arguments = result.stdout.splitlines()
                for expected in ("--oss", "features.apps=false", "model_context_window=60416", "model_auto_compact_token_limit=48332"):
                    self.assertIn(expected, arguments)
            finally:
                self.stop_started_server(pid_file)

    def open_target_environment(self, directory: Path, launcher_lines: str):
        """Ollama-Start mit einer unechten Basis-App, die ihre Aufrufe aufzeichnet (`--list-paths` kennt `demo`)."""
        config, data, environment, pid_file = self.ollama_start_fixture(directory)
        calls = directory / "app-calls.txt"
        app = directory / "fake-app"
        app.write_text(f'#!/bin/sh\n[ "$1" = --list-paths ] && {{ {launcher_lines}; exit 0; }}\nprintf "%s\\n" "$*" >> "{calls}"\n')
        app.chmod(0o755)
        environment.update({"LOCAL_DEV_WORKSPACE_LAUNCHER": str(app), "TERM_PROGRAM": "test-terminal"})
        return config, environment, pid_file, calls

    def test_local_dev_opens_in_vscode_through_the_base_app_when_chosen(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, environment, pid_file, calls = self.open_target_environment(
                directory, f'printf "demo\\t%s\\n" "{directory}/repo"')
            environment["LOCAL_DEV_OPEN_IN"] = "vscode"
            try:
                result = self.run_launcher(config, "start", extra_environment=environment)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(calls.read_text().strip(), "--project demo --local-dev ollama qwen:7b opencode")
                self.assertNotIn("OPENCODE", result.stdout)                                      # die CLI startet erst im Terminal des VS-Code-Fensters
                self.assertFalse((directory / "serve-env.txt").exists())                         # und Ollama ebenfalls erst dort
                self.assertFalse(pid_file.exists())
            finally:
                self.stop_started_server(pid_file)

    def test_local_dev_stays_in_the_terminal_when_the_repository_is_unknown_or_vscode_is_the_current_terminal(self):
        for label, known, extra in (("unknown repository", False, {}), ("already inside VS Code", True, {"TERM_PROGRAM": "vscode"})):
            with self.subTest(label), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp)
                listing = f'printf "demo\\t%s\\n" "{directory}/repo"' if known else "true"
                config, environment, pid_file, calls = self.open_target_environment(directory, listing)
                environment.update({"LOCAL_DEV_OPEN_IN": "vscode", **extra})
                try:
                    result = self.run_launcher(config, "start", extra_environment=environment)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertFalse(calls.exists())                                             # die Basis-App wurde nicht zum Oeffnen aufgerufen
                    self.assertIn('"model":"ollama/qwen:7b"', result.stdout)                      # die CLI lief im aktuellen Terminal
                    self.assertEqual("kein bekanntes Projekt" in result.stdout, not known)
                finally:
                    self.stop_started_server(pid_file)

    def test_start_asks_where_to_open_and_remembers_the_answer(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, environment, pid_file, calls = self.open_target_environment(
                directory, f'printf "demo\\t%s\\n" "{directory}/repo"')
            fake_osascript = directory / "fake-osascript"
            fake_osascript.write_text('#!/bin/sh\n/bin/cat >/dev/null\nprintf "%s\\n" "$*" >> "$ASKED"\nprintf "%s\\n" "$FAKE_ANSWER"\n')
            fake_osascript.chmod(0o755)
            environment.pop("LOCAL_DEV_MODEL")                                                   # sonst waeren alle Antworten vorgegeben: keine Frage
            environment.update({"LOCAL_DEV_OSASCRIPT_BIN": str(fake_osascript), "ASKED": str(directory / "asked.txt")})
            remembered = directory / "state" / "open-in.txt"
            try:
                environment["FAKE_ANSWER"] = "VS Code"
                result = self.run_launcher(config, "start", extra_environment=environment)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("Wo soll Local Dev geoeffnet werden?", (directory / "asked.txt").read_text())
                self.assertIn("--project demo --local-dev ollama qwen:7b opencode", calls.read_text())
                self.assertEqual(remembered.read_text().strip(), "vscode")

                calls.unlink()
                environment["FAKE_ANSWER"] = "Dieses Terminal"
                result = self.run_launcher(config, "start", extra_environment=environment)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse(calls.exists())
                self.assertIn('"model":"ollama/qwen:7b"', result.stdout)
                self.assertEqual(remembered.read_text().strip(), "terminal")
            finally:
                self.stop_started_server(pid_file)

    def open_windows_environment(self, directory: Path, answer: str):
        """Wie `open_target_environment`, mit Dialog, drei gemeldeten Fenstern (frisch, veraltet, beendet) und aufgezeichneten Aufrufen."""
        config, environment, pid_file, calls = self.open_target_environment(directory, f'printf "demo\\t%s\\n" "{directory}/repo"')
        fake_osascript = directory / "fake-osascript"
        fake_osascript.write_text('#!/bin/sh\n/bin/cat >/dev/null\nprintf "%s\\n" "$*" >> "$ASKED"\nprintf "%s\\n" "$FAKE_ANSWER"\n')
        fake_osascript.chmod(0o755)
        fake_open = directory / "fake-open"
        fake_open.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{directory}/open-calls.txt"\n')
        fake_open.chmod(0o755)
        windows = directory / "windows"
        windows.mkdir()
        environment.pop("LOCAL_DEV_MODEL")                                                       # sonst waeren alle Antworten vorgegeben: keine Frage
        environment.update({"LOCAL_DEV_OSASCRIPT_BIN": str(fake_osascript), "LOCAL_DEV_OPEN_BIN": str(fake_open),
                            "ASKED": str(directory / "asked.txt"), "FAKE_ANSWER": answer, "VIBECODE_WINDOWS_DIR": str(windows),
                            "LOCAL_DEV_WINDOW_WAIT_SECONDS": "2"})
        sleeper = subprocess.Popen(["sleep", "60"])
        finished = subprocess.Popen(["true"])
        finished.wait()
        now = int(time.time() * 1000)
        entry = {"name": "Vibe-Session (Workspace)", "folders": [str((directory / "repo").resolve())],
                 "workspaceFile": "/Users/example/.vibe-workspaces/Vibe-Session.code-workspace", "app": "/Applications/Example Code.app"}
        for pid, at, folders in ((os.getpid(), now, entry["folders"]), (sleeper.pid, now - 600000, ["/Users/example/stale"]),
                                 (finished.pid, now, ["/Users/example/gone"])):
            (windows / f"{pid}.json").write_text(json.dumps({**entry, "pid": pid, "at": at, "folders": folders}))
        self.addCleanup(lambda: (sleeper.kill(), sleeper.wait()))
        return config, environment, pid_file, calls, windows

    @staticmethod
    def answer_window(windows: Path, outcome: str = "", message: str = ""):
        """Spielt die Erweiterung: nimmt den Auftrag per rename an und antwortet (ohne `outcome` bleibt die Antwort aus)."""
        taken = []
        def run():
            request, deadline = windows / f"{os.getpid()}.request.json", time.time() + 10
            while time.time() < deadline:
                try:
                    request.rename(windows / f"{os.getpid()}.taken.json")
                except FileNotFoundError:
                    time.sleep(0.05)
                    continue
                data = json.loads((windows / f"{os.getpid()}.taken.json").read_text())
                (windows / f"{os.getpid()}.taken.json").unlink()
                taken.append(data)
                if outcome:
                    (windows / f"{os.getpid()}.result.json").write_text(json.dumps({"id": data["id"], "outcome": outcome, "message": message}))
                return
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread, taken

    def test_start_offers_open_windows_and_sends_the_request_to_the_chosen_one(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, environment, pid_file, calls, windows = self.open_windows_environment(directory, "Fenster: repo")
            thread, taken = self.answer_window(windows, "started")
            try:
                result = self.run_launcher(config, "start", extra_environment=environment)
                thread.join(5)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                asked = (directory / "asked.txt").read_text()
                # Nur das frische Fenster eines lebenden Prozesses, vorausgewaehlt weil es das Repository enthaelt.
                self.assertIn("werden? Fenster: repo Fenster: repo Neues VS-Code-Fenster Dieses Terminal", asked)
                self.assertEqual(len(taken), 1)
                self.assertEqual({key: taken[0][key] for key in ("provider", "model", "framework")},
                                 {"provider": "ollama", "model": "qwen:7b", "framework": "opencode"})
                self.assertEqual(taken[0]["repository"], str((directory / "repo").resolve()))
                self.assertEqual(taken[0]["script"], str(LAUNCHER))
                self.assertEqual(sorted(taken[0]), ["at", "framework", "id", "model", "provider", "repository", "script"])    # nur Daten, kein Befehl
                self.assertEqual((directory / "open-calls.txt").read_text().strip(),
                                 "-a /Applications/Example Code.app /Users/example/.vibe-workspaces/Vibe-Session.code-workspace")
                self.assertFalse(calls.exists())                                                  # kein neues Fenster
                self.assertNotIn("OPENCODE", result.stdout)                                       # die CLI startet erst im Terminal des Fensters
                self.assertEqual((directory / "state" / "open-in.txt").read_text().strip(), "vscode")
            finally:
                self.stop_started_server(pid_file)

    def test_a_window_that_does_not_answer_is_cancelled_and_a_new_window_opens_instead(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, environment, pid_file, calls, windows = self.open_windows_environment(directory, "Fenster: repo")
            try:
                result = self.run_launcher(config, "start", extra_environment=environment)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("nicht geantwortet", result.stdout + result.stderr)
                self.assertEqual(sorted(path.name for path in windows.iterdir() if "request" in path.name), [])    # zurueckgezogen, nichts bleibt liegen
                self.assertEqual(calls.read_text().strip(), "--project demo --local-dev ollama qwen:7b opencode")
            finally:
                self.stop_started_server(pid_file)

    def test_a_window_that_refuses_falls_back_to_a_new_window_and_one_that_took_it_is_not_started_twice(self):
        for label, outcome, message, fallback in (("refused", "error", "Das Repository fehlt.", True), ("taken without an answer", "", "", False)):
            with self.subTest(label), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp)
                config, environment, pid_file, calls, windows = self.open_windows_environment(directory, "Fenster: repo")
                thread, taken = self.answer_window(windows, outcome, message)
                try:
                    result = self.run_launcher(config, "start", extra_environment=environment)
                    thread.join(5)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(len(taken), 1)
                    if fallback:
                        self.assertIn(message, result.stdout + result.stderr)
                        self.assertEqual(calls.read_text().strip(), "--project demo --local-dev ollama qwen:7b opencode")
                    else:
                        self.assertIn("angenommen", result.stdout + result.stderr)
                        self.assertFalse(calls.exists())
                        self.assertNotIn("OPENCODE", result.stdout)
                finally:
                    self.stop_started_server(pid_file)

    def test_without_open_windows_the_dialog_keeps_its_two_choices(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, environment, pid_file, calls, windows = self.open_windows_environment(directory, "VS Code")
            for entry in windows.glob("*.json"):
                entry.unlink()
            try:
                result = self.run_launcher(config, "start", extra_environment=environment)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("werden? VS Code VS Code Dieses Terminal", (directory / "asked.txt").read_text())
                self.assertEqual(calls.read_text().strip(), "--project demo --local-dev ollama qwen:7b opencode")
            finally:
                self.stop_started_server(pid_file)

    def test_ollama_server_env_rejects_foreign_names_and_values(self):
        with tempfile.TemporaryDirectory() as temp:
            config, data, environment, _ = self.ollama_start_fixture(Path(temp))
            for bad in ({"PATH": "/tmp"}, {"OLLAMA_NUM_PARALLEL": 1}, {"OLLAMA_NUM_PARALLEL": "1\nDYLD_X=1"}):
                with self.subTest(server_env=bad):
                    data["hardware_profiles"]["m2-max-32gb"]["providers"]["ollama"] = {"server_env": bad}
                    config.write_text(json.dumps(data))
                    result = self.run_launcher(config, "--render-opencode-config", extra_environment=environment)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Ungueltige Konfiguration", result.stderr + result.stdout)

    def test_ollama_without_models_stops_before_starting_a_download(self):
        with tempfile.TemporaryDirectory() as temp:
            config, environment = self.options_fixture(Path(temp))
            environment.update(OLLAMA_MODELS=str(Path(temp) / "empty"), LOCAL_DEV_PROVIDER="ollama",
                               LOCAL_DEV_REPOSITORY_PATH=temp, LOCAL_DEV_MODEL="", LOCAL_DEV_FRAMEWORK="opencode",
                               LOCAL_DEV_OSASCRIPT_BIN="/definitely/missing/osascript")
            result = self.run_launcher(config, "start", extra_environment=environment)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Modell laden", result.stderr)
            self.assertNotIn("deepseek-coder", result.stdout)
            self.assertNotIn("Modell:  ·", result.stdout)

    def test_magnitude_lists_downloaded_models_offline_and_loads_a_missing_one_before_the_cli_starts(self):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            home, log, loaded = directory / "home", directory / "calls.log", directory / "loaded"
            here = "hf:example/here-GGUF/here.gguf"
            missing = "hf:example/missing-GGUF/missing.gguf"
            weights = home / ".magnitude/models/hub/models--example--here-GGUF/snapshots/abc/here.gguf"
            weights.parent.mkdir(parents=True)
            weights.write_text("x")
            fake = home / ".magnitude/bin/magnitude"
            fake.parent.mkdir(parents=True)
            fake.write_text(f"""#!{sys.executable}
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
MISSING, LOADED = {missing!r}, {str(loaded)!r}
open({str(log)!r}, "a").write(" ".join(sys.argv[1:]) + "\\n")
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        data = [{{"id": MISSING, "context_length": 1048576}}] if os.path.exists(LOADED) else []
        body = json.dumps({{"data": data}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass
if sys.argv[1] == "serve":
    HTTPServer(("127.0.0.1", {port}), Handler).serve_forever()
elif sys.argv[2] == "pull":
    open(LOADED, "w").close()
    print(json.dumps({{"_tag": "Model", "modelId": MISSING}}))
else:
    print(json.dumps({{"models": [{{"modelId": MISSING, "acquisitionState": {{"_tag": "Installed"}}}}]}}))
""")
            fake.chmod(0o755)
            data = json.loads(EXAMPLE.read_text())
            profile = data["providers"]["magnitude"]
            profile.update(port=port, base_url=f"http://127.0.0.1:{port}/inference/v1", health_url=f"http://127.0.0.1:{port}/health")
            data["providers"] = {"magnitude": profile}
            data.update(provider="magnitude", model=missing, framework="codex")
            data["frameworks"]["codex"]["command"] = "/bin/echo"
            config = directory / "local-ai.json"
            config.write_text(json.dumps(data))
            environment = {"HOME": str(home), "LOCAL_DEV_PROVIDER": "magnitude", "LOCAL_DEV_MODEL": missing, "LOCAL_DEV_FRAMEWORK": "codex",
                           "LOCAL_DEV_REPOSITORY_PATH": temp, "LOCAL_DEV_OSASCRIPT_BIN": "/definitely/missing/osascript",
                           "LOCAL_DEV_MEMORY_BYTES": str(32 * 1024 ** 3)}
            try:
                options = self.run_launcher(config, "--options", extra_environment=environment)
                self.assertEqual({line.split("\t")[2] for line in options.stdout.splitlines()}, {here}, options.stderr)
                self.assertFalse(log.exists())                                                  # auflisten startet Magnitude nie

                started = self.run_launcher(config, "--start", extra_environment=environment)
                self.assertEqual(started.returncode, 0, started.stderr)
                self.assertIn(f"--model {missing}", started.stdout)
                # /models nennt das Modellmaximum; das Limit richtet sich nach dem Arbeitsspeicher, damit Codex rechtzeitig kompaktiert
                self.assertIn("model_context_window=40960", started.stdout)
                self.assertIn("model_auto_compact_token_limit=32768", started.stdout)
                self.assertIn(f"models pull {missing} --json", log.read_text())

                log.unlink()
                again = self.run_launcher(config, "--start", extra_environment=environment)
                self.assertEqual(again.returncode, 0, again.stderr)
                self.assertFalse(log.exists())                                                  # laeuft und Modell da: weder serve noch pull

                small = self.run_launcher(config, "--start", extra_environment=dict(environment, LOCAL_DEV_MEMORY_BYTES=str(8 * 1024 ** 3)))
                self.assertIn("model_context_window=32768", small.stdout, small.stderr)         # Untergrenze
                data["providers"]["magnitude"]["model_limits"] = {"context": 100000}
                config.write_text(json.dumps(data))
                explicit = self.run_launcher(config, "--start", extra_environment=environment)
                self.assertIn("model_context_window=100000", explicit.stdout, explicit.stderr)  # ein gesetzter Wert gewinnt
            finally:
                stopped = self.run_launcher(config, "--stop", extra_environment=environment)
            self.assertIn("wurde gestoppt", stopped.stdout)

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_start_shows_memory_and_closes_the_chosen_app_until_the_stop(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, data, environment, pid_file = self.ollama_start_fixture(directory)
            data["memory_management"] = {"enabled": True, "close_apps_on_start": [], "restore_apps_on_stop": True}
            config.write_text(json.dumps(data))
            calls, closed, opened = directory / "memory.txt", directory / "closed", directory / "opened.txt"
            tools = directory / ".local/bin"                                                    # der Launcher sucht zuerst unter HOME
            tools.mkdir(parents=True)
            # memory.py antwortet hier fest: erst eine App, beim zweiten Fragen "Weiter".
            (tools / "python3").write_text(f"""#!/bin/sh
case "$1" in */memory.py) ;; *) exec "{sys.executable}" "$@" ;; esac
echo "$*" >> "{calls}"
[ -e "{closed}" ] || printf 'app\\tDemo App\\nagain\\n'
""")
            fake_osascript, fake_open = directory / "fake-osascript", directory / "fake-open"
            fake_osascript.write_text(f"""#!/bin/sh
script=$(cat)
case "$*" in *snapshot*) echo '[]'; exit ;; esac
case "$script" in
  *quit-requested*) touch "{closed}"; echo quit-requested ;;
  *) [ -e "{closed}" ] && echo stopped || echo running ;;
esac
""")
            fake_open.write_text(f'#!/bin/sh\necho "$*" >> "{opened}"\n')
            for tool in (tools / "python3", fake_osascript, fake_open):
                tool.chmod(0o755)
            environment = dict(environment, LOCAL_DEV_OSASCRIPT_BIN=str(fake_osascript), LOCAL_DEV_OPEN_BIN=str(fake_open),
                               LOCAL_DEV_MANAGE_APPS="1", LOCAL_DEV_OPEN_IN="terminal", HOME=str(directory))
            try:
                started = self.run_launcher(config, "start", extra_environment=environment)
                self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
                self.assertIn("Demo App wurde fuer mehr freien Arbeitsspeicher geschlossen", started.stdout)
                first, second = calls.read_text().splitlines()                                  # nach dem Beenden noch einmal mit neuen Werten
                self.assertIn("offer --provider ollama --model", first)
                self.assertRegex(first, r"--limit \d+ --token-bytes \d+")
                self.assertRegex(first, r"--server \d+")
                self.assertFalse(opened.exists())
                stopped = self.run_launcher(config, "--stop", extra_environment=environment)
                self.assertIn("Demo App wurde wieder geoeffnet", stopped.stdout, stopped.stderr)
                self.assertIn("-a Demo App", opened.read_text())
            finally:
                self.stop_started_server(pid_file)

    def runtime_fixture(self, directory: Path, provider: str, model: str):
        """Example profile of one runtime on a free port, `echo` as Codex, and no real program of this Mac in sight."""
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        data = json.loads(EXAMPLE.read_text())
        profile = data["providers"][provider]
        profile["port"] = port
        if "base_url" in profile:
            profile["base_url"] = f"http://127.0.0.1:{port}/v1"
        data["providers"] = {provider: profile}
        data.update(provider=provider, model=model, framework="codex")
        data["frameworks"]["codex"]["command"] = "/bin/echo"
        config = directory / "local-ai.json"
        config.write_text(json.dumps(data))
        environment = {"HOME": str(directory / "home"), "LOCAL_DEV_SYSTEM_ROOT": str(directory / "system"), "HF_HOME": str(directory / "hf"),
                       "LOCAL_DEV_PROVIDER": provider, "LOCAL_DEV_MODEL": model, "LOCAL_DEV_FRAMEWORK": "codex",
                       "LOCAL_DEV_REPOSITORY_PATH": str(directory), "LOCAL_DEV_OSASCRIPT_BIN": "/definitely/missing/osascript"}
        return config, environment

    @unittest.skipUnless(shutil.which("lsof"), "lsof required")
    def test_vllm_completes_a_partial_download_once_and_gets_the_parser_the_model_needs(self):
        model = "example/tiny-4bit"
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, environment = self.runtime_fixture(directory, "vllm", model)
            log, snapshot = directory / "calls.log", directory / "hf/hub/models--example--tiny-4bit/snapshots/abc"
            binary = directory / "home/.venv-vllm-metal/bin/vllm"
            binary.parent.mkdir(parents=True)
            binary.write_text(f"""#!{sys.executable}
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
open({str(log)!r}, "a").write(" ".join(sys.argv[1:]) + "\\n")
option = lambda name: sys.argv[sys.argv.index(name) + 1]
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({{"data": [{{"id": option("--model"), "max_model_len": 65536}}]}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass
HTTPServer(("127.0.0.1", int(option("--port"))), Handler).serve_forever()
""")
            python = binary.with_name("python")
            python.write_text(f"""#!/bin/sh
echo "download $4" >> '{log}'
touch '{snapshot}/model-00002-of-00002.safetensors'
echo '<tool_call><function=name></think>' > '{snapshot}/chat_template.jinja'
""")
            for path in (binary, python):
                path.chmod(0o755)
            empty = self.run_launcher(config, "--start", extra_environment=dict(environment, LOCAL_DEV_MODEL=""))
            self.assertIn("Noch kein Modell für 'vllm' geladen", empty.stderr)
            for path, text in ((snapshot / "config.json", "{}"), (snapshot / "model-00001-of-00002.safetensors", ""),          # abgebrochener Download
                               (snapshot / "model.safetensors.index.json", json.dumps({"weight_map": {"a": "model-00001-of-00002.safetensors", "b": "model-00002-of-00002.safetensors"}})),
                               (snapshot.parents[1] / "blobs/0000.deadbeef.incomplete", "")):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
            try:
                started = self.run_launcher(config, "--start", extra_environment=environment)
                self.assertEqual(started.returncode, 0, started.stderr)
                self.assertIn("model_context_window=65536", started.stdout)                     # aus max_model_len, nicht konfiguriert
                download, serve = log.read_text().splitlines()
                self.assertEqual(download, f"download {model}")
                self.assertTrue(serve.startswith("serve "), serve)
                self.assertIn("--enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3 --model " + model, serve)
                options = self.run_launcher(config, "--options", extra_environment=environment)
                self.assertEqual({line.split("\t")[2] for line in options.stdout.splitlines()}, {model}, options.stderr)
                self.run_launcher(config, "--stop", extra_environment=environment)
                again = self.run_launcher(config, "--start", extra_environment=environment)
                self.assertEqual(again.returncode, 0, again.stderr)
                self.assertEqual(log.read_text().count("download"), 1)                          # die alte Teildatei löst keinen neuen aus
            finally:
                stopped = self.run_launcher(config, "--stop", extra_environment=environment)
            self.assertIn("wurde gestoppt", stopped.stdout)

    def test_vllm_parsers_follow_the_chat_template(self):
        function = re.search(r"^vllm_parser_args\(\) \{\n.*?^\}\n", LAUNCHER.read_text(), re.MULTILINE | re.DOTALL).group()
        auto = ["--enable-auto-tool-choice", "--tool-call-parser"]
        for template, expected in (("<tool_call><function=x> </think>", [*auto, "qwen3_coder", "--reasoning-parser", "qwen3"]),
                                   ('<tool_call>{"name": x}</tool_call>', [*auto, "hermes"]),
                                   ("<tool_call>name<arg_key>", []), ("nothing about tools </think>", [])):
            for name, text in (("chat_template.jinja", template), ("tokenizer_config.json", json.dumps({"chat_template": template, "added": "<function="}))):
                with self.subTest(template=template, file=name), tempfile.TemporaryDirectory() as folder:
                    Path(folder, name).write_text(text)
                    result = subprocess.run(["zsh", "-c", function + 'expand_home() { print -r -- "$1" }; JQ_BIN=jq; MODEL=$1; vllm_parser_args', "zsh", folder],
                                            capture_output=True, text=True, timeout=10)
                    self.assertEqual((result.stdout.split(), result.stderr), (expected, ""))

    def test_lm_studio_session_loads_its_model_with_the_agents_context_and_closes_what_it_opened(self):
        from tests.test_local_hosts import FAKE_LMS
        model = "example/tiny-GGUF/tiny.gguf"
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config, environment = self.runtime_fixture(directory, "lmstudio", model)
            environment["FAKE_LOG"] = str(directory / "calls.log")
            state, studio = directory / "lms.json", directory / "home/.lmstudio"
            weights = studio / "models" / model
            for folder in (studio / "bin", studio / "llmster", weights.parent):
                folder.mkdir(parents=True)
            weights.write_text("x")
            (studio / "bin/lms").write_text(FAKE_LMS)
            (studio / "bin/lms").chmod(0o755)
            options = self.run_launcher(config, "--options", extra_environment=environment)
            self.assertEqual({line.split("\t")[2] for line in options.stdout.splitlines()}, {model}, options.stderr)
            self.assertFalse(state.exists())                                                    # auflisten oeffnet LM Studio nie
            try:
                started = self.run_launcher(config, "--start", extra_environment=environment)
                self.assertEqual(started.returncode, 0, started.stderr)
                self.assertIn(f"--model {model}", started.stdout)
                self.assertIn("model_context_window=32768", started.stdout)
                self.assertEqual([entry["identifier"] for entry in json.loads(state.read_text())["loaded"]], [model])
            finally:
                stopped = self.run_launcher(config, "--stop", extra_environment=environment)
            self.assertIn("wurde gestoppt", stopped.stdout)
            self.assertEqual(json.loads(state.read_text()), {"running": False, "server": 0, "loaded": []})

            unknown = dict(environment, LOCAL_DEV_MODEL="example/unknown")
            failed = self.run_launcher(config, "--start", extra_environment=unknown)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("konnte das Modell nicht laden", failed.stderr)
            self.assertFalse(json.loads(state.read_text())["running"])                          # kein Server bleibt zurueck

    @unittest.skipUnless(shutil.which("lsof"), "lsof required")
    def test_running_answers_silently_with_exit_0_when_the_provider_runs_and_10_when_it_does_not(self):
        class Healthy(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, format, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Healthy)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as temp:
                free = socket.socket()
                free.bind(("127.0.0.1", 0))
                closed_port = free.getsockname()[1]
                free.close()
                for port, expected in ((server.server_port, 0), (closed_port, 10)):
                    config = self.write_config(Path(temp), lambda data: data["providers"]["mlx"].update(port=port))
                    result = self.run_launcher(config, "--running")
                    self.assertEqual((result.returncode, result.stdout), (expected, ""), result.stderr)
        finally:
            server.shutdown()
            server.server_close()

    def test_mlx_readiness_rejects_wrong_server_runtime(self):
        class ModelHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/health":
                    body = b'{"status":"ok"}'
                elif self.path == "/v1/models":
                    body = b'{"data":[{"id":"XHToken/Spark-X2.5-4B"}]}'
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as temp:
                def point_to_wrong_runtime(data):
                    provider = data["providers"]["mlx"]
                    provider["port"] = server.server_port
                    provider["server_command"] = "expected-spark-wrapper"

                config = self.write_config(Path(temp), point_to_wrong_runtime)

                result = self.run_launcher(config, "--status")

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Providerprozess passen nicht", result.stdout)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    # @unittest.skipUnless(shutil.which("lsof"), "lsof required")
    # def test_spark_mlx_readiness_with_spark_model(self):
    #     class ModelHandler(BaseHTTPRequestHandler):
    #         def do_GET(self):
    #             if self.path == "/health":
    #                 body = b'{"status":"ok"}'
    #             elif self.path == "/v1/models":
    #                 body = b'{"data":[{"id":"Spark-X2.5-4B"}]}'
    #             else:
    #                 self.send_error(404)
    #                 return
    #             self.send_response(200)
    #             self.send_header("Content-Type", "application/json")
    #             self.send_header("Content-Length", str(len(body)))
    #             self.end_headers()
    #             self.wfile.write(body)
    #
    #         def log_message(self, format, *args):
    #             pass
    #
    #     server = ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler)
    #     thread = threading.Thread(target=server.serve_forever, daemon=True)
    #     thread.start()
    #     try:
    #         with tempfile.TemporaryDirectory() as temp:
    #             def point_to_spark_mlx(data):
    #                 provider = data["providers"]["mlx"]
    #                 provider["port"] = server.server_port
    #                 provider["server_command"] = "spark-mlx-wrapper"
    #                 data["model"] = "mlx-community/Spark-X2.5-4B"
    #
    #             config = self.write_config(Path(temp), point_to_spark_mlx)
    #
    #             result = self.run_launcher(config, "--status")
    #
    #             self.assertEqual(result.returncode, 0, result.stderr)
    #             self.assertIn("Providerprozess passen nicht", result.stdout)
    #     finally:
    #         server.shutdown()
    #         server.server_close()
    #         thread.join(timeout=2)

    def test_setup_keeps_profiles_dynamic_and_accepts_free_model(self):
        with tempfile.TemporaryDirectory() as temp:
            config = self.write_config(Path(temp))

            result = self.run_launcher(
                config,
                "--setup",
                input_text="\n\nmlx-community/gemma-example-4bit\n",
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            saved = json.loads(config.read_text())
            self.assertEqual(saved["provider"], "mlx")
            self.assertEqual(saved["framework"], "opencode")
            self.assertEqual(saved["model"], "mlx-community/gemma-example-4bit")
            self.assertEqual(
                saved["providers"]["mlx"]["default_model"],
                "mlx-community/gemma-example-4bit",
            )

    def test_setup_can_configure_apps_to_close(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config = self.write_config(directory)
            fake_osascript = directory / "fake-osascript"
            fake_osascript.write_text(
                "#!/bin/sh\n/bin/cat >/dev/null\nprintf '%s\\n' "
                "\"$FAKE_APP_SETTINGS\"\n"
            )
            fake_osascript.chmod(0o755)

            result = self.run_launcher(
                config,
                "--setup",
                input_text="\n\n\n",
                extra_environment={
                    "LOCAL_DEV_CONFIGURE_APPS": "1",
                    "LOCAL_DEV_OSASCRIPT_BIN": str(fake_osascript),
                    "FAKE_APP_SETTINGS": json.dumps(
                        {"enabled": True, "apps": ["Spotify", "Mail", "Notion"]}
                    ),
                },
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            saved = json.loads(config.read_text())
            self.assertTrue(saved["memory_management"]["enabled"])
            self.assertEqual(
                saved["memory_management"]["close_apps_on_start"],
                ["Spotify", "Mail", "Notion"],
            )

    def test_switching_provider_uses_its_configured_default_model(self):
        with tempfile.TemporaryDirectory() as temp:
            config = self.write_config(Path(temp))

            result = self.run_launcher(
                config,
                "--setup",
                input_text="5\n\n\n",
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            saved = json.loads(config.read_text())
            self.assertEqual(saved["provider"], "ollama")
            self.assertEqual(saved["model"], "deepseek-coder:6.7b")
            self.assertEqual(saved["framework"], "opencode")

    def test_setup_never_offers_the_model_of_the_previous_provider(self):
        with tempfile.TemporaryDirectory() as temp:
            def unreachable_magnitude(data):      # a Magnitude running on this Mac would name its own model
                data["providers"]["magnitude"].update(base_url="http://127.0.0.1:9/v1", health_url="http://127.0.0.1:9/health")

            config = self.write_config(Path(temp), unreachable_magnitude)
            before = config.read_text()

            result = self.run_launcher(config, "--setup", input_text="2\n\n\n", extra_environment={"HOME": temp})      # Magnitude, ohne Modell

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Modell-ID darf nicht leer sein", result.stderr)
            self.assertEqual(config.read_text(), before)

    def test_claude_rejects_openai_chat_source_without_rewriting_config(self):
        with tempfile.TemporaryDirectory() as temp:
            def select_claude(data):
                data["framework"] = "claude"

            config = self.write_config(Path(temp), select_claude)
            before = config.read_text()

            result = self.run_launcher(config, "--check")

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Anthropic-kompatible API", result.stderr)
            self.assertEqual(config.read_text(), before)

    @unittest.skipUnless(shutil.which("codex") and shutil.which("ollama"), "Codex and Ollama required")
    def test_codex_accepts_ollama_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            def select_codex_ollama(data):
                data["provider"] = "ollama"
                data["model"] = data["providers"]["ollama"]["default_model"]
                data["framework"] = "codex"
                self.machine_independent(data)

            config = self.write_config(Path(temp), select_codex_ollama)

            result = self.run_launcher(config, "--check")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Framework-Befehl gefunden", result.stdout)

    @unittest.skipUnless(shutil.which("claude"), "Claude Code required")
    def test_claude_accepts_anthropic_compatible_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            def add_gateway(data):
                data["providers"]["gateway"] = {
                    "type": "openai-compatible",
                    "protocol": "anthropic",
                    "provider_id": "gateway",
                    "name": "Anthropic Gateway",
                    "default_model": "local-model",
                    "base_url": "http://127.0.0.1:9000",
                    "health_url": "http://127.0.0.1:9000/health",
                    "start_command": [],
                }
                data["provider"] = "gateway"
                data["model"] = "local-model"
                data["framework"] = "claude"
                self.machine_independent(data)

            config = self.write_config(Path(temp), add_gateway)

            result = self.run_launcher(config, "--check")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Framework-Befehl gefunden", result.stdout)

    def discovered_repository_fixture(self, directory: Path):
        """projects.tsv kennt nur `Saved`; die unechte Basis-App kennt zusaetzlich `Found` (Suchordner) und doppelt `Saved`."""
        for name in ("saved", "found"):
            (directory / name).mkdir()
        projects_file = directory / "projects.tsv"
        projects_file.write_text(f"Saved\t{directory}/saved\n")
        app = directory / "fake-app"
        app.write_text(f'#!/bin/sh\n[ "$1" = --list-paths ] && printf "Found\\t%s\\nSaved\\t%s\\n" "{directory}/found" "{directory}/saved"\n')
        app.chmod(0o755)

        def enable(data):
            data["repository_selection"].update(enabled=True, projects_file=str(projects_file), remember_last=False)

        return enable, {"LOCAL_DEV_WORKSPACE_LAUNCHER": str(app)}

    def test_repository_check_counts_saved_and_discovered_repositories_once(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            enable, environment = self.discovered_repository_fixture(directory)

            def add_gateway(data):
                self.machine_independent(data)
                enable(data)

            config = self.write_config(directory, add_gateway)
            result = self.run_launcher(config, "--check", extra_environment=environment)
            self.assertIn("2 Repositories fuer den Startdialog gefunden", result.stdout)

    def test_repository_dialog_offers_repositories_the_base_app_discovers_not_only_projects_tsv(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            enable, environment = self.discovered_repository_fixture(directory)
            config, data, start_environment, pid_file = self.ollama_start_fixture(directory)
            enable(data)
            config.write_text(json.dumps(data))
            dialog_arguments = directory / "dialog-arguments.txt"
            fake_osascript = directory / "fake-osascript"
            fake_osascript.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >> "{dialog_arguments}"\ncase "$*" in *Saved*) printf "Found\\n";; *) printf "VS Code\\n";; esac\n')
            fake_osascript.chmod(0o755)
            start_environment.pop("LOCAL_DEV_REPOSITORY_PATH")
            start_environment.update(environment, LOCAL_DEV_OSASCRIPT_BIN=str(fake_osascript))
            try:
                result = self.run_launcher(config, "start", extra_environment=start_environment)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                offered = dialog_arguments.read_text().splitlines()
                self.assertEqual(offered.count("Found"), 1)                                     # aus der Basis-App, nicht aus projects.tsv
                self.assertEqual(offered.count("Saved"), 1)                                     # in beiden Quellen, aber nur einmal angeboten
            finally:
                self.stop_started_server(pid_file)

    def test_custom_source_starts_and_exports_session_environment(self):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]

        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            selected_repository = directory / "selected-repository"
            selected_repository.mkdir()
            selected_repository_real = selected_repository.resolve()
            projects_file = directory / "projects.tsv"
            projects_file.write_text(
                f"Selected Repository\t{selected_repository}\n"
            )
            fake_osascript = directory / "fake-osascript"
            fake_osascript.write_text(
                """#!/bin/sh
script_body=$(/bin/cat)
if printf '%s' "$*" | /usr/bin/grep -q 'Wo soll Local Dev'; then printf 'Dieses Terminal\n'; exit 0; fi
if printf '%s' "$*" | /usr/bin/grep -q 'Welches AI-Hosting'; then
    printf 'test-api-alt\n'
elif printf '%s' "$*" | /usr/bin/grep -q 'Welche CLI'; then
    printf 'alternate-client\n'
else
    printf '%s\n' "$FAKE_REPOSITORY_NAME"
fi
"""
            )
            fake_osascript.chmod(0o755)
            config_data = {
                "config_version": 2,
                "provider": "test-api",
                "model": "vendor/qwen-test",
                "framework": "test-client",
                "start_timeout_seconds": 8,
                "repository_selection": {
                    "enabled": True,
                    "projects_file": str(projects_file),
                    "remember_last": True,
                },
                "providers": {
                    "test-api": {
                        "type": "openai-compatible",
                        "protocol": "openai-chat",
                        "provider_id": "test",
                        "name": "Test API",
                        "default_model": "vendor/qwen-test",
                        "base_url": f"http://127.0.0.1:{port}/v1",
                        "health_url": f"http://127.0.0.1:{port}/",
                        "start_command": [
                            sys.executable,
                            "-m",
                            "http.server",
                            str(port),
                            "--bind",
                            "127.0.0.1",
                        ],
                    },
                    "test-api-alt": {
                        "type": "openai-compatible",
                        "protocol": "openai-chat",
                        "provider_id": "test_alt",
                        "name": "Alternate Test API",
                        "default_model": "vendor/qwen-test",
                        "base_url": f"http://127.0.0.1:{port}/v1",
                        "health_url": f"http://127.0.0.1:{port}/",
                        "start_command": [
                            sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1",
                        ],
                    },
                },
                "frameworks": {
                    "test-client": {
                        "adapter": "generic",
                        "name": "Environment Probe",
                        "command": "/usr/bin/env",
                        "args": [],
                        "working_directory": ".",
                    },
                    "alternate-client": {
                        "adapter": "generic",
                        "name": "Alternate Probe",
                        "command": "/usr/bin/env",
                        "args": ["SELECTED_CLIENT=alternate"],
                        "working_directory": ".",
                    },
                    "incompatible-client": {
                        "adapter": "codex",
                        "name": "Incompatible Probe",
                        "command": "/usr/bin/env",
                        "args": [],
                    },
                    "missing-client": {
                        "adapter": "generic",
                        "name": "Missing Probe",
                        "command": "definitely-missing-local-ai-client",
                        "args": [],
                    },
                },
            }
            config = directory / "local-ai.json"
            config.write_text(json.dumps(config_data))
            state_file = directory / "state" / "test-api-alt.pid"

            try:
                result = self.run_launcher(
                    config,
                    extra_environment={
                        "LOCAL_DEV_OSASCRIPT_BIN": str(fake_osascript),
                        "FAKE_REPOSITORY_NAME": "Selected Repository",
                    },
                )

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("LOCAL_AI_MODEL=vendor/qwen-test", result.stdout)
                self.assertIn(
                    f"OPENAI_BASE_URL=http://127.0.0.1:{port}/v1",
                    result.stdout,
                )
                self.assertIn("SELECTED_CLIENT=alternate", result.stdout)
                self.assertIn("LOCAL_AI_PROVIDER=test_alt", result.stdout)
                self.assertIn(f"PWD={selected_repository_real}", result.stdout)
                self.assertEqual(json.loads(config.read_text())["framework"], "test-client")
                self.assertEqual(json.loads(config.read_text())["provider"], "test-api")
                self.assertEqual(
                    (directory / "state" / "last-repository.txt").read_text().strip(),
                    str(selected_repository_real),
                )
                self.assertEqual(
                    json.loads((directory / "state" / "active-session.json").read_text()),
                    {"provider": "test-api-alt", "model": "vendor/qwen-test", "framework": "alternate-client"},
                )

                stopped = self.run_launcher(config)
                self.assertEqual(stopped.returncode, 0, stopped.stderr)
                self.assertIn("Toggle: Beende Server", stopped.stdout)
                self.assertIn("wurde gestoppt", stopped.stdout)
                self.assertFalse((directory / "state" / "active-session.json").exists())
            finally:
                if state_file.exists():
                    try:
                        os.kill(int(state_file.read_text()), signal.SIGTERM)
                    except (ProcessLookupError, ValueError):
                        pass

    def test_chrome_is_closed_on_start_and_restored_on_stop(self):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]

        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            running_file = directory / "chrome-running"
            running_file.write_text("1")
            open_log = directory / "open.log"
            chrome_data = directory / "chrome-data"
            chrome_data.mkdir()
            (chrome_data / "Local State").write_text(json.dumps({"profile": {"last_used": "Profile 7"}}))

            fake_osascript = directory / "fake-osascript"
            fake_osascript.write_text(
                """#!/bin/sh
script_body=$(/bin/cat)
if printf '%s' "$*" | /usr/bin/grep -q 'Wo soll Local Dev'; then printf 'Dieses Terminal\n'; exit 0; fi
if printf '%s' "$script_body" | /usr/bin/grep -q 'incognito: false'; then
    printf '{"incognito":false,"windows":[]}\n'
elif printf '%s' "$script_body" | /usr/bin/grep -q 'hasIncognitoWindow'; then
    if [ "$(/bin/cat "$FAKE_APP_RUNNING_FILE")" = "1" ]; then
        printf '0' > "$FAKE_APP_RUNNING_FILE"
        printf 'quit-requested\n'
    else
        printf 'not-running\n'
    fi
elif [ "$(/bin/cat "$FAKE_APP_RUNNING_FILE")" = "1" ]; then
    printf 'running\n'
else
    printf 'stopped\n'
fi
"""
            )
            fake_osascript.chmod(0o755)

            fake_open = directory / "fake-open"
            fake_open.write_text(
                """#!/bin/sh
printf '%s\n' "$*" >> "$FAKE_OPEN_LOG"
printf '1' > "$FAKE_APP_RUNNING_FILE"
"""
            )
            fake_open.chmod(0o755)

            config_data = {
                "config_version": 2,
                "provider": "test-api",
                "model": "vendor/test-model",
                "framework": "test-client",
                "start_timeout_seconds": 8,
                "memory_management": {
                    "enabled": True,
                    "close_apps_on_start": ["Google Chrome"],
                    "restore_apps_on_stop": True,
                },
                "providers": {
                    "test-api": {
                        "type": "openai-compatible",
                        "protocol": "openai-chat",
                        "provider_id": "test",
                        "name": "Test API",
                        "default_model": "vendor/test-model",
                        "base_url": f"http://127.0.0.1:{port}/v1",
                        "health_url": f"http://127.0.0.1:{port}/",
                        "start_command": [
                            sys.executable,
                            "-m",
                            "http.server",
                            str(port),
                            "--bind",
                            "127.0.0.1",
                        ],
                    }
                },
                "frameworks": {
                    "test-client": {
                        "adapter": "generic",
                        "name": "Test Client",
                        "command": "/usr/bin/true",
                        "args": [],
                        "working_directory": ".",
                    }
                },
            }
            config = directory / "local-ai.json"
            config.write_text(json.dumps(config_data))
            state_directory = directory / "state"
            provider_state = state_directory / "test-api.pid"
            app_state = state_directory / "suspended-apps.json"
            app_environment = {
                "LOCAL_DEV_MANAGE_APPS": "1",
                "LOCAL_DEV_OSASCRIPT_BIN": str(fake_osascript),
                "LOCAL_DEV_OPEN_BIN": str(fake_open),
                "LOCAL_DEV_CHROME_USER_DATA_DIR": str(chrome_data),
                "FAKE_APP_RUNNING_FILE": str(running_file),
                "FAKE_OPEN_LOG": str(open_log),
            }

            try:
                # Ein gerade erst gestartetes Chrome stellt womoeglich noch Fenster wieder her: erst abwarten, dann schliessen.
                started = self.run_launcher(
                    config,
                    "--start",
                    extra_environment={
                        **app_environment,
                        "LOCAL_DEV_CHROME_AGE_SECONDS": "89",
                        "LOCAL_DEV_CHROME_MIN_AGE_SECONDS": "90",
                    },
                )
                self.assertEqual(started.returncode, 0, started.stderr)
                self.assertIn("Chrome laeuft erst seit 89 s", started.stdout)
                self.assertIn("Google Chrome wurde", started.stdout)
                self.assertEqual(running_file.read_text(), "0")
                self.assertEqual(
                    json.loads(app_state.read_text()),
                    {"apps": ["Google Chrome"], "windows": {"Google Chrome": []}},
                )

                stopped = self.run_launcher(
                    config,
                    "--stop",
                    extra_environment=app_environment,
                )
                self.assertEqual(stopped.returncode, 0, stopped.stderr)
                self.assertIn("Google Chrome wurde wieder geoeffnet", stopped.stdout)
                self.assertEqual(running_file.read_text(), "1")
                self.assertFalse(app_state.exists())
                # Mit mehreren Profilen zeigt Chrome sonst die Profilauswahl und stellt nichts wieder her:
                # das Startprofil (hier aus Local State) wird mitgegeben, ein falscher Name legt kein neues Profil an.
                reopened = ("-a Google Chrome --args --restore-last-session --profile-directory={} "
                            "--ignore-profile-directory-if-not-exists")
                self.assertEqual(open_log.read_text().splitlines()[-1], reopened.format("Profile 7"))

                def reopen_with(**extra):
                    environment = {**app_environment, **extra}
                    self.assertEqual(self.run_launcher(config, "--start", extra_environment=environment).returncode, 0)
                    self.assertEqual(self.run_launcher(config, "--stop", extra_environment=environment).returncode, 0)
                    return open_log.read_text().splitlines()[-1]

                self.assertEqual(reopen_with(LOCAL_DEV_CHROME_PROFILE="Work 2"), reopened.format("Work 2"))
                self.assertEqual(reopen_with(LOCAL_DEV_CHROME_PROFILE="../evil"), reopened.format("Default"))
                self.assertEqual(reopen_with(LOCAL_DEV_CHROME_USER_DATA_DIR=str(directory / "nicht-lesbar")), reopened.format("Default"))
                with_profile = json.loads(config.read_text())
                with_profile["memory_management"]["chrome_profile_directory"] = "Profile 3"
                config.write_text(json.dumps(with_profile))
                self.assertEqual(reopen_with(), reopened.format("Profile 3"))
                # "none": ohne Profilangabe starten, damit Chrome (Profilauswahl aus) alle Profile selbst oeffnet.
                self.assertEqual(reopen_with(LOCAL_DEV_CHROME_PROFILE="none"), "-a Google Chrome --args --restore-last-session")
                with_profile["memory_management"].pop("chrome_profile_directory")
                config.write_text(json.dumps(with_profile))

                disabled_config = json.loads(config.read_text())
                disabled_config["memory_management"]["enabled"] = False
                config.write_text(json.dumps(disabled_config))
                started_with_app_management_disabled = self.run_launcher(
                    config,
                    "--start",
                    extra_environment=app_environment,
                )
                self.assertEqual(
                    started_with_app_management_disabled.returncode,
                    0,
                    started_with_app_management_disabled.stderr,
                )
                self.assertEqual(running_file.read_text(), "1")
                self.assertFalse(app_state.exists())

                stopped_again = self.run_launcher(
                    config,
                    "--stop",
                    extra_environment=app_environment,
                )
                self.assertEqual(stopped_again.returncode, 0, stopped_again.stderr)
            finally:
                if provider_state.exists():
                    try:
                        os.kill(int(provider_state.read_text()), signal.SIGTERM)
                    except (ProcessLookupError, ValueError):
                        pass

    def test_chrome_snapshot_survives_incomplete_manual_reopen_until_verified(self):
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]

        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            running_file = directory / "chrome-running"
            running_file.write_text("1")
            restore_log = directory / "restore.json"
            snapshot_payload = {
                "incognito": False,
                "windows": [
                    {
                        "urls": ["https://example.com/a", "https://example.com/b"],
                        "activeTabIndex": 2,
                        "bounds": {"x": 10, "y": 20, "width": 1200, "height": 800},
                        "minimized": False,
                        "givenName": "Work",
                    },
                    {
                        "urls": ["https://example.org/"],
                        "activeTabIndex": 1,
                        "bounds": {"x": 50, "y": 60, "width": 900, "height": 700},
                        "minimized": True,
                        "givenName": "",
                    },
                ],
            }

            fake_osascript = directory / "fake-osascript"
            fake_osascript.write_text(
                """#!/bin/sh
script_body=$(/bin/cat)
if printf '%s' "$*" | /usr/bin/grep -q 'Wo soll Local Dev'; then printf 'Dieses Terminal\n'; exit 0; fi
case "$*" in
    *"app-windows.js snapshot Google Chrome") printf '%s\n' "$FAKE_PLACES"; exit 0 ;;
    *"app-windows.js open Google Chrome"*) printf '%s\n' "$6" "$7" "$8 $9" > "$FAKE_RESTORE_LOG.places"; shift 6; "$@"; printf 'wrong-position\n'; exit 0 ;;
esac
if printf '%s' "$script_body" | /usr/bin/grep -q 'stringWithContentsOfFileEncodingError'; then
    printf '%s\n' "$4" > "$FAKE_RESTORE_LOG"
    printf '%s\n' "$FAKE_RESTORE_STATUS"
elif printf '%s' "$script_body" | /usr/bin/grep -q 'incognito: false'; then
    printf '%s\n' "$FAKE_SNAPSHOT_JSON"
elif printf '%s' "$script_body" | /usr/bin/grep -q 'hasIncognitoWindow'; then
    if [ "$(/bin/cat "$FAKE_APP_RUNNING_FILE")" = "1" ]; then
        printf '0' > "$FAKE_APP_RUNNING_FILE"
        printf 'quit-requested\n'
    else
        printf 'not-running\n'
    fi
elif [ "$(/bin/cat "$FAKE_APP_RUNNING_FILE")" = "1" ]; then
    printf 'running\n'
else
    printf 'stopped\n'
fi
"""
            )
            fake_osascript.chmod(0o755)
            fake_open = directory / "fake-open"
            fake_open.write_text("#!/bin/sh\nprintf '1' > \"$FAKE_APP_RUNNING_FILE\"\n")
            fake_open.chmod(0o755)

            config_data = {
                "config_version": 2,
                "provider": "test-api",
                "model": "vendor/test-model",
                "framework": "test-client",
                "start_timeout_seconds": 8,
                "memory_management": {
                    "enabled": True,
                    "close_apps_on_start": ["Google Chrome"],
                    "restore_apps_on_stop": True,
                },
                "providers": {
                    "test-api": {
                        "type": "openai-compatible",
                        "protocol": "openai-chat",
                        "provider_id": "test",
                        "name": "Test API",
                        "default_model": "vendor/test-model",
                        "base_url": f"http://127.0.0.1:{port}/v1",
                        "health_url": f"http://127.0.0.1:{port}/",
                        "start_command": [
                            sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1",
                        ],
                    }
                },
                "frameworks": {
                    "test-client": {
                        "adapter": "generic",
                        "name": "Test Client",
                        "command": "/usr/bin/true",
                        "args": [],
                        "working_directory": ".",
                    }
                },
            }
            config = directory / "local-ai.json"
            config.write_text(json.dumps(config_data))
            state_directory = directory / "state"
            provider_state = state_directory / "test-api.pid"
            windows_state = state_directory / "chrome-windows.json"
            app_environment = {
                "LOCAL_DEV_MANAGE_APPS": "1",
                "LOCAL_DEV_OSASCRIPT_BIN": str(fake_osascript),
                "LOCAL_DEV_OPEN_BIN": str(fake_open),
                "FAKE_APP_RUNNING_FILE": str(running_file),
                "FAKE_SNAPSHOT_JSON": json.dumps(snapshot_payload),
                "FAKE_RESTORE_LOG": str(restore_log),
                "FAKE_RESTORE_STATUS": "incomplete",
            }

            try:
                started = self.run_launcher(config, "--start", extra_environment=app_environment)
                self.assertEqual(started.returncode, 0, started.stderr)
                self.assertTrue(windows_state.exists())
                self.assertEqual(windows_state.stat().st_mode & 0o777, 0o600)
                self.assertEqual(json.loads(windows_state.read_text()), snapshot_payload)

                # Simulates Chrome having been opened manually during the session before --stop.
                running_file.write_text("1")
                stopped = self.run_launcher(config, "--stop", extra_environment=app_environment)
                self.assertEqual(stopped.returncode, 0, stopped.stderr)
                self.assertIn("Tabgruppen", stopped.stdout)
                self.assertEqual(restore_log.read_text().strip(), str(windows_state))
                self.assertTrue((state_directory / "suspended-apps.json").exists())
                self.assertEqual(json.loads(windows_state.read_text()), snapshot_payload)
                self.assertNotIn("https://example.com/a", (directory / "launcher.log").read_text())

                # A new launch must not overwrite the only remaining backup or quit Chrome again.
                started = self.run_launcher(config, "--start", extra_environment=app_environment)
                self.assertEqual(started.returncode, 0, started.stderr)
                self.assertIn("Chrome bleibt offen", started.stdout)
                self.assertEqual(running_file.read_text(), "1")
                self.assertEqual(json.loads(windows_state.read_text()), snapshot_payload)

                # Chrome laeuft laengst, die alte Sicherung passt nicht mehr: sie blockiert nicht ewig, bleibt aber als Kopie.
                running_file.write_text("1")
                stale_payload = {**snapshot_payload, "windows": snapshot_payload["windows"][:1]}
                windows_state.write_text(json.dumps(stale_payload))
                started = self.run_launcher(config, "--start", extra_environment={**app_environment, "LOCAL_DEV_CHROME_AGE_SECONDS": "601"})
                self.assertEqual(started.returncode, 0, started.stderr)
                self.assertNotIn("Chrome bleibt offen", started.stdout)
                self.assertIn("chrome-windows.previous.json", started.stdout)
                self.assertEqual(running_file.read_text(), "0")
                self.assertEqual(json.loads(windows_state.read_text()), snapshot_payload)                    # aktueller Zustand
                self.assertEqual(json.loads((state_directory / "chrome-windows.previous.json").read_text()), stale_payload)
                running_file.write_text("1")

                app_environment["FAKE_RESTORE_STATUS"] = "complete"
                stopped = self.run_launcher(config, "--stop", extra_environment=app_environment)
                self.assertEqual(stopped.returncode, 0, stopped.stderr)
                self.assertFalse(windows_state.exists())
                self.assertFalse((state_directory / "suspended-apps.json").exists())

                # Schreibtisch und Position werden vor dem Beenden gemerkt und beim Öffnen übergeben.
                places = [{"desktop": "A-1", "bounds": [10, 20, 800, 600]}]
                app_environment["FAKE_PLACES"] = json.dumps(places)
                started = self.run_launcher(config, "--start", extra_environment=app_environment)
                self.assertEqual(started.returncode, 0, started.stderr)
                self.assertEqual(json.loads((state_directory / "suspended-apps.json").read_text()),
                                 {"apps": ["Google Chrome"], "windows": {"Google Chrome": places}})
                stopped = self.run_launcher(config, "--stop", extra_environment=app_environment)
                self.assertEqual(stopped.returncode, 0, stopped.stderr)
                passed, opener, arguments = Path(f"{restore_log}.places").read_text().splitlines()
                self.assertEqual((json.loads(passed), opener, arguments), (places, str(fake_open), "-a Google Chrome"))
                self.assertIn("Bedienungshilfen", stopped.stdout)
                self.assertEqual(running_file.read_text(), "1")
                self.assertFalse((state_directory / "suspended-apps.json").exists())

                app_environment["FAKE_SNAPSHOT_JSON"] = "invalid"
                started = self.run_launcher(config, "--start", extra_environment=app_environment)
                self.assertEqual(started.returncode, 0, started.stderr)
                self.assertIn("Fenstersicherung fehlgeschlagen", started.stdout)
                self.assertEqual(running_file.read_text(), "1")
                self.assertFalse((state_directory / "suspended-apps.json").exists())
                self.run_launcher(config, "--stop", extra_environment=app_environment)
            finally:
                if provider_state.exists():
                    try:
                        os.kill(int(provider_state.read_text()), signal.SIGTERM)
                    except (ProcessLookupError, ValueError):
                        pass

    def test_chrome_changes_wait_for_a_running_one_and_ignore_stale_locks(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config = directory / "local-ai.json"
            config.write_text(json.dumps({
                "config_version": 2, "provider": "test-api", "model": "vendor/test-model", "framework": "test-client",
                "memory_management": {"enabled": True, "close_apps_on_start": ["Google Chrome"], "restore_apps_on_stop": True},
                "providers": {"test-api": {
                    "type": "openai-compatible", "protocol": "openai-chat", "provider_id": "test", "name": "Test API",
                    "default_model": "vendor/test-model", "base_url": "http://127.0.0.1:9/v1", "health_url": "http://127.0.0.1:9/",
                    "start_command": [sys.executable, "-m", "http.server", "9"],
                }},
                "frameworks": {"test-client": {"adapter": "generic", "name": "Test Client", "command": "/usr/bin/true",
                                               "args": [], "working_directory": "."}},
            }))
            lock = directory / "state" / "apps.lock"
            environment = {"LOCAL_DEV_MANAGE_APPS": "1"}

            # Ein anderer Lauf haelt die Sperre noch: der neue wartet, bis der Halter fertig ist.
            # Verwaist gestartet, damit das System den Halter nach seinem Ende aufraeumt (kein Zombie, der wie lebendig wirkt).
            holder = subprocess.run(["sh", "-c", "sleep 2 >/dev/null 2>&1 & echo $!"], capture_output=True, text=True)
            lock.mkdir(parents=True)
            (lock / "pid").write_text(holder.stdout.strip())
            waited = self.run_launcher(config, "--stop", extra_environment=environment)
            self.assertEqual(waited.returncode, 0, waited.stderr)
            self.assertIn("Warte, bis ein anderer Chrome-Wechsel fertig ist", waited.stdout)
            self.assertFalse(lock.exists())

            # Eine Sperre ohne lebenden Halter (abgebrochener Lauf) blockiert nichts.
            gone = subprocess.Popen(["true"])
            gone.wait()
            lock.mkdir()
            (lock / "pid").write_text(str(gone.pid))
            stale = self.run_launcher(config, "--stop", extra_environment=environment)
            self.assertEqual(stale.returncode, 0, stale.stderr)
            self.assertNotIn("Warte, bis", stale.stdout)
            self.assertFalse(lock.exists())

    @unittest.skipUnless(shutil.which("osascript"), "osascript required")
    def test_chrome_verification_waits_for_native_groups_and_never_opens_loose_tabs(self):
        source = LAUNCHER.read_text()
        body = source.split("<<'CHROME_RESTORE_JXA'\n", 1)[1].split("\nCHROME_RESTORE_JXA", 1)[0]
        # Chrome und der Window Server werden ersetzt, das Lesen der Sicherungsdatei bleibt echt.
        harness = """
const REAL_OBJC = ObjC, REAL_DOLLAR = $;
function runHarness(argv) {
    const initial = JSON.parse(argv[4]);
    const later = JSON.parse(argv[5]);
    const serverWindows = [Number(argv[6]), Number(argv[7])];
    let now = 0;
    const Date = { now: () => now };
    const delay = seconds => { now += seconds * 1000; };
    const Application = () => ({
        running: () => true,
        windows: () => (now < 2400 ? initial : later).map(w => ({
            mode: () => w.mode || "normal",
            tabs: () => w.urls.map(url => ({ url: () => url })),
        })),
    });
    const ObjC = {
        import: name => REAL_OBJC.import(name === "CoreGraphics" ? "Foundation" : name),
        unwrap: value => REAL_OBJC.unwrap(value),
        deepUnwrap: value => value,
        castRefToObject: value => value,
    };
    const $ = new Proxy(REAL_DOLLAR, { get: (target, key) => {
        if (key === "kCGWindowListOptionAll") return 0;
        if (key === "CGWindowListCopyWindowInfo") {
            return () => Array.from({ length: serverWindows[now < 2400 ? 0 : 1] }, () => ({
                kCGWindowOwnerName: "Google Chrome", kCGWindowLayer: 0, kCGWindowBounds: { Width: 800, Height: 600 },
            }));
        }
        return target[key];
    } });
    __JXA_BODY__
    return JSON.stringify([run(argv), now]);
}
function run(argv) { return runHarness(argv); }
""".replace("__JXA_BODY__", body)
        a, b = "https://example.com/a", "https://example.com/b"
        windows = [{"urls": [a, a, b]}, {"urls": [b]}]
        with tempfile.TemporaryDirectory() as temp:
            snapshot = Path(temp) / "chrome-windows.json"

            def verify(initial, later=None, stable=0, server=(3, 3), saved=None, mode="strict"):
                content = {"incognito": False, "windows": windows}
                if saved is not None:
                    content["chromeWindows"] = saved
                snapshot.write_text(json.dumps(content))
                completed = subprocess.run(
                    ["osascript", "-l", "JavaScript", "-", str(snapshot), "6000", str(stable), mode,
                     json.dumps(initial), json.dumps(later if later is not None else initial), str(server[0]), str(server[1])],
                    input=harness, text=True, capture_output=True, timeout=10,
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                answer, elapsed = json.loads(completed.stdout)
                return answer, elapsed

            blank = [{"urls": ["chrome://newtab/"]}]
            self.assertEqual(verify(windows[::-1]), ("complete 2/4/3", 0))
            self.assertEqual(verify(blank, windows), ("complete 2/4/3", 2400))
            self.assertEqual(verify(blank), ("incomplete 1/1/3", 6000))
            self.assertEqual(verify(windows[:1]), ("incomplete 1/3/3", 6000))
            self.assertEqual(verify([{"urls": [a, b]}, windows[1]]), ("incomplete 2/3/3", 6000))
            self.assertEqual(verify([windows[0], {"mode": "incognito", "urls": [b]}]), ("incomplete 1/3/3", 6000))

            # Alle Tabs sind sofort da, aber ein weiteres Chrome-Fenster (anderes Profil, fuer AppleScript unsichtbar)
            # oeffnet sich erst nach 2,4 s: Fertig ist Chrome erst, wenn sich nichts mehr aendert.
            answer, elapsed = verify(windows, stable=3000, server=(2, 3))
            self.assertEqual(answer, "complete 2/4/3")
            self.assertGreaterEqual(elapsed, 2400 + 3000)
            self.assertEqual(verify(windows, stable=3000, server=(3, 3)), ("complete 2/4/3", 3200))
            self.assertEqual(verify(windows, stable=5000, server=(2, 3)), ("unstable 2/4/3", 6000))

            # Alle Tabs sind da, aber ein Fenster anderer Profile fehlt gegenueber dem Zustand vor dem Schliessen:
            # Das ist nie "complete", solange der Window Server weniger Fenster zeigt als in der Sicherung.
            self.assertEqual(verify(windows, server=(2, 2), saved=3), ("incomplete 2/4/2", 6000))
            self.assertEqual(verify(windows, server=(2, 3), saved=3), ("complete 2/4/3", 2400))
            self.assertEqual(verify(windows, server=(3, 3), saved=2), ("complete 2/4/3", 0))
            # Die Start-Sperre ("loose") prueft nur die Tabs, damit ein nie wiederhergestelltes Fenster den Start nicht blockiert.
            self.assertEqual(verify(windows, server=(2, 2), saved=3, mode="loose"), ("complete 2/4/2", 0))

    def test_legacy_config_is_migrated_with_backup_and_all_models_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            legacy = {
                "$schema": "./local-ai.schema.json",
                "active_source": "mlx",
                "active_framework": "opencode",
                "sources": {
                    "mlx": {
                        "type": "mlx",
                        "protocol": "openai-chat",
                        "provider": "mlx",
                        "name": "MLX",
                        "model": "vendor/spark",
                        "host": "127.0.0.1",
                        "port": 8000,
                        "server_command": "missing-mlx",
                    },
                    "ollama": {
                        "type": "ollama",
                        "protocol": "openai-chat",
                        "provider": "ollama",
                        "name": "Ollama",
                        "model": "qwen:latest",
                        "host": "127.0.0.1",
                        "port": 11434,
                        "server_command": "missing-ollama",
                    },
                },
                "frameworks": {
                    "opencode": {
                        "adapter": "opencode",
                        "name": "OpenCode",
                        "command": "missing-opencode",
                        "args": [],
                    }
                },
            }
            config = directory / "local-ai.json"
            config.write_text(json.dumps(legacy))

            result = self.run_launcher(config, "--status")

            self.assertEqual(result.returncode, 0, result.stderr)
            migrated = json.loads(config.read_text())
            self.assertEqual(migrated["provider"], "mlx")
            self.assertEqual(migrated["model"], "vendor/spark")
            self.assertEqual(migrated["framework"], "opencode")
            self.assertEqual(
                migrated["providers"]["ollama"]["default_model"],
                "qwen:latest",
            )
            self.assertEqual(
                migrated["providers"]["mlx"]["provider_id"],
                "mlx",
            )
            backup = directory / "local-ai.json.pre-v2.bak"
            self.assertTrue(backup.exists())
            self.assertEqual(json.loads(backup.read_text()), legacy)


if __name__ == "__main__":
    unittest.main()
