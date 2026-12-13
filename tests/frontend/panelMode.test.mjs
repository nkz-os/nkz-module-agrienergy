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
  assert.equal(panelModeFor('urn:ngsi-ld:X:1', null), 'tracker');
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
