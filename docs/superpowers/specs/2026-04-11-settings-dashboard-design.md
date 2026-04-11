# Phanos Settings Dashboard — Design Spec

**Date:** 2026-04-11
**Status:** Approved

## Goal

Give Phanos a full control-panel settings page at `/#/settings` where every user-tweakable parameter lives in one place: chat model (multi-provider), generation params, system prompt, agent behavior, browser sub-agent, MCP server toggles, API keys, and profile presets. Changes take effect immediately (no server restart).

## Non-Goals

- Per-session overrides (all settings are global)
- Multi-user / auth (single local user)
- A visual prompt builder or template library
- Billing / usage tracking

## Architecture

### Backend

A new module `src/phanos/settings.py` owns a `Settings` dataclass and read/write to `data/settings.json`. On server start, settings load from disk with fallback to defaults from `config.py` (which stays as the default-values source only). All runtime code reads from the live `Settings` singleton rather than importing constants directly.

A new `src/phanos/providers/` package introduces a thin `LLMProvider` protocol with four implementations:

- **OpenAI-compatible** (`openai_compat.py`) — handles OpenAI and Ollama (both use `AsyncOpenAI`, differ only in base_url and key)
- **Anthropic** (`anthropic.py`) — uses the `anthropic` SDK, translates OpenAI-format tool calls ↔ Anthropic `tool_use` blocks, hoists the system message out of the messages array
- **Gemini** (`gemini.py`) — uses `google-genai`, translates to/from Gemini's function-calling format

Message history stays in OpenAI format internally; providers translate at the edges. `chat.py` holds a `provider` attribute and swaps in a fresh instance when settings change.

**Rejected:** LiteLLM. One-line provider abstraction, but heavy dep; three thin SDK adapters (~200 LOC) are tractable and stay vanilla-Python-aligned with the project's preferences.

### Frontend

A new `/#/settings` route renders `SettingsPage.tsx`: a two-column layout with a sidebar nav on the left, scrollable section cards on the right, and a sticky top bar with Reset / Save. Each section is its own component under `frontend/src/components/settings/sections/`. Reusable field primitives (slider, number, select, toggle, secret, textarea) live under `settings/fields/`.

## Data Model

`data/settings.json`:

```json
{
  "chat": {
    "provider": "ollama",
    "model": "gemma4:26b",
    "custom_model": "",
    "temperature": 0.7,
    "top_p": 1.0,
    "max_tokens": 4096,
    "num_ctx": 32768,
    "system_prompt": "...",
    "thinking_enabled": true
  },
  "agent": {
    "max_tool_iterations": 10,
    "compaction_threshold": 0.75
  },
  "browser": {
    "provider": "openai",
    "model": "gpt-4o",
    "headless": true,
    "max_actions_per_step": 4,
    "max_steps": 25
  },
  "mcp": {
    "enabled": ["filesystem", "fetch", "memory", "time", "github", "git"]
  },
  "api_keys": {
    "openai": "sk-...",
    "anthropic": "sk-ant-...",
    "gemini": "...",
    "ollama_url": "http://localhost:11434/v1"
  },
  "active_preset": "default"
}
```

Defaults in `config.py` (slimmed down) provide fallback values for any field missing from the JSON file. Load merges defaults ← disk.

## API Endpoints

All under the existing FastAPI app in `src/phanos/web/app.py`:

- `GET /api/settings` — returns current settings. API keys are masked: `{"openai": {"set": true, "preview": "sk-•••••abcd"}, ...}`
- `POST /api/settings` — accepts a partial patch, validates, writes to disk, notifies subscribers. Returns the new state (still masked).
- `GET /api/models/ollama` — proxies `GET {ollama_url}/api/tags`, returns `[{name, size, modified}, ...]`. Errors return empty list + `error` field.
- `GET /api/mcp/servers` — lists servers from `mcp_servers.json` with `{name, enabled, running, last_error}`.
- `POST /api/settings/test-connection` — body: `{provider: "openai" | "anthropic" | "gemini" | "ollama"}`. Performs a minimal "list models" or ping call with the current key/URL. Returns `{ok, error?}`.

## Hot Reload

- **Chat params + system prompt** — picked up on the next `chat.send()` call (chat reads from the live `Settings` singleton each turn)
- **Chat provider change** — next `chat.send()` swaps in a fresh provider instance
- **MCP enabled list** — the MCP manager cleanly shuts down removed servers and starts added ones on save. Running chat sessions see the new tool list on their next delegation.
- **API keys** — re-read on next provider instantiation
- **Ollama URL** — triggers provider recreation for Ollama-backed chats

The `Settings` singleton exposes a simple pub/sub (`on_change(callback)`) so the MCP manager and provider factory can react.

## Frontend Layout

```
┌──────────────────────────────────────────────────────────┐
│  ← Back   ⚙ Settings                    [Reset] [Save]   │
├──────────────┬───────────────────────────────────────────┤
│  Chat Model  │  ┌─ Chat Model ─────────────────────┐     │
│  Generation  │  │ Preset: [Default][Fast][Quality] │     │
│  System      │  │ Provider: [Ollama ▾]             │     │
│  Agent       │  │ Model:    [gemma4:26b ▾] 🔄      │     │
│  Browser     │  │ Custom model: [__________]       │     │
│  MCP Servers │  └──────────────────────────────────┘     │
│  API Keys    │  ┌─ Generation ─────────────────────┐     │
│  Presets     │  │ Temperature     [━━●━━] 0.7      │     │
│              │  │ Top-p           [━━━●━] 1.0      │     │
│              │  │ Max tokens      [4096]           │     │
│              │  │ Context window  [32768]          │     │
│              │  └──────────────────────────────────┘     │
│              │  ...                                      │
└──────────────┴───────────────────────────────────────────┘
```

