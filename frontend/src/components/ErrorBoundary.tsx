import React from 'react';
import { AlertTriangle, Home, RefreshCw, RotateCcw } from 'lucide-react';

export interface ErrorBoundaryProps {
  children: React.ReactNode;
  title?: string;
  onReset?: () => void;
  onReturnOverview?: () => void;
}

interface ErrorBoundaryState {
  hasError: boolean;
  error: Error | null;
}

export class ErrorBoundary extends React.Component<ErrorBoundaryProps, ErrorBoundaryState> {
  constructor(props: ErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    console.error('[ErrorBoundary] Uncaught render error:', error, info.componentStack);
  }

  handleReset = (): void => {
    this.setState({ hasError: false, error: null });
    this.props.onReset?.();
  };

  handleReturnOverview = (): void => {
    this.setState({ hasError: false, error: null });
    this.props.onReturnOverview?.();
  };

  handleReload = (): void => {
    window.location.reload();
  };

  render(): React.ReactNode {
    if (!this.state.hasError) {
      return this.props.children;
    }

    const { title = 'Something went wrong', onReturnOverview } = this.props;
    const message = this.state.error?.message || 'An unexpected rendering error occurred.';

    return (
      <div
        role="alert"
        className="min-h-[320px] h-full w-full flex items-center justify-center p-6 bg-[var(--tui-bg-canvas)] text-[var(--tui-ink-primary)]"
      >
        <div className="w-full max-w-md rounded-xl border border-[var(--tui-border-default)] bg-[var(--tui-bg-surface)] p-6 shadow-lg space-y-4">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-lg border border-[var(--tui-danger-border)] bg-[var(--tui-danger-soft)] text-[var(--tui-danger-ink)] flex items-center justify-center shrink-0">
              <AlertTriangle className="w-5 h-5" />
            </div>
            <div className="min-w-0">
              <h2 className="text-sm font-semibold text-[var(--tui-ink-primary)]">{title}</h2>
              <p className="mt-1 text-xs text-[var(--tui-ink-muted)] leading-relaxed">
                This view encountered an unexpected error and could not be rendered.
              </p>
            </div>
          </div>

          <div className="px-3 py-2 rounded-md border border-[var(--tui-danger-border)] bg-[var(--tui-danger-soft)] font-mono text-[11px] text-[var(--tui-danger-ink)] break-words">
            {message}
          </div>

          <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
            {onReturnOverview && (
              <button
                type="button"
                onClick={this.handleReturnOverview}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium border border-[var(--tui-border-control)] bg-[var(--tui-bg-surface)] text-[var(--tui-ink-primary)] hover:bg-[var(--tui-bg-hover)] transition-colors cursor-pointer"
              >
                <Home className="w-3.5 h-3.5" />
                <span>Return to Overview</span>
              </button>
            )}
            <button
              type="button"
              onClick={this.handleReset}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium border border-[var(--tui-border-control)] bg-[var(--tui-bg-surface)] text-[var(--tui-ink-primary)] hover:bg-[var(--tui-bg-hover)] transition-colors cursor-pointer"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Try Again</span>
            </button>
            <button
              type="button"
              onClick={this.handleReload}
              className="tui-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold transition-colors cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              <span>Reload Page</span>
            </button>
          </div>
        </div>
      </div>
    );
  }
}
