# Tasks: Report refused device insight metrics

- [x] Read issue #3267, the container log, and the export file of the recorded run.
- [x] Confirm that mistapi 0.64.0 returns an HTTP 400 as a response and does not raise.
- [x] Post the evidence on #3267, and change the title to name the real defect.
- [x] File #3297 for the same flaw in menu 75.
- [x] Write the behavior tests and the class tests.
- [x] Record the red proof on the old code.
- [x] Add `MetricRefusal` and `MetricRefusalLog`.
- [x] Use the refusal log in `DeviceMetricOperation`.
- [x] Run the tests and the quality gates.
- [x] Add the release-note fragment under `changelog.d/`.
- Commit, push, open the pull request, and comment on the issue. Retired: this was a delivery step, and the change is merged. Proof: PR #3298.
