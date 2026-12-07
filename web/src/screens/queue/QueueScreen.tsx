import clsx from "clsx";
import { Inbox, Sparkles } from "lucide-react";
import { useState, type KeyboardEvent } from "react";
import { Link, useSearchParams } from "react-router";
import type { JobsFilter } from "../../api/endpoints.ts";
import { useClearFinished, useJobs } from "../../api/queries.ts";
import type { Job } from "../../api/schemas.ts";
import { useToast } from "../../components/toast/useToast.ts";
import { Button } from "../../components/ui/Button.tsx";
import { EmptyState } from "../../components/ui/EmptyState.tsx";
import { Skeleton } from "../../components/ui/Skeleton.tsx";
import type { MessageKey } from "../../i18n/es.ts";
import { apiErrorMessage } from "../../i18n/messages.ts";
import { useI18n } from "../../i18n/useI18n.ts";
import { JobRow } from "./JobRow.tsx";

const TABS: readonly { id: JobsFilter; label: MessageKey; empty: MessageKey }[] = [
  { id: "active", label: "queue.tab.active", empty: "queue.emptyActive" },
  { id: "finished", label: "queue.tab.finished", empty: "queue.emptyFinished" },
  { id: "all", label: "queue.tab.all", empty: "queue.emptyAll" },
];

function parseTab(value: string | null): JobsFilter {
  return TABS.find((tab) => tab.id === value)?.id ?? "active";
}

function CollectionChildren({ parent }: { parent: Job }) {
  const { t } = useI18n();
  const children = useJobs("all", parent.id, { limit: 500 });
  if (children.isPending) return <p className="px-3 py-2 text-sm text-fg-muted">{t("queue.childrenLoading")}</p>;
  if (children.isError) return <p className="px-3 py-2 text-sm text-danger">{apiErrorMessage(t, children.error)}</p>;
  if (!children.data.items.length) return <p className="px-3 py-2 text-sm text-fg-muted">{t("queue.childrenEmpty")}</p>;
  return (
    <ul className="flex flex-col gap-1.5">
      {children.data.items.map((job) => (
        <JobRow key={job.id} job={job} child />
      ))}
    </ul>
  );
}

function JobEntry({ job }: { job: Job }) {
  const [expanded, setExpanded] = useState(false);
  if (!job.is_collection) return <JobRow job={job} />;
  return (
    <>
      <JobRow job={job} expanded={expanded} onToggle={() => setExpanded((open) => !open)} />
      {expanded && (
        <li className="-mt-1 ml-2 border-l border-border-strong pl-2 sm:ml-8 sm:pl-3">
          <CollectionChildren parent={job} />
        </li>
      )}
    </>
  );
}

function QueueTabs({ tab, onChange }: { tab: JobsFilter; onChange: (tab: JobsFilter) => void }) {
  const { t } = useI18n();
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    const index = (TABS.findIndex((item) => item.id === tab) + step + TABS.length) % TABS.length;
    const next = TABS[index];
    if (next) {
      onChange(next.id);
      document.getElementById(`tab-${next.id}`)?.focus();
    }
  };
  return (
    <div role="tablist" aria-label={t("queue.tabs")} onKeyDown={onKeyDown} className="flex gap-1 rounded-lg border border-border bg-surface p-1">
      {TABS.map((item) => (
        <button
          key={item.id}
          id={`tab-${item.id}`}
          role="tab"
          type="button"
          aria-selected={tab === item.id}
          aria-controls="queue-panel"
          tabIndex={tab === item.id ? 0 : -1}
          onClick={() => onChange(item.id)}
          className={clsx(
            "min-h-11 flex-1 rounded-md px-4 text-sm font-medium transition-colors duration-150 sm:flex-none lg:min-h-9",
            tab === item.id ? "bg-surface-3 text-fg" : "text-fg-muted hover:text-fg",
          )}
        >
          {t(item.label)}
        </button>
      ))}
    </div>
  );
}

export function QueueScreen() {
  const { t } = useI18n();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const tab = parseTab(params.get("tab"));
  const jobs = useJobs(tab, null);
  const clear = useClearFinished();
  const current = TABS.find((item) => item.id === tab) ?? TABS[0];

  const onClear = () =>
    clear.mutate(undefined, {
      onSuccess: ({ removed }) =>
        toast({ message: removed ? t("queue.cleared", { count: removed }) : t("queue.clearedNone"), tone: removed ? "success" : "info" }),
      onError: (error) => toast({ tone: "error", message: apiErrorMessage(t, error) }),
    });

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-display text-2xl font-bold sm:text-[32px]">{t("queue.title")}</h1>
          <p className="mt-1 text-fg-muted">{t("queue.subtitle")}</p>
        </div>
        <Button onClick={onClear} loading={clear.isPending} icon={<Sparkles aria-hidden className="size-4" strokeWidth={1.75} />}>
          {t("queue.clearFinished")}
        </Button>
      </header>
      <QueueTabs tab={tab} onChange={(next) => setParams(next === "active" ? {} : { tab: next }, { replace: true })} />
      <div id="queue-panel" role="tabpanel" aria-labelledby={`tab-${tab}`}>
        {jobs.isPending ? (
          <div className="flex flex-col gap-2">
            {Array.from({ length: 4 }, (_, i) => (
              <Skeleton key={i} className="h-20" />
            ))}
          </div>
        ) : jobs.isError ? (
          <p role="alert" className="text-danger">{apiErrorMessage(t, jobs.error)}</p>
        ) : jobs.data.items.length === 0 ? (
          <EmptyState
            icon={<Inbox aria-hidden className="size-7" strokeWidth={1.75} />}
            message={t(current?.empty ?? "queue.emptyAll")}
            action={
              <Link to="/" className="inline-flex min-h-11 items-center rounded-md bg-primary px-4 text-sm font-semibold text-on-primary hover:bg-primary-hover">
                {t("queue.emptyAction")}
              </Link>
            }
          />
        ) : (
          <ul className="flex flex-col gap-2">
            {jobs.data.items.map((job) => (
              <JobEntry key={job.id} job={job} />
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
