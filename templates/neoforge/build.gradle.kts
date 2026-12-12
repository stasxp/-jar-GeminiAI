plugins {
    id("net.neoforged.moddev") version "2.0.78"
    `maven-publish`
}

val modId: String by project
val mavenGroup: String by project
val modVersion: String by project
val neoVersion: String by project
val javaVersion: String by project

version = modVersion
group = mavenGroup

base {
    archivesName.set(modId)
}

repositories {
    mavenCentral()
    maven("https://maven.neoforged.net/releases")
}

neoForge {
    version = neoVersion
}

java {
    toolchain.languageVersion.set(JavaLanguageVersion.of(javaVersion.toInt()))
}

tasks.withType<JavaCompile>().configureEach {
    options.release.set(javaVersion.toInt())
    options.encoding = "UTF-8"
}
