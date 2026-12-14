"""Готовит один проект к сборке: тип, версии Java/Gradle, шаблон Gradle, ранние проверки."""
import json
import os
import re
import shutil
import sys
import urllib.request
from pathlib import Path

import autofix

ROOT = Path(__file__).resolve().parents[2]
VERSIONS = json.loads((ROOT / "templates/versions.json").read_text(encoding="utf-8"))


def fail(msg):
    """Останавливает сборку и кладёт причину в errors.txt, чтобы её можно было отправить Gemini."""
    print(f"::error::{msg}")
    out = ROOT / "release_output"
    out.mkdir(exist_ok=True)
    name = Path(sys.argv[1]).name if len(sys.argv) > 1 else "?"
    text = (f"Сборка проекта {name} упала. Исправь только эти ошибки, ничего другого не меняй, "
            f"и выдай весь проект одним блоком.\n\n{msg}\n")
    (out / "errors.txt").write_text(text, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(f"## Сборка {name} упала\n\n````text\n{text}````\n")
    sys.exit(1)


def read_props(path):
    props = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith(("#", "!")) and "=" in line:
                key, value = line.split("=", 1)
                props[key.strip()] = value.strip()
    return props


def mc_tuple(version):
    if not re.fullmatch(r"\d+(\.\d+){1,2}", version):
        fail(f"minecraft_version={version!r}: нужна точная версия, например 1.21.4 или 26.3")
    return tuple(int(x) for x in version.split("."))


def java_for(mc):
    if mc[0] >= 26:
        return 25
    return 21 if mc >= (1, 20, 5) else 17


def neo_version_for(mc_string):
    parts = mc_string.split(".")
    if parts[0] == "1":  # 1.21.4 -> 21.4.+ ; 1.21 -> 21.0.+
        return f"{parts[1]}.{parts[2] if len(parts) > 2 else 0}.+"
    if len(parts) == 2:  # 26.3 -> 26.3.0.+
        parts.append("0")
    return ".".join(parts) + ".+"


NEOFORGE_METADATA = "https://maven.neoforged.net/releases/net/neoforged/neoforge/maven-metadata.xml"


def pick_neo(wanted, available):
    """'26.3.0.+' -> самая новая точная версия; стабильная важнее beta."""
    found = [v for v in available if v.startswith(wanted[:-1]) and "+" not in v]
    stable = [v for v in found if "-" not in v]
    if not found:
        return None
    return max(stable or found, key=lambda v: [int(n) for n in re.findall(r"\d+", v)])


def resolve_neo(wanted):
    # ModDevGradle не умеет версии с "+", поэтому берём точную из Maven NeoForge.
    try:
        with urllib.request.urlopen(NEOFORGE_METADATA, timeout=30) as response:
            xml = response.read().decode()
    except OSError as exc:
        fail(f"Не удалось получить список версий NeoForge: {exc}. Укажи точный neo_version в gradle.properties")
    version = pick_neo(wanted, re.findall(r"<version>([^<]+)</version>", xml))
    if not version:
        fail(f"NeoForge {wanted} не найден: для этой версии Minecraft его ещё нет?")
    return version


BINARY = {".png", ".ogg", ".nbt", ".jar", ".ttf", ".otf"}


def unpack_bundle(bundle, project):
    """projects/<имя>.txt -> projects/<имя>/. Текст берётся только из файла, картинки и звуки можно держать в папке."""
    files, name, lines, ended = {}, None, [], False

    def flush():
        if name is None:
            return
        body = lines[:]
        while body and not body[-1].strip():
            body.pop()
        while body and not body[0].strip():
            body.pop(0)
        if len(body) > 1 and body[0].startswith("```") and body[-1].strip() == "```":
            body = body[1:-1]
        files[name] = "\n".join(body) + "\n"

    for line in bundle.read_text(encoding="utf-8-sig").splitlines():
        start = re.match(r"^=== FILE: (.+?) ===\s*$", line)
        if start:
            flush()
            name, lines = start.group(1).strip().strip("`").replace("\\", "/"), []
            name = re.sub(rf"^(projects/)?{re.escape(project.name)}/", "", name)
            if name.startswith("/") or ".." in name.split("/") or ":" in name:
                fail(f"{bundle.name}: недопустимый путь {name}")
            if files and name == next(iter(files)):
                # Gemini оборвал ответ и начал заново: верна только последняя попытка.
                print(f"::warning::{bundle.name}: проект начат заново, оборванное начало отброшено")
                files.clear()
            if name in files:
                fail(f"{bundle.name}: файл {name} указан дважды")
        elif re.match(r"^=== END ===\s*$", line):
            flush()
            name, ended = None, True
            break
        else:
            lines.append(line)
    if not ended:
        fail(f"{bundle.name}: нет строки '=== END ===' в конце. Ответ скопирован не полностью или Gemini его оборвал")
    if not files:
        fail(f"{bundle.name}: не найдено ни одной строки '=== FILE: путь ==='")
    if project.is_dir():
        for old in project.rglob("*"):
            if old.is_file() and old.suffix not in BINARY:
                old.unlink()
    for path, text in files.items():
        target = project / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    print(f"Распаковано файлов из {bundle.name}: {len(files)}")
    return list(files)


def apply_autofix(project, mc, bundled):
    """Чинит известные ошибки Gemini. Для проекта-файла сохраняет исправленную версию в Artifacts."""
    total = []
    for path in sorted((project / "src").rglob("*.java")):
        text, notes = autofix.fix(path.read_text(encoding="utf-8"), mc)
        if notes:
            path.write_text(text, encoding="utf-8")
            total += [f"{path.name}: {note}" for note in notes]
    if not total:
        return
    for note in total:
        print(f"::warning::Исправлено автоматически — {note}")
    if bundled:
        out = ROOT / "release_output"
        out.mkdir(exist_ok=True)
        text = "".join(f"=== FILE: {name} ===\n" + (project / name).read_text(encoding="utf-8") for name in bundled)
        (out / f"{project.name}.fixed.txt").write_text(text + "=== END ===\n", encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(f"### {project.name}: исправлено автоматически\n\n" + "".join(f"- {n}\n" for n in total))
            if bundled:
                fh.write(f"\nИсправленный файл `{project.name}.fixed.txt` лежит в Artifacts: "
                         "прикрепляй к Gemini именно его.\n")


def detect_kind(project):
    res = project / "src/main/resources"
    if (res / "fabric.mod.json").is_file():
        return "fabric"
    if (res / "META-INF/neoforge.mods.toml").is_file():
        return "neoforge"
    if (res / "plugin.yml").is_file() or (res / "paper-plugin.yml").is_file():
        return "paper"
    if (project / "pack.mcmeta").is_file():
        return "pack"
    if any((project / f).is_file() for f in ("build.gradle", "build.gradle.kts", "pom.xml")):
        return "custom"
    fail(f"{project.name}: не понял тип проекта. Нужен plugin.yml, fabric.mod.json, "
         "neoforge.mods.toml, pack.mcmeta или свой build.gradle(.kts)/pom.xml")


def require_class(project, fqcn, where):
    base = fqcn.split("::")[0].split("$")[0].replace(".", "/")
    for source_root, ext in (("src/main/java", ".java"), ("src/main/kotlin", ".kt"), ("src/client/java", ".java")):
        if (project / source_root / (base + ext)).is_file():
            return
    fail(f"{where}: класс {fqcn} указан, но файла src/main/java/{base}.java нет")


def check_sources(project, kind):
    res = project / "src/main/resources"
    for path in res.rglob("*") if res.is_dir() else []:
        if path.suffix in (".json", ".mcmeta"):
            try:
                json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                fail(f"Невалидный JSON {path.relative_to(project)}: {exc}")
    if kind == "paper":
        for name in ("plugin.yml", "paper-plugin.yml"):
            yml = res / name
            if yml.is_file():
                match = re.search(r"^main:\s*['\"]?([\w.$]+)", yml.read_text(encoding="utf-8"), re.M)
                if not match:
                    fail(f"{name}: нет поля main")
                require_class(project, match.group(1), name)
    if kind == "fabric":
        meta = json.loads((res / "fabric.mod.json").read_text(encoding="utf-8"))
        for entries in meta.get("entrypoints", {}).values():
            for entry in entries:
                require_class(project, entry["value"] if isinstance(entry, dict) else entry, "fabric.mod.json")


def tint_sources(node):
    if isinstance(node, dict):
        if node.get("type") in ("minecraft:dye", "dye", "minecraft:firework", "firework") and "default" in node:
            yield node["type"], node["default"]
        for value in node.values():
            yield from tint_sources(value)
    elif isinstance(node, list):
        for value in node:
            yield from tint_sources(value)


def model_refs(node):
    if isinstance(node, dict):
        if node.get("type") in ("minecraft:model", "model") and isinstance(node.get("model"), str):
            yield node["model"]
        for value in node.values():
            yield from model_refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from model_refs(value)


def check_mod_resources(project, mc):
    """То, что компилируется, но ломается в игре. Ошибки останавливают сборку, остальное — предупреждения."""
    res = project / "src/main/resources"
    errors, warnings = [], []

    if mc >= (1, 21):
        for old in ("functions", "recipes", "loot_tables", "advancements", "predicates", "structures",
                    "item_modifiers", "tags/functions", "tags/blocks", "tags/items"):
            for bad in res.glob(f"data/*/{old}"):
                errors.append(f"{bad.relative_to(project)}: с 1.21 папка называется в единственном числе")

    if mc >= (26, 3):
        for path in sorted(res.glob("data/*/loot_table/**/*.json")):
            if re.search(r'"(conditions|functions)"\s*:', path.read_text(encoding="utf-8")):
                errors.append(f"{path.relative_to(project)}: старый формат таблицы добычи. В 26.3 вместо "
                              '"conditions": [{"condition": id}] пиши "condition": {"type": id}, '
                              'вместо "functions": [{"function": id}] пиши "modifier": [{"type": id}]')

    for path in sorted(res.glob("assets/*/items/**/*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        where = path.relative_to(project)
        for kind, value in tint_sources(data):
            if isinstance(value, int) and 0 < value <= 0xFFFFFF:
                errors.append(f"{where}: default={value} у {kind} прозрачный, слой будет невидимым. "
                              f"Нужно отрицательное ARGB-число: {value - 0x1000000}")
        namespaces = {p.name for p in (res / "assets").iterdir()} - {"minecraft"}
        for ref in model_refs(data):
            space, name = ref.split(":", 1) if ":" in ref else ("minecraft", ref)
            if space in namespaces and not (res / "assets" / space / "models" / f"{name}.json").is_file():
                errors.append(f"{where}: нет модели assets/{space}/models/{name}.json")

    keys = set()
    for path in sorted((project / "src/main/java").rglob("*.java")):
        text = path.read_text(encoding="utf-8")
        keys.update(re.findall(r'Component\.translatable\(\s*"([^"]+)"\s*[,)]', text))
        client = re.search(r"^import\s+(net\.minecraft\.client\.|net\.fabricmc\.fabric\.api\.client\.)", text, re.M)
        if client and "client" not in path.relative_to(project / "src/main/java").parts[:-1]:
            warnings.append(f"{path.name}: клиентский импорт вне пакета client/ (выделенный сервер может упасть)")

    mod_ids = {p.name for p in (res / "assets").iterdir()} - {"minecraft"} if (res / "assets").is_dir() else set()
    own = {k for k in keys if any(m in k.split(".") for m in mod_ids)}
    for lang in sorted(res.glob("assets/*/lang/*.json")):
        missing = sorted(own - set(json.loads(lang.read_text(encoding="utf-8"))))
        if missing:
            warnings.append(f"{lang.name}: нет перевода для {', '.join(missing[:8])}")

    for note in warnings:
        print(f"::warning::{note}")
    if errors:
        fail("\n".join(errors))


def main(project_arg):
    project = (ROOT / project_arg).resolve()
    bundle = project.parent / f"{project.name}.txt"
    bundled = unpack_bundle(bundle, project) if bundle.is_file() else None
    if not project.is_dir():
        fail(f"Нет папки {project_arg}")
    kind = detect_kind(project)
    out = {"kind": kind, "tool": "none", "java": 25, "gradle": VERSIONS["gradle"], "gradle_java": 25}

    if kind != "pack":
        check_sources(project, kind)
        props = read_props(project / "gradle.properties")
        own_build = any((project / f).is_file() for f in ("build.gradle", "build.gradle.kts", "pom.xml"))
        version = props.get("minecraft_version")
        if not version and not own_build:
            fail(f"{project.name}: добавь minecraft_version=... в gradle.properties")
        mc = mc_tuple(version) if version else (1, 21)
        out["java"] = int(props.get("java_version") or java_for(mc))
        if kind in ("fabric", "neoforge"):
            check_mod_resources(project, mc)
            apply_autofix(project, mc, bundled)
        out["gradle"] = props.get("gradle_version") or VERSIONS["gradle"]

        if not own_build:
            defaults = {
                "org.gradle.jvmargs": "-Xmx2G",
                "mod_id": project.name.replace("-", "_").lower(),
                "maven_group": "com.example",
                "mod_version": "1.0.0",
                "java_version": str(out["java"]),
            }
            template = kind
            if kind == "fabric":
                template = "fabric" if mc[0] >= 26 else "fabric-remap"
                defaults["loader_version"] = VERSIONS["fabric_loader"]
                defaults.update(VERSIONS["fabric"].get(version, {}))
                needed = ["fabric_api_version"] + ([] if mc[0] >= 26 else ["yarn_mappings"])
                missing = [k for k in needed if k not in props and k not in defaults]
                if missing:
                    fail(f"Версии {version} нет в templates/versions.json. "
                         f"Укажи в gradle.properties: {', '.join(missing)}")
            if kind == "neoforge":
                defaults["neo_version"] = neo_version_for(version)
            merged = {**defaults, **props}
            if kind == "neoforge" and merged["neo_version"].endswith("+"):
                merged["neo_version"] = resolve_neo(merged["neo_version"])
                print(f"NeoForge {merged['neo_version']}")
            (project / "gradle.properties").write_text(
                "".join(f"{k}={v}\n" for k, v in merged.items()), encoding="utf-8")
            for source in (ROOT / "templates" / template).iterdir():
                if not (project / source.name).exists():
                    shutil.copy(source, project / source.name)
            print(f"Шаблон: templates/{template}, Minecraft {version}")

        out["tool"] = "maven" if (project / "pom.xml").is_file() else "gradle"
        # Gradle 9.1+ запускается на Java 25 (этого требует новый Loom); старый Gradle не умеет.
        gradle = tuple(int(x) for x in re.findall(r"\d+", out["gradle"])[:2])
        out["gradle_java"] = 25 if gradle >= (9, 1) else max(out["java"], 17) if out["java"] < 25 else 21

    print(out)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write("".join(f"{k}={v}\n" for k, v in out.items()))


if __name__ == "__main__":
    main(sys.argv[1])
