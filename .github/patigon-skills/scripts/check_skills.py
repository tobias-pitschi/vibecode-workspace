"""Check local skill packages against trusted versions or run static SkillSpector."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


TRUSTED_SOURCES = Path(__file__).resolve().parents[1] / "trusted-skill-sources.json"
# NVIDIA SkillSpector v2.13.6, Apache-2.0.
SKILLSPECTOR = (
    "skillspector @ git+https://github.com/NVIDIA/SkillSpector.git"
    "@e2674da339b0bddc6e565d059c0577c6d9cd25da"
)


def package_paths(skill):
    if not (skill / "SKILL.md").is_file():
        raise ValueError("SKILL.md fehlt.")

    paths = []
    for path in skill.rglob("*"):
        if path.is_symlink() and not path.resolve().is_relative_to(skill):
            raise ValueError("Symlink zeigt aus dem Skill-Paket.")
        name = path.name.casefold()
        template = name.endswith((".example", ".sample", ".template"))
        if not template and (name.endswith(".env") or name.startswith((".env.", "env."))):
            raise ValueError("Env-Datei im Skill-Paket.")
        if path.is_symlink() or path.is_file():
            paths.append(path)
        elif not path.is_dir():
            raise ValueError("Spezialdatei im Skill-Paket.")
    return paths


def package_fingerprint(skill, paths):
    manifest = {}
    for path in paths:
        relative = path.relative_to(skill).as_posix()
        if path.is_symlink():
            manifest[relative] = ["link", os.readlink(path)]
            continue
        digest = hashlib.sha256()
        with path.open("rb") as file:
            for block in iter(lambda: file.read(65536), b""):
                digest.update(block)
        manifest[relative] = ["file", bool(path.stat().st_mode & 0o111), digest.hexdigest()]
    data = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def trusted_source(skill, paths):
    sources = json.loads(TRUSTED_SOURCES.read_text(encoding="utf-8"))
    approved = {name: source["skills"].get(skill.name) for name, source in sources.items()}
    if not any(approved.values()):
        return None
    actual = package_fingerprint(skill, paths)
    return next((name for name, digest in approved.items() if digest == actual), None)


def check_skill(skill):
    skill = skill.resolve()
    label = f"Skill-Prüfung · {skill.name!r}"
    try:
        paths = package_paths(skill)
    except ValueError as error:
        print(f"{label}: {error} Prüfung abgebrochen.", file=sys.stderr)
        return False

    try:
        source = trusted_source(skill, paths)
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        print(f"{label}: Vertrauensliste oder Paket nicht lesbar.", file=sys.stderr)
        return False
    if source:
        print(f"{label}: Freigegebene Fassung aus {source!r}.")
        return True

    command = [
        "uvx", "--no-config", "--no-python-downloads", "--python", "3.13",
        "--from", SKILLSPECTOR, "skillspector", "scan", str(skill),
        "--no-llm", "--fail-on-findings", "--fail-on-incomplete", "--format", "json",
    ]
    env = {key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR", "UV_CACHE_DIR") if key in os.environ}
    env["PYTHON_DOTENV_DISABLED"] = "1"
    try:
        with tempfile.TemporaryDirectory(prefix="patigon-skill-scan-") as workdir:
            result = subprocess.run(command, cwd=workdir, env=env, capture_output=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        print(f"{label}: Scanner konnte nicht ausgeführt werden.", file=sys.stderr)
        return False

    # Reports may quote the scanned files. Emit only the outcome and finding count.
    try:
        report = json.loads(result.stdout)
    except ValueError:
        report = None
    if not isinstance(report, dict) or not isinstance(report.get("issues"), list):
        print(f"{label}: Kein gültiger Prüfbericht (Exit {result.returncode}).", file=sys.stderr)
        return False

    if result.returncode != 0 or report["issues"]:
        print(
            f"{label}: Prüfung blockiert ({len(report['issues'])} Befunde, Exit {result.returncode}).",
            file=sys.stderr,
        )
        return False
    print(f"{label}: Prüfung bestanden.")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="Vollständige lokale Skill-Pakete prüfen.")
    parser.add_argument("skills", nargs="+", type=Path, help="Ordner mit SKILL.md")
    parser.add_argument("--fingerprint", action="store_true", help="SHA-256 des geprüften Paketstands berechnen")
    args = parser.parse_args(argv)
    if args.fingerprint:
        for skill in args.skills:
            skill = skill.resolve()
            try:
                print(f"{package_fingerprint(skill, package_paths(skill))}  {skill.name}")
            except (OSError, ValueError) as error:
                print(f"{skill.name!r}: {error}", file=sys.stderr)
                return 1
        return 0
    results = [check_skill(path) for path in args.skills]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
