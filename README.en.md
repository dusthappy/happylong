<div align="center">

# happlylong

**An AI-agent-driven workbench for personal multi-project product development** — manage `Requirement → PRD → Development → Smoke Test` across multiple independent projects with one lightweight pipeline. Real codebases are mounted via symlinks, leaving their original structure untouched.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
![Platform](https://img.shields.io/badge/Platform-macOS%20%7C%20Linux%20%7C%20Windows-lightgrey.svg)

[简体中文](README.md) | English

</div>

---

## What is this

happlylong (**hy** for short) turns "a product-dev process with a PRD gate" into a set of AI-agent Skills plus a single-file CLI that runs inside your existing editor/terminal:

- **Multiple projects, one workspace**: manage both independent projects and related projects that share a backend or common codebase. Connect repositories through symlinks under `workspace/{project}/code_lib/`, without moving code or changing the original repository structure;
- **Iterative development with a traceable history**: each requirement becomes a separate iteration, recording its PRD, interface contract, development plan and implementation notes, and test results under `workspace/{project}/iterations/{id}/` for later reference, continuation, and review;
- **A product prototype across iterations**: demonstrate the complete product flow under each project’s `prototype/`, referencing source requirements and release plans while keeping prototype verification separate from business delivery;
- **Workspace dashboard**: see the frontend and backend repositories, all iterations, and their stage states across every registered project in one HTML file. Refresh on demand and open offline.
- **Separate sessions, parallel development**: each AI session explicitly binds to one iteration in one project. Different sessions can advance different projects or different iterations of the same project, with clearly scoped bindings and iteration artifacts. A new unbound session first asks whether to bind an existing iteration or create a new one;
- **No PRD, no code changes**: every change to a business repo must first go through `/hy-req`, which closes the PRD and its acceptance criteria (AC) — only then may the agent touch code;
- **Automatic multi-repo orchestration**: split frontend/backend repos, shared backend mounted by multiple projects — `/hy-dev` orders and routes repos by role automatically.

> Session and iteration isolation does not create isolated code copies: symlinks still point to real code directories. When sessions share a codebase, coordinate their scope to avoid simultaneous edits to the same file; serialize configuration changes within the same project.

## Design principles

| Principle | Meaning |
|-----------|---------|
| **Single-track, lightweight** | One pipeline `req → dev → test`; PRD and contract close within the req stage. No multi-framework, multi-mode machinery |
| **Zero platform mirroring** | Only `AGENTS.md` (the cross-platform open standard) and the `.hy/i18n/` bilingual language sources are maintained (`.agents/skills/` is an install artifact); no .cursor/.claude mirror directories or sync mechanisms |
| **The CLI is the source of truth** | A single-file CLI, `happlylong.py`, manages skeletons, symlinks, prototypes, the dashboard, iterations, sessions, health checks, and language; all state lives in YAML files — no hidden database |
| **Three-stage state machine** | An iteration has exactly `prd → dev → smoke` plus a contract-closure field; artifacts are four flat files |

## Quick start

Have **Git, Python 3.10 or newer, and an AI editor that supports this project's skills** ready. Run terminal commands on your computer; send `/hy-*` instructions in the AI chat, not in the terminal.

### 1. Download and initialize (once)

Run in a terminal. If you already cloned the repository, enter the directory containing `happlylong.py` instead:

```bash
git clone https://github.com/dusthappy/happylong.git
cd happylong
```

Create an isolated Python environment to avoid affecting other projects. Choose the commands for your system:

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

**Windows PowerShell**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Then, in the same terminal, run:

```bash
python -m pip install -r requirements.txt
python happlylong.py init --lang en
python happlylong.py --session-id setup-check doctor
```

Setup is complete when the health check reports no issues. `requirements.txt` installs only **PyYAML**, which reads and writes project configuration and iteration state. `init` generates the AI rules and skills; you do not create those files manually.

> Reactivate `.venv` whenever you open a new terminal; the AI should also use this environment's Python. If PowerShell blocks activation, replace `python` in subsequent commands with `.\.venv\Scripts\python.exe`; no execution-policy change is needed.

### 2. Connect a code project

Stay in the framework directory. `example` is your local project name; replace `/abs/path/your-project` with the **absolute path to an existing code directory** (for example, `D:/code/your-project` on Windows):

```bash
python happlylong.py project new example --title "My project"
python happlylong.py link add example example "/abs/path/your-project" --role fullstack
```

This creates a link without moving or copying your code; subsequent AI development modifies the original code directory. No code directory yet? Create an empty one first. Creating directory links on Windows may require Developer Mode or administrator privileges.

### 3. Start a requirement in the AI chat

Open the **framework directory `happylong`** in your AI editor and let it load the rules and skills. See the FAQ for Claude Code skill setup. If your agent does not supply a session identity automatically, configure `HY_SESSION_ID` as described in the next section first.

Send this in the chat, not the terminal:

```text
/hy-req --project example --title "Add a new feature"
I want to build: describe the feature, use case, and expected outcome here.
```

Answer the AI's questions to confirm the requirement. Once the PRD is complete, send `/hy-dev` to develop it; when development finishes, send `/hy-test` to verify it. **Proceed one step at a time, not all three instructions at once.**

For an existing codebase, optionally send `/hy-knowledge bootstrap --project example` before starting a requirement so the AI can map the code. After acceptance, use `/hy-knowledge iteration` to update the knowledge base.

## Session and language configuration (optional)

The quick start explicitly installs English. Run `python happlylong.py lang zh` to switch to Chinese, or `python happlylong.py lang en` to switch back. Without an explicit language, the first `init` uses your system language. Switching updates CLI messages, templates, and AI rules together; generated `.agents/skills/`, `AGENTS.md`, and `CLAUDE.md` stay local.

> Explicit `/hy-req --title` is the “new PRD” signal: whether or not the session is already bound, it creates and binds a new iteration. Without `--title`, routing starts from the current session; if unbound, the agent asks whether to bind an existing iteration or create a new one.

**Cross-agent session protocol**: a leading `--session-id` has the highest priority, followed by `HY_SESSION_ID`; Cursor sessions are identified automatically through `CURSOR_CONVERSATION_ID`, and Codex sessions through `CODEX_THREAD_ID`. `CURSOR_REQUEST_ID` changes on every turn and is not a session identity. Each binding is written atomically to `.hy/session/bindings/{hash}.yaml`. Only a SHA-256 digest under a fixed namespace is stored; the raw ID is never persisted. Every active or previous binding explicitly stores `project`, `iteration_id`, and `iteration_path`, and the path must exactly equal `workspace/{project}/iterations/{iteration_id}`. Both reads and writes validate this invariant; a workspace is never guessed from a bare iteration ID, recency, or cwd. Other agents should inject a stable, unique `HY_SESSION_ID` into the **session launch environment**:

```bash
export HY_SESSION_ID="claude:project-a:conversation-001"  # unique per session; unchanged for its lifetime
python3 happlylong.py session show
# If the environment cannot be configured, pass the same value before every subcommand:
python3 happlylong.py --session-id "claude:project-a:conversation-001" session show
```

The PowerShell equivalent is `$env:HY_SESSION_ID = "claude:project-a:conversation-001"`.

Context compaction does not alter the on-disk binding. As long as the ID remains unchanged across compaction, an agent restart that preserves the environment, or an agent handoff, it resolves to the same iteration. For a cross-agent handoff of one logical session, explicitly use the same `HY_SESSION_ID` on both sides and keep only one active writer at a time; genuinely concurrent sessions must use different IDs. Without a trustworthy ID, binding-dependent commands **fail closed** instead of falling back to a shared `current.yaml`, preventing silent cross-wiring.

**Unbound-session entry gate**: when a new session first receives a `/hy-*` command or natural-language request that would advance requirements, development, fixing, rechecking, smoke testing, or iteration distillation, it checks the binding first. The entire stdout of `session show` is one YAML document. When unbound, it returns `active: false` plus a machine-readable `entry_gate` that declares the workspace root and required binding fields. The agent then lists valid iterations and enters an Ask-First loop in which you choose either an existing iteration or a new one. Invalid input produces no artifacts or code changes; the agent asks again. Once binding or creation succeeds, it resumes the original request. The sole exception is explicit `/hy-req --title`, which unambiguously means a new PRD and creates a new iteration as soon as the project is resolved. Pure Q&A, framework navigation/spec/role review, project or symlink onboarding, prototype scaffold initialization/inspection, the workspace dashboard, diagnostics, framework-source maintenance and open-source/release preparation, and `/hy-knowledge bootstrap` are exempt from the business-iteration gate.

## Skills (all hy- prefixed)

| Command | Purpose |
|---------|---------|
| `/hy-spec` | Meta-spec: P0/P1 constraints + execution lifecycle + output quality grades |
| `/hy-guide` | Framework map, pipeline navigation, scenario-based quick reference |
| `/hy-roles` | PM / architect / developer three-perspective review (review only, no writes) |
| `/hy-req` | One-stop iteration + PRD entry (single-file PRD + AC + repository-scope decision + contract branching) |
| `/hy-dev` | Four-stage dev state machine (contract fallback → plan → implement → self-check) + multi-repo chaining |
| `/hy-fix` | Systematic defect fixing (fix-*.md trail) |
| `/hy-review` | Independent code review (review.md verdict) |
| `/hy-test` | Smoke execution (AC↔result↔evidence table; fail flows back to /hy-fix) |
| `/hy-knowledge` | Knowledge-base bootstrap cold start + iteration change distillation |
| `/hy-project` | Project registration, three symlink modes, prototype directories, pending links, doctor check |
| `/hy-dashboard` | Create or refresh the workspace dashboard with projects, repositories, and iteration statuses |

## shared: cross-project standards

`shared/` ships with the framework and holds cross-project standards (general coding/Git, TypeScript/Go/Rust language standards, security rules, testing standards), pointed to by `.hy/config.yaml → paths.shared_rules` and verified by `doctor`.

For user-specified Feishu requirements, follow the [CLI and local-image guide](shared/feishu-cli.md) to read content and download and verify images in the current iteration's attachments. This optional integration supplies methods only, without account configuration or business data.

## workspace: your business-project area (local only, never committed)

`workspace/` is your personal business area. **The entire directory is excluded by `.gitignore` and never enters the public repo** — the project registry and each project's profile/knowledge/prototype/iterations live only on your machine; the fictional sample is at [examples/example/](examples/example/).

Register a project first (real project dirs live on your machine, isolated from the public repo):

```bash
python3 happlylong.py project new myapp --title "My App"
# single repo (--role is mandatory: frontend/backend/service/fullstack/lib; pair with --desc and --lang)
python3 happlylong.py link add myapp myapp /abs/path/myapp --role fullstack --desc "single fullstack repo"
# frontend + backend repos
python3 happlylong.py link add myapp myapp_fe /abs/path/myapp_fe --role frontend --lang typescript --desc "web frontend"
python3 happlylong.py link add myapp myapp_be /abs/path/myapp_be --role backend --lang go --desc "business backend"
# shared backend + subproject (multiple projects mount one backend repo, routed by backend_apps submodules; service-layer repos use --role service)
python3 happlylong.py link add myapp shared_be /abs/path/shared_be --role backend --lang go --shared \
  --app myapp=api/myapp,internal/biz/myapp,internal/service/myapp,internal/data/myapp,sql/myapp \
  --desc "shared business backend, coding routed per subproject"
# target dir not created yet: register first, link later (--lang may declare code languages upfront)
python3 happlylong.py link add myapp myapp_new /abs/path/myapp_new --role frontend --lang typescript --desc "new admin console" --pending
python3 happlylong.py link apply myapp          # one-shot linking once the dir exists
```

Full details: the `/hy-project` Skill and the sample at [examples/example/](examples/example/).

## Workspace dashboard

Send `/hy-dashboard` in your AI conversation to create or refresh `workspace/dashboard.html`. It lists every registered project, repository roles including frontend and backend, and all iterations with their PRD, development, smoke, contract, and closure states. Search projects, repositories, and iterations, and filter by overall iteration status. The first run creates the file. Later runs update the same path. Double-click the HTML to view it offline. Generating and viewing the snapshot requires neither a server nor an iteration binding. Git ignores the generated HTML along with the rest of `workspace/`.

The project directory on the left is ordered by last session by default, so the projects worked on most recently come first, and each project shows that time under its name. A control above the directory switches the order to iteration count, and the choice lasts for the current page only. Last session is the later of the most recent time a session bound to the project and the most recent update to one of its iterations; a refresh only reads session bindings and never changes them. The project sections on the right keep the registry order.

The dashboard also marks which repositories are under Git. A repository counts when its directory holds a `.git` entry; the check never runs git or reads the repository. The icon beside a project on the left is solid when every repository is under Git and hollow when only some are. On the right, the project name is followed by `Git` or by a share such as `Git 3/4`, hovering over the mark lists the repositories, and each repository in the list carries the icon on its own. No mark means no repository of that project is under Git.

To show frontend and backend directories within a full stack repository, add `fullstack_paths` to the existing `role: fullstack` repository entry in `workspace/{project}/profile.yaml`.

```yaml
repos:
  example:
    role: fullstack
    target: /abs/path/example
    fullstack_paths:
      frontend: [apps/web, apps/admin]
      backend: [services/api]
```

Specify `frontend`, `backend`, or both, using a nonempty list for each side you provide. Use normalized paths relative to the repository root, with `/` as the separator and `.` for the root itself. The dashboard reads these directories from the project profile when refreshed, without scanning the repository.

The same operation is available from the terminal.

```bash
python3 happlylong.py dashboard
python3 happlylong.py dashboard --open
```

For an existing installation, run `python3 happlylong.py lang en` to install the updated skill.

## Product prototype: an interactive view across iterations

Keep the project-level product prototype at `workspace/{project}/prototype/`, alongside `iterations/`. `project new` scaffolds `_index.yaml` and `README.md` automatically. Existing projects can add missing scaffold files explicitly:

```bash
python3 happlylong.py prototype init myapp
python3 happlylong.py prototype show myapp
python3 happlylong.py prototype preview myapp
python3 happlylong.py prototype preview myapp --open
```

`init` only creates missing scaffold files and preserves existing content without generating placeholder business pages; `show` validates and displays prototype metadata and `entry_uri`. Once the entry exists, double-click its HTML file, use `preview` to obtain the local file entry, or use `preview --open` to open its file URI in the system default browser. None of these operations starts a server. For a legacy project with no `prototype/` directory at all, `doctor` only warns: it adds no failure and writes no files. Opt into scaffolding with `prototype init` or `doctor --fix`. An existing `prototype/` missing its manifest or README is an error, and `doctor --fix` can add the missing files. Invalid existing metadata remains an error and is never overwritten. These commands neither create nor switch session bindings and never change iteration stages.

`prototype/_index.yaml` uses `schema: 1` and records `project`, `title`, a relative `entry`, `preview_mode: file`, `status`, `source_iterations`, `created`, and `updated`. Schema 1 manifests without `preview_mode` default to `file`. Entries must use `.html`/`.htm`. Status is `planned`, `draft`, or `ready`: planned prototypes may lack an entry file, while draft and ready prototypes require it. `ready` means the prototype is reviewable only. Source iterations must actually exist in the same project, the entry must stay within the prototype directory, and symlinked directories or metadata are rejected.

The prototype README records how to double-click its HTML entry, source roadmap/PRD/requirements coverage, each page's target version, mocked services, and verification evidence. Maintain the cross-iteration prototype here only. Keep iteration-specific screenshots, external design references, and review snapshots in that iteration's `attach/`, linking to the prototype instead of copying it. Distinguish demonstrated, planned, and deferred behavior. Mocked login, models, payments, or speech do not establish completed business features, pass business ACs, or advance `prd/dev/smoke`. Source iterations remain authoritative for requirements and contracts; route newly discovered requirements through `/hy-req`.

Prototypes must open directly as local HTML in a browser (`file://`), using relative CSS, classic scripts, media paths, or inline assets. Do not require users to run Node/npm, a server, or a build first. Keep demo data in local classic scripts or HTML; do not depend on fetching local JSON, ES modules, a CDN, or service workers. If the browser restricts storage on file pages, visibly fall back to current-page state and offer export; never automatically migrate data from the old HTTP origin. Before marking a prototype `ready`, open it through `file://` and verify key interactions, assets, and storage fallback. Static metadata checks do not replace runtime verification.

## Directory map

```
happlylong.py|.bat    Management CLI (every command in this README)
AGENTS.md / CLAUDE.md  Agent spec and Claude Code entry (local install artifacts from init/lang, never committed)
.agents/skills/       hy-* skill set (install artifact of the active language, never committed)
.hy/config.yaml       Conventions; .hy/session/bindings/ per-session iteration bindings + language prefs (local)
.hy/i18n/{zh,en}/     Language sources (skills/ + AGENTS.md + templates/, installed by the lang command)
.hy/opensource.md     Open-source release spec (three-layer isolation / release flow / release-check)
shared/               Cross-project standards (coding/security/testing/Git + TS/Go/Rust)
examples/example/     Sanitized sample project
.github/              Issue/PR templates, CI, and Dependabot configuration
workspace/            Business-project area (local only, whole dir never committed): _index.yaml + dashboard.html + {project}/ (profile + code_lib/ symlinks + knowledge/ + prototype/ + iterations/)
```

## FAQ

- **Why no .cursor/.claude mirror directories?** `AGENTS.md` is the cross-platform open standard (`init` also generates a root `CLAUDE.md` containing just an `@AGENTS.md` reference, recognized by Claude Code directly); ZCode/Codex read `.agents/` natively. The framework maintains no sync mechanism.
- **How do I get the `/hy-*` skills in Claude Code?** No platform mirrors are maintained; link the skills once yourself: `mkdir -p .claude && ln -s ../.agents/skills .claude/skills` (run from the repo root; Claude Code's project skill path is `.claude/skills/`).
- **Why is there no workspace/ in the repo?** `workspace/` is the local business area (real projects, registry, iteration artifacts) and is **never committed as a whole**; framework-level shared standards live in root `shared/`, and the fictional sample in `examples/`.
- **How do I avoid breaking other projects when changing a shared backend repo?** Shared repos are routed to subproject directories per `backend_apps.{name}.paths`; `/hy-dev` routes automatically, and cross-subproject changes are a scope checkpoint that pauses for confirmation.
- **When does an iteration close?** After `/hy-test` reports all pass, you commit the business code, then run `python3 happlylong.py iter close` (requires smoke=pass).
- **Can concurrent AI sessions get cross-wired?** Cursor isolates chats automatically through `CURSOR_CONVERSATION_ID`, and Codex through `CODEX_THREAD_ID`; every other agent must give each session a stable, unique `HY_SESSION_ID` (or consistently pass the same `--session-id`). Without a trustworthy ID, the command fails instead of sharing `current.yaml`. `session show/set/back/clear`, `iter new`, and binding-dependent `iter show/close` operate only on the current session; show/close bypass session-based resolution when both `--project` and `--iteration-id` are explicit.
- **What happens if a new unbound session starts with “continue development”?** The agent lists valid iterations and asks whether to bind an existing one or create a new one, repeating until the target is valid or you cancel. It never guesses the “latest” iteration. `/hy-req --title "..."` is different: it explicitly means a new PRD and creates a new iteration directly.
- **How do I migrate the legacy `.hy/session/current.yaml`?** It is never read automatically. First configure a stable ID for the current agent, then use the old file's `project` and `iteration_id` values with `python3 happlylong.py session set {project} {iteration_id}`. Keep the old file only for manual reference.
- **How is privacy protected in the public repo?** See [.hy/opensource.md](.hy/opensource.md): a three-layer isolation model plus a pre-release scan checklist (the real project-name pattern source is a local private file, never committed).

## Contributing

Issues and PRs are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first: contributions target the framework layer (tool / skills / templates / shared standards / docs / examples); content from real business projects is not accepted. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md); report security vulnerabilities via the private advisory process in [SECURITY.md](SECURITY.md) (no public issues). See [CHANGELOG.md](CHANGELOG.md) for version history (current release: 0.1.2).

## Document revision history

| Date | Change |
|------|--------|
| 2026-12-11 | Document how the dashboard marks the projects and repositories that are under Git. |
| 2026-12-10 | Document how the dashboard's project directory sorts and how last session is determined. |
| 2026-11-19 | Document how to register frontend and backend directories for full stack repositories and view them on the dashboard. |
| 2026-11-18 | Add `/hy-dashboard` to create or refresh a single local HTML snapshot. |
| 2026-11-06 | Link optional Feishu CLI/local-image guidance through existing iteration attachments and skills. |
| 2026-10-16 | Switch prototypes to directly openable local HTML; add preview commands, compatible metadata, and file-page verification rules. |
| 2026-10-15 | Add project-level prototype directories, CLI usage, source traceability, delivery boundaries, and legacy-project compatibility. |

## License

[MIT](LICENSE) © The happlylong Authors
