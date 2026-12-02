/** Run from an isolated npm consumer with an installed wheel CLI; never import either checkout. */
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdtemp, readFile, writeFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { OpenFormaClient } from 'open-industries/openforma';
import { mapJointObservations } from 'open-industries/runtime';

assert.ok(process.env.OPENFORMA_CONTROL, 'Set OPENFORMA_CONTROL to the wheel-installed CLI.');
const temp = await mkdtemp(join(tmpdir(), 'openforma-installed-host-'));
const documents = JSON.parse(await readFile(new URL('./sdk-machines.json', import.meta.url), 'utf8'));
const args = ['--host','127.0.0.1','--port','0'];
for (const document of documents) {
  const path = join(temp, document.definition.machine_id+'.json');
  await writeFile(path, JSON.stringify(document)); args.push('--machine-package',path);
}
const host = spawn(process.env.OPENFORMA_CONTROL, args, {cwd:temp,env:{...process.env,PYTHONPATH:''},stdio:['ignore','pipe','pipe']});
let errors = ''; host.stderr.on('data', data => { errors += data; });
const delay = ms => new Promise(resolve => setTimeout(resolve,ms));
const clients = [];
try {
  const endpoint = await new Promise((resolve,reject) => {
    let output=''; const timer=setTimeout(()=>reject(new Error('Host startup timeout: '+errors)),15000);
    host.once('error', error=>{clearTimeout(timer);reject(error);});
    host.once('exit', ()=>{clearTimeout(timer);reject(new Error('Host exited: '+errors));});
    host.stdout.on('data', data=>{ output+=data; if(output.includes('\n')) {clearTimeout(timer);resolve(JSON.parse(output.split('\n')[0]).endpoint);} });
  });
  for (const document of documents) {
    const client = new OpenFormaClient({endpoint,machineId:document.definition.machine_id}); clients.push(client);
    let caps;
    for(let i=0;i<100;i++) {
      try {caps=await client.connect();break;} catch(error) {if(i===99)throw error;await delay(50);}
    }
    assert.equal(caps.protocol_version,2);
    assert.equal(caps.spatial.body_poses,'unsupported'); assert.equal(caps.spatial.world_up_axis,null);
    const base=endpoint+'/api/control/v2/machines/'+document.definition.machine_id;
    const invalid=await fetch(base+'/command',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({protocol_version:999})});
    assert.equal(invalid.status,409);
    await client.claim('installed SDK');
    const parameters=Object.fromEntries(document.definition.axes.map((axis,i)=>[axis.axis_id,10+i*5]));
    await assert.rejects(client.command({op:'action',action_id:'position',parameters}));
    await client.command({op:'arm'});
    const ack=await client.command({op:'action',action_id:'position',parameters});
    let receipt;
    for(let i=0;i<80;i++) {
      await client.command({op:'heartbeat'}); receipt=await client.actionStatus(ack.run_id);
      if(receipt.status!=='running')break; await delay(50);
    }
    assert.equal(receipt.status,'completed');assert.equal(receipt.provenance,'ideal-kinematics');
    const snapshot=await client.snapshot();
    const mapped=mapJointObservations(caps,snapshot,document.definition.axes.map(a=>({axisId:a.axis_id,entityId:a.axis_id+'-body'})),{source:'simulated',sourceUpAxis:'Z'});
    for(const joint of mapped)assert.ok(Math.abs(joint.value-parameters[joint.axisId]*(joint.unit==='m'?.001:Math.PI/180))<1e-6);
    assert.throws(()=>mapJointObservations(caps,snapshot,[{axisId:'missing',entityId:'unknown'}],{source:'simulated',sourceUpAxis:'Z'}));
    assert.ok(Object.values(snapshot.axes).every(axis=>axis.measured===null));
    const running=await client.command({op:'action',action_id:'position',parameters:Object.fromEntries(document.definition.axes.map(a=>[a.axis_id,-80]))});
    await client.cancel();assert.equal((await client.actionStatus(running.run_id)).status,'interrupted');
    await delay(caps.definition.timing.link_loss_ms+100);
    assert.equal((await client.snapshot()).state,'LINK_LOST');
    await client.release();assert.equal((await client.snapshot()).state,'DISARMED');client.dispose();
    console.log('PASS installed wheel + npm SDK:',document.definition.machine_id,'capabilities/action/feedback/mapping/hold/watchdog/release');
  }
} finally {
  for(const client of clients)client.dispose();
  if(host.exitCode===null&&host.signalCode===null){const exited=once(host,'exit');host.kill('SIGTERM');await exited;}
  await rm(temp,{recursive:true,force:true});
}
