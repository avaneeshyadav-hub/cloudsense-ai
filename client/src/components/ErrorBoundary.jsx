import { Component } from 'react';
import { AlertTriangle, RotateCcw, Home } from 'lucide-react';

class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  handleReset = () => {
    this.setState({ hasError: false, error: null });
  };

  handleGoHome = () => {
    this.setState({ hasError: false, error: null });
    window.location.href = '/chat';
  };

  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-[#232f3e] via-[#1a2332] to-[#0f1923] px-4">
          <div className="w-full max-w-md text-center">
            <div className="rounded-2xl shadow-2xl p-8" style={{ backgroundColor: 'var(--bg-card, #1a2332)' }}>
              <AlertTriangle className="w-16 h-16 mx-auto mb-4 text-amber-400" />
              <h1 className="text-xl font-bold mb-2 text-white">Something went wrong</h1>
              <p className="text-sm text-gray-400 mb-6">
                An unexpected error occurred. You can try again or return to the home page.
              </p>

              {this.state.error && (
                <pre className="text-xs text-left bg-black/30 rounded-lg p-3 mb-6 overflow-x-auto text-red-300 max-h-32">
                  {this.state.error.message}
                </pre>
              )}

              <div className="flex gap-3 justify-center">
                <button
                  onClick={this.handleReset}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium bg-white/10 hover:bg-white/20 text-white transition-colors"
                >
                  <RotateCcw className="w-4 h-4" />
                  Try Again
                </button>
                <button
                  onClick={this.handleGoHome}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium bg-[#FF9900] hover:bg-[#ec8600] text-white transition-colors"
                >
                  <Home className="w-4 h-4" />
                  Go Home
                </button>
              </div>
            </div>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}

export default ErrorBoundary;
