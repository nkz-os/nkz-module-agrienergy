/**
 * AgriEnergySandbox — Main context-panel component for the AgriEnergy module.
 *
 * - No entity selected: shows ParkOverview
 * - SolarTracker (or legacy AgriEnergyTracker) selected: shows TrackerDashboard + collapsible sections
 */
import { fetchWithAuth } from '../../services/fetchWithAuth';
import React, { useState, useEffect, useCallback } from 'react';
import { Card } from '@nekazari/ui-kit';
import { SlotShell } from '@nekazari/viewer-kit';
import { useTranslation, useViewerOptional } from '@nekazari/sdk';
import { ChevronDown, ChevronRight, Zap, FlaskConical } from 'lucide-react';
import { ParkOverview } from '../park/ParkOverview';
import { TrackerDashboard } from '../tracker/TrackerDashboard';
import { AlgorithmPanel } from '../tracker/AlgorithmPanel';
import { ConfigureSignals } from './ConfigureSignals';

const agrienergyAccent = { base: '#F97316', soft: '#FFF7ED', strong: '#C2410C' };

const STATUS_POLL_INTERVAL_MS = 10_000;

interface SignalMappingRow {
  contextKey: string;
  entityId: string;
  attribute: string;
}

interface TrackerStatus {
  tracker_id: string;
  orientation: { tilt: number; azimuth: number };
  power: { measured_w?: number; expected_w?: number };
  storage?: { soc?: number };
  sensors: Record<string, number>;
  signal_mapping?: SignalMappingRow[] | null;
  active_algorithm_id?: string | null;
  control_status?: string | null;
  signal_faults?: string[];
  timestamp: string;
  sensor_units?: Record<string, string>;
  park_id?: string | null;
  axis_azimuth?: number | null;
  measured_angle?: number | null;
  would_send?: {
    angle: number | null;
    tilt?: number | null;
    azimuth?: number | null;
    control_status?: string | null;
    assumed_inputs?: string[];
    error?: 'tracker_without_location' | 'evaluation_failed' | null;
  } | null;
}

/** Collapsible section wrapper */
const CollapsibleSection: React.FC<{
  title: string;
  icon?: React.ReactNode;
  defaultOpen?: boolean;
  children: React.ReactNode;
}> = ({ title, icon, defaultOpen = false, children }) => {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <Card className="bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="w-full flex items-center gap-2 px-3 py-2.5 hover:bg-gray-50 dark:hover:bg-gray-750 transition-colors"
      >
        <span className="text-gray-500 dark:text-gray-400 transition-transform duration-200">
          {open
            ? React.createElement(ChevronDown, { size: 14 })
            : React.createElement(ChevronRight, { size: 14 })}
        </span>
        {icon && <span className="flex-shrink-0">{icon}</span>}
        <span className="text-xs font-semibold text-gray-700 dark:text-gray-300 flex-1 text-left">
          {title}
        </span>
      </button>
      {open && <div className="px-3 pb-3">{children}</div>}
    </Card>
  );
};

export const AgriEnergySandbox: React.FC = () => {
  const { t } = useTranslation();
  const viewer = useViewerOptional();
  const selectedEntityId = viewer?.selectedEntityId ?? null;
  // Only trackers are relevant to this panel. When another entity type is
  // selected (parcel, device, ...) stay quiet instead of polling a 404.
  // A missing type is still attempted (selections made without type metadata).
  const selectedEntityType = viewer?.selectedEntityType ?? null;
  const trackerId =
    selectedEntityId && (!selectedEntityType ||
      selectedEntityType.includes('SolarTracker') ||
      selectedEntityType.includes('AgriEnergyTracker'))
      ? selectedEntityId
      : null;

  const [status, setStatus] = useState<TrackerStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  const fetchStatus = useCallback(async () => {
    if (!trackerId) {
      setStatus(null);
      setStatusError(null);
      return;
    }
    try {
      const res = await fetchWithAuth(
        `/api/agrienergy/status?tracker_id=${encodeURIComponent(trackerId)}`
      );
      if (res.ok) {
        const data = await res.json();
        setStatus(data);
        setStatusError(null);
      } else {
        setStatus(null);
        setStatusError('Not found');
      }
    } catch {
      setStatus(null);
      setStatusError(t('agrienergy.panel.noData'));
    }
  }, [trackerId, t]);

  useEffect(() => {
    fetchStatus();
    if (!trackerId) return;
    const id = setInterval(fetchStatus, STATUS_POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [trackerId, fetchStatus]);

  // No entity selected — show park overview
  if (!selectedEntityId) {
    return (
      <SlotShell moduleId="agrienergy" accent={agrienergyAccent}>
        <ParkOverview />
      </SlotShell>
    );
  }

  // Another module's entity is selected — this panel has nothing to show
  if (!trackerId) return null;

  // Entity selected but no data yet
  if (!status && !statusError) {
    return (
      <SlotShell moduleId="agrienergy" accent={agrienergyAccent}>
        <div className="p-4 text-center">
          <div className="animate-pulse flex flex-col items-center gap-2">
            <Zap size={20} className="text-gray-300 dark:text-gray-600" />
            <p className="text-xs text-gray-500 dark:text-gray-400">{t('common.loading')}</p>
          </div>
        </div>
      </SlotShell>
    );
  }

  // Entity selected but error / not found
  if (!status && statusError) {
    return (
      <SlotShell moduleId="agrienergy" accent={agrienergyAccent}>
        <div className="p-4 text-center">
          <Zap size={20} className="text-amber-400 mx-auto mb-2" />
          <p className="text-xs text-amber-600 dark:text-amber-400">{t('agrienergy.panel.noData')}</p>
          <p className="text-[10px] text-gray-400 mt-1">{selectedEntityId}</p>
        </div>
        <ParkOverview />
      </SlotShell>
    );
  }

  // Entity selected with data
  return (
    <SlotShell moduleId="agrienergy" accent={agrienergyAccent}>
      {/* 1. TrackerDashboard (always expanded) */}
      {status && <TrackerDashboard status={status} />}

      {/* 2. Park-level settings (algorithm and signals are chosen once per park) */}
      {status?.park_id && (
        <>
          <CollapsibleSection
            title={t('agrienergy.algorithms.title')}
            icon={React.createElement(FlaskConical, { size: 14, className: 'text-blue-500' })}
          >
            <p className="text-[10px] text-gray-500 dark:text-gray-400 mb-2">{t('agrienergy.parks.settingsPerPark')}</p>
            <AlgorithmPanel
              parkId={status.park_id}
              currentAlgorithmId={status.active_algorithm_id}
              onSaved={fetchStatus}
            />
          </CollapsibleSection>

          <CollapsibleSection
            title={t('agrienergy.signals.title')}
            icon={React.createElement(Zap, { size: 14, className: 'text-purple-500' })}
          >
            <p className="text-[10px] text-gray-500 dark:text-gray-400 mb-2">{t('agrienergy.parks.settingsPerPark')}</p>
            <ConfigureSignals
              parkId={status.park_id}
              currentMapping={status.signal_mapping}
              onSaved={fetchStatus}
            />
          </CollapsibleSection>
        </>
      )}

    </SlotShell>
  );
};
