import { Component } from 'react';

/** Shows a view's render error instead of blanking the window; resets when resetKey changes. */
export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidUpdate(prev) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="view">
        <div className="banner">
          This view hit an error: {String(this.state.error?.message || this.state.error)}
          {'\n'}Refresh (Cmd+R) recomputes the data; if it keeps happening, the engine and the app may be out of step.
        </div>
      </div>
    );
  }
}
