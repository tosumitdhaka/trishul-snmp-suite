import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import {
  Activity,
  Bell,
  Database,
  FolderTree,
  Moon,
  Play,
  RotateCcw,
  Route,
  Search,
  Server,
  Sliders,
  Square,
  Sun,
} from 'lucide-react';
import { api } from '../lib/api';
import {
  DEFAULT_SIMULATOR_PORT,
  filterPaletteItems,
  isNumericOid,
  stripLeadingOidDot,
  type PaletteItem,
} from '../lib/workbench';
import { useWorkbench } from '../context/WorkbenchContext';
import { useTelemetrySelector } from '../context/telemetryStore';
import type { MibNodeRecord, WorkspaceId } from '../types/api';

interface CommandAction extends PaletteItem {
  icon: React.ReactNode;
  run: () => void;
  secondaryAction?: {
    label: string;
    title?: string;
    run: () => void;
  };
}

const CommandPaletteDialogContent: React.FC = () => {
  const {
    setPaletteOpen,
    navigate,
    theme,
    toggleTheme,
    toggleSimulator,
    toggleTrapReceiver,
    notify,
    confirm,
    refreshLiveState,
  } = useWorkbench();

  const simRunning = useTelemetrySelector((s) => Boolean(s.simulatorStatus?.running));
  const simPort = useTelemetrySelector((s) => s.simulatorStatus?.port ?? DEFAULT_SIMULATOR_PORT);
  const trapRunning = useTelemetrySelector((s) => Boolean(s.trapStatus?.running));
  const trapPort = useTelemetrySelector((s) => s.trapStatus?.port ?? 1162);

  const [query, setQuery] = useState('');
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [mibResults, setMibResults] = useState<MibNodeRecord[]>([]);
  const [searchingMibs, setSearchingMibs] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const optionRefs = useRef<Map<number, HTMLDivElement>>(new Map());
  const listboxId = useId();
  const baseId = useId();

  const previousFocusRef = useRef<HTMLElement | null>(null);

  // Debounced live MIB search when query >= 2 chars (supports numeric OIDs and symbols)
  useEffect(() => {
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setMibResults([]);
      setSearchingMibs(false);
      return;
    }
    const controller = new AbortController();
    let cancelled = false;
    setSearchingMibs(true);
    const timer = window.setTimeout(async () => {
      try {
        if (isNumericOid(trimmed)) {
          const cleanOid = stripLeadingOidDot(trimmed);
          const nodeRes = await api.getBrowseNode(cleanOid, undefined, controller.signal).catch(() => null);
          if (!cancelled) {
            setMibResults(nodeRes?.node ? [nodeRes.node] : []);
          }
        } else {
          const res = await api.searchBrowse(trimmed, undefined, undefined, 8, controller.signal);
          if (!cancelled) setMibResults(res.results || []);
        }
      } catch {
        if (!cancelled) setMibResults([]);
      } finally {
        if (!cancelled) setSearchingMibs(false);
      }
    }, 180);

    return () => {
      cancelled = true;
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [query]);

  const baseActions = useMemo<CommandAction[]>(() => {
    const go = (ws: WorkspaceId) => () => {
      navigate(ws);
      setPaletteOpen(false);
    };

    const actions: CommandAction[] = [
      {
        id: 'nav-overview',
        label: 'Overview',
        hint: 'Command center & telemetry',
        group: 'Workspaces',
        keywords: ['dashboard', 'home', 'stats'],
        icon: <Activity className="w-4 h-4" />,
        run: go('overview'),
      },
      {
        id: 'nav-simulator',
        label: 'SNMP Simulator',
        hint: 'Responder lifecycle & custom OID overrides',
        group: 'Workspaces',
        keywords: ['agent', 'udp', 'logs'],
        icon: <Server className="w-4 h-4" />,
        run: go('simulator'),
      },
      {
        id: 'nav-walker',
        label: 'Walk & Parse',
        hint: 'Execute SNMP walks and export tables',
        group: 'Workspaces',
        keywords: ['walk', 'getnext', 'json', 'csv'],
        icon: <Route className="w-4 h-4" />,
        run: go('walker'),
      },
      {
        id: 'nav-traps',
        label: 'Traps Console',
        hint: 'Send traps/informs, capture notifications, decode BER',
        group: 'Workspaces',
        keywords: ['receiver', 'inform', 'ber', 'decode'],
        icon: <Bell className="w-4 h-4" />,
        run: go('traps'),
      },
      {
        id: 'nav-browser',
        label: 'MIB Browser',
        hint: 'Explore module & OID hierarchy',
        group: 'Workspaces',
        keywords: ['tree', 'oid', 'enums', 'syntax'],
        icon: <FolderTree className="w-4 h-4" />,
        run: go('browser'),
      },
      {
        id: 'nav-mibs',
        label: 'MIB Manager',
        hint: 'Upload sources, diff bundles, rollback',
        group: 'Workspaces',
        keywords: ['bundle', 'upload', 'compile', 'export'],
        icon: <Database className="w-4 h-4" />,
        run: go('mibs'),
      },
      {
        id: 'nav-settings',
        label: 'Settings',
        hint: 'Credentials, runtime defaults, metadata',
        group: 'Workspaces',
        keywords: ['auth', 'password', 'timeout'],
        icon: <Sliders className="w-4 h-4" />,
        run: go('settings'),
      },
      {
        id: 'act-sim-toggle',
        label: simRunning ? 'Stop SNMP Simulator' : 'Start SNMP Simulator',
        hint: `UDP ${simPort}`,
        group: 'Quick Actions',
        keywords: ['simulator', 'start', 'stop', 'responder'],
        icon: simRunning ? (
          <Square className="w-4 h-4 text-[var(--tui-danger)]" />
        ) : (
          <Play className="w-4 h-4 text-[var(--tui-success)]" />
        ),
        run: async () => {
          setPaletteOpen(false);
          try {
            await toggleSimulator();
          } catch (err) {
            notify(err instanceof Error ? err.message : 'Simulator action failed', 'error');
          }
        },
      },
      {
        id: 'act-trap-toggle',
        label: trapRunning ? 'Stop Trap Receiver' : 'Start Trap Receiver',
        hint: `UDP ${trapPort}`,
        group: 'Quick Actions',
        keywords: ['trap', 'receiver', 'listener', 'start', 'stop'],
        icon: trapRunning ? (
          <Square className="w-4 h-4 text-[var(--tui-danger)]" />
        ) : (
          <Play className="w-4 h-4 text-[var(--tui-success)]" />
        ),
        run: async () => {
          setPaletteOpen(false);
          try {
            await toggleTrapReceiver();
          } catch (err) {
            notify(err instanceof Error ? err.message : 'Trap receiver action failed', 'error');
          }
        },
      },
      {
        id: 'act-theme',
        label: theme === 'dark' ? 'Switch to Light Mode' : 'Switch to Dark Mode',
        hint: 'Toggle light or dark appearance',
        group: 'Quick Actions',
        keywords: ['theme', 'dark', 'light', 'appearance'],
        icon: theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />,
        run: () => {
          toggleTheme();
          setPaletteOpen(false);
        },
      },
      {
        id: 'act-reset-stats',
        label: 'Reset Activity Counters',
        hint: 'Zero simulator, walk, and trap counters',
        group: 'Quick Actions',
        keywords: ['clear', 'counters', 'metrics'],
        icon: <RotateCcw className="w-4 h-4" />,
        run: async () => {
          setPaletteOpen(false);
          const ok = await confirm({
            title: 'Reset all activity counters?',
            message: 'This clears cumulative SNMP request, walk, trap, and reload statistics.',
            confirmLabel: 'Reset Counters',
          });
          if (!ok) return;
          try {
            await api.resetStats();
            await refreshLiveState();
            notify('Activity counters reset.', 'success');
          } catch (err) {
            notify(err instanceof Error ? err.message : 'Reset failed', 'error');
          }
        },
      },
    ];
    return actions;
  }, [
    navigate,
    setPaletteOpen,
    simRunning,
    simPort,
    trapRunning,
    trapPort,
    theme,
    toggleTheme,
    toggleSimulator,
    toggleTrapReceiver,
    notify,
    confirm,
    refreshLiveState,
  ]);

  const combinedItems = useMemo<CommandAction[]>(() => {
    const filtered = filterPaletteItems(baseActions, query);
    const dynamicMibs: CommandAction[] = mibResults.map((node) => ({
      id: `mib-${node.oid}-${node.full_name}`,
      label: node.full_name,
      hint: `${node.oid}${node.syntax ? ` · ${node.syntax}` : ''}`,
      group: node.entry_type === 'notification' ? 'Notifications (MIB Catalog)' : 'OIDs (MIB Catalog)',
      icon:
        node.entry_type === 'notification' ? (
          <Bell className="w-4 h-4 text-[var(--tui-warning)]" />
        ) : (
          <FolderTree className="w-4 h-4 text-[var(--tui-info)]" />
        ),
      run: () => {
        if (node.entry_type === 'notification') {
          navigate('traps', { trapOid: node.oid, trapFullName: node.full_name });
        } else {
          navigate('walker', { walkOid: node.oid });
        }
        setPaletteOpen(false);
      },
      secondaryAction: {
        label: 'MIB Browser',
        title: 'Open in MIB Browser (Shift+Enter)',
        run: () => {
          navigate('browser', { browseOid: node.oid, browseModule: node.module });
          setPaletteOpen(false);
        },
      },
    }));
    return [...filtered, ...dynamicMibs];
  }, [baseActions, query, mibResults, navigate, setPaletteOpen]);

  useEffect(() => {
    setSelectedIndex(0);
  }, [query, mibResults.length]);

  useEffect(() => {
    const el = optionRefs.current.get(selectedIndex);
    el?.scrollIntoView?.({ block: 'nearest' });
  }, [selectedIndex, combinedItems.length]);

  const handleSearchKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setSelectedIndex((i) => (combinedItems.length ? (i + 1) % combinedItems.length : 0));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setSelectedIndex((i) =>
        combinedItems.length ? (i - 1 + combinedItems.length) % combinedItems.length : 0
      );
    } else if (e.key === 'Enter' && combinedItems[selectedIndex]) {
      e.preventDefault();
      const selected = combinedItems[selectedIndex];
      if (e.shiftKey && selected.secondaryAction) {
        selected.secondaryAction.run();
      } else {
        selected.run();
      }
    }
  };

  // Group items preserving order
  const groups: Array<{ name: string; items: Array<{ action: CommandAction; globalIndex: number }> }> = [];
  combinedItems.forEach((action, idx) => {
    let g = groups.find((x) => x.name === action.group);
    if (!g) {
      g = { name: action.group, items: [] };
      groups.push(g);
    }
    g.items.push({ action, globalIndex: idx });
  });

  const activeOptionId =
    combinedItems[selectedIndex] != null ? `${baseId}-opt-${selectedIndex}` : undefined;

  return (
    <Dialog.Content
      onOpenAutoFocus={(event) => {
        previousFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
        event.preventDefault();
        inputRef.current?.focus();
      }}
      onCloseAutoFocus={(event) => {
        event.preventDefault();
        const target = previousFocusRef.current;
        if (target?.isConnected) target.focus();
        else document.getElementById('main-content')?.focus();
      }}
      onKeyDown={handleSearchKeyDown}
      className="fixed left-1/2 top-[12vh] -translate-x-1/2 z-[65] w-[calc(100%-2rem)] max-w-xl rounded-xl bg-[var(--tui-bg-surface)] border border-[var(--tui-border-default)] shadow-2xl overflow-hidden"
    >
      <Dialog.Title className="sr-only">Command Palette</Dialog.Title>
      <Dialog.Description className="sr-only">
        Jump to workspaces, execute quick actions, or search MIB OIDs and notifications.
      </Dialog.Description>

      <div className="flex items-center gap-3 px-4 py-3 border-b border-[var(--tui-border-default)]">
        <Search className="w-4 h-4 text-[var(--tui-ink-muted)] shrink-0" />
        <input
          ref={inputRef}
          type="text"
          role="combobox"
          aria-expanded={true}
          aria-autocomplete="list"
          aria-controls={listboxId}
          aria-activedescendant={activeOptionId}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Jump to workspace, run an action, or search MIB OIDs (e.g. sysDescr, 1.3.6.1)..."
          aria-label="Command palette search"
          className="min-w-0 flex-1 bg-transparent px-1 py-0.5 rounded text-sm text-[var(--tui-ink-primary)] placeholder:text-[var(--tui-ink-soft)]"
        />
        <kbd className="px-1.5 py-0.5 text-[10px] font-mono rounded border border-[var(--tui-border-default)] text-[var(--tui-ink-muted)]">
          ESC
        </kbd>
      </div>

      <div
        id={listboxId}
        role="listbox"
        aria-label="Command palette results"
        className="max-h-[min(380px,60vh)] overflow-y-auto py-2"
      >
        {groups.length === 0 ? (
          <div className="py-10 text-center text-xs text-[var(--tui-ink-muted)]">
            {searchingMibs ? 'Searching MIB catalog...' : 'No matching commands or OIDs.'}
          </div>
        ) : (
          groups.map((group, groupIdx) => {
            const groupLabelId = `${baseId}-grp-${groupIdx}`;
            return (
              <div key={group.name} role="group" aria-labelledby={groupLabelId} className="mb-2 last:mb-0">
                <div
                  id={groupLabelId}
                  className="px-4 py-1 text-[11px] font-semibold text-[var(--tui-ink-muted)]"
                >
                  {group.name}
                </div>
                {group.items.map(({ action, globalIndex }) => {
                  const active = globalIndex === selectedIndex;
                  const optionId = `${baseId}-opt-${globalIndex}`;
                  return (
                    <div
                      key={action.id}
                      id={optionId}
                      ref={(node) => {
                        if (node) optionRefs.current.set(globalIndex, node);
                        else optionRefs.current.delete(globalIndex);
                      }}
                      role="option"
                      tabIndex={-1}
                      aria-selected={active}
                      onMouseEnter={() => setSelectedIndex(globalIndex)}
                      onClick={action.run}
                      className={`w-full flex flex-wrap sm:flex-nowrap items-center justify-between gap-x-3 gap-y-1 px-4 py-2 text-left text-xs transition-colors cursor-pointer ${
                        active
                          ? 'bg-[var(--tui-brand-soft)] text-[var(--tui-ink-primary)]'
                          : 'text-[var(--tui-ink-secondary)] hover:bg-[var(--tui-bg-hover)]'
                      }`}
                    >
                      <span className="flex items-center gap-2.5 min-w-0 flex-1">
                        <span className="text-[var(--tui-ink-muted)] shrink-0">{action.icon}</span>
                        <span className="font-medium text-[var(--tui-ink-primary)] truncate">
                          {action.label}
                        </span>
                      </span>
                      <span className="flex items-center gap-2 min-w-0 max-w-full basis-full pl-[26px] sm:pl-0 sm:basis-auto sm:max-w-[280px]">
                        {action.hint && (
                          <span className="min-w-0 font-mono text-[11px] text-[var(--tui-ink-muted)] truncate">
                            {action.hint}
                          </span>
                        )}
                        {action.secondaryAction && (
                          <button
                            type="button"
                            tabIndex={-1}
                            title={action.secondaryAction.title}
                            onClick={(e) => {
                              e.stopPropagation();
                              action.secondaryAction?.run();
                            }}
                            className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border border-[var(--tui-border-control)] bg-[var(--tui-bg-surface)] hover:bg-[var(--tui-bg-hover)] text-[10px] font-mono font-semibold text-[var(--tui-ink-secondary)] hover:text-[var(--tui-ink-primary)] whitespace-nowrap shrink-0 cursor-pointer transition-colors"
                          >
                            <span>Browse</span>
                            <kbd className="text-[9px] text-[var(--tui-ink-muted)]">⇧↵</kbd>
                          </button>
                        )}
                      </span>
                    </div>
                  );
                })}
              </div>
            );
          })
        )}
      </div>

      <div className="px-4 py-2 border-t border-[var(--tui-border-default)] bg-[var(--tui-bg-subtle)] flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-[11px] text-[var(--tui-ink-muted)]">
        <span>OIDs: ↵ Walk · ⇧↵ MIB Browser · Notifications: ↵ Traps</span>
        <span className="font-mono shrink-0">↑↓ Navigate · ↵ Select</span>
      </div>
    </Dialog.Content>
  );
};

export const CommandPalette: React.FC = () => {
  const { paletteOpen, setPaletteOpen } = useWorkbench();

  return (
    <Dialog.Root open={paletteOpen} onOpenChange={setPaletteOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[65] bg-[var(--tui-backdrop)] backdrop-blur-[2px]" />
        {paletteOpen && <CommandPaletteDialogContent />}
      </Dialog.Portal>
    </Dialog.Root>
  );
};
