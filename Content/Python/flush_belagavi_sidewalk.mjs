import {UnrealMCPClient} from "./unreal_mcp_client.mjs";
import {writeFile} from "node:fs/promises";
const c=new UnrealMCPClient(45000,Number(process.argv[2] || 8000));
await c.initialize();
async function call(name,args={}){
 const r=await c.call(name,args);
 if(r.isError)throw Error(JSON.stringify(r.content));
 return JSON.parse(r.content[0].text).returnValue;
}
const scene='editor_toolset.toolsets.scene.SceneTools.',act='editor_toolset.toolsets.actor.ActorTools.';
const play=await call("EditorToolset.EditorAppToolset.IsPIERunning");
const items=await call(scene+'find_actors',{name:'BelagaviCity_Sidewalk',tag:'',collision_channels:[]});
if(items.length!==1||!items[0].refPath.includes("Lvl_VehicleBasic.Lvl_VehicleBasic:PersistentLevel."))throw Error(JSON.stringify(items));
const actor=items[0];
const xform=await call(act+'get_actor_transform',{actor});
const points=[[16888,6557],[5819,4574],[-17598,1498],[-38766,-180],[-47972,-34],[16784,7010],[5742,5032],[-17649,1960],[-38772,285],[-47933,430]];
async function sample(){
 let heights=[];
 for(const [x,y] of points) heights.push(1000-await call(scene+'trace_world',{start:{x,y,z:1000},end:{x,y,z:0}}));
 return heights;
}
const before=await sample();
console.log({play,xform,before});
if(play){
 if(!before.every(z=>Math.abs(z-102)<.1))throw Error("Raised edge detected");
 await writeFile('Saved/BelagaviFlushEdges.json',JSON.stringify({actor,xform,points,heights_cm:before},null,2));
}
