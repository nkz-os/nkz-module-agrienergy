/**
 * What the AgriEnergy panel shows for the current viewer selection.
 *
 * - 'parks'   → park list (create parks, add trackers)
 * - 'tracker' → the selected tracker's status and park settings
 * - 'none'    → render nothing (another module's entity)
 */
export type PanelMode = 'parks' | 'tracker' | 'none';

const TRACKER_TYPES: ReadonlySet<string> = new Set(['SolarTracker', 'AgriEnergyTracker']);

// Entities a park is built on or stands for: the parcel it is linked to, the
// park itself, and a photovoltaic installation registered from the entity wizard.
const PARK_CONTEXT_TYPES: ReadonlySet<string> = new Set([
  'AgriParcel',
  'GreenEnergyGenerator',
  'PhotovoltaicDevice',
]);

/** Short type name from a short name or an expanded IRI (`…/SolarTracker`, `…#SolarTracker`). */
export function localTypeName(type: string): string {
  const cut = Math.max(type.lastIndexOf('/'), type.lastIndexOf('#'));
  return cut >= 0 ? type.slice(cut + 1) : type;
}

/** Type segment of an NGSI-LD id (`urn:ngsi-ld:<Type>:...`), or null. */
export function typeFromEntityId(id: string): string | null {
  const m = /^urn:ngsi-ld:([^:]+):/.exec(id);
  return m ? m[1] : null;
}

export function panelModeFor(
  selectedEntityId: string | null | undefined,
  selectedEntityType: string | null | undefined,
): PanelMode {
  if (!selectedEntityId) return 'parks';
  // The host map selects entities it draws without a layer prefix (trackers,
  // photovoltaic devices) with type 'Unknown': fall back to the id.
  const declared = selectedEntityType && selectedEntityType !== 'Unknown' ? selectedEntityType : null;
  const type = declared ?? typeFromEntityId(selectedEntityId);
  // A selection whose type cannot be known is still tried as a tracker.
  if (!type) return 'tracker';
  const name = localTypeName(type);
  if (TRACKER_TYPES.has(name)) return 'tracker';
  if (PARK_CONTEXT_TYPES.has(name)) return 'parks';
  return 'none';
}
