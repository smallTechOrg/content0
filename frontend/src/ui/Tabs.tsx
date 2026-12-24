export type TabItem<K extends string> = { key: K; label: string; disabled?: boolean };

type Props<K extends string> = {
  tabs: TabItem<K>[];
  active: K;
  onChange: (key: K) => void;
  /** Each tab gets `data-testid="<prefix>-<key>"`, e.g. prefix "brand-tab". */
  testIdPrefix?: string;
  label?: string;
};

export function Tabs<K extends string>({ tabs, active, onChange, testIdPrefix = "tab", label = "Sections" }: Props<K>) {
  return (
    <div role="tablist" aria-label={label} className="flex flex-wrap gap-1 border-b border-slate-200">
      {tabs.map((tab) => {
        const selected = tab.key === active;
        return (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={selected}
            disabled={tab.disabled}
            data-testid={`${testIdPrefix}-${tab.key}`}
            onClick={() => onChange(tab.key)}
            className={`-mb-px rounded-t-md border-b-2 px-3 py-2 text-sm font-medium disabled:text-slate-400 ${
              selected ? "border-indigo-600 text-indigo-700" : "border-transparent text-slate-600 hover:text-slate-900"
            }`}
          >
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}
