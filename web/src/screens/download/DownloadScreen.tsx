import { ArrowDownToLine, ShieldCheck } from "lucide-react";
import { useMemo, useRef, useState, type DragEvent } from "react";
import { useNavigate } from "react-router";
import { useCreateJobs, useInspect, useSettings } from "../../api/queries.ts";
import type { JobOptions, Preset } from "../../api/schemas.ts";
import { useToast } from "../../components/toast/useToast.ts";
import { Button } from "../../components/ui/Button.tsx";
import { apiErrorMessage } from "../../i18n/messages.ts";
import { useI18n } from "../../i18n/useI18n.ts";
import { useDebouncedValue } from "../../lib/useDebouncedValue.ts";
import { linksFromTransfer, MAX_URLS_PER_REQUEST, parseLinks } from "../../lib/urls.ts";
import { OptionsPanel } from "./OptionsPanel.tsx";
import { PresetPicker } from "./PresetPicker.tsx";
import { PreviewCard, PreviewError, PreviewSkeleton } from "./PreviewCard.tsx";
import { RecentJobs } from "./RecentJobs.tsx";
import { SupportedSites } from "./SupportedSites.tsx";
import { UrlInput } from "./UrlInput.tsx";
import { usePasteAnywhere } from "./usePasteAnywhere.ts";

const INSPECT_DEBOUNCE_MS = 600;

function appendLines(current: string, text: string): string {
  const base = current.trimEnd();
  return base ? `${base}\n${text}` : text;
}

function compactOptions(options: JobOptions): JobOptions {
  return Object.fromEntries(Object.entries(options).filter(([, value]) => value != null));
}

interface PreviewProps {
  url: string | null;
  waiting: boolean;
  preset: Preset;
  onUsePreset: (preset: Preset) => void;
}

function Preview({ url, waiting, preset, onUsePreset }: PreviewProps) {
  const inspect = useInspect(url);
  if (waiting) return <PreviewSkeleton />;
  if (!url) return null;
  if (inspect.isPending) return <PreviewSkeleton />;
  if (inspect.isError) return <PreviewError error={inspect.error} />;
  return <PreviewCard result={inspect.data} preset={preset} onUsePreset={onUsePreset} />;
}

export function DownloadScreen() {
  const { t } = useI18n();
  const toast = useToast();
  const navigate = useNavigate();
  const settings = useSettings();
  const createJobs = useCreateJobs();
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const [text, setText] = useState("");
  const [chosenPreset, setChosenPreset] = useState<Preset | null>(null);
  const [options, setOptions] = useState<JobOptions>({});
  const [dragging, setDragging] = useState(false);

  const preset = chosenPreset ?? settings.data?.default_preset ?? "auto";
  const links = useMemo(() => parseLinks(text), [text]);
  const single = links.valid.length === 1 && links.invalid.length === 0 ? (links.valid[0] ?? null) : null;
  const previewUrl = useDebouncedValue(single, INSPECT_DEBOUNCE_MS);
  const waiting = single !== null && single !== previewUrl;
  const canSubmit = links.valid.length > 0 && links.valid.length <= MAX_URLS_PER_REQUEST;

  usePasteAnywhere(inputRef, (pasted) => setText((current) => appendLines(current, pasted)));

  const submit = () => {
    if (!canSubmit || createJobs.isPending) return;
    createJobs.mutate(
      { urls: links.valid, preset, options: compactOptions(options) },
      {
        onSuccess: (created) => {
          setText("");
          toast({
            message: created.items.length > 1 ? t("download.addedMany", { count: created.items.length }) : t("download.added"),
            action: { label: t("download.viewQueue"), onClick: () => void navigate("/queue") },
          });
        },
        onError: (error) => toast({ tone: "error", message: apiErrorMessage(t, error) }),
      },
    );
  };

  const onDrop = (event: DragEvent<HTMLElement>) => {
    event.preventDefault();
    setDragging(false);
    const raw = event.dataTransfer.getData("text/uri-list") || event.dataTransfer.getData("text/plain");
    const dropped = linksFromTransfer(raw);
    if (dropped.length) {
      setText((current) => appendLines(current, dropped.join("\n")));
      inputRef.current?.focus();
    }
  };

  return (
    <div className="flex flex-col gap-12">
      <section
        aria-labelledby="download-title"
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false);
        }}
        onDrop={onDrop}
        className="flex flex-col gap-6"
      >
        <header className="flex max-w-3xl flex-col gap-3">
          <h1 id="download-title" className="font-display text-[32px] leading-[1.1] font-bold text-balance sm:text-hero">
            {t("download.title")}
          </h1>
          <p className="max-w-2xl text-base text-fg-muted">{t("download.subtitle")}</p>
        </header>
        <form
          className="flex flex-col gap-5"
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
        >
          <UrlInput ref={inputRef} value={text} onChange={setText} onSubmit={submit} dragging={dragging} />
          <PresetPicker value={preset} onChange={setChosenPreset} />
          <OptionsPanel value={options} onChange={setOptions} />
          <div className="flex flex-col-reverse gap-3 sm:flex-row sm:items-center sm:justify-between">
            <p className="flex items-center gap-2 text-sm text-fg-subtle">
              <ShieldCheck aria-hidden className="size-4 shrink-0" strokeWidth={1.75} />
              {t("download.privacy")}
            </p>
            <Button
              type="submit"
              variant="primary"
              size="lg"
              disabled={!canSubmit}
              loading={createJobs.isPending}
              icon={<ArrowDownToLine aria-hidden className="size-5" strokeWidth={2} />}
              className="w-full sm:w-auto sm:min-w-48"
            >
              {createJobs.isPending
                ? t("download.submitting")
                : links.valid.length > 1
                  ? t("download.submitMany", { count: links.valid.length })
                  : t("download.submit")}
            </Button>
          </div>
        </form>
        <div aria-live="polite">
          <Preview url={single !== null && !waiting ? previewUrl : null} waiting={waiting} preset={preset} onUsePreset={setChosenPreset} />
        </div>
      </section>
      <RecentJobs />
      <SupportedSites />
    </div>
  );
}
