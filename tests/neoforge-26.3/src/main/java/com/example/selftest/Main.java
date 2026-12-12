package com.example.selftest;

import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.common.Mod;
import net.neoforged.neoforge.registries.DeferredRegister;

@Mod("selftest")
public final class Main {
    private static final DeferredRegister.Items ITEMS = DeferredRegister.createItems("selftest");

    public Main(IEventBus modBus) {
        ITEMS.registerSimpleItem("test_item");
        ITEMS.register(modBus);
    }
}
