# Data Model: Hold a Quality-Gate Issue Open

**Feature**: [spec.md](../spec.md)
**Research**: [research.md](research.md)

## Entities

### Gate issue (GitHub issue)

| Field | Type | Source | Use |
| - | - | - | - |
| number | integer | GitHub | Names the issue in the run log |
| title | string | Created by the sync | `CI: quality-gate` followed by the gate name and `failed`. A pull request run adds ` (PR #<number>)`. |
| state | open or closed | GitHub | Only an open issue can be closed or held |
| labels | list of names | GitHub | Holds the hold label check |

### Hold label (configuration)

| Field | Type | Default | Use |
| - | - | - | - |
| hold-label | string | `hold` | The name that keeps an open gate issue open |

### Pull request reference (read from the title)

| Field | Type | Use |
| - | - | - |
| number | integer, optional | Read from the ` (PR #<number>)` suffix of the title |
| state | OPEN, MERGED, or CLOSED | Read with the GitHub CLI |

## Derived attribute

- `held` (boolean): true when `hold-label` is not empty and the lowercase form of one label name equals the lowercase form of `hold-label`.

## Validation rules

| Rule | Statement |
| - | - |
| VR-01 | The default value of `hold-label` is `hold`. |
| VR-02 | The label comparison ignores case. |
| VR-03 | An empty `hold-label` disables the hold. No issue is held. |
| VR-04 | The sync never closes a held issue, on any run. |
| VR-05 | The sync keeps the current close rule for each issue that is not held. |

## State transitions

| Current state | Trigger | Condition | Result |
| - | - | - | - |
| Open and held | A gate passes on the default branch or in a pull request run | None | The issue stays open. The run log names the hold. |
| Open and not held | A gate passes on the default branch | The named pull request is not open | The issue closes with the current comment. |
| Open and not held | A gate passes on the default branch | The named pull request is open | The issue stays open. This is the current rule. |
| Open and not held | A pull request run passes for its own title | None | The issue closes. This is the current rule. |
| Closed | Any run | None | No change |
| No open issue | A gate fails | No open issue matches the gate scope | A new issue opens. This is unchanged. |

A person can close a held issue at any time. The sync does not reopen it.
