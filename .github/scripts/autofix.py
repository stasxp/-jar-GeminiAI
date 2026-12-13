"""Чинит известные ошибки «по старой памяти» в коде Fabric/NeoForge для 26.x до компиляции.

Только механические замены, проверенные на настоящих сборках и исходниках Fabric API.
Новое правило добавляется в функцию fix().
"""
import re


def split_args(text, start):
    """start — позиция после '('. Возвращает (аргументы, позиция после ')') или None."""
    depth, args, last, i = 0, [], start, start
    while i < len(text):
        ch = text[i]
        if ch in "\"'":
            i += 1
            while i < len(text) and text[i] != ch:
                i += 2 if text[i] == "\\" else 1
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                args.append(text[last:i])
                return args, i + 1
            depth -= 1
        elif ch == "," and depth == 0:
            args.append(text[last:i])
            last = i + 1
        i += 1
    return None


def rewrite_calls(text, pattern, rewrite):
    """Для каждого вызова, подходящего под pattern (заканчивается на '('), вызывает rewrite(match, args)."""
    pos, count = 0, 0
    while True:
        match = re.compile(pattern).search(text, pos)
        if not match:
            return text, count
        parsed = split_args(text, match.end())
        new = rewrite(match, parsed[0]) if parsed else None
        if new is None:
            pos = match.end()
            continue
        text = text[:match.start()] + new + text[parsed[1]:]
        pos = match.start() + 1
        count += 1


def add_import(text, name):
    if f"import {name};" in text:
        return text
    return re.sub(r"^(package [\w.]+;\n)", rf"\1\nimport {name};", text, count=1, flags=re.M)


