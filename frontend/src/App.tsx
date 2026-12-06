import React, { Suspense, lazy } from 'react';
import { Loader2 } from 'lucide-react';
import { useWorkbench } from './context/WorkbenchContext';
import { AuthGate } from './components/AuthGate';
import { ErrorBoundary } from './components/ErrorBoundary';
import { WorkbenchShell } from './components/WorkbenchShell';
import { CommandPalette } from './components/CommandPalette';
import { ConfirmModal, ToastStack, TrishulMark } from './components/UiPrimitives';

const OverviewWorkspace = lazy(() =>
  import('./workspaces/OverviewWorkspace').then((m) => ({ default: m.OverviewWorkspace }))
);
const SimulatorWorkspace = lazy(() =>
  import('./workspaces/SimulatorWorkspace').then((m) => ({ default: m.SimulatorWorkspace }))
);
const WalkerWorkspace = lazy(() =>
  import('./workspaces/WalkerWorkspace').then((m) => ({ default: m.WalkerWorkspace }))
);
const TrapsWorkspace = lazy(() =>
  import('./workspaces/TrapsWorkspace').then((m) => ({ default: m.TrapsWorkspace }))
);
const BrowserWorkspace = lazy(() =>
  import('./workspaces/BrowserWorkspace').then((m) => ({ default: m.BrowserWorkspace }))
);
const MibsWorkspace = lazy(() =>
  import('./workspaces/MibsWorkspace').then((m) => ({ default: m.MibsWorkspace }))
);
const SettingsWorkspace = lazy(() =>
  import('./workspaces/SettingsWorkspace').then((m) => ({ default: m.SettingsWorkspace }))
);

const WorkspaceFallback: React.FC = () => (
  <div className="h-full min-h-[240px] flex items-center justify-center gap-2 text-xs font-mono text-[var(--tui-ink-muted)]">
    <Loader2 className="w-4 h-4 animate-spin text-[var(--tui-brand)]" />
    Loading workspace...
  </div>
);

export const App: React.FC = () => {
  const { authChecking, authenticated, activeWorkspace, navigate } = useWorkbench();

  if (authChecking) {
    return (
      <div className="min-h-screen bg-[var(--tui-bg-canvas)] flex flex-col items-center justify-center gap-3">
        <TrishulMark className="w-8 h-8" />
        <div className="flex items-center gap-2 text-xs font-mono text-[var(--tui-ink-muted)]">
          <Loader2 className="w-3.5 h-3.5 animate-spin text-[var(--tui-brand)]" />
          Verifying operator session...
        </div>
      </div>
    );
  }

  if (!authenticated) {
    return (
      <>
        <AuthGate />
        <ToastStack />
      </>
    );
  }

  const renderWorkspace = () => {
    switch (activeWorkspace) {
      case 'simulator':
        return <SimulatorWorkspace />;
      case 'walker':
        return <WalkerWorkspace />;
      case 'traps':
        return <TrapsWorkspace />;
      case 'browser':
        return <BrowserWorkspace />;
      case 'mibs':
        return <MibsWorkspace />;
      case 'settings':
        return <SettingsWorkspace />;
      case 'overview':
      default:
        return <OverviewWorkspace />;
    }
  };

  return (
    <>
      <WorkbenchShell>
        <ErrorBoundary
          key={activeWorkspace}
          title="Workspace Error"
          onReturnOverview={activeWorkspace !== 'overview' ? () => navigate('overview') : undefined}
        >
          <Suspense fallback={<WorkspaceFallback />}>{renderWorkspace()}</Suspense>
        </ErrorBoundary>
      </WorkbenchShell>
      <CommandPalette />
      <ToastStack />
      <ConfirmModal />
    </>
  );
};

export default App;
