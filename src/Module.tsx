import { defineModule } from '@nekazari/module-kit';
import { lazy } from 'react';
import './i18n';
import { moduleSlots } from './slots';
import pkg from '../package.json';

const MainPage = lazy(() => import('./pages/AgriEnergyPage'));

export default defineModule({
  id: 'agrienergy',
  displayName: 'AgriEnergy Orchestrator',
  version: pkg.version,
  hostApiVersion: '^2.0.0',
  description: 'Energy orchestration and solar tracker control — Nekazari Platform Module',
  accent: { base: '#F97316', soft: '#FFF7ED', strong: '#C2410C' },
  icon: 'zap',
  main: MainPage,
  route: '/agrienergy',
  requiredPlan: 'premium',
  requiredRoles: ['Farmer', 'TenantAdmin', 'PlatformAdmin'],
  slots: moduleSlots as never,
});
