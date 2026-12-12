"""Готовит один проект к сборке: тип, версии Java/Gradle, шаблон Gradle, ранние проверки."""
import json
import os
import re
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VERSIONS = json.loads((ROOT / "templates/versions.json").read_text(encoding="utf-8"))


def fail(msg):
    print(f"::error::{msg}")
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


def main(project_arg):
    project = (ROOT / project_arg).resolve()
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
