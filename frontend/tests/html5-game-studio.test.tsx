import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Html5GamePlayer } from "@/components/html5-game-player";
import { OriginalGameStudio } from "@/components/original-game-studio";
import type { OriginalGame } from "@/lib/original-game";

const { gameRequestMock, MockGameRequestError } = vi.hoisted(() => ({
  gameRequestMock: vi.fn(),
  MockGameRequestError: class extends Error {
    status: number;
    constructor(message: string, status = 400) {
      super(message);
      this.status = status;
    }
  },
}));
vi.mock("@/lib/mini-game", () => ({
  gameRequest: (...args: unknown[]) => gameRequestMock(...args),
  GameRequestError: MockGameRequestError,
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("draft=aaaaaaaaaaaaaaaaaaaaaa"),
}));

const SAMPLE_GAME: OriginalGame = {
  version: 3,
  kind: "original",
  build_id: "bbbbbbbbbbbbbbbbbbbbbb",
  title: "Solar Glider",
  premise: "Ride thermal columns across broken cloud temples.",
  objective: "Collect 5 sun shards.",
  genre: "platformer",
  controls: [{ label: "Glide", keys: "WASD / Arrows" }, { label: "Boost", keys: "Space" }],
  html: "<!doctype html><html><body><canvas></canvas><script>window.addEventListener('message',()=>{});</script></body></html>",
  thumbnail_url: "data:image/jpeg;base64,AAAA",
  qa_summary: {
    verified_frames: 4,
    console_errors: 0,
    canvas_changed: true,
    critic_scores: { visual_craft: 9, readability: 9, hud_and_ui: 8, gameplay_dynamism: 9, prompt_fidelity: 9 },
    repair_rounds: 0,
  },
  sound: true,
  music_volume: 65,
};

describe("Html5GamePlayer and Edit with AI studio", () => {
  beforeEach(() => gameRequestMock.mockReset());

  it("renders sandboxed iframe, notifies ready, and dispatches mute postMessage", () => {
    const onFrame = vi.fn();
    render(<Html5GamePlayer game={SAMPLE_GAME} onFrame={onFrame} />);
    const frame = screen.getByTitle("Solar Glider") as HTMLIFrameElement;
    expect(frame.getAttribute("sandbox")).toBe("allow-scripts");
    expect(frame.getAttribute("srcDoc") ?? frame.getAttribute("srcdoc")).toContain("<canvas>");
    fireEvent.load(frame);
    expect(onFrame).toHaveBeenCalledWith(true);

    const postSpy = vi.fn();
    const focusSpy = vi.fn();
    Object.defineProperty(frame, "contentWindow", { value: { postMessage: postSpy, focus: focusSpy }, configurable: true });
    const domFocusSpy = vi.spyOn(frame, "focus");
    // Clicking directly inside cross-origin iframe blurs parent window with activeElement === iframe
    Object.defineProperty(document, "activeElement", { value: frame, configurable: true });
    fireEvent(window, new Event("blur"));
    expect(screen.queryByRole("button", { name: "Click or press inside to focus controls" })).not.toBeInTheDocument();
    delete (document as { activeElement?: unknown }).activeElement;

    fireEvent.click(screen.getByRole("button", { name: "Mute sound" }));
    expect(postSpy).toHaveBeenCalledWith({ type: "STUDIO_MUTE", muted: true }, "*");
    expect(domFocusSpy).toHaveBeenCalled();

    // Restart mounts a fresh iframe; when focused before restart, onLoad refocuses the new iframe automatically
    fireEvent.click(screen.getByRole("button", { name: "Restart" }));
    const restartedFrame = screen.getByTitle("Solar Glider") as HTMLIFrameElement;
    const restartWindowFocusSpy = vi.fn();
    Object.defineProperty(restartedFrame, "contentWindow", {
      value: { postMessage: vi.fn(), focus: restartWindowFocusSpy },
      configurable: true,
    });
    const restartFocusSpy = vi.spyOn(restartedFrame, "focus");
    fireEvent.load(restartedFrame);
    expect(restartFocusSpy).toHaveBeenCalled();
    expect(restartWindowFocusSpy).toHaveBeenCalled();
  });

  it("retries AI revision polling on transient 502 error instead of dropping the job", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      gameRequestMock
        .mockResolvedValueOnce({ id: "aaaaaaaaaaaaaaaaaaaaaa", revision: 1, current: 1, history: [{ revision: 1, created: 1 }], game: SAMPLE_GAME })
        .mockResolvedValueOnce({ id: "revbuildid333333333333" })
        .mockRejectedValueOnce(new MockGameRequestError("Gateway timeout", 502))
        .mockResolvedValueOnce({ status: "complete", attempt: 1, error: null, events: [], draft: "aaaaaaaaaaaaaaaaaaaaaa" })
        .mockResolvedValueOnce({ id: "aaaaaaaaaaaaaaaaaaaaaa", revision: 2, current: 2, history: [{ revision: 2, created: 2 }, { revision: 1, created: 1 }], game: { ...SAMPLE_GAME, title: "Solar Glider Rev2" } });

      render(<OriginalGameStudio />);
      await vi.waitFor(() => expect(screen.getByRole("heading", { name: "Solar Glider" })).toBeInTheDocument());
      fireEvent.click(screen.getByRole("button", { name: "Edit with AI" }));
      fireEvent.change(screen.getByLabelText("Describe improvements"), { target: { value: "Keep polling on 502." } });
      fireEvent.click(screen.getByRole("button", { name: "Build revision" }));

      await vi.waitFor(() => expect(gameRequestMock).toHaveBeenCalledTimes(3));
      await vi.advanceTimersByTimeAsync(3600);
      await vi.waitFor(() => expect(screen.getByRole("heading", { name: "Solar Glider Rev2" })).toBeInTheDocument());
    } finally {
      vi.useRealTimers();
    }
  });

  it("submits Edit with AI prompt and polls build revision cleanly", async () => {
    gameRequestMock
      .mockResolvedValueOnce({ id: "aaaaaaaaaaaaaaaaaaaaaa", revision: 1, current: 1, history: [{ revision: 1, created: 1 }], game: SAMPLE_GAME })
      .mockResolvedValueOnce({ id: "revbuildid222222222222" })
      .mockResolvedValueOnce({ status: "complete", attempt: 1, error: null, events: [{ sequence: 1, timestamp: 1, stage: "playtest", kind: "result", text: "Passed" }], draft: "aaaaaaaaaaaaaaaaaaaaaa" })
      .mockResolvedValueOnce({ id: "aaaaaaaaaaaaaaaaaaaaaa", revision: 2, current: 2, history: [{ revision: 2, created: 2 }, { revision: 1, created: 1 }], game: { ...SAMPLE_GAME, title: "Solar Glider II" } });

    render(<OriginalGameStudio />);
    await screen.findByRole("heading", { name: "Solar Glider" });
    fireEvent.click(screen.getByRole("button", { name: "Edit with AI" }));
    fireEvent.change(screen.getByLabelText("Describe improvements"), { target: { value: "Add wind gusts and boss totem." } });
    fireEvent.click(screen.getByRole("button", { name: "Build revision" }));

    await waitFor(() => expect(gameRequestMock).toHaveBeenCalledWith(
      "original/drafts/aaaaaaaaaaaaaaaaaaaaaa/revise",
      expect.objectContaining({ base_revision: 1, instructions: "Add wind gusts and boss totem." }),
    ));
    await screen.findByRole("heading", { name: "Solar Glider II" });
  });
});
