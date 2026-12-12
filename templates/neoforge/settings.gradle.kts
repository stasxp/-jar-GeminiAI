pluginManagement {
    repositories {
        maven("https://maven.neoforged.net/releases") {
            name = "NeoForged"
        }
        mavenCentral()
        gradlePluginPortal()
    }
}

rootProject.name = providers.gradleProperty("mod_id").getOrElse("neoforge-mod")
