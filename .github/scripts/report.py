"""Делает из лога сборки короткий отчёт, который можно целиком отправить Gemini."""
import os
import re
import sys
from pathlib import Path


def java_errors(log):
    lines = log.splitlines()
    found, seen = [], set()
    head = re.compile(r"^(?:e: )?(.*?\.java):(\d+): error: (.*)$")
    for i, line in enumerate(lines):
        match = head.match(line)
        if not match:
            continue
        path = match.group(1).split("/projects/")[-1].split("/", 1)[-1]
        key = (path, match.group(2), match.group(3))
        if key in seen:
            continue
        seen.add(key)
        block = [f"{path}:{match.group(2)}: {match.group(3)}"]
        for j, extra in enumerate(lines[i + 1:i + 9]):
            if head.match(extra) or (j and not extra.startswith(" ")):
                break
            if extra.strip() != "^":
                block.append("    " + extra.strip())
        found.append("\n".join(block))
    return found


def other_error(log):
    start = log.find("* What went wrong:")
    if start >= 0:
        return log[start:log.find("* Try:", start) if "* Try:" in log[start:] else start + 2000].strip()
    return "\n".join(log.splitlines()[-40:])


def main():
    log_path, project = Path(sys.argv[1]), Path(sys.argv[2])
    log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
    if not log and Path("release_output/errors.txt").is_file():
        return  # сборка не начиналась: отчёт уже записал prepare.py
    errors = java_errors(log)
    body = "\n\n".join(errors[:30]) if errors else other_error(log)
    text = (f"Сборка проекта {project.name} упала. Исправь только эти ошибки, ничего другого не меняй, "
            f"и выдай весь проект одним блоком.\n\n{body}\n")
    out = Path("release_output")
    out.mkdir(exist_ok=True)
    (out / "errors.txt").write_text(text, encoding="utf-8")
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(f"## Сборка {project.name} упала\n\nСкопируй блок (кнопка справа) и отправь Gemini "
                     f"вместе с файлом проекта.\n\n````text\n{text}````\n")


if __name__ == "__main__":
    main()
