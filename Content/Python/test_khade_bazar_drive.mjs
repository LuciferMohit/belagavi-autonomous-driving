import { writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { UnrealMCPClient } from './unreal_mcp_client.mjs';

const root = new URL('../../', import.meta.url);
const city = process.argv.includes('--city');
const pilot = city ? '/Game/VehicleTemplate/Maps/Lvl_VehicleBasic' : '/Game/KhadeBazarPilot/Maps/Lvl_KhadeBazarPilot';
const app = 'EditorToolset.EditorAppToolset.';
const client = new UnrealMCPClient(25000);
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

async function call(name, args = {}) {
  const result = await client.call(name, args);
  if (result.isError) throw new Error(`${name}: ${JSON.stringify(result.content)}`);
  return JSON.parse(result.content[0].text).returnValue;
}

async function save(path, content) {
  await writeFile(fileURLToPath(new URL(`Saved/${path}`, root)), content);
}

async function capture(path) {
  const image = await call(app + 'CaptureEditorImage');
  await save(path, Buffer.from(image.data, 'base64'));
}

await client.initialize();
const tools = await client.listTools();
const find = method => {
  const name = tools.find(tool => tool.name.endsWith(`.KhadePilotTools.${method}`))?.name;
  if (!name) throw new Error(`Unreal has not registered KhadePilotTools.${method}`);
  return name;
};
const status = async () => JSON.parse(await call(find('route_status')));
const select = async (start, destination) =>
  JSON.parse(await call(find('select_trip'), { start, destination }));
const drive = async () => JSON.parse(await call(find('drive_trip')));
const reset = async () => JSON.parse(await call(find('reset_trip')));

if (await call(app + 'IsPIERunning')) throw new Error('Stop the active Play session first.');
const scene = 'editor_toolset.toolsets.scene.SceneTools.';
if (city && await call(scene + 'get_current_level') === pilot) {
  await call(scene + 'load_level', {level_path:'/Game/KhadeBazarPilot/Maps/Lvl_KhadeBazarPilot'});
}
if (await call(scene + 'get_current_level') !== pilot) await call(scene + 'load_level', { level_path: pilot });
if (await call(scene + 'get_current_level') !== pilot) throw new Error('The pilot map did not open.');
const routes = [
  ['Khade Bazar East', 'Bhagwan Gali'],
  ['Bhendi Bazar', 'Darbar Galli'],
];
const report = { level: pilot, trips: [] };
const perf = {refPath:'/Script/UnrealEd.Default__EditorPerformanceSettings'};
const objects = 'editor_toolset.toolsets.object.ObjectTools.';
const flag = 'bThrottleCPUWhenNotForeground';
const previous = JSON.parse(await call(objects + 'get_properties', {instance:perf, properties:[flag]}));
let started = false;

try {
  await call(objects + 'set_properties', {instance:perf,values:JSON.stringify({[flag]:false})});
  started = true;
  await call(app + 'StartPIE', { options: { bSimulate: false, playMode: 'PlayMode_InViewPort', warmupSeconds: 3 } });
  const preview = await select(routes[0][0], routes[0][0]);
  if (preview.preview_points || (await drive()).phase !== 'Preview') {
    throw new Error('Drive was available when start and destination matched.');
  }
  report.same_location_rejected = true;

  for (const [start, destination] of routes) {
    const preview = await select(start, destination);
    if (preview.phase !== 'Preview' || preview.start !== start || preview.destination !== destination ||
        preview.preview_points < 10 || preview.route_lanes.length < 2) {
      throw new Error(`Invalid preview: ${JSON.stringify(preview)}`);
    }
    if (!report.trips.length) await capture(city ? 'BelagaviRoutePreview.png' : 'KhadeRoutePreview.png');
    const launched = await drive();
    if (launched.phase !== 'Settling' && launched.phase !== 'Driving') {
      throw new Error(`Drive did not start: ${JSON.stringify(launched)}`);
    }
    console.log(`Driving ${start} to ${destination}, ${preview.distance_m} m`);

    const deadline = Date.now() + 200000;
    let arrival = await status();
    while (['Settling', 'Driving'].includes(arrival.phase) && Date.now() < deadline) {
      await wait(1250);
      arrival = await status();
    }
    if (arrival.phase !== 'Arrived' || arrival.destination_error_m > 1.0 || arrival.speed_kmh > 0.324 ||
        arrival.progress_m < preview.distance_m - 1.0) {
      throw new Error(`Trip did not stop at the selected destination: ${JSON.stringify(arrival)}`);
    }
    await wait(1200);
    const held = await status();
    if (held.phase !== 'Arrived' || held.speed_kmh > 0.324 || held.destination_error_m > 1.0) {
      throw new Error(`The car did not stay stopped: ${JSON.stringify(held)}`);
    }
    report.trips.push({ preview, arrival, held });
    console.log(`Arrived within ${held.destination_error_m} m at ${held.speed_kmh} km/h`);
    if (report.trips.length === routes.length) await capture(city ? 'BelagaviRouteArrival.png' : 'KhadeRouteArrival.png');
    const resetState = await reset();
    if (resetState.phase !== 'Preview') throw new Error('Reset did not return to the preview');
  }
  report.ok = true;
} catch (error) {
  report.ok = false;
  report.error = error.message;
  throw error;
} finally {
  if (started && await call(app + 'IsPIERunning')) await call(app + 'StopPIE');
  await call(objects + 'set_properties', {instance:perf,values:JSON.stringify(previous)});
  await save(city ? 'belagavi_turns_report.json' : 'khade_bazar_drive_report.json', JSON.stringify(report, null, 2) + '\n');
}
