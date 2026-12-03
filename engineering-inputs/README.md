# Engineering inputs

Hand-written records that the dataset traces from. Each file is Markdown with YAML front matter;
templates are in `templates/`.

| Folder | Id format | Meaning |
|---|---|---|
| `requirements/` | `REQ-0001`–`REQ-0099` application, `REQ-0101`+ dataset | What the system must do |
| `adr/` | `ADR-nnnn` | Architecture decisions and their rationale |
| `tasks/` | `TASK-nnnn` | Units of work (later mirrored to GitHub issues) |
| `defects/` | `DEF-nnnn` | Real defects only, each with captured failure evidence |

Reference these ids in commit trailers (`Refs:`, `Task:`, `Defect:`) so the collector can link
commits to them. `defects/` is empty until a real defect is observed.
