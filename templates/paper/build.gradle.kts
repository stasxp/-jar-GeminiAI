plugins {
    java
}

fun prop(name: String) = providers.gradleProperty(name).get()

group = prop("maven_group")
version = prop("mod_version")
base.archivesName.set(prop("mod_id"))

repositories {
    mavenCentral()
    maven("https://repo.papermc.io/repository/maven-public/")
}

dependencies {
    val mc = prop("minecraft_version")
    val api = if (mc.startsWith("1.")) "$mc-R0.1-SNAPSHOT" else "$mc.build.+"
    compileOnly("io.papermc.paper:paper-api:$api")
}

java {
    toolchain.languageVersion.set(JavaLanguageVersion.of(prop("java_version").toInt()))
}

tasks.withType<JavaCompile>().configureEach {
    options.encoding = "UTF-8"
}

tasks.processResources {
    val v = project.version.toString()
    inputs.property("version", v)
    filesMatching(listOf("plugin.yml", "paper-plugin.yml")) {
        filter { it.replace("\${version}", v) }
    }
}
