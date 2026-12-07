import { ArrowRight, History } from "lucide-react";
import { Link } from "react-router";
import { useJobs } from "../../api/queries.ts";
import { Skeleton } from "../../components/ui/Skeleton.tsx";
import { useI18n } from "../../i18n/useI18n.ts";
import { JobRow } from "../queue/JobRow.tsx";

const RECENT_COUNT = 5;

export function RecentJobs() {
  const { t } = useI18n();
  const jobs = useJobs("all", null);
  const items = jobs.data?.items.slice(0, RECENT_COUNT) ?? [];
  return (
    <section aria-labelledby="recent-title" className="flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <h2 id="recent-title" className="flex items-center gap-2 font-display text-lg font-semibold">
          <History aria-hidden className="size-5 text-fg-subtle" strokeWidth={1.75} />
          {t("download.recent")}
        </h2>
        {items.length > 0 && (
          <Link to="/queue?tab=all" className="inline-flex min-h-11 items-center gap-1 text-sm font-medium text-fg-muted hover:text-fg lg:min-h-8">
            {t("download.seeAll")}
            <ArrowRight aria-hidden className="size-4" strokeWidth={1.75} />
          </Link>
        )}
      </div>
      {jobs.isPending ? (
        <div className="flex flex-col gap-2">
          {Array.from({ length: 3 }, (_, i) => (
            <Skeleton key={i} className="h-16" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border-strong px-4 py-6 text-center text-sm text-fg-muted">
          {t("download.recentEmpty")}
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {items.map((job) => (
            <JobRow key={job.id} job={job} compact />
          ))}
        </ul>
      )}
    </section>
  );
}
