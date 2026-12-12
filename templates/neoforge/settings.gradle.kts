pluginManagement {
    repositories {
        maven("https://maven.neoforged.net/releases")
        mavenCentral()
        gradlePluginPortal()
    }
}

rootProject.name = providers.gradleProperty("mod_id").get()
