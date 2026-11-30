const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
// Exercise production helpers without a browser or another test framework.
const source = fs.readFileSync(path.join(__dirname, '../src/interactionData.ts'), 'utf8');
const compiled = ts.transpileModule(source, {compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const loaded = {exports:{}};
new Function('exports', 'require', 'module', compiled)(loaded.exports, require, loaded);
const {decorateInteraction,latestInteraction,stageSamples,contactDomain,sequenceValue,sequencePanels,sequenceSegments} = loaded.exports;
const row = (time_s,z_nm,force_nn,contact,phase='approach',interaction_state='approaching') => ({time_s,z_nm,force_nn,contact,phase,interaction_state});
const cycle = [row(0,-320,0,false,'retract','fully_retracted'),row(1,-8,-.02,false),row(2,-2,-.15,false),row(3,0,-.4,true),row(4,9,3,true,'hold'),row(5,5,1,true,'retract'),row(6,-2,-.55,true,'retract'),row(7,-4,-.02,false,'retract'),row(8,-320,0,false,'retract','fully_retracted')];

test('snap-in, contact, adhesion and pull-off use actual samples and transition brackets',()=>{
  const raw=JSON.stringify(cycle),stages=stageSamples(decorateInteraction(cycle));
  assert.equal(stages.snap_in.reading,cycle[3]); assert.equal(stages.snap_in.previous,cycle[2]);
  assert.equal(stages.touching.reading,cycle[4]); assert.equal(stages.adhesive.reading,cycle[6]);
  assert.equal(stages.pull_off.reading,cycle[7]); assert.equal(stages.pull_off.previous,cycle[6]);
  assert.equal(JSON.stringify(cycle),raw);
});
test('detached attraction alone creates neither adhesive contact nor transition events',()=>{
  const samples=decorateInteraction([row(0,-10,-.1,false),row(1,-5,-.2,false)]);
  assert.equal(samples.every(s=>s.state==='approaching'&&!s.event),true);
  assert.equal(stageSamples(samples).adhesive,undefined);
});
test('starting attached does not invent snap-in and lateral loss is not pull-off',()=>{
  const samples=decorateInteraction([row(0,2,1,true,'hold'),row(1,2,0,false,'constant height','contact_lost')]);
  assert.equal(samples.every(s=>!s.event),true); assert.equal(samples[1].state,'contact_lost');
});
test('invalid, reference-seek and reversed-time intervals do not establish events',()=>{
  for(const middle of [row(1,0,NaN,false),row(1,0,0,false,'contact reference')]){
    assert.equal(decorateInteraction([row(0,-5,0,false),middle,row(2,0,.5,true)]).some(s=>s.event),false);
  }
  assert.equal(decorateInteraction([row(2,-5,0,false),row(1,0,.5,true)])[1].event,undefined);
});
test('absent tensile branch stays absent instead of inventing adhesion',()=>{
  const stages=stageSamples(decorateInteraction([row(0,-5,0,false),row(1,1,1,true),row(2,-5,0,false,'retract')]));
  assert.equal(stages.adhesive,undefined); assert.equal(stages.pull_off.event,'pull_off');
});
test('latest cycle retains approach and clearance without merging earlier cycles',()=>{
  const second=cycle.slice(1).map(r=>({...r,time_s:r.time_s+10}));
  const latest=latestInteraction(decorateInteraction([...cycle,...second,row(20,-200,0,false)]));
  assert.equal(latest[0].reading,cycle[8]); assert.equal(latest.at(-1).reading.time_s,18);
  assert.equal(latest.filter(s=>s.event==='snap_in').length,1);
});
test('latest partial cycle appears before withdrawal is acquired',()=>{
  const latest=latestInteraction(decorateInteraction([...cycle,...cycle.slice(1,5).map(r=>({...r,time_s:r.time_s+10}))]));
  assert.equal(latest.at(-1).reading.time_s,14); assert.equal(stageSamples(latest).pull_off,undefined);
});
test('contact zoom includes event brackets; whole interaction retains long clearance',()=>{
  const samples=decorateInteraction(cycle),detail=contactDomain(samples,true),whole=contactDomain(samples,false);
  assert.ok(detail[0]<=-4 && detail[1]>=9); assert.ok(detail[0]>-50);
  assert.ok(whole[0]<-320); assert.deepEqual(contactDomain([],true),[-5,20]);
});


test('force, Z and temperature panels read the same original timestamp sequence',()=>{
  const readings=cycle.map((r,i)=>({...r,probe_temperature_c:35-i*.01}));
  const samples=decorateInteraction(readings),panels=sequencePanels(samples);
  assert.deepEqual(panels.map(p=>p.kind),['force','z','thermal']);
  assert.ok(panels[0].bottom<panels[1].top && panels[1].bottom<panels[2].top);
  for(const kind of ['force','z','thermal']) assert.deepEqual(sequenceSegments(samples,kind).map(s=>[s.from.reading.time_s,s.to.reading.time_s]),readings.slice(1).map((r,i)=>[readings[i].time_s,r.time_s]));
  const thermal=panels[2]; assert.ok(thermal.low<34.92 && thermal.high>35);
});
test('missing temperature is unavailable, never zero or interpolated across a gap',()=>{
  const samples=decorateInteraction(cycle.slice(0,5).map((r,i)=>({...r,probe_temperature_c:[35,null,34.9,34.8,NaN][i]})));
  assert.equal(sequenceValue(samples[1].reading,'thermal'),null);
  assert.equal(sequenceValue(samples[4].reading,'thermal'),null);
  const segments=sequenceSegments(samples,'thermal');
  assert.equal(segments.length,1); assert.equal(segments[0].from,samples[2]); assert.equal(segments[0].to,samples[3]);
  assert.ok(sequencePanels(samples)[2].low>34);
});
test('absent physical thermal channel has no synthetic curve',()=>{
  const samples=decorateInteraction(cycle.map(r=>({...r,probe_temperature_c:null})));
  assert.equal(sequencePanels(samples)[2].available,false);
  assert.deepEqual(sequenceSegments(samples,'thermal'),[]);
  assert.equal(sequenceValue(cycle[0],'thermal'),null);
});
test('constant probe temperature has a finite readable scale',()=>{
  const samples=decorateInteraction(cycle.map(r=>({...r,probe_temperature_c:23})));
  const thermal=sequencePanels(samples)[2];
  assert.ok(thermal.low<23 && thermal.high>23); assert.equal(thermal.digits,3);
});
