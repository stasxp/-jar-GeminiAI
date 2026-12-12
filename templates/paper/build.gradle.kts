plugins {
    java
    id("com.gradleup.shadow") version "9.0.0-beta12"
}

val modId: String by project
val mavenGroup: String by project
val modVersion: String by project
val minecraftVersion: String by project
val javaVersion: String by project

group = mavenGroup
version = modVersion

repositories {
    mavenCentral()
    maven("https://repo.papermc.io/repository/maven-public/")
}

dependencies {
    val paperApiCoord = if (minecraftVersion.startsWith("26.")) {
        "io.papermc.paper:paper-api:${minecraftVersion}.build.+"
    } else {
        "io.papermc.paper:paper-api:${minecraftVersion}-R0.1-SNAPSHOT"
    }
    compileOnly(paperApiCoord)
}

java {
    toolchain.languageVersion.set(JavaLanguageVersion.of(javaVersion.toInt()))
}

tasks.withType<JavaCompile>().configureEach {
    options.encoding = "UTF-8"
    options.release.set(javaVersion.toInt())
}

tasks.jar {
    archiveClassifier.set("plain")
}

tasks.shadowJar {
    archiveClassifier.set("")
}

tasks.build {
    dependsOn(tasks.shadowJar)
}
