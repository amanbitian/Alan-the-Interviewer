import type { ReactNode } from 'react';

/** The top of every page: its name, one line about it, and its main buttons on the right. */
export function PageHeader({ title, description, children }: {
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="buddy-page-head">
      <div>
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {children && <div className="buddy-page-actions">{children}</div>}
    </header>
  );
}
