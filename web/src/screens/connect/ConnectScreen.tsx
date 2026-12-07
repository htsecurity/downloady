import { useQueryClient } from "@tanstack/react-query";
import { KeyRound, LoaderCircle } from "lucide-react";
import { useState, type ReactNode, type SyntheticEvent } from "react";
import { normalizeToken, setToken, verifyToken, type VerifyResult } from "../../api/token.ts";
import { useLinkRefused, useTokenRejected } from "../../api/useToken.ts";
import { LogoMark } from "../../components/layout/Logo.tsx";
import { Button } from "../../components/ui/Button.tsx";
import { Field, TextInput } from "../../components/ui/Field.tsx";
import type { MessageKey } from "../../i18n/es.ts";
import { useI18n } from "../../i18n/useI18n.ts";

const FIELD_ID = "connect-token";
const NOTICE_ID = "connect-notice";
const ERRORS: Record<Exclude<VerifyResult, "ok">, MessageKey> = {
  invalid: "connect.invalid",
  unreachable: "connect.unreachable",
};

function ConnectCard({ children }: { children: ReactNode }) {
  return (
    <main id="main" className="flex min-h-dvh items-center justify-center px-4 py-10">
      <div className="w-full max-w-md rounded-lg border border-border bg-surface p-6 motion-safe:animate-enter sm:p-8">
        <LogoMark className="size-12" />
        {children}
      </div>
    </main>
  );
}

/** Shown for the moment a `#token=` link is checked against the server. */
export function ConnectingScreen() {
  const { t } = useI18n();
  return (
    <ConnectCard>
      <p role="status" className="mt-5 flex items-center gap-2.5 text-base font-semibold text-fg">
        <LoaderCircle aria-hidden className="size-5 shrink-0 motion-safe:animate-spin text-primary" strokeWidth={1.75} />
        {t("connect.checking")}
      </p>
    </ConnectCard>
  );
}

/** Why the user is here: a refused link wins over a refused saved code. */
function useNoticeKey(): MessageKey | null {
  const linkRefused = useLinkRefused();
  const rejected = useTokenRejected();
  if (linkRefused) return "connect.linkRefused";
  return rejected ? "connect.rejected" : null;
}

function inputError(value: string): MessageKey | null {
  if (!value.trim()) return "connect.empty";
  return normalizeToken(value) ? null : "connect.invalid";
}

/** Shown while this browser has no accepted pairing token. */
export function ConnectScreen() {
  const { t } = useI18n();
  const client = useQueryClient();
  const [value, setValue] = useState("");
  const [error, setError] = useState<MessageKey | null>(null);
  const [checking, setChecking] = useState(false);
  const notice = useNoticeKey();

  const submit = async (event: SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    const candidate = normalizeToken(value);
    if (!candidate) {
      setError(inputError(value));
      return;
    }
    setChecking(true);
    setError(null);
    const result = await verifyToken(candidate);
    setChecking(false);
    if (result !== "ok") {
      setError(ERRORS[result]);
      return;
    }
    client.clear();
    setToken(candidate);
  };

  const describedBy = [notice ? NOTICE_ID : null, error ? `${FIELD_ID}-error` : `${FIELD_ID}-hint`].filter(Boolean).join(" ");

  return (
    <ConnectCard>
      <h1 className="mt-5 font-display text-xl font-bold tracking-[-0.02em] text-fg">{t("connect.title")}</h1>
      <p className="mt-2 text-sm text-fg-muted">{t("connect.intro")}</p>
      {notice && (
        <p id={NOTICE_ID} role="alert" className="mt-4 rounded-md border border-warning/30 bg-warning/10 px-3 py-2 text-sm text-fg">
          {t(notice)}
        </p>
      )}
      <form className="mt-6 flex flex-col gap-4" onSubmit={(event) => void submit(event)} noValidate>
        <Field id={FIELD_ID} label={t("connect.label")} hint={t("connect.hint")} error={error ? t(error) : null}>
          <TextInput
            id={FIELD_ID}
            name="token"
            value={value}
            onChange={(event) => setValue(event.target.value)}
            placeholder={t("connect.placeholder")}
            autoComplete="off"
            autoCapitalize="off"
            autoCorrect="off"
            spellCheck={false}
            // The only field, and this screen replaces whatever had focus (after a 401 swap).
            autoFocus
            aria-invalid={error !== null}
            aria-describedby={describedBy}
            className="h-12 font-mono"
          />
        </Field>
        <Button type="submit" variant="primary" size="lg" loading={checking} icon={<KeyRound aria-hidden className="size-5" strokeWidth={1.75} />}>
          {t("connect.submit")}
        </Button>
      </form>
    </ConnectCard>
  );
}