### UX Principles

- **Sticky save bar with dirty detection** — Save button disabled until any field changes; "unsaved changes" badge; `beforeunload` confirm on nav away.
- **Sidebar anchor navigation** — click a section → smooth scroll. `IntersectionObserver` highlights the section currently in view.
- **Inline help text** beneath every field explaining the *why* (e.g., "Higher temperature = more creative, less focused").
- **Masked secrets** — API keys render as `sk-•••••abcd` with click-to-reveal and "Clear" button.
- **Provider-aware model dropdown** — switching provider updates the model list. Ollama list is fetched from `/api/models/ollama`; others are a curated static list plus a free-form "custom model ID" field.
- **Field types matched to data** — sliders (with numeric display) for floats; number inputs for ints; textareas for prompts; toggles for bools; checkbox grid for MCP servers.
- **Test connection buttons** inline per provider — green check on success, red error on failure.
- **Presets section** — chips: Default / Fast (Ollama) / Quality (Claude Opus) / Cheap (gpt-4o-mini). Clicking a preset populates fields; still requires Save to commit.

## Component Breakdown

### Backend — new files

- `src/phanos/settings.py` — `Settings` dataclass, load/save, pub/sub
- `src/phanos/providers/__init__.py` — `LLMProvider` protocol + factory
- `src/phanos/providers/openai_compat.py` — OpenAI + Ollama
- `src/phanos/providers/anthropic_provider.py` — Anthropic adapter
- `src/phanos/providers/gemini_provider.py` — Gemini adapter
- `tests/test_settings.py` — load/save/defaults/merge tests
- `tests/test_providers.py` — per-provider message translation with mocked HTTP

### Backend — modified

- `src/phanos/chat.py` — reads from `settings.chat`, uses provider factory
- `src/phanos/browser_agent.py` — reads from `settings.browser`
- `src/phanos/web/app.py` — new settings endpoints, MCP enable/disable wiring
- `src/phanos/config.py` — slimmed to default values only

### Frontend — new files

- `frontend/src/components/settings/SettingsPage.tsx` — page shell, sidebar, sticky save bar, `useSettings` integration
- `frontend/src/components/settings/sections/ChatModelSection.tsx`
- `frontend/src/components/settings/sections/GenerationSection.tsx`
- `frontend/src/components/settings/sections/SystemPromptSection.tsx`
- `frontend/src/components/settings/sections/AgentSection.tsx`
- `frontend/src/components/settings/sections/BrowserSection.tsx`
- `frontend/src/components/settings/sections/McpSection.tsx`
- `frontend/src/components/settings/sections/ApiKeysSection.tsx`
- `frontend/src/components/settings/sections/PresetsSection.tsx`
- `frontend/src/components/settings/fields/SliderField.tsx`
- `frontend/src/components/settings/fields/NumberField.tsx`
- `frontend/src/components/settings/fields/SelectField.tsx`
- `frontend/src/components/settings/fields/TextField.tsx`
- `frontend/src/components/settings/fields/TextareaField.tsx`
- `frontend/src/components/settings/fields/ToggleField.tsx`
- `frontend/src/components/settings/fields/SecretField.tsx`
- `frontend/src/hooks/useSettings.ts`
- shadcn primitives not yet installed: `ui/slider.tsx`, `ui/input.tsx`, `ui/textarea.tsx`, `ui/switch.tsx`, `ui/select.tsx`

### Frontend — modified

- `frontend/src/App.tsx` — add `#/settings` route
- `frontend/src/components/chat/ChatView.tsx` — gear icon in header → `window.location.hash = "#/settings"`

## Error Handling

- Invalid settings (bad JSON, out-of-range values) → `POST /api/settings` returns 400 with `{field, message}`; current settings unchanged.
- Missing API key for the selected chat provider → save allowed; next chat message returns an inline error "OpenAI key not set — open Settings".
- Ollama unreachable for model discovery → `/api/models/ollama` returns `{models: [], error: "..."}`; UI shows "Can't reach Ollama at {url}".
- MCP server fails to start after enable → the manager rolls back just that server and reports the error over the existing WS channel; other servers keep running.
- Provider test-connection failure → structured error back to UI, rendered inline near the test button.

## Testing

- **Unit:** `test_settings.py` covers load/save, default merging, invalid-JSON recovery, pub/sub notification.
- **Unit:** `test_providers.py` mocks HTTP and checks message/tool translation for each provider (esp. Anthropic system hoisting and Gemini function-calling shape).
- **Manual end-to-end:**
  1. Start server, open `/#/settings`, verify all fields populated from defaults
  2. Switch provider Ollama → OpenAI, save, send a chat message, verify it used OpenAI
  3. Disable `github` MCP, save, verify the coordinator no longer lists it as an available tool category
  4. Change temperature mid-session, verify the next response reflects the new value
  5. Enter a bad API key, click "Test Connection", verify inline error
