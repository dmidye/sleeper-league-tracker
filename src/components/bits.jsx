/** Small shared pieces: cards, stat tiles, team names with their color key. */

export function Card({ title, sub, actions, children }) {
  return (
    <section className="card">
      {(title || actions) && (
        <div className="card-head">
          {title && <h2 className="card-title">{title}</h2>}
          {sub && <span className="card-sub">{sub}</span>}
          {actions && <div className="actions">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, sub, hero }) {
  return (
    <div className={`stat${hero ? ' hero' : ''}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  );
}

/** Team name with its series color as a dot beside it (the text stays in text color). */
export function Team({ name, color, you }) {
  return (
    <span className="team">
      <span className="key" style={{ background: color || 'var(--text-muted)' }} />
      {name}
      {you ? <span className="muted">&nbsp;(you)</span> : null}
    </span>
  );
}

export function Empty({ children }) {
  return <div className="empty">{children}</div>;
}
