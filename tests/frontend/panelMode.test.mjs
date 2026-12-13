import { test } from 'node:test';
import assert from 'node:assert/strict';
import { panelModeFor, localTypeName } from '../../src/components/sandbox/panelMode.ts';

test('no selection shows the park list', () => {
  assert.equal(panelModeFor(null, null), 'parks');
  assert.equal(panelModeFor(undefined, 'AgriParcel'), 'parks');
});

test('parcel, park and photovoltaic installation show the park list', () => {
  for (const type of ['AgriParcel', 'GreenEnergyGenerator', 'PhotovoltaicDevice']) {
    assert.equal(panelModeFor('urn:ngsi-ld:X:1', type), 'parks', type);
  }
  assert.equal(
    panelModeFor('urn:ngsi-ld:X:1', 'https://smartdatamodels.org/dataModel.Energy/PhotovoltaicDevice'),
    'parks',
  );
});

test('trackers show the tracker view, also untyped selections', () => {
  assert.equal(panelModeFor('urn:ngsi-ld:SolarTracker:1', 'SolarTracker'), 'tracker');
  assert.equal(panelModeFor('urn:ngsi-ld:SolarTracker:1', 'https://example.org/ns#SolarTracker'), 'tracker');
  assert.equal(panelModeFor('urn:ngsi-ld:AgriEnergyTracker:1', 'AgriEnergyTracker'), 'tracker');
  assert.equal(panelModeFor('tracker-01', null), 'tracker');
});

test('negative control: other modules\' entities render nothing', () => {
  for (const type of ['Device', 'WeatherObserved', 'AgriCrop', 'ManufacturingMachine', 'AgriParcelRecord', 'NotASolarTracker']) {
    assert.equal(panelModeFor('urn:ngsi-ld:X:1', type), 'none', type);
  }
});

test('localTypeName keeps short names and strips IRI prefixes', () => {
  assert.equal(localTypeName('AgriParcel'), 'AgriParcel');
  assert.equal(localTypeName('https://smartdatamodels.org/dataModel.Agrifood/AgriParcel'), 'AgriParcel');
  assert.equal(localTypeName('https://example.org/ns#SolarTracker'), 'SolarTracker');
});

test('map clicks typed "Unknown" resolve the type from the NGSI-LD id', () => {
  assert.equal(panelModeFor('urn:ngsi-ld:PhotovoltaicDevice:tenant-a:pv-1', 'Unknown'), 'parks');
  assert.equal(panelModeFor('urn:ngsi-ld:SolarTracker:tenant-a:t-1', 'Unknown'), 'tracker');
  assert.equal(panelModeFor('urn:ngsi-ld:GreenEnergyGenerator:tenant-a:park-1', null), 'parks');
  // negative control: another module's entity stays hidden
  assert.equal(panelModeFor('urn:ngsi-ld:Device:tenant-a:d-1', 'Unknown'), 'none');
  // an id that names no type is still tried as a tracker
  assert.equal(panelModeFor('tracker-01', 'Unknown'), 'tracker');
});
