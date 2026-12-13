import { UnrealMCPClient } from './unreal_mcp_client.mjs';
const client = new UnrealMCPClient(120000);
for(let attempt=0; ; attempt++) {
  try { await client.initialize(); break; }
  catch(error) {
    if (attempt>=60 || error.cause?.code!=='ECONNREFUSED') throw error;
    await new Promise(resolve=>setTimeout(resolve,2000));
  }
}
const response = await client.call('khade_pilot_editor.KhadePilotTools.install_city_layout',{});
console.log(response.content[0].text);
if(response.isError) process.exitCode=1;
