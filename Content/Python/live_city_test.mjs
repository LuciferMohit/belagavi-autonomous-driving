import {UnrealMCPClient} from "./unreal_mcp_client.mjs";
import {writeFile} from "node:fs/promises";
const c=new UnrealMCPClient(45000,8011);
await c.initialize();
const call=async(name,args={})=>{
 const r=await c.call(name,args);
 if(r.isError)throw Error(JSON.stringify(r.content));
 return JSON.parse(r.content[0].text).returnValue;
};
const app="EditorToolset.EditorAppToolset.",pilot="khade_pilot_editor.KhadePilotTools.";
const mode=process.argv[2];
const level=await call("editor_toolset.toolsets.scene.SceneTools.get_current_level");console.log(level);
if(!(await call(app+"IsPIERunning")) && level.replace(/UEDPIE_[0-9]+_/g,"")!=="/Game/VehicleTemplate/Maps/Lvl_VehicleBasic")throw Error("Wrong level");
if(mode==="start" && !(await call(app+"IsPIERunning"))) {
 await call(app+"StartPIE",{options:{bSimulate:false,playMode:"PlayMode_InViewPort",warmupSeconds:3}});
}
if(mode==="recover"){await call(app+"StopPIE");} else if(mode==="stop"){
 const prior=JSON.parse(await call(pilot+"route_status"));
 if(prior.phase==="Driving" || prior.phase==="Settling")throw Error("Active route");
 await call(app+"StopPIE");
 process.exitCode=0;
} else {
if(mode==="pin"){
 const [x,y,first]=process.argv.slice(3);
 await call(pilot+"city_pin",{x:Number(x),y:Number(y),first:first==="a"});
}
if(mode==="go")await call(pilot+"drive_trip");
if(mode==="capture"){
 const img=await call(app+"CaptureEditorImage");
 await writeFile("Saved/BelagaviLiveTest.png",Buffer.from(img.data,"base64"));
}
if(mode==="drive"){
 const before=JSON.parse(await call(pilot+"route_status"));
 if(before.world!=="Lvl_VehicleBasic")throw Error(before.world);
 if(!["Preview","Arrived","Stopped before arrival"].includes(before.phase)) throw Error(before.phase);
 await call(pilot+"select_trip",{start:"Khade Bazar East",destination:"Khade Bazar West"});
 await call(pilot+"drive_trip");
}
let state=JSON.parse(await call(pilot+"route_status"));
console.log(JSON.stringify({...state,traffic:[state.traffic.light,state.traffic.reason,state.traffic.gap_m]}));

}
