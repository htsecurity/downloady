import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { LibraryFacetsSchema } from "../../api/schemas.ts";
import { sampleFacets } from "../../test/fixtures/samples.ts";
import { renderWithProviders } from "../../test/render.tsx";
import { LibraryFilters, type LibraryFiltersProps } from "./LibraryFilters.tsx";

function setup(overrides: Partial<LibraryFiltersProps> = {}) {
  const props: LibraryFiltersProps = {
    facets: LibraryFacetsSchema.parse(sampleFacets),
    kind: null,
    platform: null,
    sort: "newest",
    search: "",
    view: "grid",
    onKind: vi.fn(),
    onPlatform: vi.fn(),
    onSort: vi.fn(),
    onSearch: vi.fn(),
    onView: vi.fn(),
    ...overrides,
  };
  renderWithProviders(<LibraryFilters {...props} />);
  return props;
}

describe("LibraryFilters", () => {
  test("kind chips show facet counts and toggle the filter", async () => {
    const user = userEvent.setup();
    const props = setup();

    expect(screen.getByRole("button", { name: "Todo 7" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Vídeos 4" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Imágenes 0" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Música 3" }));

    expect(props.onKind).toHaveBeenCalledWith("music");
  });

  test("clicking the active kind clears it", async () => {
    const user = userEvent.setup();
    const props = setup({ kind: "video" });
    await user.click(screen.getByRole("button", { name: "Vídeos 4" }));
    expect(props.onKind).toHaveBeenCalledWith(null);
  });

  test("platform select lists facet platforms with names, sort and view toggle report changes", async () => {
    const user = userEvent.setup();
    const props = setup();

    await user.selectOptions(screen.getByRole("combobox", { name: "Plataforma" }), "spotify");
    await user.selectOptions(screen.getByRole("combobox", { name: "Ordenar" }), "title");
    await user.click(screen.getByRole("button", { name: "Lista" }));
    await user.type(screen.getByRole("searchbox"), "a");

    expect(screen.getByRole("option", { name: "YouTube (4)" })).toBeInTheDocument();
    expect(props.onPlatform).toHaveBeenCalledWith("spotify");
    expect(props.onSort).toHaveBeenCalledWith("title");
    expect(props.onView).toHaveBeenCalledWith("list");
    expect(props.onSearch).toHaveBeenCalledWith("a");
  });
});
