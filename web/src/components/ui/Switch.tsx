import clsx from "clsx";

interface SwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  hint?: string;
  id: string;
}

export function Switch({ checked, onChange, label, hint, id }: SwitchProps) {
  const hintId = hint ? `${id}-hint` : undefined;
  return (
    <div className="flex items-start justify-between gap-4 py-1">
      <div className="min-w-0">
        <label htmlFor={id} className="block text-sm font-medium text-fg">
          {label}
        </label>
        {hint && (
          <p id={hintId} className="mt-0.5 text-sm text-fg-muted">
            {hint}
          </p>
        )}
      </div>
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        aria-describedby={hintId}
        onClick={() => onChange(!checked)}
        className="flex min-h-11 shrink-0 items-center lg:min-h-8"
      >
        <span
          className={clsx(
            "relative inline-flex h-6 w-11 items-center rounded-full transition-colors duration-200",
            checked ? "bg-primary" : "bg-surface-3 ring-1 ring-border-strong ring-inset",
          )}
        >
          <span
            className={clsx(
              "inline-block size-5 rounded-full bg-fg shadow transition-transform duration-200 ease-out",
              checked ? "translate-x-5.5" : "translate-x-0.5",
            )}
          />
        </span>
      </button>
    </div>
  );
}
