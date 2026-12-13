import assert from 'node:assert/strict';
import { writeFile } from 'node:fs/promises';
import { UnrealMCPClient } from './unreal_mcp_client.mjs';

const client = new UnrealMCPClient(25000);
const app = 'EditorToolset.EditorAppToolset.';
const scene = 'editor_toolset.toolsets.scene.SceneTools.';
const city = process.argv.includes('--city');
const pilot = city ? '/Game/VehicleTemplate/Maps/Lvl_VehicleBasic' : '/Game/KhadeBazarPilot/Maps/Lvl_KhadeBazarPilot';
const report = { level: pilot, runs: [] };
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
for (let attempt = 0; ; attempt++) {
  try { await client.initialize(); break; }
  catch (error) {
    if (attempt >= 30 || error.cause?.code !== 'ECONNREFUSED') throw error;
    await wait(2000);
  }
}
async function call(name, args = {}) {
  const r = await client.call(name, args);
  if (r.isError) throw Error(name + ': ' + JSON.stringify(r.content));
  return JSON.parse(r.content[0].text).returnValue;
}
const tools = await client.listTools();
const menu = async (method, args) => JSON.parse(await call(
  tools.find(t => t.name.endsWith('.KhadePilotTools.' + method)).name, args));
assert.equal(await call(app + 'IsPIERunning'), false);
if (await call(scene + 'get_current_level') !== pilot) await call(scene + 'load_level', {level_path: pilot});
if (process.argv.includes('--build')) console.log('Pilot traffic actors:', await menu('build_traffic'));
const perf = {refPath:'/Script/UnrealEd.Default__EditorPerformanceSettings'};
const objects = 'editor_toolset.toolsets.object.ObjectTools.';
const setting = 'bThrottleCPUWhenNotForeground';
const previous = JSON.parse(await call(objects + 'get_properties', {instance:perf, properties:[setting]}));
let started = false;
try {
  await call(objects + 'set_properties', {instance:perf, values:JSON.stringify({[setting]:false})});
  await call(app + 'StartPIE', {options:{bSimulate:false, playMode:'PlayMode_InViewPort',warmupSeconds:3}});
  started = true;
  for (const queued of [true, false]) {
    let status = await menu('select_trip', {start:'Khade Bazar East', destination:'Khade Bazar West'});
    assert.ok(status.world.endsWith(pilot.split('/').at(-1)));
    if (status.traffic_enabled !== queued) await menu('toggle_traffic');
    status = await menu('drive_trip');
    if (city && queued) {
      assert.ok(status.traffic.vehicles.length >= 8);
      assert.equal(status.traffic.signal_heads, 7);
    } else {
      assert.equal(status.traffic.vehicles.length, queued ? 3 : 0);
    }
    const run = {queued, vehicles:status.traffic.vehicles, samples:[]};
    report.runs.push(run);
    const deadline = Date.now() + 240000;
    while (['Driving','Settling'].includes(status.phase) && Date.now() < deadline) {
      await wait(350);
      status = await menu('route_status');
      const {time_s, light, reason, gap_m, leader_speed_kmh, stop_line_clearance_m} = status.traffic;
      const expectedReason = queued ? 'Behind Compact hatchback' : 'Red light';
      if (!run.image && light === 'Red' && reason === expectedReason && time_s > 5 &&
          status.speed_kmh < 0.32 && (queued ? gap_m < 4 : stop_line_clearance_m < 2)) {
        run.image = (city ? 'Belagavi' : 'Khade') + (queued ? 'QueueStop.png' : 'SignalStop.png');
        const frame = await call(app + 'CaptureEditorImage');
        await writeFile(new URL('../../Saved/' + run.image, import.meta.url), Buffer.from(frame.data,'base64'));
      }
      run.samples.push({vehicle_kmh:status.traffic.vehicle_kmh,time_s,light,reason,gap_m,leader_speed_kmh,stop_line_clearance_m,
                        progress_m:status.progress_m,speed_kmh:status.speed_kmh});
    }
    if (city && !queued) {
      const speeds = run.samples.filter(s => s.progress_m >= 110 && s.progress_m <= 210)
        .map(s => s.speed_kmh).sort((a, b) => a - b);
      assert.ok(speeds.length >= 10);
      run.straight_median_kmh = speeds[Math.floor(speeds.length / 2)];
      assert.ok(run.straight_median_kmh >= 30, "Low cruise speed on the clear city straight");
    }
    run.arrival = status;
    assert.equal(status.phase,'Arrived');
    const stops = run.samples.filter(s => s.light === 'Red' && s.speed_kmh < 0.32 &&
      (queued ? s.reason === 'Behind Compact hatchback' && s.gap_m >= 1 && s.gap_m < 4 :
       s.reason === 'Red light' && s.stop_line_clearance_m > 0 && s.stop_line_clearance_m < 2));
    assert.ok(stops.length >= 2);
    run.hold_s = +(stops.at(-1).time_s - stops[0].time_s).toFixed(2);
    assert.ok(run.hold_s >= 2);
    assert.ok(run.samples.filter(s=>s.time_s<25).every(s=>s.stop_line_clearance_m > 0));
    assert.ok(run.samples.every(s=>s.gap_m===null || s.gap_m > 0));
    if (queued) {
      const waitingOnGreen = run.samples.filter(s=>s.light==='Green' && s.leader_speed_kmh===0);
      assert.ok(waitingOnGreen.length >= 2 && waitingOnGreen.every(s=>s.speed_kmh < 0.32));
      const resumed = run.samples.find(s=>s.time_s>waitingOnGreen.at(-1).time_s && s.speed_kmh>1);
      assert.ok(resumed?.leader_speed_kmh > 1);
      run.queue_wait_on_green_s = +(waitingOnGreen.at(-1).time_s - 25).toFixed(2);
      run.resumed = resumed;
    }
    const crossing = run.samples.find(s=>s.stop_line_clearance_m < 0);
    assert.equal(crossing?.light,'Green');
    assert.ok(crossing.speed_kmh > 1);
    run.crossing = crossing;
    console.log(JSON.stringify({queued,hold_s:run.hold_s,stopped:stops.at(-1),crossing}));
    await menu('reset_trip');
  }
  report.ok = true;
} catch(e) { report.error = String(e); throw e; }
finally {
  await writeFile(new URL(city ? '../../Saved/belagavi_city_drive_report.json' : '../../Saved/khade_traffic_report.json',import.meta.url),JSON.stringify(report,null,2));
  try { if (started) await call(app+'StopPIE'); }
  finally { await call(objects+'set_properties', {instance:perf, values:JSON.stringify(previous)}); }
}
