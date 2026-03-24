import { Component, type ErrorInfo, type ReactNode } from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { Dashboard } from './pages/Dashboard';
import { TaskDetail } from './pages/TaskDetail';
import { ChildOrderAnalysis } from './pages/ChildOrderAnalysis';

class ErrorBoundary extends Component<
  { children: ReactNode },
  { error: Error | null }
> {
  state = { error: null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('React render error:', error, info);
  }
  render() {
    if (this.state.error) {
      const err = this.state.error as Error;
      return (
        <div style={{ padding: 24, fontFamily: 'monospace' }}>
          <strong style={{ color: '#dc2626' }}>页面渲染错误</strong>
          <pre style={{ marginTop: 8, fontSize: 12, whiteSpace: 'pre-wrap', color: '#374151' }}>
            {err.message}
            {'\n\n'}
            {err.stack}
          </pre>
          <button onClick={() => this.setState({ error: null })}>重试</button>
        </div>
      );
    }
    return this.props.children;
  }
}

function App() {
  return (
    <ErrorBoundary>
      <BrowserRouter>
        <Routes>
          <Route path="/"                     element={<Dashboard />} />
          <Route path="/tasks/:taskId"        element={<TaskDetail />} />
          <Route path="/analysis/:runId"      element={<ChildOrderAnalysis />} />
        </Routes>
      </BrowserRouter>
    </ErrorBoundary>
  );
}

export default App;
