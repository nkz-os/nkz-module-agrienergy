/**
 * ParkOverview — Park management and tracker overview table.
 * Shown when no entity is selected. Includes park selector, summary, tracker table, and create form.
 */
import { fetchWithAuth } from '../../services/fetchWithAuth';
import React, { useState, useEffect, useCallback } from 'react';
import { Card, Button } from '@nekazari/ui-kit';
import { useTranslation, useViewerOptional } from '@nekazari/sdk';
import { StatusBadge } from '../ui/StatusBadge';
import { ConfigureSignals } from '../sandbox/ConfigureSignals';
import { AlgorithmPanel } from '../tracker/AlgorithmPanel';
import { axisForNewTracker, parseAxis } from './parkAxis';
import {
  Building2,
  Plus,
  Zap,
  LayoutGrid,
  RefreshCw,
  Pencil,
  Compass,
  ChevronDown,
  ChevronRight,
} from 'lucide-react';

interface ParkSummary {
  park_id: string;
  name: string;
  ref_agri_parcel: string;
  parcel_name?: string;
  tracker_count: number;
  tracker_ids: string[];
  type?: 'GreenEnergyGenerator' | 'AgriSolarPark';
  axis_azimuth?: number | null;
  signal_mapping?: { contextKey: string; entityId: string; attribute: string; required?: boolean }[];
  active_algorithm_id?: string | null;
  has_custom_algorithm?: boolean;
}

interface TrackerConfig {
  tracker_id: string;
  name?: string | null;
  lon?: number | null;
  lat?: number | null;
  axis_azimuth?: number | null;
  panel_length?: number | null;
  panel_width?: number | null;
  nominal_power?: number | null;
  clearance_height?: number | null;
}

interface TrackerForm {
  name: string;
  lon: string;
  lat: string;
  panel_length: string;
  panel_width: string;
  nominal_power: string;
  clearance_height: string;
}

const EMPTY_FORM: TrackerForm = {
  name: '',
  lon: '',
  lat: '',
  panel_length: '',
  panel_width: '',
  nominal_power: '',
  clearance_height: '',
};

const INPUT_CLASS =
  'w-full rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-2 py-1 text-xs text-gray-900 dark:text-gray-100';

/** Parse a numeric text field; empty string gives undefined, invalid gives NaN. */
function parseNum(v: string): number | undefined {
  if (v.trim() === '') return undefined;
  return Number(v);
}

interface TrackerRow {
  tracker_id: string;
  name?: string;
  angle?: number | null;
  power_w?: number;
  status?: 'ok' | 'warning' | 'critical' | 'offline';
  algorithm_name?: string;
}

interface ParcelItem {
  id: string;
  name: string;
}

interface TrackerStatusResponse {
  tracker_id: string;
  orientation: { tilt: number; azimuth: number };
  power: { measured_w?: number; expected_w?: number };
  active_algorithm_id?: string | null;
  control_status?: string | null;
  signal_mapping?: { contextKey: string; entityId: string; attribute: string; required?: boolean }[] | null;
  measured_angle?: number | null;
  timestamp: string;
}

interface AlgorithmPreset {
  id: string;
  name: string;
}

