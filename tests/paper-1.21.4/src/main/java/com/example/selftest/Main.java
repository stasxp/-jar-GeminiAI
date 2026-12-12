package com.example.selftest;

import net.kyori.adventure.text.Component;
import org.bukkit.plugin.java.JavaPlugin;

public final class Main extends JavaPlugin {
    @Override
    public void onEnable() {
        getComponentLogger().info(Component.text("selftest ok"));
    }
}
