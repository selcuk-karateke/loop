import { useState, type ReactNode } from "react";

type CollapsibleCardProps = {
  title: ReactNode;
  description?: ReactNode;
  headerActions?: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
  className?: string;
  "data-testid"?: string;
};

export function CollapsibleCard({
  title,
  description,
  headerActions,
  children,
  defaultOpen = false,
  className = "",
  "data-testid": testId,
}: CollapsibleCardProps) {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <section
      className={`studio-card group/collapse ${className}`}
      data-testid={testId}
      data-open={open ? "true" : "false"}
    >
      <div
        className={`px-4 py-3 ${open ? "border-b border-mist/10" : ""}`}
      >
        <div className="flex flex-wrap items-start gap-2">
          <button
            type="button"
            className="flex min-w-0 flex-1 basis-48 items-start gap-2 rounded-md text-left outline-none hover:bg-mist/5 focus-visible:ring-2 focus-visible:ring-ember/40"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
          >
            <span
              className={`mt-1 inline-block size-4 shrink-0 text-ash transition-transform ${
                open ? "rotate-0" : "-rotate-90"
              }`}
              aria-hidden
            >
              ▾
            </span>
            <span className="min-w-0 flex-1">
              <h2 className="font-heading text-base font-medium leading-snug">
                {title}
              </h2>
              {description ? (
                <p className="mt-1 line-clamp-2 text-sm text-ash">{description}</p>
              ) : null}
            </span>
          </button>
          {headerActions ? (
            <div className="flex max-w-full shrink-0 flex-wrap items-center justify-end gap-2">
              {headerActions}
            </div>
          ) : null}
        </div>
      </div>
      {open ? <div>{children}</div> : null}
    </section>
  );
}
