# Config Patterns

Complete config examples for common recon use cases. Copy one into a file of your own, adapt it, and create the mission from it: `recon init <mission> -c <file>` (after a later edit, add `--replace`). recon keeps its copy as the mission's config and reads that.

## Contents

- [Files on Disk](#files-on-disk)
- [Code Mining (Multi-Repo)](#code-mining-multi-repo)
- [Code Mining (Single Repo)](#code-mining-single-repo)
- [Forensic Code Analysis with code-maat](#forensic-code-analysis-with-code-maat)
- [Content Tracking (Scheduled)](#content-tracking-scheduled)
- [Release Monitoring](#release-monitoring)
- [RSS / Blog Tracking](#rss--blog-tracking)
- [Dependency Audits](#dependency-audits)
- [Doc Site Survey](#doc-site-survey)
- [Issue Triage Across Repos](#issue-triage-across-repos)
- [Modern Search APIs (POST body)](#modern-search-apis-post-body)
- [MCP Results Captured by a Hook](#mcp-results-captured-by-a-hook)

## Files on Disk

A `local` source is a directory, not a file reader: a `cli` collector reads a file by running a command there, and recon parses its stdout a line at a time. A line that is a JSON object is that record; any other line is `{line_number, line}`, a CSV header included. recon parses no CSV and no JSON document spread over lines, and ships no converter for either: convert in the command, one JSON object a line.

```yaml
catalog:
  - name: data
    type: local
    url: data          # a directory, relative to the project root

collectors:
  - name: people       # JSON lines
    type: cli
    source: data
    run: cat people.jsonl
    changes: {key: [id]}
  - name: teams        # CSV, a record a row keyed by the header
    type: cli
    source: data
    run: >-
      python3 -c "import csv, json, sys;
      [print(json.dumps(row)) for row in csv.DictReader(open('teams.csv'))]"
  - name: repos        # one JSON array, a record an item
    type: cli
    source: data
    run: >-
      python3 -c "import json;
      [print(json.dumps(r)) for r in json.load(open('repos.json'))]"
```

```
recon query team "SELECT p.name, t.lead FROM people p JOIN teams t USING (team)" --json
```

Run again, each survey writes a whole new archive: the latest holds no duplicates, and `--archive <id>` reads an earlier one. `people_changes` holds what changed, by `id`: on the mission's first survey every record is an `insert`; with `changes:` added to a mission that has archives already, the next survey writes one `rebaselined` row and nothing else, and changes are told from the survey after it. A file a record names is read through `$markitdown` (`-r normalize-spec`): a text or markdown file as its own text, a PDF, DOCX or XLSX file as markdown; `recon --skill`, Files on disk, has the mission for a folder of notes, a record a file. A `file` source is for `tail` alone (`-r streaming`).

## Code Mining (Multi-Repo)

Fan-out across multiple repositories. Each collector runs against every catalog source of a kind it uses (`local`, for `cli`). Give `rg` an explicit path (`.`): with none it reads stdin, which is empty under recon, so it finds nothing.

```yaml
catalog:
  - name: tokio
    type: local
    url: /Users/dev/oss/tokio
  - name: tower
    type: local
    url: /Users/dev/oss/tower
  - name: hyper
    type: local
    url: /Users/dev/oss/hyper
  - name: axum
    type: local
    url: /Users/dev/oss/axum

collectors:
  - name: scars
    type: cli
    run: "rg --json -C3 'note that|SAFETY|INVARIANT|must not|never|critical|be careful' --type rust ."
    normalize:
      kind: type                       # rg --json also prints begin, context, end and summary lines
      file: "data.path.text"
      line: "data.line_number"
      content: "data.lines.text"

  - name: oscillations
    type: cli
    run: "git log --oneline --all --grep=revert -n 50"

  - name: signatures
    type: cli
    run: "rg --json 'pub (fn|struct|trait|enum|type)' --type rust ."
    normalize:
      kind: type
      file: "data.path.text"
      line: "data.line_number"
      content: "data.lines.text"

  - name: unsafe-census
    type: cli
    run: "rg --count-matches 'unsafe' --type rust ."   # text: <file>:<count> per line
```

**Produces:** tables `scars-tokio`, `scars-tower`, `signatures-tokio`, etc.

**Query example:**
```sql
SELECT file, line, content FROM scars_tokio
WHERE kind = 'match' AND content LIKE '%SAFETY%'
```

---

## Code Mining (Single Repo)

Pin to a specific source when working with one repository.

```yaml
catalog:
  - name: project
    type: local
    url: /Users/dev/my-project

collectors:
  - name: todos
    type: cli
    source: project
    run: "rg --json 'TODO|FIXME|HACK|XXX' --type-add 'src:*.{rs,py,ts}' --type src ."
    normalize:
      kind: type
      file: "data.path.text"
      line: "data.line_number"
      content: "data.lines.text"

  - name: recent-changes
    type: cli
    source: project
    run: "git log --format='{\"hash\":\"%H\",\"author\":\"%an\",\"date\":\"%aI\",\"subject\":\"%s\"}' -n 100"

  - name: issues
    type: cli
    run: "gh issue list --repo owner/repo --json title,body,labels,state --limit 50 --jq '.[]'"
    normalize:
      title: title
      body: body
      labels: "labels.*.name"
      state: state
```

---

## Forensic Code Analysis with code-maat

[code-maat](https://github.com/adamtornhill/code-maat) is Adam Tornhill's git-history analysis tool from *Your Code as a Crime Scene*. It surfaces hotspots (files changed most often), temporal coupling (files that change together), code age (time since last modification), knowledge distribution, and effort by author. These forensic signals are things static analyzers miss — they live in the history, not the code.

code-maat emits CSV. Recon consumes JSONL. A small python pipeline bridges the two. Each collector generates a per-run logfile, runs one analysis, and pipes the CSV through `csv.DictReader` → `json.dumps`.

**Install:** download the standalone jar from the code-maat release page and put a `maat` script on `PATH` that runs `java -jar <path to the jar> "$@"` (the command runs in `/bin/sh`, so a shell alias does not reach it).

**Pattern:**

```yaml
catalog:
  - name: tokio
    type: local
    url: /Users/dev/oss/tokio
  - name: hyper
    type: local
    url: /Users/dev/oss/hyper

collectors:
  # Hotspots — files with the most revisions (candidates for refactoring)
  - name: hotspots
    type: cli
    run: |
      LOG=$(mktemp)
      git log --all --numstat --date=short --pretty=format:'--%h--%ad--%aN' --no-renames > "$LOG"
      maat -l "$LOG" -c git2 -a revisions | \
        python3 -c "import csv,json,sys; [print(json.dumps(r)) for r in csv.DictReader(sys.stdin)]"
      rm -f "$LOG"

  # Temporal coupling — files that tend to change in the same commit
  - name: coupling
    type: cli
    run: |
      LOG=$(mktemp)
      git log --all --numstat --date=short --pretty=format:'--%h--%ad--%aN' --no-renames > "$LOG"
      maat -l "$LOG" -c git2 -a coupling | \
        python3 -c "import csv,json,sys; [print(json.dumps(r)) for r in csv.DictReader(sys.stdin)]"
      rm -f "$LOG"

  # Code age — days since last modification (identifies stable vs churning code)
  - name: age
    type: cli
    run: |
      LOG=$(mktemp)
      git log --all --numstat --date=short --pretty=format:'--%h--%ad--%aN' --no-renames > "$LOG"
      maat -l "$LOG" -c git2 -a age | \
        python3 -c "import csv,json,sys; [print(json.dumps(r)) for r in csv.DictReader(sys.stdin)]"
      rm -f "$LOG"

  # Entity effort — who contributed what, as a percentage per file
  - name: entity-effort
    type: cli
    run: |
      LOG=$(mktemp)
      git log --all --numstat --date=short --pretty=format:'--%h--%ad--%aN' --no-renames > "$LOG"
      maat -l "$LOG" -c git2 -a entity-effort | \
        python3 -c "import csv,json,sys; [print(json.dumps(r)) for r in csv.DictReader(sys.stdin)]"
      rm -f "$LOG"
```

**Query examples:**

```sql
-- Top 20 hotspots across tokio
SELECT entity, "n-revs" AS revisions
FROM hotspots_tokio
ORDER BY CAST("n-revs" AS INTEGER) DESC
LIMIT 20;
```

```sql
-- Strongly-coupled file pairs in hyper (high coupling degree + enough shared commits)
SELECT entity, coupled, degree, "average-revs"
FROM coupling_hyper
WHERE CAST(degree AS INTEGER) > 50
  AND CAST("average-revs" AS INTEGER) > 10
ORDER BY CAST(degree AS INTEGER) DESC;
```

```sql
-- Cross-repo hotspot comparison
SELECT 'tokio' AS repo, entity, "n-revs" FROM hotspots_tokio
UNION ALL
SELECT 'hyper', entity, "n-revs" FROM hotspots_hyper
ORDER BY CAST("n-revs" AS INTEGER) DESC
LIMIT 30;
```

**Available analyses** (pass to `-a`):

| Analysis | Reveals |
|----------|---------|
| `revisions` | Hotspots — files with highest change frequency |
| `coupling` | Temporal coupling — files that change together |
| `age` | Days since last modification per file |
| `entity-effort` | Author contribution percentage per file |
| `main-dev` | Primary contributor per file |
| `entity-ownership` | Added lines by author per file |
| `communication` | Developer communication needs from shared files |
| `abs-churn` | Absolute code churn per date |
| `author-churn` | Churn grouped by author |

**Why this is useful:** static analysis finds bugs and code smells in a single snapshot. code-maat finds the *social* and *historical* signals — where complexity has accumulated, what changes in lockstep, which modules are owned by one person, where knowledge silos have formed. These inform architectural decisions that static tools can't see.

---

## Content Tracking (Scheduled)

Monitor content sources on a recurring schedule. Two phases: set up the config once, then schedule the survey.

### Phase 1: Setup (one-time)

Write the mission, then `recon init arxiv-weekly -c <file>` and plan it with `recon survey arxiv-weekly --dry-run`:

```yaml
catalog:
  - name: arxiv
    type: api
    url: https://export.arxiv.org/api

  - name: semantic-scholar
    type: api
    url: https://api.semanticscholar.org/graph/v1
    auth: { header: x-api-key, token: env:S2_API_KEY }
    rate_limit: { rps: 0.33, burst: 1 }

collectors:
  - name: arxiv-new
    type: api
    source: arxiv
    endpoint: /query
    params:
      search_query: "cat:cs.AI AND abs:collaborative+intelligence"
      sortBy: submittedDate
      sortOrder: descending
      max_results: "30"
    response_format: xml
    extract: "feed.entry"
    normalize:
      title: title
      abstract: summary
      authors: "author.*.name"
      published: published
      source_id: id

  - name: s2-citations
    type: api
    source: semantic-scholar
    endpoint: /paper/search
    params:
      query: "collaborative intelligence human-AI"
      limit: "20"
      fields: "title,abstract,year,authors,citationCount,openAccessPdf"
      sort: "citationCount:desc"
    extract: "data"
    normalize:
      title: title
      abstract: abstract
      authors: "authors.*.name"
      year: year
      citations: citationCount
      pdf_url: "openAccessPdf.url"
```

### Phase 2: Schedule (recurring)

Run the survey on a schedule, for example from cron every Monday at 09:00:

```
0 9 * * 1 cd /path/to/project && recon survey arxiv-weekly --json
```

Each run adds one archive. To report what changed, compare the latest archive with the one before it (`recon status arxiv-weekly` lists them).

The config never changes — only the archives accumulate.

**What is new since an earlier archive** (its id from `recon status arxiv-weekly`), named as the baseline:
```
recon query arxiv-weekly "SELECT title, published FROM arxiv_new EXCEPT SELECT title, published FROM baseline.arxiv_new" --baseline <archive id> --json
```

---

## Release Monitoring

Track GitHub releases (or PyPI / crates.io / npm) for a set of dependencies. Recurring survey — diff across archives to surface new versions.

```yaml
catalog:
  - name: github
    type: api
    url: https://api.github.com
    auth:
      header: Authorization
      token: env:GITHUB_TOKEN
      prefix: "Bearer "
    rate_limit: { rps: 1, burst: 2 }
    user_agent: "release-monitor/1 (mailto:you@example.org)"

collectors:
  - name: tokio-releases
    type: api
    source: github
    endpoint: /repos/tokio-rs/tokio/releases
    params:
      per_page: "10"
    normalize:
      tag: tag_name
      name: name
      published: published_at
      author: "author.login"
      prerelease: prerelease
      url: html_url

  - name: serde-releases
    type: api
    source: github
    endpoint: /repos/serde-rs/serde/releases
    params:
      per_page: "10"
    normalize:
      tag: tag_name
      published: published_at
      author: "author.login"
      url: html_url
```

**PyPI variant** — PyPI's JSON API is an `api` collector with no auth:

```yaml
catalog:
  - name: pypi
    type: api
    url: https://pypi.org/pypi

collectors:
  - name: pydantic-releases
    type: api
    source: pypi
    endpoint: /pydantic/json
    extract: "releases"
    # releases is one object keyed by version, so this is one record whose columns are
    # the versions; probe it before writing a normalize spec.
```

---

## RSS / Blog Tracking

Track a set of blogs or RSS feeds with an api collector that reads each answer as a document (`response_format: document`): one uniform record a page (`url`, `title`, `content`, `content_type`), its `content` the page as markdown.

```yaml
catalog:
  - name: overreacted
    type: api
    url: https://overreacted.io
    rate_limit: { rps: 1, burst: 1 }

  - name: simonwillison
    type: api
    url: https://simonwillison.net
    rate_limit: { rps: 1, burst: 1 }

collectors:
  # Fetch the index page for each blog
  - name: index
    type: api
    endpoint: /
    response_format: document
    # no source: → fans out across both blogs
```

**Produces:** tables `index-overreacted`, `index-simonwillison`, each with the markdown-converted homepage. Claude extracts post titles and dates from the `content` field by querying them.

For actual RSS/Atom feeds, treat them as `response_format: xml` API collectors and use `extract: "rss.channel.item"` or `extract: "feed.entry"`.

---

## Dependency Audits

Inspect installed dependencies across a codebase using native package manager CLIs. Pins to a single local source.

```yaml
catalog:
  - name: project
    type: local
    url: /Users/dev/my-project

collectors:
  - name: cargo-tree
    type: cli
    source: project
    run: "cargo tree --format '{p} {f}' --prefix none"
    # text output — one line per dependency

  - name: npm-outdated
    type: cli
    source: project
    run: "npm outdated --json | jq -c 'to_entries[] | {package: .key} + .value'"
    # npm prints one indented object keyed by package; jq makes one line per package
    # (the pipeline's exit is jq's, so npm's exit 1 for "updates exist" does not fail it)

  - name: uv-tree
    type: cli
    source: project
    run: "uv tree --depth 1"

  - name: python-audit
    type: cli
    source: project
    run: "uv run pip-audit --format=json | jq -c '.dependencies[]'"
    # one line per dependency: {name, version, vulns: [...]}
```

**Query example:**
```sql
SELECT name, version, vulns FROM python_audit WHERE len(vulns) > 0
```

---

## Doc Site Survey

Scrape a documentation site section by section, each page read as a document. Useful for building a structured index of a docs tree.

```yaml
catalog:
  - name: svelte-docs
    type: api
    url: https://svelte.dev
    rate_limit: { rps: 1, burst: 1 }

collectors:
  - name: docs-intro
    type: api
    source: svelte-docs
    endpoint: /docs/svelte/overview
    response_format: document

  - name: docs-runes
    type: api
    source: svelte-docs
    endpoint: /docs/svelte/what-are-runes
    response_format: document

  - name: docs-state
    type: api
    source: svelte-docs
    endpoint: /docs/svelte/$state
    response_format: document

  # ...one collector per docs page to fetch
```

Each collector produces one record per page with markdown content. Claude can then SQL-query for specific topics or diff across time to catch doc changes.

For dozens of pages, generate the collectors from a sitemap with a script: each page is one collector.

---

## Issue Triage Across Repos

Pull open issues from multiple GitHub repos for triage review. Uses `gh` CLI via the cli collector — inherits the user's gh auth automatically. `gh --json` prints one JSON array, which a `cli` collector would keep as a single `{line_number, line}` record; `--jq '.[]'` prints one object per line, one record each.

```yaml
catalog:
  - name: repo-a
    type: local
    url: /tmp                 # cwd is irrelevant here; gh uses its own auth

collectors:
  - name: issues-tokio
    type: cli
    source: repo-a
    run: "gh issue list --repo tokio-rs/tokio --state open --json number,title,labels,createdAt,author --limit 50 --jq '.[]'"
    normalize:
      number: number
      title: title
      labels: "labels.*.name"
      created: createdAt
      author: "author.login"

  - name: issues-axum
    type: cli
    source: repo-a
    run: "gh issue list --repo tokio-rs/axum --state open --json number,title,labels,createdAt,author --limit 50 --jq '.[]'"
    normalize:
      number: number
      title: title
      labels: "labels.*.name"
      created: createdAt
      author: "author.login"

  - name: prs-review-requested
    type: cli
    source: repo-a
    run: "gh search prs --review-requested=@me --state=open --json number,title,repository,url --limit 30 --jq '.[]'"
    normalize:
      number: number
      title: title
      repo: "repository.nameWithOwner"
      url: url
```

**Cross-repo query:**
```sql
SELECT 'tokio' AS repo, title FROM issues_tokio WHERE 'bug' = ANY(labels)
UNION ALL
SELECT 'axum', title FROM issues_axum WHERE 'bug' = ANY(labels)
```

---

## Modern Search APIs (POST body)

Exa, Firecrawl, Serper, Tavily, Perplexity, Linkup, and most modern search APIs take a POST with a JSON body instead of GET + query-string. Recon supports this via `method: POST` + `body:` on the collector, and `auth.prefix:` on the source (for `Authorization: Bearer $KEY` style auth).

**Keep configs as templates.** Put the changing values in `vars:` and reference them as `{placeholder}` in `body:` string values (or in `endpoint:`). The substitution is recursive through dicts and lists; non-string values (ints, bools) pass through literally. This means swapping a search term is a one-line edit — no regeneration of the whole YAML, no LLM in the loop for a mechanical operation. **An unresolved `{foo}` is a plan problem** (`unresolved`, exit 3) naming the placeholder, so a forgotten `vars:` entry fails before any request is sent. `vars:` are sent nowhere else; `params:` are the query string, sent as written.

### Exa — neural and keyword search

```yaml
catalog:
  - name: exa
    type: api
    url: https://api.exa.ai
    auth: { header: x-api-key, token: env:EXA_API_KEY }
    rate_limit: { rps: 1, burst: 2 }

collectors:
  - name: exa-neural
    type: api
    source: exa
    endpoint: /search
    method: POST
    vars:
      topic: "transformer attention mechanism survey"
      category: "research paper"
    body:
      query: "{topic}"
      numResults: 15
      type: "neural"
      category: "{category}"
      contents:
        text: true
        summary: true
    extract: "results"
    normalize:
      title: title
      url: url
      text: "text"
      summary: summary
      score: score
      published: publishedDate
```

**Query example:**
```sql
SELECT title, url, score FROM exa_neural WHERE score > 0.7 ORDER BY score DESC
```

### Firecrawl — scrape a URL to markdown

```yaml
catalog:
  - name: firecrawl
    type: api
    url: https://api.firecrawl.dev
    auth:
      header: Authorization
      token: env:FIRECRAWL_API_KEY
      prefix: "Bearer "
    rate_limit: { rps: 1, burst: 2 }

collectors:
  - name: scrape
    type: api
    source: firecrawl
    endpoint: /v1/scrape
    method: POST
    vars:
      target_url: "https://example.com/article"
    body:
      url: "{target_url}"
      formats: ["markdown", "links"]
      onlyMainContent: true
    extract: "data"                  # wraps result in {success, data: {...}}
    normalize:
      markdown: markdown
      title: "metadata.title"
      description: "metadata.description"
      source_url: "metadata.sourceURL"
      status_code: "metadata.statusCode"
```

**Note:** Firecrawl's async `/crawl` endpoint (submit → poll → retrieve) is not a good fit for recon's one-shot model. Use `/v1/scrape` (sync) for single-URL scrapes, or shell out to the Firecrawl SDK via a `cli` collector for multi-URL crawls.

### Tavily — LLM-optimized search

```yaml
catalog:
  - name: tavily
    type: api
    url: https://api.tavily.com
    auth:
      header: Authorization
      token: env:TAVILY_API_KEY
      prefix: "Bearer "
    rate_limit: { rps: 2, burst: 5 }

collectors:
  - name: tavily-search
    type: api
    source: tavily
    endpoint: /search
    method: POST
    vars:
      topic: "recent advances in state-space models"
    body:
      query: "{topic}"
      search_depth: "advanced"
      max_results: 10
      include_raw_content: true
    extract: "results"
    normalize:
      title: title
      url: url
      content: content
      raw_content: raw_content
      score: score
```

### Serper — Google results via API

```yaml
catalog:
  - name: serper
    type: api
    url: https://google.serper.dev
    auth: { header: X-API-KEY, token: env:SERPER_API_KEY }   # no "Bearer" prefix
    rate_limit: { rps: 5, burst: 10 }

collectors:
  - name: serper-web
    type: api
    source: serper
    endpoint: /search
    method: POST
    vars:
      query: "arxiv transformer survey 2025"
    body:
      q: "{query}"
      num: 20
      gl: "us"
      hl: "en"
    extract: "organic"                 # Serper returns {organic: [...], knowledgeGraph: {...}}
    normalize:
      title: title
      url: link
      snippet: snippet
      position: position
```

### Perplexity — completions as a search backend

Perplexity's `/chat/completions` is chat-shaped, but you can use it as a search-with-synthesis collector:

```yaml
catalog:
  - name: perplexity
    type: api
    url: https://api.perplexity.ai
    auth:
      header: Authorization
      token: env:PERPLEXITY_API_KEY
      prefix: "Bearer "
    rate_limit: { rps: 0.5, burst: 1 }

collectors:
  - name: pplx
    type: api
    source: perplexity
    endpoint: /chat/completions
    method: POST
    vars:
      question: "What are the most-cited papers on mixture of experts from 2024?"
    body:
      model: "sonar-large-online"
      messages:
        - role: "system"
          content: "Be precise. List sources with URLs."
        - role: "user"
          content: "{question}"
    # response shape: {choices: [{message: {content: "..."}}], citations: [...]}
    normalize:
      answer: "choices.0.message.content"
      citations: "citations"
      model: model
```

### Composed mission — Exa discovery → Firecrawl scrape

Two missions: an Exa search, then a Firecrawl scrape of the URLs it found. recon does not feed one collector's output into another, so Claude reads the first archive and writes the second mission.

```yaml
# mission 1: exa.yaml — discovery
catalog:
  - name: exa
    type: api
    url: https://api.exa.ai
    auth: { header: x-api-key, token: env:EXA_API_KEY }

collectors:
  - name: discovery
    type: api
    source: exa
    endpoint: /search
    method: POST
    vars:
      topic: "state space models post-Mamba"
    body: { query: "{topic}", numResults: 10, type: "neural" }
    extract: "results"
    normalize: { title: title, url: url, score: score }
```

`recon init exa-discovery -c exa.yaml`, `recon survey exa-discovery`, then `recon query exa-discovery "SELECT url FROM discovery WHERE score > 0.6"`. Write a second mission with one Firecrawl `scrape` collector per URL, each with its own `vars: {target_url: ...}`, and survey it.

### Auth prefix cheatsheet

| Service | `header` | `prefix` | Env var holds |
|---|---|---|---|
| Exa | `x-api-key` | `""` | raw key |
| Firecrawl | `Authorization` | `"Bearer "` | raw key (prefix adds "Bearer ") |
| Tavily | `Authorization` | `"Bearer "` | raw key |
| Serper | `X-API-KEY` | `""` | raw key |
| Perplexity | `Authorization` | `"Bearer "` | raw key |
| OpenAI-compatible | `Authorization` | `"Bearer "` | raw key |
| GitHub (legacy) | `Authorization` | `"token "` | PAT |
| GitHub (modern) | `Authorization` | `"Bearer "` | fine-grained token |

When in doubt, probe with the minimal config (no normalize), inspect the JSONL, then add the normalize spec.

## MCP Results Captured by a Hook

A server behind OAuth that signs in through a browser cannot be called by an `mcp` collector: the agent calls its tools, and a hook captures the results. `recon capture <mission>` appends one Claude Code `PostToolUse` hook payload, read from stdin, to the mission's log. To make those results a table: `recon init mcp -t mcp-captures`, then add this hook to `.claude/settings.json`, and `recon survey mcp` normalizes what it captured (the `cd` makes recon find `.recon/` at the project root wherever the session's directory is):

```json
{"hooks": {"PostToolUse": [{"matcher": "mcp__.*", "hooks": [{"type": "command", "command": "cd \"$CLAUDE_PROJECT_DIR\" && recon capture mcp"}]}]}}
```

In the capture collector's `normalize:`, `_capture.*` reaches the capture line itself (`_capture.request.tool_input.query`). The line format: `recon --skill -r capture-format`.
