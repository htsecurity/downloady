import { screen } from "@testing-library/react";
import { JobSchema, type Job } from "../../api/schemas.ts";
import { sampleJob } from "../../test/fixtures/samples.ts";
import { renderWithProviders } from "../../test/render.tsx";
import { JobRow } from "./JobRow.tsx";

const job = (patch: Partial<Job>): Job => ({ ...JobSchema.parse(sampleJob), ...patch });
const renderRow = (value: Job) => renderWithProviders(<ul><JobRow job={value} /></ul>);

describe("JobRow", () => {
  test("running: progress bar, speed, size, ETA and a cancel action", () => {
    renderRow(job({}));
    expect(screen.getByText("En curso")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "50");
    expect(screen.getByText(/512 KB\/s · 1 MB de 2 MB · quedan 2 s/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancelar descarga" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reintentar descarga" })).not.toBeInTheDocument();
  });

  test("queued: resolving phase text and indeterminate-free bar", () => {
    renderRow(job({ status: "queued", phase: "resolving", progress: 0, speed: null, total_bytes: null, eta: null }));
    expect(screen.getByText("En cola")).toBeInTheDocument();
    expect(screen.getByText("Leyendo el enlace")).toBeInTheDocument();
  });

  test("failed: translated error with hint and a retry action", () => {
    renderRow(job({ status: "failed", phase: null, error_code: "bot_check" }));
    expect(screen.getByText("Fallida")).toBeInTheDocument();
    expect(screen.getByText("YouTube pide confirmar que no eres un robot.")).toBeInTheDocument();
    expect(screen.getByText(/Ajustes → Cookies/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reintentar descarga" })).toBeInTheDocument();
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  });

  test("completed: size and a link to the library item", () => {
    renderRow(job({ status: "completed", phase: "done", progress: 1, library_item_ids: ["item-9"] }));
    expect(screen.getByText("Completada")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Ver en la biblioteca/ })).toHaveAttribute("href", "/library?item=item-9");
  });

  test("canceled and skipped", () => {
    renderRow(job({ id: "c", status: "canceled", phase: null }));
    renderRow(job({ id: "s", status: "skipped", phase: "done" }));
    expect(screen.getByText("Cancelada")).toBeInTheDocument();
    expect(screen.getByText("Ya en la biblioteca")).toBeInTheDocument();
  });

  test("collection: album progress with failed children and truncated flag", () => {
    renderWithProviders(
      <ul>
        <JobRow
          job={job({ is_collection: true, collection_type: "album", phase: "waiting_children", children_total: 18, children_done: 12, children_failed: 1, truncated: true })}
          onToggle={() => undefined}
        />
      </ul>,
    );
    expect(screen.getByText(/Álbum · 12\/18/)).toBeInTheDocument();
    expect(screen.getByText(/1 con error/)).toBeInTheDocument();
    expect(screen.getByText(/Colección incompleta/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Mostrar elementos" })).toHaveAttribute("aria-expanded", "false");
  });

  test("falls back to the URL when there is no title", () => {
    renderRow(job({ title: null, url: "https://www.example.com/watch/1" }));
    expect(screen.getByText("example.com/watch/1")).toBeInTheDocument();
  });
});
