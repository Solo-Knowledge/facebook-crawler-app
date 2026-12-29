import type { ReactNode } from "react";

export interface TabItem {
  id: string;
  label: string;
}

/** Tabs the keyboard can use: arrows move between them. The caller shows the active panel. */
export function Tabs({
  tabs,
  active,
  onChange,
  children,
}: {
  tabs: TabItem[];
  active: string;
  onChange: (id: string) => void;
  children: ReactNode;
}) {
  const move = (index: number, step: number) => {
    const next = tabs[(index + step + tabs.length) % tabs.length];
    if (next) onChange(next.id);
  };
  return (
    <div className="tabs">
      <div role="tablist">
        {tabs.map((tab, index) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            id={`tab-${tab.id}`}
            aria-selected={tab.id === active}
            aria-controls={`panel-${tab.id}`}
            tabIndex={tab.id === active ? 0 : -1}
            onClick={() => onChange(tab.id)}
            onKeyDown={(event) => {
              if (event.key === "ArrowRight") move(index, 1);
              if (event.key === "ArrowLeft") move(index, -1);
            }}
          >
            {tab.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`panel-${active}`} aria-labelledby={`tab-${active}`}>
        {children}
      </div>
    </div>
  );
}
