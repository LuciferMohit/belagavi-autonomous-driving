"""Create the pilot's Canvas-root UMG asset with Unreal's Python commandlet."""

import json

import unreal


def main():
    folder = "/Game/KhadeBazarPilot/UI"
    name = "WBP_KhadeRouteMenu"
    path = f"{folder}/{name}"
    if unreal.EditorAssetLibrary.does_asset_exist(path):
        return
    cls = unreal.load_class(None, "/Script/UMGEditor.UMGEditorProjectSettings")
    defaults = unreal.get_default_object(cls)
    props = ("bUseWidgetTemplateSelector", "DefaultRootWidget")
    previous = unreal.ToolsetLibrary.get_object_properties(defaults, list(props))
    canvas = unreal.CanvasPanel.static_class().get_path_name()
    new_values = json.dumps({props[0]: False, props[1]: {"refPath": canvas}})
    try:
        if not unreal.ToolsetLibrary.set_object_properties(defaults, new_values):
            raise RuntimeError("Could not set the temporary canvas factory defaults")
        factory = unreal.WidgetBlueprintFactory()
        factory.set_editor_property("parent_class", unreal.UserWidget)
        widget = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            name, folder, unreal.WidgetBlueprint, factory)
    finally:
        unreal.ToolsetLibrary.set_object_properties(defaults, previous)
    if not widget or not unreal.EditorAssetLibrary.save_loaded_asset(widget):
        raise RuntimeError("Could not save the Khade route menu")
    tree = unreal.load_object(None, widget.get_path_name() + ":WidgetTree")
    if not unreal.find_object(tree, "CanvasPanel_0"):
        raise RuntimeError("The route menu has no CanvasPanel_0 root widget")
    unreal.log("Khade route menu Canvas root saved")


if __name__ == "__main__":
    main()
