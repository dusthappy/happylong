---
name: hy-dashboard
description: "Refresh the happlylong workspace dashboard to see all registered projects, their frontend and backend repositories, and every iteration with its stage states in one local HTML file. Use for /hy-dashboard or requests to view or refresh the project overview."
metadata:
  hy:
    command: hy-dashboard
    kind: workspace
    entry: false
---

# hy-dashboard · Workspace dashboard

Run `python3 happlylong.py dashboard`. When outside the framework root, use the absolute path to this workspace's `happlylong.py`. Add `--open` when the user asks to open the result.

The tool builds a snapshot from the project registry, repository profiles, iteration metadata, and session bindings, and checks each repository directory for a `.git` entry. The first run creates `workspace/dashboard.html`. Later runs refresh the same file. Use the tool to generate the HTML so each run writes to the same path. Generation and offline viewing require neither a server nor an iteration binding.

The project directory on the left is ordered by last session by default. A control above it switches to iteration count, and the choice lasts for the current page only. Last session is the later of the most recent time a session bound to the project and the most recent update to one of its iterations; the tool only reads session bindings and never changes them.

Projects and repositories under Git carry a mark: a repository counts when its directory holds a `.git` entry, and the tool never runs git. On the left, a solid icon means every repository is under Git and a hollow one means only some are. On the right, the project name is followed by `Git` or a share such as `Git 3/4`, and each repository in the list carries the icon. When you describe a partially covered project to the user, name the repositories that are not under Git yet.

On success, link to the local HTML path returned by the tool. Report the affected location and reason if the tool encounters a read or write problem. When the tool reports data notices, also say which records could not be read and which part of the dashboard is incomplete as a result.

## Revision history

| Date | Change |
|------|--------|
| 2026-12-11 | Mark the projects and repositories that are under Git, with the share when only some repositories count. |
| 2026-12-10 | Let the project directory sort by last session or iteration count; require data notices to be explained. |
| 2026-11-18 | Add the workspace dashboard skill. |

## [Next Steps]

- Refresh after data changes → `/hy-dashboard`
- Refresh and open from the terminal → `python3 happlylong.py dashboard --open`
