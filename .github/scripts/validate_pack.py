"""Проверяет datapack / resource pack и собирает .zip. Команды .mcfunction и содержимое рецептов НЕ проверяются."""
import hashlib
import json
import os
import re
import struct
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VERSIONS = json.loads((ROOT / "templates/versions.json").read_text(encoding="utf-8"))
VALID_PATH = re.compile(r"^[a-z0-9/._-]+$")
SKIP = {"template.txt", "gradle.properties", "README.md", "Thumbs.db"}
errors = []


def error(msg):
    errors.append(msg)


def major(value):
    if isinstance(value, list) and value and isinstance(value[0], int):
        return value[0]
    return int(value) if isinstance(value, (int, float)) else None


def split_id(ref):
    return ref.split(":", 1) if ":" in ref else ("minecraft", ref)


def check_mcmeta(project, mcmeta):
    pack = mcmeta.get("pack") if isinstance(mcmeta, dict) else None
    if not isinstance(pack, dict):
        return error("pack.mcmeta: нет объекта 'pack'")
    if "description" not in pack:
        error("pack.mcmeta: нет description")
    kinds = [k for k, folder in (("data", "data"), ("resource", "assets")) if (project / folder).is_dir()]
    if len(kinds) != 1:
        return error("В паке должна быть ровно одна из папок: data/ (датапак) или assets/ (ресурспак)")
    kind = kinds[0]
    known = VERSIONS[f"{kind}_pack_formats"]
    threshold = 82 if kind == "data" else 65
    low, high, legacy = major(pack.get("min_format")), major(pack.get("max_format")), major(pack.get("pack_format"))
    if low is None and high is None:
        if legacy is None:
            return error("pack.mcmeta: нет pack_format или min_format/max_format")
        if legacy >= threshold:
            error(f"pack.mcmeta: для формата {legacy} нужны min_format и max_format")
        low = high = legacy
    elif low is None or high is None:
        return error("pack.mcmeta: min_format и max_format указываются вместе")
    if low > high:
        error("pack.mcmeta: min_format больше max_format")
    if high >= threshold and "supported_formats" in pack:
        error(f"pack.mcmeta: supported_formats запрещён для формата >= {threshold}")
    if not any(low <= f <= high for f in known):
        error(f"pack.mcmeta: формат {low}..{high} не подходит ни одной известной версии для {kind} pack "
              "(перепутаны датапак/ресурспак? Новые версии добавляются в templates/versions.json)")
    if kind == "data" and low >= 48:
        for old in ("functions", "recipes", "loot_tables", "advancements", "predicates", "structures",
                    "item_modifiers", "tags/functions", "tags/blocks", "tags/items"):
            for bad in (project / "data").glob(f"*/{old}"):
                error(f"{bad.relative_to(project)}: с 1.21 папка называется в единственном числе")


def check_png(path, project):
    head = path.read_bytes()[:24]
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return error(f"{path.relative_to(project)}: это не PNG")
    width, height = struct.unpack(">II", head[16:24])
    if path.name == "pack.png" and width != height:
        error(f"pack.png должен быть квадратным, сейчас {width}x{height}")


