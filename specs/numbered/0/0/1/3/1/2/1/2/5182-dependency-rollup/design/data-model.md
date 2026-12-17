# Dependency Roll-up Decision Model

This model records update decisions for review. It does not define runtime data.

## Update Candidate

| Field | Meaning |
| - | - |
| Pull request | Source change under review |
| Package or workflow | Dependency or workflow item |
| Current value | Version or commit in the target branch |
| Proposed value | Version or commit in the source pull request |
| Constraint | Required version or compatibility rule |
| Decision | Include, exclude, or defer |
| Evidence | Repository file, guard, or upstream metadata that supports the decision |

## Candidate Decisions

| Pull request | Package or workflow | Current value | Proposed value | Constraint | Decision |
| - | - | - | - | - | - |
| #5038 | Pylint | 4.1.4 | 4.2.0 | Must use a compatible Astroid release | Include with lock and export updates |
| #5037 | Reusable auto-merge workflow | `2239e7bd468fd27e40c43f2b87fcd35a2e49672b` | `cf61e24b574e449c90b54a972a5946302b2eafec` | Update the full-commit guard in the same change | Include |
| #5035 | packaging | 26.3 | 26.4 | Kombu 5.7.0 requires packaging 26.3 | Exclude |
| #4890 | python-dateutil | 2.9.0.post0 | 4.0.0 | Celery 5.7.0 requires python-dateutil 2.9.0.post0 | Exclude |
| #4888 | mando | 0.7.1 | 0.8.2 | Radon 6.0.1 requires mando below 0.8 | Exclude |
| #4208 | WAN performance dashboard | N/A | N/A | Unrelated to dependency maintenance | Exclude |
