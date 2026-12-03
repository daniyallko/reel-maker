# AMD TokenLab video pipeline

1. Route new studio projects through the AMD endpoint when an AMD key is configured. Send bearer-authenticated Chat Completions from the backend and use configurable text and vision model IDs. Keep jobs on AMD if a request fails, and report the affected stage.
2. Build a short, sourced story with a strong opening, a sequence of visible changes and a closing payoff. Feed the supplied brief, uploaded text, website capture and available reference images into the shot plan. Give every shot a shared visual direction, its own camera and action, and a line that fits the available speaking time.
3. Generate deterministic Canvas animation shot by shot with bounded concurrency. Reserve the header and caption areas in the renderer, and redraw the specific shots flagged by visual review. Synthesize speech with local Piper and time the edit around measured lines. Use the existing music mix, captions and encoder.
4. Check actual encoded frames and run media QA before publishing. Record the AMD provider and model IDs alongside the result. Bound request size and retries so a failed draft cannot keep consuming credits.
5. Test the request contract, provider isolation and failure paths locally. Verify the AMD account catalog and render a complete live project once a TokenLab key is available. Inspect the actual export for legibility, narration timing and story continuity.

The AMD portal requires an account to view its dashboard. Use your account's model catalog to confirm the configured model IDs. [AMD TokenLab portal](https://notebooks.amd.com/tokenlab)

If AMD reports that the text model is at capacity, a job can switch to `AMD_TOKENLAB_BACKUP_TEXT_MODEL` on the same AMD endpoint. The default backup is `Qwen3.8-27B`. The premiere records only models that successfully contributed.
