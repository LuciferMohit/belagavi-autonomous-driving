import unreal

# Check all plugins via AssetRegistry or Engine
try:
    plugins = unreal.PluginSubsystem().get_all_plugins()
    unreal.log_warning(f"Found {len(plugins)} total plugins from PluginSubsystem")
    for p in plugins:
        name = p.get_name()
        if any(k in name.lower() for k in ["learn", "chaos", "python"]):
            unreal.log_warning(f"  Plugin: {name}, enabled: {p.is_enabled()}, mounted: {p.is_mounted()}")
except Exception as e:
    unreal.log_warning(f"PluginSubsystem failed: {e}")