def fix(text, mc):
    notes = []

    def sub(pattern, new, label, since=(26, 1), imports=()):
        nonlocal text
        if mc < since:
            return
        text, count = re.subn(pattern, new, text, flags=re.M)
        if count:
            notes.append(f"{label} ({count})")
            for name in imports:
                text = add_import(text, name)

    # Fabric API
    sub(r"net\.fabricmc\.fabric\.api\.itemgroup\.v1\.ItemGroupEvents",
        "net.fabricmc.fabric.api.creativetab.v1.CreativeModeTabEvents", "импорт ItemGroupEvents")
    sub(r"\bItemGroupEvents\.modifyEntriesEvent\b", "CreativeModeTabEvents.modifyOutputEvent",
        "ItemGroupEvents → CreativeModeTabEvents")
    sub(r"\bplayS2C\(\)", "clientboundPlay()", "playS2C → clientboundPlay")
    sub(r"\bplayC2S\(\)", "serverboundPlay()", "playC2S → serverboundPlay")
    sub(r"\b(START|END)_WORLD_TICK\b", r"\1_LEVEL_TICK", "WORLD_TICK → LEVEL_TICK")

    # Minecraft
    sub(r"net\.minecraft\.util\.Identifier\b", "net.minecraft.resources.Identifier", "пакет Identifier")
    sub(r"\bResourceLocation\b", "Identifier", "ResourceLocation → Identifier")
    sub(r"\bSoundEvents\.LEASH_KNOT_PLACE\b", "SoundEvents.LEAD_TIED", "звук LEASH_KNOT_PLACE → LEAD_TIED")
    sub(r"\bSoundEvents\.LEASH_KNOT_BREAK\b", "SoundEvents.LEAD_BREAK", "звук LEASH_KNOT_BREAK → LEAD_BREAK")
    sub(r"\bRenderTypes\.entityCutoutNoCull\b", "RenderTypes.entityCutout", "entityCutoutNoCull → entityCutout")
    sub(r"import net\.minecraft\.client\.renderer\.LightTexture;",
        "import net.minecraft.util.LightCoordsUtil;", "импорт LightTexture")
    sub(r"\bLightTexture\.", "LightCoordsUtil.", "LightTexture → LightCoordsUtil",
        imports=["net.minecraft.util.LightCoordsUtil"])
    sub(r"\bLevelRenderer\.getLightColor\(", "LightCoordsUtil.getLightCoords(", "getLightColor → getLightCoords",
        imports=["net.minecraft.util.LightCoordsUtil"])
    sub(r"\bhurtMarked\b", "syncVelocity", "hurtMarked → syncVelocity", since=(26, 3))
    sub(r"net\.minecraft\.world\.entity\.player\.Prediction\b", "net.minecraft.util.Prediction",
        "пакет Prediction", since=(26, 3))

    # 26.3: рендер и клавиши (ввод переехал с GLFW на SDL)
    sub(r"net\.minecraft\.client\.renderer\.state\.CameraRenderState\b",
        "net.minecraft.client.renderer.state.level.CameraRenderState", "пакет CameraRenderState", since=(26, 3))
    sub(r"\.mulPose\(\s*Axis\.([XYZ][PN])\.rotationDegrees\(((?:[^()\n]|\([^()\n]*\))*)\)\s*\)",
        r".rotateDegrees(Axis.\1, \2)", "mulPose → rotateDegrees", since=(26, 3))
    sub(r"\bInputConstants\.Type\.KEYSYM\b", "InputConstants.Type.KEYBOARD", "KEYSYM → KEYBOARD", since=(26, 3))
    sub(r"\bGLFW\.GLFW_KEY_([A-Z])\b", r"InputConstants.KEY_\1", "клавиша GLFW → InputConstants",
        since=(26, 3), imports=["com.mojang.blaze3d.platform.InputConstants"])
    if mc >= (26, 3) and not re.search(r"\bGLFW\.", text):
        text = re.sub(r"^import org\.lwjgl\.glfw\.GLFW;\n", "", text, flags=re.M)

    # Обрезанные при копировании дженерики: "Iterator> it = ..." -> "var it = ..."
    sub(r"^(\s*)(?:Iterator|Map\.Entry|Map|List|Set|Optional)>+[ \t]+(\w+)[ \t]*=", r"\1var \2 =",
        "обрезанный тип → var", since=(0,))

    if mc >= (26, 1):
        def message(match, args):
            if len(args) != 2 or args[1].strip() not in ("true", "false"):
                return None
            name = "sendOverlayMessage" if args[1].strip() == "true" else "sendSystemMessage"
            return f".{name}({args[0].rstrip()})"

        text, count = rewrite_calls(text, r"\.displayClientMessage\(", message)
        if count:
            notes.append(f"displayClientMessage → sendOverlayMessage ({count})")

    if mc >= (26, 3):
        prediction = "net.minecraft.util.Prediction.SERVER_ONLY"

        def drop(match, args):
            if len(args) != 2 or args[1].strip() not in ("true", "false"):
                return None
            return f"{match.group(0)}{args[0]},{args[1]}, {prediction})"

        def give_back(match, args):
            if len(args) != 1 or not args[0].strip():
                return None
            return f"{match.group(0)}{args[0]}, {prediction})"

        def block_properties(match, args):
            # NeoForge: третьим аргументом нужен Supplier, а не готовые Properties
            if len(args) != 3 or not args[2].strip().startswith("BlockBehaviour.Properties."):
                return None
            third = args[2].replace("BlockBehaviour.Properties.", "() -> BlockBehaviour.Properties.", 1)
            return f"{match.group(0)}{args[0]},{args[1]},{third})"

        for pattern, rewrite, label in (
                (r"\.registerBlock\(", block_properties, "registerBlock: Properties → Supplier"),
                (r"\b(?:player|wearer|owner|target|serverPlayer)\.drop\(", drop, "drop: добавлен Prediction"),
                (r"\.placeItemBackInInventory\(", give_back, "placeItemBackInInventory: добавлен Prediction")):
            text, count = rewrite_calls(text, pattern, rewrite)
            if count:
                notes.append(f"{label} ({count})")

    return text, notes
