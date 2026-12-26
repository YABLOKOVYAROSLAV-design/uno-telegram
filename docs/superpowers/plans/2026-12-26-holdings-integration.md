# Holdings 2.0 Integration Plan

**Goal:** Integrate the existing feature without replacing production's subsequent releases.

**Architecture:** Cherry-pick 16081c2 onto a branch from b592062. Preserve existing legacy shares in biz_share, use biz_fine for new reserve-funded firms, and have consumers read biz_ownership.

**Tech Stack:** Python, SQLite, existing Mini App HTML/JS, GitHub Actions.

**Spec:** docs/superpowers/specs/2026-12-26-holdings-integration-design.md

- [x] Run focused baseline for the production business / city / seasonal features.
- [x] Integrate the existing commit; resolve both CI lists, week_gov and ownership schema, keep seasonal cash rewards and reinvestment, timed seasonal cards, HQ appearance and council roles.
- [x] Add failing regression tests for exact-share permissions, shared-owner supply, season eligibility, council supply status and Docker bundle; fix those cases and rerun.
- [ ] Verify non-browser tests and UI tests where Chromium is available. If UI is unavailable locally, report the cause and use CI without claiming success until verified.
- [ ] Publish isolated branch / draft PR, never merge or deploy. Document remaining device, migration and restoration acceptance checks.
