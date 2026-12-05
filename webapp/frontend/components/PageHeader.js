/**
 * Full-bleed page heading for the main panel.
 * The bottom rule extends to the sidebar's vertical border (counteracts .main padding).
 */
export default function PageHeader({ title, subtitle, actions, children, className = "" }) {
  return (
    <header className={`page-header ${className}`.trim()}>
      <div className="page-header__inner">
        <div className="page-header__text">
          <h1>{title}</h1>
          {subtitle ? <p className="subtitle">{subtitle}</p> : null}
          {children}
        </div>
        {actions ? <div className="page-header__actions">{actions}</div> : null}
      </div>
    </header>
  );
}
