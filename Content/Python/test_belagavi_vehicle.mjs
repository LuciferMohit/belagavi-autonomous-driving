import { readFile, writeFile } from 'node:fs/promises';
import { UnrealMCPClient } from './unreal_mcp_client.mjs';

const track = JSON.parse(await readFile('RL/circuit_track_points.json', 'utf8'));
const [spawnX, spawnY] = track.spawn.location_cm;
const roadZ = track.points[0].z;
const client = new UnrealMCPClient();
await client.initialize();
let started = false;

try {
  const running = await client.call('EditorToolset.EditorAppToolset.IsPIERunning');
  if (JSON.parse(running.content[0].text).returnValue) {
    throw new Error('A Play session is already active; it will not be stopped by this test');
  }
  console.log('START', JSON.stringify(await client.call('EditorToolset.EditorAppToolset.StartPIE', {
    options: { bSimulate: false, playMode: 'PlayMode_InViewPort', warmupSeconds: 3 },
  })));
  started = true;
  const script = `import json

def call(name, args):
    return execute_tool(name, json.dumps(args))

def run():
    cars = call("editor_toolset.toolsets.scene.SceneTools.find_actors", {
        "name": "", "tag": "", "collision_channels": [],
        "actor_type": {"refPath": "/Game/VehicleTemplate/Blueprints/SportsCar/BP_VehicleAdvSportsCar.BP_VehicleAdvSportsCar_C"},
    })["returnValue"]
    if len(cars) != 1:
        raise RuntimeError("Expected one sports car, found %d" % len(cars))
    transform = call("editor_toolset.toolsets.actor.ActorTools.get_actor_transform", {"actor": cars[0]})["returnValue"]
    return {"actor": cars[0], "transform": transform}
`;
  const result = await client.call('editor_toolset.toolsets.programmatic.ProgrammaticToolset.execute_tool_script', { script });
  if (result.isError) throw new Error(JSON.stringify(result));
  const vehicle = JSON.parse(JSON.parse(result.content[0].text).returnValue);
  console.log('VEHICLE', JSON.stringify(vehicle, null, 2));
  const position = vehicle.transform.location;
  if (Math.abs(position.x - spawnX) > 50 || Math.abs(position.y - spawnY) > 50 || position.z < roadZ + 3 || position.z > roadZ + 58) {
    throw new Error('The sports car did not settle within the expected spawn area');
  }
  const capture = await client.call('EditorToolset.EditorAppToolset.CaptureViewport', {
    captureTransform: null, annotations: null, bShowUI: false,
  });
  const image = JSON.parse(capture.content[0].text).returnValue.image;
  await writeFile('Saved/Belagavi_Vehicle.png', Buffer.from(image.data, 'base64'));
  const editorCapture = await client.call('EditorToolset.EditorAppToolset.CaptureEditorImage');
  const editorImage = JSON.parse(editorCapture.content[0].text).returnValue;
  await writeFile('Saved/Belagavi_Vehicle_PlayWindow.png', Buffer.from(editorImage.data, 'base64'));
  console.log('SCREENSHOTS Saved/Belagavi_Vehicle.png and Saved/Belagavi_Vehicle_PlayWindow.png');
} finally {
  if (started) console.log('STOP', JSON.stringify(await client.call('EditorToolset.EditorAppToolset.StopPIE')));
}

const roadResult = await client.call('editor_toolset.toolsets.programmatic.ProgrammaticToolset.execute_tool_script', {
  script: `import json

def run():
    distance = execute_tool("editor_toolset.toolsets.scene.SceneTools.trace_world", json.dumps({
        "start": {"x": ${spawnX}, "y": ${spawnY}, "z": 20000.0},
        "end": {"x": ${spawnX}, "y": ${spawnY}, "z": 0.0},
    }))["returnValue"]
    return {"distance": distance}
`,
});
const distance = JSON.parse(JSON.parse(roadResult.content[0].text).returnValue).distance;
const roadHeight = 20000 - distance;
if (!Number.isFinite(roadHeight) || Math.abs(roadHeight - roadZ) > 0.01) throw new Error(`Expected road at Z=${roadZ} cm, got ${roadHeight}`);
console.log(`ROAD_AT_SPAWN ${roadHeight} cm`);
