# Skills

Each skill module exposes a clear, stable function signature and falls back to
deterministic mock data when its live integration is not implemented. This
keeps the pipeline runnable end-to-end and makes swapping in real
integrations a drop-in change.

## `skills/profile_parser.py`

**Public API**

```python
parse_profile(source: str) -> dict
```

**Behavior**

- `""` (empty) → returns the built-in sample profile (`Alex Morgan`).
- `http(s)://...` → returns a deterministic mock profile
  (`_mock_profile`), until a real LinkedIn scraper is added.
- `.pdf` path → extracts text with **PyPDF2** (`_extract_with_pypdf2`), then
  derives fields with regex (`_extract_with_regex`).
- Other file path → read as UTF-8 text, then regex extraction.

**Returned profile keys**

`name`, `email`, `phone`, `headline`, `location`, `skills`,
`experience`, `education`, `source` (plus `raw_text` for file inputs).

**Integration hook**

`TODO: replace with a real LinkedIn scraper integration` in the URL branch.

---

## `skills/job_searcher.py`

**Public API**

```python
search_jobs(profile: dict) -> list[dict]
```

**Behavior**

Ignores the profile and returns a hard-coded list of five sample remote jobs
(`_SAMPLE_JOBS`) so the flow is fully testable offline.

**Job dict keys**

`id`, `title`, `company`, `location`, `url`, `description`,
`skills_required`, `salary`.

**Integration hook**

Replace the body with a real job-board/LinkedIn jobs scraper — the signature
and return shape stay the same.

---

## `skills/job_scorer.py`

**Public API**

```python
score_jobs(profile: dict, jobs: list[dict], llm=None) -> list[dict]
score_jobs_heuristic(profile: dict, jobs: list[dict]) -> list[dict]
```

**Behavior**

- Scores each job 0–100 and annotates each dict with `score` and `rationale`.
- Returns the list **sorted descending** by score.
- When `llm is None`, obtains the provider-agnostic model via
  `core.llm_gateway.get_llm()`, builds `SystemMessage(scorer_prompt.txt)`
  concatenated with `HumanMessage(json of {profile, job})`, and parses the
  response (JSON or `score: N`).
- Provider failures are logged and **re-raised** (never silently downgraded,
  so a surprise provider switch never quietly changes output quality).
- **Heuristic path** — `score_jobs_heuristic()` exists for tests and keyless
  contexts; it performs keyword overlap of `profile.skills` vs
  `job.skills_required`:

```python
ratio = matched / required
score  = round(ratio * 100)
```

- The top `N` (default `3`, set by `graph.nodes.TOP_N`) advance downstream.

---

## `skills/recruiter_finder.py`

**Public API**

```python
async find_recruiters(jobs: list[dict]) -> dict
```

**Behavior**

- Returns a mapping `job_id -> recruiter contact`.
- `_find_with_playwright` currently returns `{}` (stub), so the caller falls
  back to `_mock_recruiter_map`, which maps known companies to deterministic
  contacts and synthesises a generic contact for unknown ones.

**Recruiter dict keys**

`name`, `title`, `email`, `linkedin`.

**Integration hook**

Implement `_find_with_playwright()` to launch a browser and scrape
recruiter/HR info from job or company pages.

---

## `skills/message_drafter.py`

**Public API**

```python
draft_messages(profile: dict, top_jobs: list[dict],
               recruiter_map: dict, llm=None) -> list[dict]
draft_messages_template(profile: dict, top_jobs: list[dict],
                        recruiter_map: dict) -> list[dict]
```

**Behavior**

- When `llm is None`, obtains the provider-agnostic model via
  `core.llm_gateway.get_llm(temperature=0.7)` and sends
  `SystemMessage(drafter_prompt.txt)` + `HumanMessage(json of
  {profile, job, recruiter})` per job.
- Provider failures are logged and **re-raised** (no silent downgrade).
- **Template path** — `draft_messages_template()` exists for tests and keyless
  contexts; it produces a deterministic, professional InMail with candidate
  name, headline, top skills, job title, company, and recruiter name.

**Returned message dict keys**

`job_id`, `job_title`, `company`, `recruiter`, `message`.

---

## Prompt files

| File | Used by | Role |
|------|---------|------|
| `prompts/scorer_prompt.txt` | `job_scorer` | Instructs the LLM to output `{score, rationale}` JSON |
| `prompts/drafter_prompt.txt` | `message_drafter` | Instructs the LLM to write a concise, personalised InMail |
| `prompts/orchestrator_prompt.txt` | (system prompt) | Encodes the agent persona and 7-step workflow |

The orchestrator prompt ships as an authored document encoding the
parse → search → score → find-recruiter → draft → present → approve pipeline
and guardrails; it is kept in `prompts/` for versioning and later use as the
orchestrator's system message.