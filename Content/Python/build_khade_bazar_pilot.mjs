import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { UnrealMCPClient } from './unreal_mcp_client.mjs';

const root = new URL('../../', import.meta.url);
const network = JSON.parse(await readFile(new URL('SourceArt/KhadeBazarPilot/khade_bazar_network.json', root), 'utf8'));
const level = '/Game/KhadeBazarPilot/Maps/Lvl_KhadeBazarPilot';
const folder = '/Game/KhadeBazarPilot/Streets';
const client = new UnrealMCPClient(90000);

async function tool(name, args = {}) {
  const response = await client.call(name, args);
  if (response.isError) throw new Error(`${name}: ${JSON.stringify(response.content)}`);
  return JSON.parse(response.content[0].text).returnValue;
}

const call = (name, args) => tool(`editor_toolset.toolsets.${name}`, args);
const object = refPath => ({ refPath });
const scene = (method, args) => call(`scene.SceneTools.${method}`, args);
const assets = (method, args) => call(`asset.AssetTools.${method}`, args);
const staticMesh = (method, args) => call(`static_mesh.StaticMeshTools.${method}`, args);

await client.initialize();
if (await tool('EditorToolset.EditorAppToolset.IsPIERunning')) throw new Error('Stop Play in Editor first.');
if (await scene('get_current_level') !== level) await scene('load_level', { level_path: level });
if (await scene('get_current_level') !== level) throw new Error('Pilot level is unavailable. Run the Unreal setup first.');

const saved = [];
for (const entry of network.meshes) {
  const path = `${folder}/${entry.name}`;
  const mesh = await assets('exists', { path }) ? object(`${path}.${entry.name}`) :
    (await staticMesh('import_file', { folder_path: folder, asset_name: entry.name,
      source_file: fileURLToPath(new URL(entry.file, root)).replaceAll('\\', '/') }))[0];
  if (!mesh?.refPath?.startsWith(`${folder}/`)) throw new Error(`Unexpected imported mesh for ${entry.name}`);
  await staticMesh('set_nanite_enabled', { mesh, enabled: false });
  await staticMesh('remove_collisions', { mesh });
  const body = JSON.parse(await call('object.ObjectTools.get_properties', {
    instance: mesh, properties: ['BodySetup']
  })).BodySetup;
  if (!body?.refPath?.startsWith(mesh.refPath)) throw new Error(`Missing body setup for ${entry.name}`);
  const flag = entry.collision ? 'CTF_UseComplexAsSimple' : 'CTF_UseSimpleAsComplex';
  if (!await call('object.ObjectTools.set_properties', {
    instance: body, values: JSON.stringify({ CollisionTraceFlag: flag })
  })) throw new Error(`Could not configure collision on ${entry.name}`);
  const settings = JSON.parse(await call('object.ObjectTools.get_properties', {
    instance: body, properties: ['CollisionTraceFlag']
  }));
  if (settings.CollisionTraceFlag !== flag) throw new Error(`Wrong collision flag on ${entry.name}: ${JSON.stringify(settings)}`);
  const materialFolder = entry.material.startsWith('MI_KhadePilot') ?
    '/Game/KhadeBazarPilot/Materials' : '/Game/Belagavi/Materials';
  const slots = await staticMesh('get_material_slots', { mesh });
  for (const slot_name of slots) {
    await staticMesh('set_material', {
      mesh, slot_name, material: object(`${materialFolder}/${entry.material}.${entry.material}`)
    });
  }

  const bounds = await staticMesh('get_bounds', { mesh });
  const error = mirror => Math.max(
    Math.abs(bounds.min.x - entry.bounds_cm[0][0]), Math.abs(bounds.max.x - entry.bounds_cm[1][0]),
    Math.abs(bounds.min.z - entry.bounds_cm[0][2]), Math.abs(bounds.max.z - entry.bounds_cm[1][2]),
    Math.abs((mirror < 0 ? -bounds.max.y : bounds.min.y) - entry.bounds_cm[0][1]),
    Math.abs((mirror < 0 ? -bounds.min.y : bounds.max.y) - entry.bounds_cm[1][1])
  );
  const y = error(-1) < error(1) ? -1 : 1;
  if (error(y) > 1) throw new Error(`Mesh dimensions do not match source for ${entry.name}`);
  const xform = { location: { x: 0, y: 0, z: 0 }, rotation: { pitch: 0, yaw: 0, roll: 0 },
    scale: { x: 1, y, z: 1 } };
  const existing = await scene('find_actors', { name: entry.name, tag: '', collision_channels: [] });
  if (existing.length > 1) throw new Error(`Duplicate actor ${entry.name}`);
  const actor = existing[0] ?? await scene('add_to_scene_from_asset', {
    asset_path: mesh.refPath, name: entry.name, xform
  });
  const [component] = await call('actor.ActorTools.get_components', {
    actor, component_type: object('/Script/Engine.StaticMeshComponent')
  });
  if (!component) throw new Error(`Missing mesh component on ${entry.name}`);
  if (existing.length) {
    const mounted = JSON.parse(await call('object.ObjectTools.get_properties', {
      instance: component, properties: ['StaticMesh']
    })).StaticMesh;
    if (mounted?.refPath !== mesh.refPath && !await call('object.ObjectTools.set_properties', {
      instance: component, values: JSON.stringify({ StaticMesh: mesh })
    })) throw new Error(`Could not update the mesh on ${entry.name}`);
    await call('actor.ActorTools.set_actor_transform', { actor, xform });
  }
  await scene('set_actor_folder', { actor, folder_path: 'Pilot streets' });
  saved.push(mesh.refPath);
  console.log(`Placed ${entry.name}, bounds error ${error(y).toFixed(2)} cm`);
}
const starts = await scene('find_actors', { name: 'Pilot Player Start', tag: '', collision_channels: [] });
if (starts.length !== 1) throw new Error('Expected one pilot Player Start');
const [x, y, z] = network.spawn_cm;
await call('actor.ActorTools.set_actor_transform', {
  actor: starts[0], xform: { location: { x, y, z },
    rotation: { pitch: 0, yaw: network.spawn_yaw_deg, roll: 0 } }
});
if (!await assets('save_assets', { asset_paths: saved })) throw new Error('Could not save pilot meshes.');
if (!await assets('save_assets', { asset_paths: [level] })) throw new Error('Could not save pilot map.');
