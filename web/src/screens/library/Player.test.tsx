import { fireEvent, screen } from "@testing-library/react";
import { LibraryItemSchema } from "../../api/schemas.ts";
import { sampleLibraryItem } from "../../test/fixtures/samples.ts";
import { renderWithProviders } from "../../test/render.tsx";
import { Player } from "./Player.tsx";

const NOTICE = /no puede reproducir este formato/i;

function item(kind: "video" | "music") {
  return LibraryItemSchema.parse({ ...sampleLibraryItem, kind, missing: false });
}

describe("Player", () => {
  test("a video whose picture the browser cannot decode shows a notice", () => {
    const { container } = renderWithProviders(<Player item={item("video")} />);
    const video = container.querySelector("video");
    expect(video).not.toBeNull();
    expect(screen.queryByText(NOTICE)).not.toBeInTheDocument();

    fireEvent.loadedMetadata(video as HTMLVideoElement); // jsdom: videoWidth is 0

    expect(screen.getByText(NOTICE)).toBeInTheDocument();
  });

  test("a media error on audio shows the same notice", () => {
    const { container } = renderWithProviders(<Player item={item("music")} />);
    const audio = container.querySelector("audio");
    expect(audio).not.toBeNull();

    fireEvent.error(audio as HTMLAudioElement);

    expect(screen.getByText(NOTICE)).toBeInTheDocument();
  });
});
