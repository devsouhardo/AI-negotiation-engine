import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  clearMappingDraft,
  readMappingDraft,
  writeMappingDraft,
  type MappingDraft,
} from "./mappingDraft";

const documentId = "doc-1";

const draft: MappingDraft = {
  template: "po",
  columnMap: { po_number: "PO Number" },
  currencyDefault: "USD",
  taxConvention: "exclusive",
  mappingName: "Purchase order mapping",
};

// Node's built-in localStorage (which this jsdom version delegates to) needs
// --localstorage-file to work at all, which the test runner does not pass, so
// tests stub a minimal in-memory Storage instead of relying on the real one.
function memoryStorage(): Storage {
  const store = new Map<string, string>();
  return {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => {
      store.set(key, value);
    },
    removeItem: (key: string) => {
      store.delete(key);
    },
    clear: () => {
      store.clear();
    },
    key: (index: number) => Array.from(store.keys())[index] ?? null,
    get length() {
      return store.size;
    },
  };
}

beforeEach(() => {
  vi.stubGlobal("localStorage", memoryStorage());
});

describe("mappingDraft", () => {
  it("returns null for a never-written key", () => {
    expect(readMappingDraft(documentId)).toBeNull();
  });

  it("round-trips a write then read", () => {
    writeMappingDraft(documentId, draft);
    expect(readMappingDraft(documentId)).toEqual(draft);
  });

  it("returns null for corrupted JSON instead of throwing", () => {
    localStorage.setItem(`mapping.draft.${documentId}`, "{");
    expect(() => readMappingDraft(documentId)).not.toThrow();
    expect(readMappingDraft(documentId)).toBeNull();
  });

  it("returns null for a JSON value of the wrong shape", () => {
    localStorage.setItem(
      `mapping.draft.${documentId}`,
      JSON.stringify("just a string"),
    );
    expect(readMappingDraft(documentId)).toBeNull();

    localStorage.setItem(`mapping.draft.${documentId}`, JSON.stringify({}));
    expect(readMappingDraft(documentId)).toBeNull();
  });

  it("keeps an untouched mapping as null so name matches still apply", () => {
    writeMappingDraft(documentId, {
      ...draft,
      columnMap: null,
      currencyDefault: null,
    });
    expect(readMappingDraft(documentId)?.columnMap).toBeNull();
  });

  it("clearMappingDraft removes a previously written key", () => {
    writeMappingDraft(documentId, draft);
    clearMappingDraft(documentId);
    expect(readMappingDraft(documentId)).toBeNull();
  });
});
