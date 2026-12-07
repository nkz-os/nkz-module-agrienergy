/** Context keys exposed in ConfigureSignals — must match JSON Logic var paths in backend presets. */
export const DEFAULT_SIGNAL_CONTEXT_KEYS = [
  'weather.ghi',
  'weather.dni',
  'weather.dhi',
  'weather.temperature',
  'weather.wind_speed',
  'weather.wind_direction',
  'weather.humidity',
  'sensors.leaf_temperature',
  'sensors.par_under_panel',
  'tracker.angle',
  'power.production',
] as const;

/** Legacy UI keys persisted on trackers before contract alignment. */
export const LEGACY_SIGNAL_KEY_MAP: Record<string, string> = {
  'crop.leaf_temperature': 'sensors.leaf_temperature',
  'crop.par': 'sensors.par_under_panel',
};

export function normalizeSignalContextKey(key: string): string {
  return LEGACY_SIGNAL_KEY_MAP[key] ?? key;
}

/** Display unit per UN/CEFACT code (as returned in status.sensor_units). */
export const UNIT_CODE_DISPLAY: Record<string, string> = {
  CEL: '\u00B0C',
  MTS: 'm/s',
  DD: '\u00B0',
  WTT: 'W',
  KWT: 'kW',
  D54: 'W/m\u00B2',
  P1: '%',
  C62: '',
};

/** Fallback display unit per context key when the backend sends no unit code. */
export const CONTEXT_KEY_DEFAULT_UNIT: Record<string, string> = {
  'weather.ghi': 'W/m\u00B2',
  'weather.dni': 'W/m\u00B2',
  'weather.dhi': 'W/m\u00B2',
  'weather.temperature': '\u00B0C',
  'weather.wind_speed': 'm/s',
  'weather.wind_direction': '\u00B0',
  'weather.humidity': '%',
  'sensors.leaf_temperature': '\u00B0C',
  'sensors.par_under_panel': '\u00B5mol/m\u00B2/s',
  'tracker.angle': '\u00B0',
};

/** Resolve the unit to display: sensor unit code first, then key default. */
export function displayUnit(contextKey: string, unitCode?: string | null): string {
  if (unitCode && unitCode in UNIT_CODE_DISPLAY) return UNIT_CODE_DISPLAY[unitCode];
  if (unitCode) return unitCode;
  return CONTEXT_KEY_DEFAULT_UNIT[contextKey] ?? '';
}
