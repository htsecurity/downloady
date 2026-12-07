import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import type { Preset } from "../../api/schemas.ts";
import { renderWithProviders } from "../../test/render.tsx";
import { PresetPicker } from "./PresetPicker.tsx";
import { UrlInput } from "./UrlInput.tsx";

function ControlledInput({ onSubmit, initial = "" }: { onSubmit: () => void; initial?: string }) {
  const [value, setValue] = useState(initial);
  return <UrlInput value={value} onChange={setValue} onSubmit={onSubmit} />;
}

describe("UrlInput", () => {
  test("shows a platform chip per link and the link count", async () => {
    const user = userEvent.setup();
    renderWithProviders(<ControlledInput onSubmit={() => undefined} />);

    await user.type(screen.getByLabelText("Enlaces para descargar"), "https://youtu.be/abc{Enter}https://open.spotify.com/track/x");

    expect(screen.getByText("2 enlaces")).toBeInTheDocument();
    expect(screen.getByText("YouTube")).toBeInTheDocument();
    expect(screen.getByText("Spotify")).toBeInTheDocument();
  });

  test("warns about lines that are not links", () => {
    renderWithProviders(<ControlledInput onSubmit={() => undefined} initial={"https://a.example\nhola"} />);
    expect(screen.getByText("1 líneas no son enlaces http(s) y se ignorarán.")).toBeInTheDocument();
  });

  test("Ctrl+Enter submits and the clear button empties the box", async () => {
    const onSubmit = vi.fn();
    const user = userEvent.setup();
    renderWithProviders(<ControlledInput onSubmit={onSubmit} initial="https://a.example" />);
    const box = screen.getByLabelText("Enlaces para descargar");

    fireEvent.keyDown(box, { key: "Enter", ctrlKey: true });
    await user.click(screen.getByRole("button", { name: "Vaciar" }));

    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(box).toHaveValue("");
  });
});

function ControlledPicker({ onChange }: { onChange: (preset: Preset) => void }) {
  const [value, setValue] = useState<Preset>("auto");
  return (
    <PresetPicker
      value={value}
      onChange={(next) => {
        setValue(next);
        onChange(next);
      }}
    />
  );
}

describe("PresetPicker", () => {
  test("renders the five presets as a radiogroup with the hint of the selected one", () => {
    renderWithProviders(<ControlledPicker onChange={() => undefined} />);
    expect(screen.getAllByRole("radio")).toHaveLength(5);
    expect(screen.getByRole("radio", { name: /Automático/ })).toBeChecked();
    expect(screen.getByText("Vídeo en la mejor calidad; música como audio etiquetado.")).toBeInTheDocument();
  });

  test("click and arrow keys change the selection", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    renderWithProviders(<ControlledPicker onChange={onChange} />);

    await user.click(screen.getByRole("radio", { name: "MP3 320" }));
    await user.keyboard("{ArrowRight}");

    expect(onChange).toHaveBeenNthCalledWith(1, "audio_mp3");
    expect(onChange).toHaveBeenNthCalledWith(2, "auto");
    expect(screen.getByRole("radio", { name: /Automático/ })).toHaveFocus();
  });
});