export const ParkOverview: React.FC = () => {
  const { t } = useTranslation();
  const viewer = useViewerOptional();

  const [parks, setParks] = useState<ParkSummary[]>([]);
  const [parcels, setParcels] = useState<ParcelItem[]>([]);
  const [selectedParkId, setSelectedParkId] = useState<string | null>(null);
  const [trackerRows, setTrackerRows] = useState<TrackerRow[]>([]);
  const [loadingParks, setLoadingParks] = useState(false);
  const [loadingTrackers, setLoadingTrackers] = useState(false);
  const [showCreateForm, setShowCreateForm] = useState(false);

  // Create form
  const [createName, setCreateName] = useState('');
  const [createParcelId, setCreateParcelId] = useState('');
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [algorithmNames, setAlgorithmNames] = useState<Record<string, string>>({});
  const [trackerConfigs, setTrackerConfigs] = useState<TrackerConfig[]>([]);
  const [reloadKey, setReloadKey] = useState(0);
  const [axisInput, setAxisInput] = useState('');
  const [axisMsg, setAxisMsg] = useState<'ok' | 'error' | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null); // tracker id, or 'new'
  const [form, setForm] = useState<TrackerForm>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [savingTracker, setSavingTracker] = useState(false);
  const [openSection, setOpenSection] = useState<'signals' | 'algorithm' | null>(null);

  const fetchParks = useCallback(async () => {
    setLoadingParks(true);
    try {
      const res = await fetchWithAuth('/api/agrienergy/parks');
      if (res.ok) {
        const data = await res.json();
        setParks(data.parks || []);
      }
    } catch {
      setParks([]);
    } finally {
      setLoadingParks(false);
    }
  }, []);

  const fetchParcels = useCallback(async () => {
    try {
      const res = await fetchWithAuth('/api/agrienergy/parcels');
      if (res.ok) {
        const data = await res.json();
        setParcels(data.parcels || []);
      }
    } catch {
      setParcels([]);
    }
  }, []);

  const fetchAlgorithms = useCallback(async () => {
    try {
      const res = await fetchWithAuth('/api/agrienergy/algorithms');
      if (res.ok) {
        const data = await res.json();
        const names: Record<string, string> = {};
        (data.algorithms as AlgorithmPreset[] | undefined)?.forEach((a) => {
          names[a.id] = a.name;
        });
        setAlgorithmNames(names);
      }
    } catch {
      setAlgorithmNames({});
    }
  }, []);

  useEffect(() => {
    fetchParks();
    fetchParcels();
    fetchAlgorithms();
  }, [fetchParks, fetchParcels, fetchAlgorithms]);

  // Load tracker details when a park is selected
  useEffect(() => {
    if (!selectedParkId) {
      setTrackerRows([]);
      setTrackerConfigs([]);
      return;
    }
    setLoadingTrackers(true);

    fetchWithAuth(`/api/agrienergy/parks/${encodeURIComponent(selectedParkId)}/trackers`)
      .then((res) => (res.ok ? res.json() : { trackers: [] }))
      .then(async (data: { trackers?: TrackerConfig[] }) => {
        const trackers = data.trackers || [];
        setTrackerConfigs(trackers);
        // Fetch individual tracker statuses in parallel
        const rows: TrackerRow[] = await Promise.all(
          trackers.map(async (tr) => {
            const row: TrackerRow = { tracker_id: tr.tracker_id, name: tr.name ?? undefined };
            try {
              const sRes = await fetchWithAuth(
                `/api/agrienergy/status?tracker_id=${encodeURIComponent(tr.tracker_id)}`
              );
              if (sRes.ok) {
                const s: TrackerStatusResponse = await sRes.json();
                row.angle = s.measured_angle ?? null;
                row.power_w = s.power.measured_w ?? s.power.expected_w;
                row.algorithm_name = s.active_algorithm_id
                  ? algorithmNames[s.active_algorithm_id] ?? s.active_algorithm_id
                  : undefined;
                const age = Date.now() - new Date(s.timestamp).getTime();
                if (s.control_status === 'degraded') {
                  row.status = 'critical';
                } else {
                  row.status = age < 60_000 ? 'ok' : age < 300_000 ? 'warning' : 'offline';
                }
              } else {
                row.status = 'offline';
              }
            } catch {
              row.status = 'offline';
            }
            return row;
          })
        );
        setTrackerRows(rows);
      })
      .catch(() => {
        setTrackerRows([]);
        setTrackerConfigs([]);
      })
      .finally(() => setLoadingTrackers(false));
  }, [selectedParkId, algorithmNames, reloadKey]);

  const selectedPark = parks.find((p) => p.park_id === selectedParkId);
  const isEditable = selectedPark?.type === 'GreenEnergyGenerator';

  // Reset park-scoped UI state when the park changes
  useEffect(() => {
    setEditingId(null);
    setForm(EMPTY_FORM);
    setFormError(null);
    setAxisMsg(null);
    setOpenSection(null);
  }, [selectedParkId]);

  useEffect(() => {
    setAxisInput(selectedPark?.axis_azimuth != null ? String(selectedPark.axis_azimuth) : '');
  }, [selectedPark?.park_id, selectedPark?.axis_azimuth]);

  const handleSaveAxis = async () => {
    if (!selectedParkId) return;
    const value = parseAxis(axisInput);
    if (value === undefined) {
      setAxisMsg('error');
      return;
    }
    setAxisMsg(null);
    try {
      const res = await fetchWithAuth(
        `/api/agrienergy/parks/${encodeURIComponent(selectedParkId)}/axis`,
        { method: 'PATCH', body: JSON.stringify({ axis_azimuth: value }) }
      );
      if (res.ok) {
        setAxisMsg('ok');
        fetchParks();
        setReloadKey((k) => k + 1);
      } else {
        setAxisMsg('error');
      }
    } catch {
      setAxisMsg('error');
    }
  };

  const startNewTracker = () => {
    setEditingId('new');
    setForm(EMPTY_FORM);
    setFormError(null);
  };

  const startEditTracker = (cfg: TrackerConfig) => {
    const f = (v?: number | null) => (v != null ? String(v) : '');
    setEditingId(cfg.tracker_id);
    setForm({
      name: cfg.name ?? '',
      lon: f(cfg.lon),
      lat: f(cfg.lat),
      panel_length: f(cfg.panel_length),
      panel_width: f(cfg.panel_width),
      nominal_power: f(cfg.nominal_power),
      clearance_height: f(cfg.clearance_height),
    });
    setFormError(null);
  };

  const handleSaveTracker = async () => {
    if (!selectedParkId || !editingId) return;
    const lon = parseNum(form.lon);
    const lat = parseNum(form.lat);
    const optional = {
      panel_length: parseNum(form.panel_length),
      panel_width: parseNum(form.panel_width),
      nominal_power: parseNum(form.nominal_power),
      clearance_height: parseNum(form.clearance_height),
    };
    const invalid =
      !form.name.trim() ||
      lon === undefined || !Number.isFinite(lon) || lon < -180 || lon > 180 ||
      lat === undefined || !Number.isFinite(lat) || lat < -90 || lat > 90 ||
      Object.values(optional).some((v) => v !== undefined && (!Number.isFinite(v) || v <= 0));
    if (invalid) {
      setFormError(t('agrienergy.trackers.invalid'));
      return;
    }
    const body: Record<string, unknown> = { name: form.name.trim(), lon, lat };
    Object.entries(optional).forEach(([k, v]) => {
      if (v !== undefined) body[k] = v;
    });
    setSavingTracker(true);
    setFormError(null);
    try {
      let res: Response;
      if (editingId === 'new') {
        if (!selectedPark) return;
        const parkAxis = axisForNewTracker(selectedPark, axisInput);
        if ('error' in parkAxis) {
          setFormError(t(parkAxis.error as any));
          return;
        }
        res = await fetchWithAuth(
          `/api/agrienergy/parks/${encodeURIComponent(selectedParkId)}/trackers`,
          { method: 'POST', body: JSON.stringify({ ...body, axis_azimuth: parkAxis.axis }) }
        );
      } else {
        res = await fetchWithAuth(`/api/agrienergy/trackers/${encodeURIComponent(editingId)}`, {
          method: 'PATCH',
          body: JSON.stringify(body),
        });
      }
      if (res.ok) {
        setEditingId(null);
        setForm(EMPTY_FORM);
        fetchParks();
        setReloadKey((k) => k + 1);
      } else {
        const d = await res.json().catch(() => ({}));
        setFormError(typeof d.detail === 'string' ? d.detail : t('agrienergy.trackers.saveError'));
      }
    } catch {
      setFormError(t('agrienergy.trackers.saveError'));
    } finally {
      setSavingTracker(false);
    }
  };

  const handleCreatePark = async () => {
    if (!createName.trim() || !createParcelId.trim()) return;
    setCreating(true);
    setCreateError(null);
    try {
      const res = await fetchWithAuth('/api/agrienergy/parks', {
        method: 'POST',
        body: JSON.stringify({ name: createName.trim(), ref_agri_parcel: createParcelId }),
      });
      if (res.ok) {
        setShowCreateForm(false);
        setCreateName('');
        setCreateParcelId('');
        fetchParks();
      } else {
        const d = await res.json().catch(() => ({}));
        setCreateError(d.detail || t('agrienergy.parks.createError'));
      }
    } catch {
      setCreateError(t('agrienergy.parks.createError'));
    } finally {
      setCreating(false);
    }
  };

  const selectTracker = (trackerId: string) => {
    viewer?.selectEntity?.(trackerId, 'SolarTracker');
  };

  const totalPower = trackerRows.reduce((sum, r) => sum + (r.power_w ?? 0), 0);
  const onlineCount = trackerRows.filter((r) => r.status === 'ok').length;

  return (
    <div className="space-y-3">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Building2 size={16} className="text-blue-500" />
          <span className="text-sm font-semibold text-gray-900 dark:text-gray-100">
            {t('agrienergy.parks.title')}
          </span>
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => fetchParks()}
            className="p-1 rounded hover:bg-gray-100 dark:hover:bg-gray-700 transition-colors"
            title={t('agrienergy.parkOverview.refresh')}
          >
            <RefreshCw size={14} className="text-gray-400" />
          </button>
          <button
            type="button"
            onClick={() => {
              setShowCreateForm(!showCreateForm);
              setCreateError(null);
            }}
            className="p-1 rounded hover:bg-gray-100 dark:hover:bg-gray-700 transition-colors"
          >
            <Plus size={14} className={showCreateForm ? 'text-red-500' : 'text-blue-500'} />
          </button>
        </div>
      </div>

      {/* Create form */}
      {showCreateForm && (
        <Card className="bg-white dark:bg-gray-800 border border-blue-200 dark:border-blue-700">
          <div className="p-3 space-y-2">
            <span className="text-xs font-semibold text-gray-700 dark:text-gray-300">
              {t('agrienergy.parks.createPark')}
            </span>
            <input
              type="text"
              value={createName}
              onChange={(e) => setCreateName(e.target.value)}
              placeholder={t('agrienergy.parks.parkNamePlaceholder')}
              className="w-full rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-2 py-1 text-xs text-gray-900 dark:text-gray-100"
            />
            <select
              value={createParcelId}
              onChange={(e) => setCreateParcelId(e.target.value)}
              className="w-full rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-2 py-1 text-xs text-gray-900 dark:text-gray-100"
            >
              <option value="">{t('agrienergy.parks.selectParcel')}</option>
              {parcels.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            {parcels.length === 0 && (
              <p className="text-[10px] text-amber-600">{t('agrienergy.parks.noParcels')}</p>
            )}
            <Button
              size="sm"
              onClick={handleCreatePark}
              disabled={creating || !createName.trim() || !createParcelId.trim()}
              className="w-full bg-blue-600 hover:bg-blue-700 text-white text-xs"
            >
              {creating ? t('common.loading') : t('agrienergy.parks.create')}
            </Button>
            {createError && <p className="text-[10px] text-red-600">{createError}</p>}
          </div>
        </Card>
      )}

      {/* Park selector */}
      {loadingParks && (
        <p className="text-xs text-gray-500 dark:text-gray-400">{t('common.loading')}</p>
      )}
      {!loadingParks && parks.length === 0 && !showCreateForm && (
        <Card className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700">
          <div className="p-4 text-center">
            <Building2 size={24} className="text-gray-300 dark:text-gray-600 mx-auto mb-2" />
            <p className="text-xs text-gray-500 dark:text-gray-400">{t('agrienergy.parks.noParks')}</p>
          </div>
        </Card>
      )}
      {!loadingParks && parks.length > 0 && (
        <select
          value={selectedParkId ?? ''}
          onChange={(e) => setSelectedParkId(e.target.value || null)}
          className="w-full rounded border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-700 px-2 py-1.5 text-xs text-gray-900 dark:text-gray-100"
        >
          <option value="">{t('agrienergy.parks.selectPark')}</option>
          {parks.map((p) => (
            <option key={p.park_id} value={p.park_id}>
              {p.name} ({p.tracker_count} {t('agrienergy.parks.trackers')})
            </option>
          ))}
        </select>
      )}

      {/* Park summary cards */}
      {selectedPark && !loadingTrackers && trackerRows.length > 0 && (
        <div className="grid grid-cols-3 gap-2">
          <div className="flex flex-col items-center p-2 rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800">
            <LayoutGrid size={14} className="text-blue-500 mb-1" />
            <span className="font-mono text-sm font-bold text-gray-900 dark:text-gray-100">
              {trackerRows.length}
            </span>
            <span className="text-[10px] text-gray-500 dark:text-gray-400">
              {t('agrienergy.parks.trackers')}
            </span>
          </div>
          <div className="flex flex-col items-center p-2 rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800">
            <Zap size={14} className="text-emerald-500 mb-1" />
            <span className="font-mono text-sm font-bold text-emerald-600 dark:text-emerald-400">
              {totalPower >= 1000 ? (totalPower / 1000).toFixed(1) + 'k' : totalPower.toFixed(0)}
            </span>
            <span className="text-[10px] text-gray-500 dark:text-gray-400">W</span>
          </div>
          <div className="flex flex-col items-center p-2 rounded-lg border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800">
            <span className="text-[10px] text-gray-500 dark:text-gray-400 mb-1">
              {t('agrienergy.parkOverview.online')}
            </span>
            <span className="font-mono text-sm font-bold text-gray-900 dark:text-gray-100">
              {onlineCount}/{trackerRows.length}
            </span>
            <StatusBadge
              status={onlineCount === trackerRows.length ? 'ok' : onlineCount > 0 ? 'warning' : 'critical'}
            />
          </div>
        </div>
      )}

      {/* Old-type park: read-only */}
      {selectedPark && !isEditable && (
        <p className="text-[10px] text-amber-600 dark:text-amber-400 rounded border border-amber-200 dark:border-amber-700 px-2 py-1.5">
          {t('agrienergy.parks.legacyReadOnly')}
        </p>
      )}

      {/* Axis azimuth (per park) */}
      {selectedPark && isEditable && (
        <Card className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700">
          <div className="p-3 space-y-1.5">
            <div className="flex items-center gap-1.5">
              <Compass size={14} className="text-blue-500" />
              <span className="text-xs font-semibold text-gray-700 dark:text-gray-300">
                {t('agrienergy.parks.axisAzimuth')}
              </span>
            </div>
            <p className="text-[10px] text-gray-500 dark:text-gray-400">{t('agrienergy.parks.axisHint')}</p>
            <div className="flex items-center gap-2">
              <input
                type="number"
                min={0}
                max={359.99}
                step="any"
                value={axisInput}
                onChange={(e) => {
                  setAxisInput(e.target.value);
                  setAxisMsg(null);
                }}
                className={INPUT_CLASS}
                aria-label={t('agrienergy.parks.axisAzimuth')}
              />
              {selectedPark.tracker_count > 0 && (
                <Button
                  size="sm"
                  onClick={handleSaveAxis}
                  className="bg-blue-600 hover:bg-blue-700 text-white text-xs"
                >
                  {t('agrienergy.parks.save')}
                </Button>
              )}
            </div>
            {selectedPark.tracker_count === 0 && (
              <p className="text-[10px] text-nkz-muted">{t('agrienergy.parks.axisWithFirstTracker')}</p>
            )}
            {axisMsg === 'ok' && (
              <p className="text-[10px] text-emerald-600 dark:text-emerald-400">{t('agrienergy.parks.axisSaved')}</p>
            )}
            {axisMsg === 'error' && (
              <p className="text-[10px] text-red-600 dark:text-red-400">{t('agrienergy.parks.axisError')}</p>
            )}
          </div>
        </Card>
      )}

      {/* Tracker table */}
      {selectedParkId && loadingTrackers && (
        <p className="text-xs text-gray-500 dark:text-gray-400">{t('common.loading')}</p>
      )}
      {selectedParkId && !loadingTrackers && trackerRows.length === 0 && (
        <p className="text-xs text-gray-500 dark:text-gray-400">{t('agrienergy.parks.noTrackersInPark')}</p>
      )}
      {selectedParkId && !loadingTrackers && trackerRows.length > 0 && (
        <Card className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-gray-50 dark:bg-gray-750 border-b border-gray-200 dark:border-gray-700">
                  <th className="text-left px-2 py-1.5 font-medium text-gray-500 dark:text-gray-400">
                    {t('agrienergy.parkOverview.name')}
                  </th>
                  <th className="text-right px-2 py-1.5 font-medium text-gray-500 dark:text-gray-400">
                    {t('agrienergy.parkOverview.measuredAngle')}
                  </th>
                  <th className="text-right px-2 py-1.5 font-medium text-gray-500 dark:text-gray-400">
                    {t('agrienergy.panel.W')}
                  </th>
                  <th className="text-center px-2 py-1.5 font-medium text-gray-500 dark:text-gray-400">
                    {t('agrienergy.parkOverview.status')}
                  </th>
                  {isEditable && <th className="px-2 py-1.5" />}
                </tr>
              </thead>
              <tbody>
                {trackerRows.map((row) => {
                  const cfg = trackerConfigs.find((c) => c.tracker_id === row.tracker_id);
                  return (
                    <tr
                      key={row.tracker_id}
                      onClick={() => selectTracker(row.tracker_id)}
                      className="border-b border-gray-100 dark:border-gray-700/50 cursor-pointer hover:bg-blue-50 dark:hover:bg-blue-900/20 transition-colors"
                    >
                      <td className="px-2 py-1.5">
                        <span className="font-mono text-blue-600 dark:text-blue-400 hover:underline truncate block max-w-[120px]">
                          {row.name || row.tracker_id.split(':').pop()}
                        </span>
                        {row.algorithm_name && (
                          <span className="text-[9px] text-gray-400 dark:text-gray-500 truncate block max-w-[120px]">
                            {row.algorithm_name}
                          </span>
                        )}
                      </td>
                      <td className="text-right px-2 py-1.5 font-mono text-gray-700 dark:text-gray-300">
                        {row.angle != null ? `${row.angle.toFixed(0)}${t('agrienergy.panel.deg')}` : '\u2014'}
                      </td>
                      <td className="text-right px-2 py-1.5 font-mono text-emerald-600 dark:text-emerald-400">
                        {row.power_w != null ? row.power_w.toFixed(0) : '\u2014'}
                      </td>
                      <td className="text-center px-2 py-1.5">
                        <StatusBadge status={row.status || 'offline'} />
                      </td>
                      {isEditable && (
                        <td className="px-2 py-1.5">
                          {cfg && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                startEditTracker(cfg);
                              }}
                              className="p-1 rounded hover:bg-gray-100 dark:hover:bg-gray-700"
                              title={t('agrienergy.trackers.edit')}
                            >
                              <Pencil size={12} className="text-gray-400" />
                            </button>
                          )}
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* Tracker add / edit */}
      {selectedPark && isEditable && editingId == null && (
        <Button
          size="sm"
          variant="secondary"
          onClick={startNewTracker}
          className="w-full text-xs"
        >
          {t('agrienergy.trackers.add')}
        </Button>
      )}
      {selectedPark && isEditable && editingId != null && (
        <Card className="bg-white dark:bg-gray-800 border border-blue-200 dark:border-blue-700">
          <div className="p-3 space-y-2">
            <span className="text-xs font-semibold text-gray-700 dark:text-gray-300">
              {editingId === 'new' ? t('agrienergy.trackers.add') : t('agrienergy.trackers.edit')}
            </span>
            {(
              [
                ['name', 'text', 'agrienergy.trackers.name'],
                ['lon', 'number', 'agrienergy.trackers.lon'],
                ['lat', 'number', 'agrienergy.trackers.lat'],
                ['panel_length', 'number', 'agrienergy.trackers.panelLength'],
                ['panel_width', 'number', 'agrienergy.trackers.panelWidth'],
                ['nominal_power', 'number', 'agrienergy.trackers.nominalPower'],
                ['clearance_height', 'number', 'agrienergy.trackers.clearanceHeight'],
              ] as [keyof TrackerForm, string, string][]
            ).map(([field, type, label]) => (
              <label key={field} className="block text-[10px] text-gray-500 dark:text-gray-400">
                {t(label as any)}
                <input
                  type={type}
                  step={type === 'number' ? 'any' : undefined}
                  value={form[field]}
                  onChange={(e) => setForm((f) => ({ ...f, [field]: e.target.value }))}
                  className={INPUT_CLASS}
                />
              </label>
            ))}
            {formError && <p className="text-[10px] text-red-600 dark:text-red-400">{formError}</p>}
            <div className="flex gap-2">
              <Button
                size="sm"
                onClick={handleSaveTracker}
                disabled={savingTracker}
                className="flex-1 bg-blue-600 hover:bg-blue-700 text-white text-xs"
              >
                {savingTracker ? t('common.loading') : t('agrienergy.parks.save')}
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => {
                  setEditingId(null);
                  setFormError(null);
                }}
                disabled={savingTracker}
                className="text-xs"
              >
                {t('agrienergy.parks.cancel')}
              </Button>
            </div>
          </div>
        </Card>
      )}

      {/* Per-park settings */}
      {selectedPark && isEditable && (
        <div className="space-y-2">
          <p className="text-[10px] text-gray-500 dark:text-gray-400">{t('agrienergy.parks.settingsPerPark')}</p>
          {(
            [
              ['signals', 'agrienergy.signals.title'],
              ['algorithm', 'agrienergy.algorithms.title'],
            ] as ['signals' | 'algorithm', string][]
          ).map(([section, label]) => (
            <Card
              key={section}
              className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 overflow-hidden"
            >
              <button
                type="button"
                onClick={() => setOpenSection(openSection === section ? null : section)}
                className="w-full flex items-center gap-2 px-3 py-2.5 hover:bg-gray-50 dark:hover:bg-gray-750 transition-colors"
              >
                {openSection === section ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                <span className="text-xs font-semibold text-gray-700 dark:text-gray-300 flex-1 text-left">
                  {t(label as any)}
                </span>
              </button>
              {openSection === section && (
                <div className="px-3 pb-3">
                  {section === 'signals' ? (
                    <ConfigureSignals
                      parkId={selectedPark.park_id}
                      currentMapping={selectedPark.signal_mapping ?? null}
                      onSaved={() => {
                        fetchParks();
                        setReloadKey((k) => k + 1);
                      }}
                    />
                  ) : (
                    <>
                    {selectedPark.has_custom_algorithm && (
                      <p className="text-[10px] font-semibold text-purple-600 dark:text-purple-400 mb-1">
                        {t('agrienergy.algorithms.customRule')}
                      </p>
                    )}
                    <AlgorithmPanel
                      parkId={selectedPark.park_id}
                      currentAlgorithmId={selectedPark.active_algorithm_id ?? null}
                      onSaved={() => {
                        fetchParks();
                        setReloadKey((k) => k + 1);
                      }}
                    />
                    </>
                  )}
                </div>
              )}
            </Card>
          ))}
        </div>
      )}
    </div>
  );
};
