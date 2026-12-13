import { UnrealMCPClient } from './unreal_mcp_client.mjs';

const [folder = 'Buildings', startText = '0', countText = '100'] = process.argv.slice(2);
const start = Number(startText);
const count = Number(countText);
if (!['Roads', 'Buildings', 'Ground'].includes(folder) || !Number.isInteger(start) || start < 0 || !Number.isInteger(count) || count < 1 || count > 100) {
  throw new Error('Usage: node apply_belagavi_materials.mjs [Roads|Buildings|Ground] [start] [count: 1-100]');
}
const client = new UnrealMCPClient();
await client.initialize();
const script = `import json

def call(name,args):
    return execute_tool(name,json.dumps(args))

def run():
    actors=call("editor_toolset.toolsets.scene.SceneTools.get_actors_in_folder",{"folder_path":"BelagaviCity/${folder}","recursive":False})["returnValue"]
    if ${start} >= len(actors):
        raise ValueError("Start index is outside the actor list")
    name="MI_Belagavi${folder === 'Ground' ? 'Ground' : folder.slice(0, -1)}"
    material={"refPath":"/Game/Belagavi/Materials/"+name+"."+name}
    updated=0
    unchanged=0
    batch=actors[${start}:${start + count}]
    for actor in batch:
        root=call("editor_toolset.toolsets.actor.ActorTools.get_root_component",{"actor":actor})["returnValue"]
        values=json.loads(call("editor_toolset.toolsets.object.ObjectTools.get_properties",{"instance":root,"properties":["OverrideMaterials"]})["returnValue"])
        if values["OverrideMaterials"] == [material]:
            unchanged+=1
        else:
            call("editor_toolset.toolsets.object.ObjectTools.set_properties",{"instance":root,"values":json.dumps({"OverrideMaterials":[material]})})
            updated+=1
    verified=0
    for actor in batch:
        root=call("editor_toolset.toolsets.actor.ActorTools.get_root_component",{"actor":actor})["returnValue"]
        values=json.loads(call("editor_toolset.toolsets.object.ObjectTools.get_properties",{"instance":root,"properties":["OverrideMaterials"]})["returnValue"])
        if values["OverrideMaterials"] == [material]:
            verified+=1
    return {"folder":"${folder}","start":${start},"updated":updated,"unchanged":unchanged,"verified":verified,"batch_size":len(batch),"total":len(actors)}
`;
const result = await client.call('editor_toolset.toolsets.programmatic.ProgrammaticToolset.execute_tool_script', { script });
const payload = JSON.parse(result.content[0].text);
console.log(result.isError ? payload : payload.returnValue);
if (result.isError) process.exitCode = 1;
