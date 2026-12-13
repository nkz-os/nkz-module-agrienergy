/**
 * AgriEnergyPage — module page reached from the main menu (/agrienergy).
 *
 * Shows the same content as the viewer panel: the park list (create parks,
 * add trackers) and, once a tracker is picked, its status and park settings.
 * The host wraps module pages in their own viewer context, so picking a
 * tracker here does not change the map selection.
 */
import React from 'react';
import { Button } from '@nekazari/ui-kit';
import { useTranslation, useViewerOptional } from '@nekazari/sdk';
import { ArrowLeft } from 'lucide-react';
import { AgriEnergySandbox } from '../components/sandbox/AgriEnergySandbox';

const AgriEnergyPage: React.FC = () => {
  const { t } = useTranslation();
  const viewer = useViewerOptional();
  const hasSelection = !!viewer?.selectedEntityId;

  return (
    <div className="max-w-4xl mx-auto p-4 space-y-3">
      <div>
        <h1 className="text-lg font-semibold text-gray-900 dark:text-gray-100">{t('agrienergy.page.title')}</h1>
        <p className="text-sm text-nkz-muted">{t('agrienergy.page.subtitle')}</p>
      </div>
      {hasSelection && (
        <Button variant="ghost" onClick={() => viewer?.selectEntity(null)}>
          <ArrowLeft size={14} />
          <span>{t('agrienergy.page.backToParks')}</span>
        </Button>
      )}
      <AgriEnergySandbox />
    </div>
  );
};

export default AgriEnergyPage;
