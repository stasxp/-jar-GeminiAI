"""Составляет список того, что собирать: изменённые projects/<имя> и, при изменении сборки, все tests/<имя>."""
import json
import os
import subprocess
from pathlib import Path


def children(folder):
    return sorted(p.as_posix() for p in Path(folder).glob("*") if p.is_dir())


def changed_files(before):
    if not before or set(before) == {"0"}:
        return None
    result = subprocess.run(["git", "diff", "--name-only", before, "HEAD"], capture_output=True, text=True)
    return result.stdout.splitlines() if result.returncode == 0 else None


def select(event, manual, selftest, changed):
    if event == "workflow_dispatch":
        if selftest:
            return children("tests")
        return [manual.rstrip("/")] if manual else children("projects")
    if changed is None:
        return children("projects") + children("tests")
    picked = []
    if any(f.startswith((".github/", "templates/", "tests/")) for f in changed):
        picked += children("tests")
    names = sorted({f.split("/")[1] for f in changed if f.startswith("projects/") and f.count("/") >= 2})
    picked += [f"projects/{n}" for n in names if Path("projects", n).is_dir()]
    stray = [f for f in changed if f.startswith(("src/", "assets/", "data/")) or f in ("pack.mcmeta", "gradle.properties")]
    if stray:
        print(f"::warning::Файлы загружены в корень, а не в projects/<имя>/ и не собираются: {stray[:5]}")
    return picked


if __name__ == "__main__":
    picked = select(os.environ.get("EVENT", ""), os.environ.get("MANUAL", "").strip(),
                    os.environ.get("SELFTEST") == "true", changed_files(os.environ.get("BEFORE", "")))
    matrix = [{"dir": d, "name": d.replace("/", "-")} for d in picked]
    print(matrix)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(f"matrix={json.dumps(matrix)}\n")
