import React from 'react';
import ReactDOM from 'react-dom/client';
import { ErrorBoundary } from './components/ErrorBoundary';
import { WorkbenchProvider } from './context/WorkbenchContext';
import { App } from './App';
import './index.css';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ErrorBoundary title="Application Error">
      <WorkbenchProvider>
        <App />
      </WorkbenchProvider>
    </ErrorBoundary>
  </React.StrictMode>
);
