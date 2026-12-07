import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "../../App.tsx";
import { adoptLinkToken, forgetToken, getToken, initToken, resetTokenCache, setToken } from "../../api/token.ts";
import { sampleSettings } from "../../test/fixtures/samples.ts";
import { renderWithProviders } from "../../test/render.tsx";
import { ConnectScreen } from "./ConnectScreen.tsx";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const GOOD = "good-token-000000001";
const BAD = "wrong-token-00000002";
const LABEL = /Pairing code|Código de emparejamiento/;
const urlOf = (input: RequestInfo | URL) => (typeof input === "string" ? input : input instanceof URL ? input.href : input.url);
const headerOf = (init: RequestInit | undefined) => (init?.headers as Record<string, string> | undefined)?.["X-Downloady-Token"];

/** A server that accepts only GOOD. */
function server(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const url = urlOf(input);
  if (url.startsWith("/api/health")) return Promise.resolve(json({ app: "downloady", version: "0.1.0" }));
  if (headerOf(init) !== GOOD) return Promise.resolve(json({ detail: "invalid_token" }, 401));
  if (url.startsWith("/api/settings")) return Promise.resolve(json(sampleSettings));
  if (url.startsWith("/api/jobs")) return Promise.resolve(json({ items: [], total: 0 }));
  return Promise.resolve(json({ detail: "not_found" }, 404));
}

describe("ConnectScreen", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    window.localStorage.clear();
    window.history.replaceState(null, "", "/");
    resetTokenCache();
    fetchMock.mockImplementation(server);
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    fetchMock.mockReset();
    window.localStorage.clear();
    resetTokenCache();
  });

  test("has a labelled field, the CLI hint and validates an empty submit", async () => {
    const user = userEvent.setup();
    renderWithProviders(<ConnectScreen />);

    expect(screen.getByRole("heading", { name: "Conecta este navegador" })).toBeInTheDocument();
    expect(screen.getByText(/downloady token/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Conectar" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Pega el código para continuar.");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("a wrong code shows an error and is not saved", async () => {
    const user = userEvent.setup();
    renderWithProviders(<ConnectScreen />, { lang: "en" });

    await user.type(screen.getByLabelText("Pairing code"), BAD);
    await user.click(screen.getByRole("button", { name: "Connect" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("That code isn't valid");
    const input = screen.getByLabelText("Pairing code");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input.getAttribute("aria-describedby")?.split(" ")).toContain(alert.id);
    expect(getToken()).toBeNull();
    expect(window.localStorage.getItem("downloady.token")).toBeNull();
  });

  test("a malformed (non-empty) code says it is not valid, not that it is empty", async () => {
    const user = userEvent.setup();
    renderWithProviders(<ConnectScreen />, { lang: "en" });

    await user.type(screen.getByLabelText("Pairing code"), "a code with spaces in it");
    await user.click(screen.getByRole("button", { name: "Connect" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("That code isn't valid");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("the field has focus and the hint describes it", () => {
    renderWithProviders(<ConnectScreen />, { lang: "en" });
    const input = screen.getByLabelText("Pairing code");
    expect(input).toHaveFocus();
    const hint = screen.getByText(/downloady token/);
    expect(input.getAttribute("aria-describedby")?.split(" ")).toContain(hint.id);
  });

  test("a good code is checked against the server and saved", async () => {
    const user = userEvent.setup();
    renderWithProviders(<ConnectScreen />);

    await user.type(screen.getByLabelText("Código de emparejamiento"), `  ${GOOD} `);
    await user.click(screen.getByRole("button", { name: "Conectar" }));

    await waitFor(() => expect(getToken()).toBe(GOOD));
    expect(window.localStorage.getItem("downloady.token")).toBe(GOOD);
    expect(urlOf(fetchMock.mock.calls[0]?.[0] ?? "")).toBe("/api/jobs?limit=1");
  });
});

describe("App token gate", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    window.localStorage.clear();
    window.history.replaceState(null, "", "/");
    resetTokenCache();
    fetchMock.mockImplementation(server);
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    fetchMock.mockReset();
    window.localStorage.clear();
    resetTokenCache();
  });

  test("without a token only the connect screen renders and no API call is made", () => {
    initToken();
    render(<App />);

    expect(screen.getByLabelText(LABEL)).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test("a stale stored token lands on the connect screen after the first 401, announced and focused", async () => {
    window.localStorage.setItem("downloady.token", "stale-token-0000003");
    initToken();
    render(<App />);

    const input = await screen.findByLabelText(LABEL);
    const notice = screen.getByRole("alert");
    expect(notice).toHaveTextContent(/no longer valid|ya no es válido/);
    expect(input).toHaveFocus();
    expect(input.getAttribute("aria-describedby")?.split(" ")).toContain(notice.id);
    expect(window.localStorage.getItem("downloady.token")).toBeNull();
  });

  test("a valid token from the link shows a connecting state, then opens the app and sets the pairing meta", async () => {
    window.history.replaceState(null, "", `/#token=${GOOD}`);
    initToken();
    const done = adoptLinkToken();
    render(<App />);

    expect(screen.getByRole("status")).toHaveTextContent(/Connecting|Conectando/);
    expect(screen.queryByLabelText(LABEL)).not.toBeInTheDocument();
    await done;

    expect((await screen.findAllByRole("navigation", { name: /Main navigation|Navegación principal/ })).length).toBeGreaterThan(0);
    expect(window.location.hash).toBe("");
    await waitFor(() =>
      expect(document.head.querySelector<HTMLMetaElement>('meta[name="downloady-token"]')?.content).toBe(GOOD),
    );
    forgetToken(GOOD);
    expect(await screen.findByLabelText(LABEL)).toBeInTheDocument();
    setToken(GOOD);
  });

  test("a wrong link with a working stored token keeps the app open and shows a dismissible notice", async () => {
    const user = userEvent.setup();
    window.localStorage.setItem("downloady.token", GOOD);
    initToken();
    window.history.replaceState(null, "", `/#token=${BAD}`);
    const done = adoptLinkToken();
    render(<App />);
    await done;

    expect((await screen.findAllByRole("navigation", { name: /Main navigation|Navegación principal/ })).length).toBeGreaterThan(0);
    const notice = await screen.findByRole("alert");
    expect(notice).toHaveTextContent(/link|enlace/);
    expect(getToken()).toBe(GOOD);
    expect(window.localStorage.getItem("downloady.token")).toBe(GOOD);

    await user.click(screen.getByRole("button", { name: /Close|Cerrar/ }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  test("a wrong link with nothing stored shows the connect screen with the link notice", async () => {
    window.history.replaceState(null, "", `/#token=${BAD}`);
    initToken();
    const done = adoptLinkToken();
    render(<App />);
    await done;

    const input = await screen.findByLabelText(LABEL);
    const notice = screen.getByRole("alert");
    expect(notice).toHaveTextContent(/link|enlace/);
    expect(input.getAttribute("aria-describedby")?.split(" ")).toContain(notice.id);
    expect(window.localStorage.getItem("downloady.token")).toBeNull();
  });
});
