import hashlib
import json
import os
import re
import sys
import zipfile
from pathlib import Path

VALID_PATH_RE = re.compile(r"^[a-z0-9/._-]+$")


def fail(msg: str) -> None:
    print(f"::error::{msg}")
    sys.exit(1)


def main() -> None:
    if len(sys.argv) < 3:
        fail("Использование: validate_pack.py <project_dir> <output_dir>")

    project_dir = Path(sys.argv[1]).resolve()
    output_dir = Path(sys.argv[2]).resolve()

    mcmeta_path = project_dir / "pack.mcmeta"
    if not mcmeta_path.is_file():
        fail(f"Не найден pack.mcmeta в {project_dir}")

    try:
        mcmeta = json.loads(mcmeta_path.read_text(encoding="utf-8"))
        if "pack" not in mcmeta or not isinstance(mcmeta["pack"], dict):
            fail("В pack.mcmeta отсутствует объект 'pack'")
    except Exception as exc:
        fail(f"Ошибка синтаксиса в pack.mcmeta: {exc}")

    # 1. Проверка путей и валидности всех JSON
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fname in files:
            if fname.startswith("."):
                continue
            full_path = Path(root) / fname
            rel_path = full_path.relative_to(project_dir).as_posix()

            if rel_path.startswith(("assets/", "data/")) and not VALID_PATH_RE.match(rel_path):
                fail(f"Недопустимые символы в пути (нужен строгий lowercase): {rel_path}")

            if fname.endswith((".json", ".mcmeta")):
                try:
                    json.loads(full_path.read_text(encoding="utf-8"))
                except Exception as exc:
                    fail(f"Невалидный JSON в {rel_path}: {exc}")

    # 2. Проверка шрифтов (ascent <= height и существование PNG)
    assets_dir = project_dir / "assets"
    if assets_dir.is_dir():
        for font_file in assets_dir.glob("*/font/*.json"):
            data = json.loads(font_file.read_text(encoding="utf-8"))
            for idx, provider in enumerate(data.get("providers", [])):
                if provider.get("type") == "bitmap":
                    ascent = provider.get("ascent")
                    height = provider.get("height", 8)
                    if ascent is None or ascent > height:
                        fail(
                            f"{font_file.relative_to(project_dir)}: провайдер #{idx} нарушает правило ascent ({ascent}) <= height ({height})"
                        )
                    tex_ref = provider.get("file", "")
                    if ":" in tex_ref:
                        ns, sub = tex_ref.split(":", 1)
                    else:
                        ns, sub = "minecraft", tex_ref
                    tex_path = assets_dir / ns / "textures" / sub
                    if not tex_path.is_file():
                        fail(
                            f"{font_file.relative_to(project_dir)}: не найдена текстура {tex_ref} (ожидался файл assets/{ns}/textures/{sub})"
                        )

        # 3. Проверка ссылок в Item Model Definitions (1.21.4+)
        for item_def in assets_dir.glob("*/items/*.json"):
            data = json.loads(item_def.read_text(encoding="utf-8"))
            model_obj = data.get("model", {})
            if isinstance(model_obj, dict) and model_obj.get("type") == "minecraft:model":
                model_ref = model_obj.get("model", "")
                if ":" in model_ref:
                    ns, sub = model_ref.split(":", 1)
                    if ns != "minecraft":
                        target_model = assets_dir / ns / "models" / f"{sub}.json"
                        if not target_model.is_file():
                            fail(
                                f"{item_def.relative_to(project_dir)}: модель {model_ref} не найдена по пути assets/{ns}/models/{sub}.json"
                            )

    # 4. Упаковка в .zip (pack.mcmeta строго в корне архива)
    pack_name = project_dir.name if project_dir.name not in ("", ".") else "minecraft_pack"
    zip_path = output_dir / f"{pack_name}.zip"

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(project_dir):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for fname in sorted(files):
                if fname.startswith("."):
                    continue
                full_path = Path(root) / fname
                arcname = full_path.relative_to(project_dir).as_posix()
                zf.write(full_path, arcname)

    sha1 = hashlib.sha1(zip_path.read_bytes()).hexdigest()
    print(f"Успешно собран архив: {zip_path.name}")
    print(f"SHA-1: {sha1}")

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as sf:
            sf.write(f"### Сборка пака `{zip_path.name}` завершена\n\n")
            sf.write(f"| Параметр | Значение |\n| :--- | :--- |\n")
            sf.write(f"| Файл | `{zip_path.name}` |\n")
            sf.write(f"| Размер | `{zip_path.stat().st_size}` байт |\n")
            sf.write(f"| **SHA-1** (`resource-pack-sha1`) | `{sha1}` |\n")


if __name__ == "__main__":
    main()
