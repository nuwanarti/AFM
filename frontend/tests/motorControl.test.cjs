const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const ts=require('typescript');
const compiled=ts.transpileModule(fs.readFileSync(path.join(__dirname,'../src/motorControl.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText;
const loaded={exports:{}};
new Function('exports','require','module',compiled)(loaded.exports,require,loaded);
const {stepMoveBounds,motorSteps}=loaded.exports;
const axis={minimum:0,maximum:3276800,max_increment:8192,motor_reference:{backlash_steps:8192}};

test('nominal micrometres become signed whole controller steps',()=>{
  assert.equal(motorSteps(10,819.2),8192);
  assert.equal(motorSteps(-10,819.2),-8192);
  assert.equal(motorSteps(1,819.2),819);
  assert.ok(Number.isNaN(motorSteps(1.5)));
  assert.ok(Number.isNaN(motorSteps(Infinity,819.2)));
  assert.ok(Number.isNaN(motorSteps(1,0)));
});
test('referenced zero permits the positive move with backlash clearance',()=>{
  assert.deepEqual(stepMoveBounds(axis,0),{minimum:8192,maximum:8192});
});
test('middle of travel permits both signed increments',()=>{
  assert.deepEqual(stepMoveBounds(axis,81920),{minimum:-8192,maximum:8192});
});
test('near either boundary, target margin narrows the allowed move',()=>{
  assert.deepEqual(stepMoveBounds(axis,9000),{minimum:-808,maximum:8192});
  assert.deepEqual(stepMoveBounds(axis,3267800),{minimum:-8192,maximum:808});
});
