import { JobSchema, type Job, type JobList } from "./schemas.ts";
import { applyJobToList, removeJobFromList } from "./cache.ts";
import { sampleJob } from "../test/fixtures/samples.ts";

const job = (patch: Partial<Job>): Job => ({ ...JobSchema.parse(sampleJob), ...patch });
const list = (...items: Job[]): JobList => ({ items, total: items.length });

describe("applyJobToList", () => {
  test("prepends a new matching job", () => {
    const result = applyJobToList(list(job({ id: "a" })), job({ id: "b" }), "all", null);
    expect(result.items.map((j) => j.id)).toEqual(["b", "a"]);
    expect(result.total).toBe(2);
  });

  test("replaces an existing job in place", () => {
    const result = applyJobToList(list(job({ id: "a", progress: 0.1 })), job({ id: "a", progress: 0.9 }), "all", null);
    expect(result.items[0]?.progress).toBe(0.9);
    expect(result.total).toBe(1);
  });

  test("removes a job that no longer matches the active filter", () => {
    const result = applyJobToList(list(job({ id: "a" })), job({ id: "a", status: "completed" }), "active", null);
    expect(result.items).toEqual([]);
    expect(result.total).toBe(0);
  });

  test("ignores children in the top-level list and routes them to their parent list", () => {
    const child = job({ id: "c", parent_id: "p" });
    expect(applyJobToList(list(), child, "all", null).items).toEqual([]);
    expect(applyJobToList(list(), child, "all", "p").items).toHaveLength(1);
  });

  test("keeps the same object when nothing changes", () => {
    const base = list();
    expect(applyJobToList(base, job({ id: "x", status: "failed" }), "active", null)).toBe(base);
  });
});

test("removeJobFromList drops the job and its children", () => {
  const result = removeJobFromList(list(job({ id: "p" }), job({ id: "c", parent_id: "p" }), job({ id: "z" })), "p");
  expect(result.items.map((j) => j.id)).toEqual(["z"]);
  expect(result.total).toBe(1);
});
