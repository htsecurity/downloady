import { LibraryItemSchema } from "../../api/schemas.ts";
import { sampleLibraryItem } from "../../test/fixtures/samples.ts";
import { itemThumbnail } from "./libraryText.ts";

const item = (fields: Record<string, unknown>) => LibraryItemSchema.parse({ ...sampleLibraryItem, ...fields });

describe("itemThumbnail", () => {
  test("an image without a separate thumbnail uses the picture itself", () => {
    const url = itemThumbnail(item({ kind: "image", thumbnail_path: null, missing: false }));
    expect(url).toMatch(/\/api\/library\/[^/]+\/file/);
  });

  test("a missing image file has no thumbnail", () => {
    expect(itemThumbnail(item({ kind: "image", thumbnail_path: null, missing: true }))).toBeNull();
  });

  test("other kinds without a thumbnail have none", () => {
    expect(itemThumbnail(item({ kind: "file", thumbnail_path: null }))).toBeNull();
  });
});