def walk_models(node):
    if isinstance(node, dict):
        if node.get("type") in ("minecraft:model", "model") and isinstance(node.get("model"), str):
            yield node["model"]
        for value in node.values():
            yield from walk_models(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk_models(value)


def check_assets(project, parsed):
    assets = project / "assets"
    for path, data in parsed.items():
        parts = path.relative_to(project).parts
        if len(parts) < 4 or parts[0] != "assets" or not isinstance(data, dict):
            continue
        rel = path.relative_to(project).as_posix()
        folder = parts[2]
        if folder == "font":
            for i, p in enumerate(data.get("providers", [])):
                if p.get("type") != "bitmap":
                    continue
                ascent, height = p.get("ascent"), p.get("height", 8)
                if ascent is None or ascent > height:
                    error(f"{rel}: провайдер #{i}: ascent ({ascent}) должен быть <= height ({height})")
                ns, sub = split_id(p.get("file", ""))
                if ns != "minecraft" and not (assets / ns / "textures" / sub).is_file():
                    error(f"{rel}: нет текстуры assets/{ns}/textures/{sub}")
        elif folder == "items":
            for ref in walk_models(data):
                ns, sub = split_id(ref)
                if ns != "minecraft" and not (assets / ns / "models" / f"{sub}.json").is_file():
                    error(f"{rel}: нет модели assets/{ns}/models/{sub}.json")
        elif folder == "models":
            for ref in data.get("textures", {}).values():
                if isinstance(ref, str) and not ref.startswith("#"):
                    ns, sub = split_id(ref)
                    if ns != "minecraft" and not (assets / ns / "textures" / f"{sub}.png").is_file():
                        error(f"{rel}: нет текстуры assets/{ns}/textures/{sub}.png")


def old_format(folder, node):
    """True, если в JSON остались названия полей до 26.3. folder: loot_table, predicate, advancement и т. п."""
    if isinstance(node, list):
        return any(old_format(folder, v) for v in node)
    if not isinstance(node, dict):
        return False
    # было {"condition": "minecraft:x", ...}, стало {"type": "minecraft:x", ...}
    if isinstance(node.get("condition"), str) and not {"type", "rolls", "entries", "effect"} & set(node):
        return True
    if folder == "loot_table" and ({"conditions", "functions"} & set(node) or isinstance(node.get("function"), str)):
        return True
    if folder == "item_modifier" and isinstance(node.get("function"), str):
        return True
    return any(old_format(folder, v) for v in node.values())


def old_format_errors(data_dir, base):
    """Список ошибок по всем JSON в data/, чей формат сменился в 26.3."""
    found = []
    for folder in ("loot_table", "predicate", "item_modifier", "advancement", "enchantment"):
        for path in sorted(data_dir.glob(f"*/{folder}/**/*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                continue  # о невалидном JSON сообщает отдельная проверка
            if old_format(folder, data):
                found.append(f'{path.relative_to(base).as_posix()}: старый формат (до 26.3). У условий и функций '
                             'вместо "condition"/"function": id пиши "type": id; в таблицах добычи '
                             '"conditions" → "condition": {...}, "functions" → "modifier": [...]')
    return found


COMMAND_VERSIONS = {121: "26.3", 129: "26.4"}  # формат датапака → версия с деревом команд
ARG_WIDTH = {"minecraft:block_pos": 3, "minecraft:vec3": 3, "minecraft:vec2": 2,
             "minecraft:rotation": 2, "minecraft:column_pos": 2}


def tokenize(line):
    """Делит команду по пробелам, не разрывая [..], {..} и строки в кавычках."""
    tokens, current, depth, quote, escaped = [], "", 0, "", False
    for ch in line:
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch in "[{(":
            depth += 1
        elif ch in "]})":
            depth -= 1
        elif ch == " " and depth == 0:
            if current:
                tokens.append(current)
            current = ""
            continue
        current += ch
    return tokens + [current] if current else tokens


def parse_command(root, tokens):
    """(подходит ли команда дереву, номер самого дальнего разобранного слова)."""
    furthest, seen = 0, set()

    def walk(node, i):
        nonlocal furthest
        furthest = max(furthest, i)
        if i == len(tokens):
            return bool(node.get("executable"))
        if (id(node), i) in seen:
            return False
        seen.add((id(node), i))
        for name, child in node.get("children", {}).items():
            if child.get("type") == "literal":
                if tokens[i] != name:
                    continue
                width = 1
            else:
                parser = child.get("parser", "")
                width = ARG_WIDTH.get(parser, 1)
                greedy = parser == "minecraft:message" or child.get("properties", {}).get("type") == "greedy"
                if greedy:
                    width = len(tokens) - i
                if parser == "brigadier:integer" and not re.fullmatch(r"-?\d+", tokens[i]):
                    continue
                if parser in ("brigadier:float", "brigadier:double") and not re.fullmatch(r"-?(\d+\.?\d*|\.\d+)", tokens[i]):
                    continue
            if i + width > len(tokens):
                continue
            target = child
            if child.get("redirect"):
                target = root
                for step in child["redirect"]:
                    target = target["children"][step]
            elif child.get("type") == "literal" and not child.get("children") and not child.get("executable"):
                target = root  # "execute ... run", "return run"
            if walk(target, i + width):
                return True
        return False

    return walk(root, 0), furthest


def check_functions(project, root):
    for path in sorted((project / "data").glob("*/function/**/*.mcfunction")):
        text = re.sub(r"\\\r?\n\s*", "", path.read_text(encoding="utf-8"))
        for number, raw in enumerate(text.splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith(("#", "$")):
                continue
            tokens = tokenize(line)
            ok, at = parse_command(root, tokens)
            where = f"{path.relative_to(project).as_posix()}:{number}"
            if not ok:
                bad = tokens[at] if at < len(tokens) else "(команда оборвана)"
                error(f"{where}: команда не разбирается на слове «{bad}»: {line[:120]}")
            for kind, ref in re.findall(r"\b(function|predicate) ([a-z0-9_.-]+:[a-z0-9_./-]+)", line):
                ns, sub = split_id(ref)
                ext = "mcfunction" if kind == "function" else "json"
                if (project / "data" / ns).is_dir() and not (project / "data" / ns / kind / f"{sub}.{ext}").is_file():
                    error(f"{where}: нет файла data/{ns}/{kind}/{sub}.{ext}")


def check_commands(project, low):
    if low not in COMMAND_VERSIONS:
        return
    url = (f"https://raw.githubusercontent.com/misode/mcmeta/{COMMAND_VERSIONS[low]}-summary/commands/data.json")
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            root = json.load(response)
    except Exception as exc:  # сеть недоступна: не валим сборку
        print(f"::warning::Команды не проверены, дерево команд не скачалось: {exc}")
        return
    check_functions(project, root)


def check_time_check(project, parsed):
    """С 26.1 у minecraft:time_check обязательно поле clock."""
    def walk(node):
        if isinstance(node, dict):
            if "time_check" in str(node.get("type", "")) and "clock" not in node:
                return True
            return any(walk(v) for v in node.values())
        return isinstance(node, list) and any(walk(v) for v in node)

    for path, data in parsed.items():
        if path.suffix == ".json" and walk(data):
            error(f'{path.relative_to(project).as_posix()}: в minecraft:time_check нужно поле '
                  '"clock": "minecraft:overworld"')


def main():
    project, output = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    files = sorted(p for p in project.rglob("*") if p.is_file() and p.name not in SKIP
                   and not any(part.startswith(".") for part in p.relative_to(project).parts))
    parsed = {}
    for path in files:
        rel = path.relative_to(project).as_posix()
        if rel.startswith(("assets/", "data/")) and not VALID_PATH.match(rel):
            error(f"{rel}: только строчные латинские буквы, цифры, . _ -")
        if path.suffix in (".json", ".mcmeta"):
            try:
                parsed[path] = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                error(f"{rel}: невалидный JSON: {exc}")
        elif path.suffix == ".png":
            check_png(path, project)
    mcmeta = project / "pack.mcmeta"
    if mcmeta in parsed:
        check_mcmeta(project, parsed[mcmeta])
    elif not mcmeta.is_file():
        error("Нет pack.mcmeta в корне пака")
    check_assets(project, parsed)
    pack = parsed.get(mcmeta, {})
    if (major(pack.get("pack", {}).get("min_format")) or 0) >= 121:  # 121 = датапак 26.3
        errors.extend(old_format_errors(project / "data", project))
        check_time_check(project, parsed)
        check_commands(project, major(pack["pack"]["min_format"]))

    if errors:
        for msg in errors:
            print(f"::error::{msg}")
        sys.exit(1)

    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"{project.name}.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for path in files:
            # Фиксированная дата: одинаковые файлы дают одинаковый SHA-1.
            info = zipfile.ZipInfo(path.relative_to(project).as_posix(), (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())
    sha1 = hashlib.sha1(archive.read_bytes()).hexdigest()
    print(f"{archive.name}\nSHA-1: {sha1}")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(f"`{archive.name}` — resource-pack-sha1: `{sha1}`\n")


if __name__ == "__main__":
    main()
