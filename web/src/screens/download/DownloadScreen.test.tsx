import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { resetTokenCache } from "../../api/token.ts";
import { sampleJob, sampleSettings } from "../../test/fixtures/samples.ts";
import { renderWithProviders } from "../../test/render.tsx";
import { DownloadScreen } from "./DownloadScreen.tsx";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

describe("DownloadScreen", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    document.head.innerHTML = '<meta name="downloady-token" content="tok">';
    resetTokenCache();
    fetchMock.mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.startsWith("/api/settings")) return Promise.resolve(json({ ...sampleSettings, default_preset: "audio_best" }));
      if (url.startsWith("/api/jobs") && init?.method === "POST") return Promise.resolve(json({ items: [sampleJob, { ...sampleJob, id: "job-2" }], total: 2 }, 201));
      if (url.startsWith("/api/jobs")) return Promise.resolve(json({ items: [], total: 0 }));
      return Promise.resolve(json({ detail: "not_found" }, 404));
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    fetchMock.mockReset();
    document.head.innerHTML = "";
    resetTokenCache();
  });

  test("sends the links with the default preset from settings and confirms with a toast", async () => {
    const user = userEvent.setup();
    renderWithProviders(<DownloadScreen />);
    await waitFor(() => expect(screen.getByRole("radio", { name: /Audio original/ })).toBeChecked());

    await user.type(screen.getByLabelText("Enlaces para descargar"), "https://youtu.be/a{Enter}https://youtu.be/b");
    await user.click(screen.getByRole("button", { name: "Descargar 2" }));

    await screen.findByText("2 descargas añadidas a la cola");
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse(post?.[1]?.body as string)).toEqual({
      urls: ["https://youtu.be/a", "https://youtu.be/b"],
      preset: "audio_best",
      options: {},
    });
    expect(screen.getByLabelText("Enlaces para descargar")).toHaveValue("");
  });

  test("the submit button is disabled without links and shows the empty recent state", async () => {
    renderWithProviders(<DownloadScreen />);
    expect(screen.getByRole("button", { name: "Descargar" })).toBeDisabled();
    expect(await screen.findByText("Aquí aparecerán tus últimas descargas.")).toBeInTheDocument();
  });
});
