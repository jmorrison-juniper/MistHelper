### Reviewed Pillow audit exception

- **Security**: The `pip-audit (CVE scan)` gate ignores CVE-2026-137940 in Pillow 13.0.0 after a reachability review. The fault is in `ImageMath` integer division and modulo, and no MistHelper file or installed package that requires Pillow names `ImageMath`. A guard test fails when the Pillow pin changes or when a scanned file names `ImageMath`. Issue #5408.
