import unreal

level_subsystem = unreal.get_editor_subsystem(unreal.LevelEditorSubsystem)
unreal.log_warning(f"LevelEditorSubsystem: {level_subsystem}")
unreal.log_warning(f"Is in play in editor: {level_subsystem.is_in_play_in_editor()}")
