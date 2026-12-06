import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Catalog, ReversalForm, mergePublicationRows, shownRenderCap } from "../src/App.jsx";

// The first web tests (US-049). App.jsx mounts a 2500-line tree with fetch
// effects on every screen, so these tests exercise the extracted pure
// helpers and two isolated exported components instead — mergePublicationRows
// (the Post publications merge), shownRenderCap and Catalog (the US-044 cap
// panel, renderable because its only mount effect is one /catalog fetch),
// and ReversalForm (the reversal busy-guard).
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

afterEach(() => {
  vi.unstubAllGlobals();
});

function render(ui) {
  const container = document.createElement("div");
  document.body.appendChild(container);
  const root = createRoot(container);
  act(() => root.render(ui));
  return {
    container,
    unmount() {
      act(() => root.unmount());
      container.remove();
    },
  };
}

function typeIn(input, value) {
  const setter = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype,
    "value",
  ).set;
  act(() => {
    setter.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function pressEnter(input) {
  let event;
  act(() => {
    event = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true });
    input.dispatchEvent(event);
  });
  return event;
}

function jsonOk(body) {
  return Promise.resolve({
    ok: true,
    status: 200,
    text: () => Promise.resolve(JSON.stringify(body)),
  });
}

function platformRow(overrides = {}) {
  return {
    account_id: "",
    token: "",
    url: "",
    views: "",
    watch_time_seconds: "",
    likes: "",
    comments: "",
    shares: "",
    publication: null,
    ...overrides,
  };
}

function emptyForms() {
  return {
    tiktok: platformRow(),
    instagram: platformRow(),
    youtube: platformRow(),
  };
}

describe("mergePublicationRows — the Post publications merge (US-047 AC2)", () => {
  it("picks the newest row per platform and prefills account_id and URL from it", () => {
    const oldRow = {
      id: "pub-old",
      platform: "tiktok",
      account_id: "acct-old",
      post_url: "https://old.example/a",
      status: "posted",
    };
    const newRow = {
      id: "pub-new",
      platform: "tiktok",
      account_id: "acct-new",
      post_url: "https://new.example/b",
      status: "manual_needed",
    };

    const next = mergePublicationRows(emptyForms(), [oldRow, newRow]);

    expect(next.tiktok.account_id).toBe("acct-new");
    expect(next.tiktok.url).toBe("https://new.example/b");
    expect(next.tiktok.publication).toBe(newRow);
    expect(next.instagram.publication).toBeNull();
    expect(next.youtube.publication).toBeNull();
  });

  it("lets values the operator already typed win over the fetch", () => {
    const existing = emptyForms();
    existing.tiktok = platformRow({
      account_id: "acct-typed",
      url: "https://typed.example/c",
    });
    const newRow = {
      id: "pub-new",
      platform: "tiktok",
      account_id: "acct-new",
      post_url: "https://new.example/b",
    };

    const next = mergePublicationRows(existing, [newRow]);

    expect(next.tiktok.account_id).toBe("acct-typed");
    expect(next.tiktok.url).toBe("https://typed.example/c");
    expect(next.tiktok.publication).toBe(newRow);
  });

  it("ignores platforms the dashboard has no row for", () => {
    const next = mergePublicationRows(emptyForms(), [
      { platform: "pinterest", account_id: "acct-x", post_url: "https://pin.example/" },
    ]);

    expect(Object.keys(next)).toEqual(["tiktok", "instagram", "youtube"]);
    expect(next.tiktok.publication).toBeNull();
  });
});

describe("ReversalForm — the reversal busy-guard (US-047)", () => {
  const entry = { id: 7, amount_cents: 500 };

  it("confirms on Enter and keeps the input enabled while idle", () => {
    const onConfirm = vi.fn();
    const view = render(
      <ReversalForm
        entry={entry}
        busy=""
        note=""
        onNoteChange={vi.fn()}
        onConfirm={onConfirm}
        onCancel={vi.fn()}
      />,
    );
    const input = view.container.querySelector("input");
    expect(input.disabled).toBe(false);

    const event = pressEnter(input);

    expect(event.defaultPrevented).toBe(true); // never submits the payout form
    expect(onConfirm).toHaveBeenCalledTimes(1);
    view.unmount();
  });

  it("disables the input and both buttons while a reversal is in flight", () => {
    const onConfirm = vi.fn();
    const view = render(
      <ReversalForm
        entry={entry}
        busy="reverse"
        note="oops"
        onNoteChange={vi.fn()}
        onConfirm={onConfirm}
        onCancel={vi.fn()}
      />,
    );
    const input = view.container.querySelector("input");
    expect(input.disabled).toBe(true);
    const buttons = [...view.container.querySelectorAll("button")];
    expect(buttons.map((button) => button.disabled)).toEqual([true, true]);

    pressEnter(input);

    expect(onConfirm).not.toHaveBeenCalled(); // no double-POST, no fake 409
    view.unmount();
  });

  it("routes typing through onNoteChange", () => {
    const onNoteChange = vi.fn();
    const view = render(
      <ReversalForm
        entry={entry}
        busy=""
        note=""
        onNoteChange={onNoteChange}
        onConfirm={vi.fn()}
        onCancel={vi.fn()}
      />,
    );

    typeIn(view.container.querySelector("input"), "wrong amount");

    expect(onNoteChange).toHaveBeenCalledWith("wrong amount");
    view.unmount();
  });
});

describe("the render cap (US-044)", () => {
  it("shows the stored cap, including a real 0", async () => {
    expect(shownRenderCap(0)).toBe(0);
    expect(shownRenderCap("3")).toBe(3);
    expect(shownRenderCap(undefined)).toBe(8);
    expect(shownRenderCap("later")).toBe(8);

    vi.stubGlobal("fetch", vi.fn(() => jsonOk({ catalog: {}, render_cap: 0 })));
    const view = render(<Catalog onBuilt={vi.fn()} />);
    await act(async () => {});
    expect(view.container.querySelector(".cap strong").textContent).toBe("0");
    expect(view.container.querySelector("#render-cap").value).toBe("0");
    view.unmount();
  });

  it("falls back to 8 when the catalog carries no cap", async () => {
    vi.stubGlobal("fetch", vi.fn(() => jsonOk({ catalog: {} })));
    const view = render(<Catalog onBuilt={vi.fn()} />);
    await act(async () => {});
    expect(view.container.querySelector(".cap strong").textContent).toBe("8");
    view.unmount();
  });
});
