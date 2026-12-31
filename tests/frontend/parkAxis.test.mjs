import { test } from 'node:test';
import assert from 'node:assert/strict';
import { axisForNewTracker, parseAxis } from '../../src/components/park/parkAxis.ts';

const empty = { tracker_count: 0, axis_azimuth: null };

test('first tracker of an empty park takes the typed axis', () => {
  assert.deepEqual(axisForNewTracker(empty, '90'), { axis: 90 });
  assert.deepEqual(axisForNewTracker(empty, '0'), { axis: 0 });
});

test('first tracker without a usable axis is refused, never defaulted', () => {
  assert.deepEqual(axisForNewTracker(empty, '  '), { error: 'agrienergy.trackers.axisRequired' });
  for (const typed of ['360', '-1', 'abc']) {
    assert.deepEqual(axisForNewTracker(empty, typed), { error: 'agrienergy.parks.axisError' }, typed);
  }
});

test('later trackers take the saved park axis, not an unsaved edit', () => {
  assert.deepEqual(axisForNewTracker({ tracker_count: 4, axis_azimuth: 90 }, '15'), { axis: 90 });
  assert.deepEqual(axisForNewTracker({ tracker_count: 6, axis_azimuth: 0 }, ''), { axis: 0 });
});

test('trackers with mixed axes need the park axis saved first', () => {
  assert.deepEqual(axisForNewTracker({ tracker_count: 2, axis_azimuth: null }, '90'),
    { error: 'agrienergy.trackers.axisRequired' });
});

test('axis range is 0 to under 360', () => {
  assert.equal(parseAxis('0'), 0);
  assert.equal(parseAxis('359.99'), 359.99);
  for (const bad of ['', '360', '-0.1', 'x', 'Infinity']) assert.equal(parseAxis(bad), undefined, bad);
});
