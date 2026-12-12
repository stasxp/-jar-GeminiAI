plugins {
    id("net.fabricmc.fabric-loom-remap") version "1.19-SNAPSHOT"
}

fun prop(name: String) = providers.gradleProperty(name).get()

group = prop("maven_group")
version = prop("mod_version")
base.archivesName.set(prop("mod_id"))

dependencies {
    minecraft("com.mojang:minecraft:${prop("minecraft_version")}")
    mappings("net.fabricmc:yarn:${prop("yarn_mappings")}:v2")
    modImplementation("net.fabricmc:fabric-loader:${prop("loader_version")}")
    modImplementation("net.fabricmc.fabric-api:fabric-api:${prop("fabric_api_version")}")
}

java {
    toolchain.languageVersion.set(JavaLanguageVersion.of(prop("java_version").toInt()))
}

tasks.withType<JavaCompile>().configureEach {
    options.release.set(prop("java_version").toInt())
    options.encoding = "UTF-8"
}

tasks.processResources {
    val v = project.version.toString()
    inputs.property("version", v)
    filesMatching("fabric.mod.json") {
        filter { it.replace("\${version}", v) }
    }
}
