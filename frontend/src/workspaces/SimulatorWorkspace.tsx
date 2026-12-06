import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownToLine,
  BookOpen,
  Braces,
  Copy,
  Download,
  FileText,
  Play,
  RotateCcw,
  RotateCw,
  Save,
  Search,
  Square,
  Trash2,
  X,
} from 'lucide-react';
import { api } from '../lib/api';
import {
  DEFAULT_SIMULATOR_PORT,
  countLogsByLevel,
  defaultValueForVarbind,
  downloadTextFile,
  formatRelativeTime,
  formatUptime,
  inferSnmpVarbindType,
  normalizeEnums,
} from '../lib/workbench';
import { useWorkbench } from '../context/WorkbenchContext';
import { useSimulatorLogs, useSimulatorStatus, useStats } from '../context/telemetryStore';
import { SecretInput, StatusLabel } from '../components/UiPrimitives';
import { MibObjectPickerDrawer } from '../components/MibObjectPickerDrawer';
import type { MibObjectSearchItem } from '../types/api';

type LogFilterLevel = 'all' | 'info' | 'success' | 'warning' | 'error';

const NUMERIC_TYPES = new Set(['Integer', 'Gauge32', 'Counter32', 'Counter64', 'TimeTicks']);

export const SimulatorWorkspace: React.FC = () => {
  const {
    clearLocalSimulatorLogs,
    handoff,
    clearHandoff,
    refreshLiveState,
    notify,
    confirm,
  } = useWorkbench();
  const simulatorStatus = useSimulatorStatus();
  const stats = useStats();
  const simulatorLogs = useSimulatorLogs();

  const [port, setPort] = useState<number>(simulatorStatus?.port || DEFAULT_SIMULATOR_PORT);
  const [community, setCommunity] = useState<string>(simulatorStatus?.community || 'public');
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [customDataWarnings, setCustomDataWarnings] = useState<string[]>([]);

  // Live 1-second uptime ticker
  const [liveUptime, setLiveUptime] = useState<number | null>(simulatorStatus?.uptime_seconds ?? null);

  useEffect(() => {
    setLiveUptime(simulatorStatus?.uptime_seconds ?? null);
  }, [simulatorStatus?.uptime_seconds, simulatorStatus?.running]);

  useEffect(() => {
    if (!simulatorStatus?.running) return;
    const id = window.setInterval(() => {
      setLiveUptime((prev) => (prev == null ? 1 : prev + 1));
    }, 1000);
    return () => window.clearInterval(id);
  }, [simulatorStatus?.running]);

  // Custom JSON editor state
  const [jsonText, setJsonText] = useState<string>('{}');
  const [savedJsonText, setSavedJsonText] = useState<string>('{}');
  const [dataLoaded, setDataLoaded] = useState(false);
  const [jsonError, setJsonError] = useState<string | null>(null);
  const [savingData, setSavingData] = useState(false);
  const [oidPickerOpen, setOidPickerOpen] = useState(false);
  const jsonTextareaRef = useRef<HTMLTextAreaElement | null>(null);

  // Log stream state
  const [logSearch, setLogSearch] = useState('');
  const [logLevel, setLogLevel] = useState<LogFilterLevel>('all');
  const [followLogs, setFollowLogs] = useState(true);
  const logBoxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (simulatorStatus) {
      setPort(simulatorStatus.port || DEFAULT_SIMULATOR_PORT);
      setCommunity(simulatorStatus.community || 'public');
    }
  }, [simulatorStatus?.port, simulatorStatus?.community]);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const data = await api.getSimulatorData();
        if (!active) return;
        const formatted = JSON.stringify(data || {}, null, 2);
        setJsonText(formatted);
        setSavedJsonText(formatted);
        setJsonError(null);
      } catch (err) {
        if (active) notify(err instanceof Error ? err.message : 'Failed to load custom data', 'error');
      } finally {
        if (active) setDataLoaded(true);
      }
    })();
    return () => {
      active = false;
    };
  }, [notify]);

  // Consume cross-workspace handoff from MIB Browser ("Override in Simulator")
  useEffect(() => {
    if (!dataLoaded || !handoff?.browseOid) return;
    const overrideKey = handoff.browseOid;
    clearHandoff();
    let parsed: Record<string, unknown> = {};
    try {
      const current = JSON.parse(jsonText);
      if (current && typeof current === 'object' && !Array.isArray(current)) {
        parsed = { ...(current as Record<string, unknown>) };
      }
    } catch {
      notify('Fix JSON syntax errors before inserting an OID override.', 'warning');
      return;
    }
    if (!(overrideKey in parsed)) {
      parsed[overrideKey] = '';
      setJsonText(JSON.stringify(parsed, null, 2));
      setJsonError(null);
      notify(`Added override template "${overrideKey}". Save to apply to responder.`, 'success');
    } else {
      notify(`Override "${overrideKey}" is already present in custom OID overrides.`, 'info');
    }
    window.requestAnimationFrame(() => {
      jsonTextareaRef.current?.focus();
    });
  }, [dataLoaded, handoff, clearHandoff, jsonText, notify]);

  const dirty = jsonText !== savedJsonText;

  // Debounce JSON.parse validation (200ms) while editing custom OID overrides
  useEffect(() => {
    const timer = window.setTimeout(() => {
      try {
        const parsed = JSON.parse(jsonText);
        if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
          setJsonError('Root value must be a JSON object mapping OIDs to values.');
        } else {
          setJsonError(null);
        }
      } catch (err) {
        setJsonError(err instanceof Error ? err.message : 'Invalid JSON syntax');
      }
    }, 200);
    return () => window.clearTimeout(timer);
  }, [jsonText]);

  const handleJsonChange = (next: string) => {
    setJsonText(next);
  };

  const handleFormatJson = () => {
    try {
      const parsed = JSON.parse(jsonText);
      setJsonText(JSON.stringify(parsed, null, 2));
      setJsonError(null);
    } catch (err) {
      setJsonError(err instanceof Error ? err.message : 'Cannot format invalid JSON');
    }
  };

  const handleInsertOidOverride = (obj: MibObjectSearchItem) => {
    let parsed: Record<string, unknown> = {};
    try {
      const current = JSON.parse(jsonText);
      if (current && typeof current === 'object' && !Array.isArray(current)) {
        parsed = { ...(current as Record<string, unknown>) };
      }
    } catch {
      notify('Fix JSON syntax errors before inserting an OID override.', 'warning');
      return;
    }

    const snmpType = inferSnmpVarbindType(obj);
    const enums = normalizeEnums(obj.enum_values);
    const rawDef = defaultValueForVarbind(snmpType, enums, obj.constraint);
    const typedValue: string | number =
      NUMERIC_TYPES.has(snmpType) && /^-?\d+$/.test(rawDef)
        ? Number(rawDef)
        : rawDef || `custom-${obj.name}`;
    const key = `${obj.full_name || obj.oid}.0`;
    parsed[key] = typedValue;
    setJsonText(JSON.stringify(parsed, null, 2));
    setJsonError(null);
    setOidPickerOpen(false);
    notify(`Inserted override "${key}". Save to apply to responder.`, 'success');
  };

  const handleSaveData = async (restartAfter = false) => {
    let parsed: Record<string, unknown>;
    try {
      const raw: unknown = JSON.parse(jsonText);
      if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) {
        setJsonError('Root value must be a JSON object mapping OIDs to values.');
        return;
      }
      parsed = raw as Record<string, unknown>;
      setJsonError(null);
    } catch (err) {
      setJsonError(err instanceof Error ? err.message : 'Invalid JSON syntax');
      return;
    }
    setSavingData(true);
    try {
      const res = await api.saveSimulatorData(parsed);
      const formatted = JSON.stringify(parsed, null, 2);
      setJsonText(formatted);
      setSavedJsonText(formatted);
      if (restartAfter && simulatorStatus?.running) {
        const restartRes = await api.restartSimulator();
        const warnings = Array.isArray(restartRes.custom_data_warnings)
          ? restartRes.custom_data_warnings
          : [];
        setCustomDataWarnings(warnings);
        notify(
          restartRes.message || 'Custom OID overrides saved and simulator restarted.',
          'success'
        );
        if (warnings.length > 0) {
          notify(`Custom data warnings: ${warnings.length} item(s)`, 'warning');
        }
      } else {
        notify(res.message || 'Custom OID overrides saved.', 'success');
      }
      await refreshLiveState();
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to save custom data', 'error');
    } finally {
      setSavingData(false);
    }
  };

  const handleTextareaKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      if (!jsonError && !savingData) {
        void handleSaveData(false);
      }
      return;
    }
    if (e.key === 'Tab' && !e.shiftKey) {
      e.preventDefault();
      const el = e.currentTarget;
      const start = el.selectionStart;
      const end = el.selectionEnd;
      const nextValue = `${jsonText.slice(0, start)}  ${jsonText.slice(end)}`;
      setJsonText(nextValue);
      window.requestAnimationFrame(() => {
        el.selectionStart = start + 2;
        el.selectionEnd = start + 2;
      });
    }
  };

  const handleCopyLogLine = async (line: string) => {
    try {
      await navigator.clipboard.writeText(line);
      notify('Log line copied to clipboard.', 'success');
    } catch {
      notify('Unable to copy to clipboard.', 'error');
    }
  };

  const handleLifecycle = async (action: 'start' | 'stop' | 'restart') => {
    setBusyAction(action);
    try {
      if (action === 'start') {
        const res = await api.startSimulator(port, community.trim() || 'public');
        const warnings = Array.isArray(res.custom_data_warnings) ? res.custom_data_warnings : [];
        setCustomDataWarnings(warnings);
        notify(res.message || `Simulator started on UDP ${res.port ?? port}.`, 'success');
        if (warnings.length > 0) {
          notify(`Custom data warnings: ${warnings.length} item(s)`, 'warning');
        }
      } else if (action === 'stop') {
        const res = await api.stopSimulator();
        setCustomDataWarnings([]);
        notify(res.message || 'Simulator stopped.', 'info');
      } else {
        const res = await api.restartSimulator();
        const warnings = Array.isArray(res.custom_data_warnings) ? res.custom_data_warnings : [];
        setCustomDataWarnings(warnings);
        notify(res.message || 'Simulator restarted.', 'success');
        if (warnings.length > 0) {
          notify(`Custom data warnings: ${warnings.length} item(s)`, 'warning');
        }
      }
      await refreshLiveState();
    } catch (err) {
      notify(err instanceof Error ? err.message : `Failed to ${action} simulator`, 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleClearLogs = async () => {
    const ok = await confirm({
      title: 'Clear simulator logs?',
      message: 'This clears the in-memory simulator request and lifecycle log history.',
      confirmLabel: 'Clear Logs',
    });
    if (!ok) return;
    try {
      await api.clearSimulatorLogs();
      clearLocalSimulatorLogs();
      notify('Simulator logs cleared.', 'info');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to clear logs', 'error');
    }
  };

  const levelCounts = useMemo(() => countLogsByLevel(simulatorLogs), [simulatorLogs]);

  const filteredLogs = useMemo(() => {
    const q = logSearch.trim().toLowerCase();
    return simulatorLogs.filter((entry) => {
      const lvl = entry.level.toLowerCase();
      if (logLevel !== 'all') {
        if (logLevel === 'warning' && lvl !== 'warning' && lvl !== 'warn') return false;
        if (logLevel === 'error' && lvl !== 'error' && lvl !== 'danger') return false;
        if (logLevel !== 'warning' && logLevel !== 'error' && lvl !== logLevel) return false;
      }
      if (!q) return true;
      return (
        entry.message.toLowerCase().includes(q) ||
        entry.time.toLowerCase().includes(q) ||
        (entry.request_type || '').toLowerCase().includes(q)
      );
    });
  }, [simulatorLogs, logSearch, logLevel]);

  useEffect(() => {
    if (followLogs && logBoxRef.current) {
      logBoxRef.current.scrollTop = logBoxRef.current.scrollHeight;
    }
  }, [filteredLogs.length, followLogs]);

  const running = Boolean(simulatorStatus?.running);

  return (
    <div className="min-h-full lg:h-full flex flex-col lg:flex-row lg:overflow-hidden">
      {/* Left Workbench Pane: Runtime Control + Custom OID JSON Editor */}
      <div className="w-full lg:w-[400px] xl:w-[420px] shrink-0 flex flex-col border-b lg:border-b-0 lg:border-r border-[var(--tui-border-default)] bg-[var(--tui-bg-surface)] lg:overflow-y-auto">
        {/* Runtime Header */}
        <div className="p-4 border-b border-[var(--tui-border-default)] space-y-4">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div>
              <h2 className="text-xs font-semibold text-[var(--tui-ink-primary)]">SNMP Responder</h2>
              <p className="text-[11px] font-mono text-[var(--tui-ink-muted)] mt-0.5 tabular-nums">
                {running
                  ? `UDP ${simulatorStatus?.port} · PID ${simulatorStatus?.pid ?? 'in-proc'}`
                  : 'Responder stopped'}
              </p>
            </div>
            <div className="flex items-center gap-1.5">
              {simulatorStatus?.restart_required && (
                <StatusLabel tone="warning" label="Restart required" />
              )}
              <StatusLabel
                tone={running ? 'success' : 'neutral'}
                label={running ? 'RUNNING' : 'STOPPED'}
                liveDot={running}
              />
            </div>
          </div>

          <div className="grid grid-cols-3 gap-px bg-[var(--tui-border-default)] border border-[var(--tui-border-default)] rounded-lg overflow-hidden text-center">
            <div className="bg-[var(--tui-bg-subtle)] py-2 px-2">
              <div className="text-[10px] text-[var(--tui-ink-muted)]">Uptime</div>
              <div className="text-xs font-mono font-semibold text-[var(--tui-ink-primary)] tabular-nums mt-0.5">
                {formatUptime(liveUptime)}
              </div>
            </div>
            <div className="bg-[var(--tui-bg-subtle)] py-2 px-2">
              <div className="text-[10px] text-[var(--tui-ink-muted)]">Requests</div>
              <div className="text-xs font-mono font-semibold text-[var(--tui-ink-primary)] tabular-nums mt-0.5">
                {simulatorStatus?.requests ?? stats?.simulator.snmp_requests_served ?? 0}
              </div>
            </div>
            <div className="bg-[var(--tui-bg-subtle)] py-2 px-2">
              <div className="text-[10px] text-[var(--tui-ink-muted)]">Last Activity</div>
              <div className="text-xs font-mono font-semibold text-[var(--tui-ink-primary)] tabular-nums mt-0.5 truncate">
                {formatRelativeTime(simulatorStatus?.last_activity)}
              </div>
            </div>
          </div>

          {/* Port & Community */}
          <div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label
                  htmlFor="next-sim-port"
                  className="block text-[11px] font-medium text-[var(--tui-ink-muted)] mb-1"
                >
                  UDP Port
                </label>
                <input
                  id="next-sim-port"
                  type="number"
                  min={1}
                  max={65535}
                  disabled={running}
                  value={port}
                  onChange={(e) => setPort(Number(e.target.value))}
                  className="w-full h-8 px-2.5 rounded-md font-mono text-xs bg-[var(--tui-bg-canvas)] border border-[var(--tui-border-control)] text-[var(--tui-ink-primary)] disabled:opacity-60 disabled:cursor-not-allowed focus-visible:border-[var(--tui-brand)]"
                />
              </div>
              <div>
                <label
                  htmlFor="next-sim-comm"
                  className="block text-[11px] font-medium text-[var(--tui-ink-muted)] mb-1"
                >
                  Community
                </label>
                <SecretInput
                  id="next-sim-comm"
                  value={community}
                  onChange={setCommunity}
                  disabled={running}
                  toggleLabel="simulator community"
                  className="!bg-[var(--tui-bg-canvas)]"
                />
              </div>
            </div>
            {running && (
              <p className="mt-1.5 text-[11px] text-[var(--tui-ink-muted)]">
                Stop simulator to edit configuration.
              </p>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={running || busyAction !== null}
              onClick={() => void handleLifecycle('start')}
              className="tui-btn-primary flex-1 h-8 px-3 rounded-md text-xs font-semibold inline-flex items-center justify-center gap-1.5 disabled:opacity-45 transition-all cursor-pointer disabled:cursor-not-allowed"
            >
              <Play className="w-3.5 h-3.5" />
              <span>Start</span>
            </button>
            <button
              type="button"
              disabled={!running || busyAction !== null}
              onClick={() => void handleLifecycle('stop')}
              className="flex-1 h-8 px-3 rounded-md text-xs font-semibold inline-flex items-center justify-center gap-1.5 bg-[var(--tui-danger-btn-bg)] text-[var(--tui-danger-btn-ink)] hover:bg-[var(--tui-danger-btn-hover)] disabled:opacity-45 transition-colors cursor-pointer disabled:cursor-not-allowed"
            >
              <Square className="w-3.5 h-3.5" />
              <span>Stop</span>
            </button>
            <button
              type="button"
              disabled={!running || busyAction !== null}
              onClick={() => void handleLifecycle('restart')}
              aria-label="Restart simulator"
              title="Restart simulator"
              className="h-8 w-9 rounded-md border border-[var(--tui-border-control)] bg-[var(--tui-bg-surface)] hover:bg-[var(--tui-bg-hover)] inline-flex items-center justify-center text-[var(--tui-ink-primary)] disabled:opacity-45 transition-colors cursor-pointer disabled:cursor-not-allowed"
            >
              <RotateCw className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Custom Data JSON Editor */}
        <div className="flex-1 flex flex-col p-4 min-h-[280px]">
          <div className="flex items-center justify-between gap-2 mb-2 flex-wrap">
            <div className="flex items-center gap-2">
              <h3 className="text-xs font-semibold text-[var(--tui-ink-primary)]">Custom OID Overrides</h3>
              {dirty && <StatusLabel tone="warning" label="Unsaved" />}
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setOidPickerOpen(true)}
                title="Pick a MIB object to insert into overrides"
                className="h-7 px-2 rounded border border-[var(--tui-brand-border)] bg-[var(--tui-brand-soft)] text-[var(--tui-brand-ink)] hover:brightness-95 dark:hover:brightness-110 text-[11px] font-semibold inline-flex items-center gap-1 cursor-pointer"
              >
                <BookOpen className="w-3 h-3" />
                <span>Insert OID</span>
              </button>
              {dirty && (
                <button
                  type="button"
                  onClick={() => {
                    setJsonText(savedJsonText);
                    setJsonError(null);
                  }}
                  title="Revert unsaved edits"
                  aria-label="Revert custom OID edits"
                  className="h-7 w-7 rounded border border-[var(--tui-border-control)] bg-[var(--tui-bg-subtle)] hover:bg-[var(--tui-bg-hover)] text-[var(--tui-ink-secondary)] inline-flex items-center justify-center cursor-pointer"
                >
                  <RotateCcw className="w-3 h-3" />
                </button>
              )}
              <button
                type="button"
                onClick={handleFormatJson}
                title="Format JSON"
                aria-label="Format JSON"
                className="h-7 px-2 rounded border border-[var(--tui-border-control)] bg-[var(--tui-bg-subtle)] hover:bg-[var(--tui-bg-hover)] text-[11px] font-medium text-[var(--tui-ink-secondary)] inline-flex items-center gap-1 cursor-pointer"
              >
                <Braces className="w-3 h-3" />
              </button>
              {running && dirty && !jsonError && (
                <button
                  type="button"
                  disabled={savingData || busyAction !== null}
                  onClick={() => void handleSaveData(true)}
                  title="Save overrides and restart responder"
                  className="h-7 px-2 rounded border border-[var(--tui-brand-border)] bg-[var(--tui-brand-soft)] text-[var(--tui-brand-ink)] hover:brightness-95 dark:hover:brightness-110 text-[11px] font-semibold disabled:opacity-45 inline-flex items-center gap-1 cursor-pointer disabled:cursor-not-allowed"
                >
                  <RotateCw className="w-3 h-3" />
                  <span>Save &amp; Restart</span>
                </button>
              )}
              <button
                type="button"
                disabled={Boolean(jsonError) || savingData}
                onClick={() => void handleSaveData(false)}
                className="tui-btn-primary h-7 px-2.5 rounded text-[11px] font-semibold disabled:opacity-45 inline-flex items-center gap-1 cursor-pointer disabled:cursor-not-allowed"
              >
                <Save className="w-3 h-3" />
                <span>{savingData ? 'Saving...' : 'Save'}</span>
              </button>
            </div>
          </div>

          <p className="text-[11px] text-[var(--tui-ink-muted)] mb-2">
            Map symbolic or numeric OIDs to custom values, e.g.{' '}
            <code className="px-1 py-0.5 rounded bg-[var(--tui-bg-muted)] text-[var(--tui-ink-primary)]">
              IF-MIB::ifSpeed.1
            </code>
            . Save and restart responder to apply custom overrides.
          </p>

          {customDataWarnings.length > 0 && (
            <div
              role="status"
              className="mb-2 p-2.5 rounded-md bg-[var(--tui-warning-soft)] border border-[var(--tui-warning-border)] text-[11px] text-[var(--tui-warning-ink)] flex items-start justify-between gap-2"
            >
              <div>
                <div className="font-semibold flex items-center gap-1.5 mb-1">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                  <span>Custom SNMP data warnings on startup:</span>
                </div>
                <ul className="list-disc pl-4 space-y-0.5">
                  {customDataWarnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              </div>
              <button
                type="button"
                onClick={() => setCustomDataWarnings([])}
                aria-label="Dismiss startup warnings"
                className="p-0.5 rounded hover:bg-[var(--tui-bg-hover)] cursor-pointer shrink-0"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          <textarea
            ref={jsonTextareaRef}
            aria-label="Custom OID overrides JSON"
            value={jsonText}
            onChange={(e) => handleJsonChange(e.target.value)}
            onKeyDown={handleTextareaKeyDown}
            spellCheck={false}
            className="flex-1 w-full min-h-[200px] p-3 rounded-lg font-mono text-xs leading-relaxed bg-[var(--tui-bg-canvas)] border border-[var(--tui-border-control)] text-[var(--tui-ink-primary)] resize-y focus-visible:border-[var(--tui-brand)]"
          />

          {jsonError && (
            <div
              role="alert"
              className="mt-2 px-2.5 py-1.5 rounded-md bg-[var(--tui-danger-soft)] border border-[var(--tui-danger-border)] text-[11px] font-mono text-[var(--tui-danger-ink)]"
            >
              {jsonError}
            </div>
          )}
        </div>
      </div>

      {/* Right Workbench Pane: High-Contrast Live Activity Terminal */}
      <div className="flex-1 min-w-0 flex flex-col bg-[var(--tui-bg-canvas)] lg:overflow-hidden min-h-[360px]">
        {/* Toolbar */}
        <div className="px-3.5 py-2.5 border-b border-[var(--tui-border-default)] bg-[var(--tui-bg-surface)] flex flex-wrap xl:flex-nowrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 flex-1 min-w-0 flex-wrap sm:flex-nowrap">
            <div className="relative flex-1 min-w-[140px] max-w-[240px]">
              <Search className="w-3.5 h-3.5 text-[var(--tui-ink-muted)] absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={logSearch}
                onChange={(e) => setLogSearch(e.target.value)}
                placeholder="Filter activity logs..."
                aria-label="Filter activity logs"
                className="h-8 pl-8 pr-7 w-full rounded-md text-xs bg-[var(--tui-bg-canvas)] border border-[var(--tui-border-control)] text-[var(--tui-ink-primary)] placeholder:text-[var(--tui-ink-soft)] focus-visible:border-[var(--tui-brand)]"
              />
              {logSearch && (
                <button
                  type="button"
                  onClick={() => setLogSearch('')}
                  aria-label="Clear activity log filter"
                  className="absolute right-2 top-1/2 -translate-y-1/2 text-[var(--tui-ink-muted)] hover:text-[var(--tui-ink-primary)] cursor-pointer"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>

            <div className="inline-flex items-center shrink-0 p-0.5 rounded-md bg-[var(--tui-bg-muted)] border border-[var(--tui-border-default)]">
              {(['all', 'info', 'success', 'warning', 'error'] as const).map((lvl) => (
                <button
                  key={lvl}
                  type="button"
                  onClick={() => setLogLevel(lvl)}
                  className={`px-1.5 py-1 text-[11px] font-medium rounded-[4px] capitalize transition-colors cursor-pointer ${
                    logLevel === lvl
                      ? 'bg-[var(--tui-bg-surface)] text-[var(--tui-ink-primary)] shadow-xs'
                      : 'text-[var(--tui-ink-muted)] hover:text-[var(--tui-ink-primary)]'
                  }`}
                >
                  {lvl}{' '}
                  <span className="font-mono tabular-nums opacity-75">{levelCounts[lvl]}</span>
                </button>
              ))}
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => setFollowLogs((f) => !f)}
              aria-pressed={followLogs}
              className={`h-8 px-2.5 rounded-md text-xs font-medium inline-flex items-center gap-1.5 border transition-colors cursor-pointer ${
                followLogs
                  ? 'bg-[var(--tui-brand-soft)] border-[var(--tui-brand-border)] text-[var(--tui-brand-ink)]'
                  : 'bg-[var(--tui-bg-surface)] border-[var(--tui-border-control)] text-[var(--tui-ink-secondary)] hover:bg-[var(--tui-bg-hover)]'
              }`}
            >
              <ArrowDownToLine className="w-3.5 h-3.5" />
              <span>Follow</span>
            </button>
            <button
              type="button"
              onClick={() =>
                downloadTextFile(
                  'trishul-simulator-logs.txt',
                  filteredLogs.map((e) => `[${e.time}] [${e.level.toUpperCase()}] ${e.message}`).join('\n'),
                  'text/plain;charset=utf-8'
                )
              }
              title="Export filtered logs as TXT"
              aria-label="Export logs as TXT"
              className="h-8 px-2 rounded-md border border-[var(--tui-border-control)] bg-[var(--tui-bg-surface)] hover:bg-[var(--tui-bg-hover)] inline-flex items-center gap-1 text-[11px] font-medium text-[var(--tui-ink-secondary)] cursor-pointer"
            >
              <FileText className="w-3.5 h-3.5" />
              <span>TXT</span>
            </button>
            <button
              type="button"
              onClick={() =>
                downloadTextFile(
                  'trishul-simulator-logs.json',
                  JSON.stringify(filteredLogs, null, 2),
                  'application/json'
                )
              }
              title="Export filtered logs as JSON"
              aria-label="Export logs as JSON"
              className="h-8 px-2 rounded-md border border-[var(--tui-border-control)] bg-[var(--tui-bg-surface)] hover:bg-[var(--tui-bg-hover)] inline-flex items-center gap-1 text-[11px] font-medium text-[var(--tui-ink-secondary)] cursor-pointer"
            >
              <Download className="w-3.5 h-3.5" />
              <span>JSON</span>
            </button>
            <button
              type="button"
              onClick={() => void handleClearLogs()}
              title="Clear logs"
              aria-label="Clear simulator logs"
              className="h-8 w-8 rounded-md border border-[var(--tui-danger-border)] bg-[var(--tui-bg-surface)] hover:bg-[var(--tui-danger-soft)] inline-flex items-center justify-center text-[var(--tui-danger-ink)] cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Terminal Stream Body */}
        <div
          ref={logBoxRef}
          className="flex-1 overflow-y-auto p-4 bg-[var(--tui-bg-terminal)] text-[var(--tui-terminal-text)] font-mono text-xs leading-relaxed"
        >
          {filteredLogs.length === 0 ? (
            <div className="h-full min-h-[240px] flex items-center justify-center text-[var(--tui-terminal-muted)]">
              {simulatorLogs.length === 0
                ? 'Waiting for simulator activity...'
                : 'No log entries match the active filter.'}
            </div>
          ) : (
            <div className="space-y-1">
              {filteredLogs.map((entry, idx) => {
                const lvl = entry.level.toLowerCase();
                const badgeColor =
                  lvl === 'success'
                    ? 'text-[var(--tui-success-ink)]'
                    : lvl === 'warning' || lvl === 'warn'
                      ? 'text-[var(--tui-warning-ink)]'
                      : lvl === 'error' || lvl === 'danger'
                        ? 'text-[var(--tui-danger-ink)]'
                        : 'text-[var(--tui-info-ink)]';
                const formattedLine = `[${entry.time}] [${entry.level.toUpperCase()}] ${entry.message}`;
                return (
                  <div
                    key={entry.id ?? `${idx}-${entry.time}`}
                    className="group flex items-start gap-3 py-1 border-b border-[var(--tui-terminal-border)]"
                  >
                    <span className="text-[var(--tui-terminal-muted)] shrink-0 tabular-nums">
                      [{entry.time}]
                    </span>
                    <span className={`uppercase text-[10px] font-semibold w-14 shrink-0 pt-0.5 ${badgeColor}`}>
                      {lvl}
                    </span>
                    <span className="text-[var(--tui-terminal-text)] break-words flex-1">
                      {entry.message}
                    </span>
                    <button
                      type="button"
                      onClick={() => void handleCopyLogLine(formattedLine)}
                      title="Copy log line"
                      aria-label="Copy log line"
                      className="opacity-0 group-hover:opacity-100 focus-visible:opacity-100 transition-opacity p-1 rounded text-[var(--tui-terminal-muted)] hover:text-[var(--tui-terminal-text)] hover:bg-white/10 shrink-0 cursor-pointer"
                    >
                      <Copy className="w-3 h-3" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Insert OID Override Drawer */}
      <MibObjectPickerDrawer
        open={oidPickerOpen}
        onClose={() => setOidPickerOpen(false)}
        title="Insert Custom OID Override"
        subtitle="Select any compiled MIB object to append a typed default override entry to the JSON editor"
        actionLabel="Insert"
        onSelect={handleInsertOidOverride}
      />
    </div>
  );
};
