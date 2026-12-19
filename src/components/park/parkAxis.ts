/**
 * Rotation axis of a park. It is stored on the park's trackers (`axisAzimuth`), so a
 * park without trackers has none: the first tracker line brings it.
 */

/** Degrees clockwise from north, 0 to under 360; undefined when empty or out of range. */
export function parseAxis(typed: string): number | undefined {
  if (typed.trim() === '') return undefined;
  const value = Number(typed);
  return Number.isFinite(value) && value >= 0 && value < 360 ? value : undefined;
}

/** Axis for a new tracker line, or the i18n key that says why there is none. */
export function axisForNewTracker(
  park: { tracker_count: number; axis_azimuth?: number | null },
  typedAxis: string,
): { axis: number } | { error: string } {
  if (park.axis_azimuth != null) return { axis: park.axis_azimuth };
  if (park.tracker_count > 0 || typedAxis.trim() === '') {
    return { error: 'agrienergy.trackers.axisRequired' };
  }
  const axis = parseAxis(typedAxis);
  return axis === undefined ? { error: 'agrienergy.parks.axisError' } : { axis };
}
