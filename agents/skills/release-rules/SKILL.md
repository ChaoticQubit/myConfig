---
name: release-rules
description: >-
  Release cadence and version numbering (major.minor.patch ceilings). Use when
  cutting a release, choosing a version bump, or planning what ships when.
---
# Releases and versions

- **One dev release every day.** Two days at most, and only when the owner says so. A release ships what is merged that day, after the release PR's full suite (skill `review-gate`). The owner's word per tag stays.
- **Version = major.minor.patch.**
  - Major only for the versioning milestones V1, V2, V3, V4 (1.0.0, 2.0.0, ...).
  - Minor for a new feature or addition. Ceiling 25: past 25, the remaining tasks move to the next major.
  - Patch for fixes, security findings and backlog medium and low items. Ceiling 50: past 50, the remaining work moves to a minor bump.
