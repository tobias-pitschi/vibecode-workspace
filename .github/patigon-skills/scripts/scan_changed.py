"""Run the PATIGON skill checker on complete packages changed in a Git diff."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from check_skills import check_skill


ROOTS = tuple(Path(value) for value in (
    ".agents/skills", ".agents/paused-skills", ".claude/skills", ".agent/skills",
    ".github/skills", "patigon-devmanagement/skills", "patigon-devmanagement/skills-paused",
))


def git(*args):
    return subprocess.check_output(["git", *args])


def changed_packages(root, paths):
    packages = set()
    for path in paths:
        for directory in ROOTS:
            if not path.is_relative_to(directory):
                continue
            candidate = root / path
            while candidate.is_relative_to(root / directory):
                if candidate.is_symlink() or candidate.exists():
                    resolved = candidate.resolve(strict=True)
                    if not any(resolved.is_relative_to(root / allowed) for allowed in ROOTS):
                        raise ValueError(f"Skill path leaves approved roots: {path!r}")
                    if (resolved / "SKILL.md").is_file():
                        packages.add(resolved)
                        break
                if candidate == root / directory:
                    break
                candidate = candidate.parent
    return sorted(packages)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", help="full base commit SHA from the GitHub event")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-fA-F0-9]{40}", args.base):
        parser.error("base must be a full Git SHA")
    try:
        root = Path(os.fsdecode(git("rev-parse", "--show-toplevel")).strip()).resolve()
        os.chdir(root)
        # A first push has no parent; check all tracked packages.
        if args.base == "0" * 40:
            raw = git("ls-files", "-z")
        else:
            raw = git("diff", "--name-only", "--no-renames", "-z", args.base, "HEAD")
        changed = [Path(os.fsdecode(p)) for p in raw.split(b"\0") if p]
        packages = changed_packages(root, changed)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Skill change detection failed: {error!r}", file=sys.stderr)
        return 1
    if not packages and any(
        path.is_relative_to(Path(".github/patigon-skills"))
        or path == Path(".github/workflows/patigon-skill-gate.yml")
        or path == Path("patigon-devmanagement/scripts/check_skills.py")
        or path == Path("patigon-devmanagement/scripts/scan_changed.py")
        or path == Path("patigon-devmanagement/trusted-skill-sources.json")
        for path in changed
    ):
        # A workflow-only PR must still prove that the real scanner can run.
        with tempfile.TemporaryDirectory(prefix="skill-gate-smoke-") as directory:
            skill = Path(directory) / "skill-gate-smoke"
            skill.mkdir()
            (skill / "SKILL.md").write_text(
                "---\nname: skill-gate-smoke\ndescription: Check Markdown headings for consistency.\n---\n\n"
                "# Markdown headings\n\nUse one top-level heading and descriptive subsection titles.\n",
                encoding="utf-8",
            )
            return 0 if check_skill(skill) else 1
    if not packages:
        print("No changed skill packages.")
        return 0
    return 0 if all(check_skill(package) for package in packages) else 1


if __name__ == "__main__":
    sys.exit(main())
