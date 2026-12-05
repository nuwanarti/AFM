const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ts = require('typescript');
const React = require('react');
const {renderToStaticMarkup} = require('react-dom/server');

/** Load the production TypeScript components and helpers using the existing Node test runner. */
function loadSource(filename) {
  const compiled = ts.transpileModule(fs.readFileSync(path.join(__dirname, '../src', filename), 'utf8'), {
    compilerOptions: {module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX},
  }).outputText;
  const loaded = {exports: {}};
  const localRequire = name => name === './alignerData' ? loadSource('alignerData.ts') : require(name);
  new Function('exports', 'require', 'module', compiled)(loaded.exports, localRequire, loaded);
  return loaded.exports;
}
const {alignerPoint, alignerVoltage} = loadSource('alignerData.ts');
const {PositionAligner} = loadSource('PositionAligner.tsx');
const {StrainGaugePanel} = loadSource('StrainGaugePanel.tsx');
const reading = {mode: 'monitor', signals_v: {xdiff: .05, ydiff: -.05, sum: .021, xpos: -9, ypos: 9}};

test('strain sensor shows signed measured units and reference state without replacing missing data', () => {
  const props = {controller:{id:'strain_x',serial:'test',sensor_axis:'x',sensor_zero_writes:true},
    readAt:Date.now(),live:true,blocked:false,zeroReady:false,command:async()=>true};
  const result = renderToStaticMarkup(React.createElement(StrainGaugePanel, {...props,reading:{axis:'x',position_um:-.0012,full_scale_um:20,mode:'position',zeroed:true,zeroing:false,valid:true,raw_counts:-2,status_bits:'0x10'}}));
  assert.match(result, /-0\.0012/);
  assert.match(result, /-1\.2 nm/);
  assert.match(result, /Z · Zeroed/);
  assert.match(result, /Replace the existing sensor zero reference/);
  const empty = renderToStaticMarkup(React.createElement(StrainGaugePanel, props));
  assert.doesNotMatch(empty, /0\.0000/);
  assert.match(empty, /Position not referenced\/available/);
});

test('grid uses signed detector differences, independent of position-demand outputs', () => {
  assert.deepEqual(alignerPoint(reading.signals_v, .1), {x: .5, y: -.5, clipped: false});
  assert.deepEqual(alignerPoint({xdiff: 0, ydiff: 0}, .1), {x: 0, y: 0, clipped: false});
});

test('out-of-range points are bounded without losing the clipping indicator', () => {
  assert.deepEqual(alignerPoint({xdiff: 2, ydiff: -3}, 1), {x: 1, y: -1, clipped: true});
  assert.deepEqual(alignerPoint({xdiff: 1, ydiff: -1}, 1), {x: 1, y: -1, clipped: false});
});

test('missing and nonfinite replies never become a synthetic centre marker', () => {
  for (const signals of [undefined, {}, {xdiff: 0}, {xdiff: NaN, ydiff: 0}, {xdiff: 0, ydiff: Infinity}, {xdiff: null, ydiff: 0}]) {
    assert.equal(alignerPoint(signals, .1), null);
  }
  for (const range of [0, -1, NaN, Infinity]) assert.equal(alignerPoint(reading.signals_v, range), null);
  assert.equal(alignerVoltage(undefined), 'Unavailable');
  assert.equal(alignerVoltage(NaN), 'Unavailable');
  assert.equal(alignerVoltage(0), '0.0000 V');
});

test('rendered grid places positive X right and negative Y below centre and exposes SUM', () => {
  const html = renderToStaticMarkup(React.createElement(PositionAligner, {id: 'detector', serial: 'test', reading,
    readAt: Date.now(), live: true, connected: true, error: ''}));
  assert.match(html, /cx="272" cy="244"/);
  assert.match(html, /0\.0210 V/);
  assert.match(html, /Live reading/);
  assert.match(html, /not stage displacement/);
});

test('empty, stale, disconnected and clipped views explicitly distinguish unavailable or old data', () => {
  const base = {id: 'detector', serial: 'test', readAt: Date.now(), live: true, connected: true, error: ''};
  const empty = renderToStaticMarkup(React.createElement(PositionAligner, base));
  assert.match(empty, /No valid X\/Y reading/);
  assert.doesNotMatch(empty, /class="aligner-marker /);
  const stale = renderToStaticMarkup(React.createElement(PositionAligner, {...base, reading, readAt: Date.now() - 15000}));
  assert.match(stale, /Stale reading/);
  assert.match(stale, /class="aligner-marker last"/);
  const disconnected = renderToStaticMarkup(React.createElement(PositionAligner, {...base, reading, connected: false}));
  assert.match(disconnected, /Disconnected · last reading/);
  const clipped = renderToStaticMarkup(React.createElement(PositionAligner, {...base, reading: {mode: 'monitor', signals_v: {xdiff: 1, ydiff: -1}}}));
  assert.match(clipped, /Outside ±0\.1 V/);
  assert.match(clipped, /cx="344" cy="316"/);
});
