import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, type RenderResult } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { ToastProvider } from "../components/toast/ToastProvider.tsx";
import { I18nProvider } from "../i18n/I18nProvider.tsx";
import type { Lang } from "../i18n/translate.ts";

export function renderWithProviders(ui: ReactElement, options: { lang?: Lang; route?: string } = {}): RenderResult & { client: QueryClient } {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  const result = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[options.route ?? "/"]}>
        <I18nProvider lang={options.lang ?? "es"}>
          <ToastProvider>{ui}</ToastProvider>
        </I18nProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...result, client };
}
