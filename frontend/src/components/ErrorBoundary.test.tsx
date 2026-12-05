import React from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ErrorBoundary } from './ErrorBoundary';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const ThrowingChild: React.FC<{ shouldThrow: boolean; message?: string }> = ({
  shouldThrow,
  message = 'Boom!',
}) => {
  if (shouldThrow) {
    throw new Error(message);
  }
  return <div>Healthy content</div>;
};

describe('ErrorBoundary', () => {
  it('renders children normally when no error is thrown', () => {
    render(
      <ErrorBoundary title="Workspace Error">
        <ThrowingChild shouldThrow={false} />
      </ErrorBoundary>
    );
    expect(screen.getByText('Healthy content')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('catches render errors and allows resetting via Try Again', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const onReset = vi.fn();

    let shouldThrow = true;
    const Controlled: React.FC = () => <ThrowingChild shouldThrow={shouldThrow} message="Chart crashed" />;

    render(
      <ErrorBoundary title="Workspace Error" onReset={onReset}>
        <Controlled />
      </ErrorBoundary>
    );

    expect(screen.getByRole('alert')).toBeTruthy();
    expect(screen.getByText('Workspace Error')).toBeTruthy();
    expect(screen.getByText('Chart crashed')).toBeTruthy();

    shouldThrow = false;
    fireEvent.click(screen.getByRole('button', { name: 'Try Again' }));
    expect(onReset).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Healthy content')).toBeTruthy();
  });

  it('renders Return to Overview button when callback is provided and resets boundary on click', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const onReturnOverview = vi.fn();

    let shouldThrow = true;
    const Controlled: React.FC = () => <ThrowingChild shouldThrow={shouldThrow} message="Fatal crash" />;

    render(
      <ErrorBoundary title="Workspace Error" onReturnOverview={onReturnOverview}>
        <Controlled />
      </ErrorBoundary>
    );

    const overviewBtn = screen.getByRole('button', { name: 'Return to Overview' });
    shouldThrow = false;
    fireEvent.click(overviewBtn);

    expect(onReturnOverview).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Healthy content')).toBeTruthy();
  });
});
