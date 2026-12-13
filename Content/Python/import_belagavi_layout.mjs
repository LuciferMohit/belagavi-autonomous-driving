import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { UnrealMCPClient } from './unreal_mcp_client.mjs';

const root = new URL('../../', import.meta.url);
const network = JSON.parse(await readFile(new URL('SourceArt/BelagaviCity/layout.json', root), 'utf8'));
const level = '/Game/VehicleTemplate/Maps/Lvl_VehicleBasic';
const folder = '/Game/Belagavi/CityStreets';
const client = new UnrealMCPClient(240000);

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
if (await scene('get_current_level') !== level) throw new Error('Open the main Belagavi level.');

const saved = [];
for (const [kind,expected] of Object.entries(network.meshes)) {
  const entry = {name:'SM_City_' + kind, file:'SourceArt/BelagaviCity/' + kind + '.obj',
                 bounds_cm:expected, collision:kind !== 'Markings'};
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
  const bounds = await staticMesh('get_bounds', { mesh });
  const error = mirror => Math.max(
    Math.abs(bounds.min.x - entry.bounds_cm[0][0]), Math.abs(bounds.max.x - entry.bounds_cm[1][0]),
    Math.abs(bounds.min.z - entry.bounds_cm[0][2]), Math.abs(bounds.max.z - entry.bounds_cm[1][2]),
    Math.abs((mirror < 0 ? -bounds.max.y : bounds.min.y) - entry.bounds_cm[0][1]),
    Math.abs((mirror < 0 ? -bounds.min.y : bounds.max.y) - entry.bounds_cm[1][1])
  );
  const y = error(-1) < error(1) ? -1 : 1;
  if (error(y) > 1) throw new Error(`Mesh dimensions do not match source for ${entry.name}`);
  if (y !== -1) throw new Error('Unexpected OBJ orientation for ' + kind);
  saved.push(mesh.refPath);
  console.log('Checked', kind);
}
if (!await assets('save_assets', {asset_paths:saved})) throw new Error('City mesh save failed');

