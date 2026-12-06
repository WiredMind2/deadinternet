# Work register

Index of story files in `items/`. Ids are stable and never reused; scan this
index and `archive/` before minting a new one.

## Items

| Id | Title | Points | Status |
|---|---|---|---|
| US-001 | Run the backend tests on this machine regardless of global site-packages | 1 | Done |
| US-002 | Recover the fix-pipeline-ux worktree features onto main, then remove that worktree | 5 | Done |
| US-003 | Close a finished video from the dashboard | 2 | Done |
| US-004 | Show snapshot views on Results | 3 | Done |
| US-005 | Copy a video's tracking link from the dashboard | 2 | Done |
| US-006 | Show why a render failed | 1 | Done |
| US-007 | Accept or discard each suggested draft on its own | 3 | Done |
| US-008 | Recover the vendor-ig-tools proposer lint work onto main, then remove that worktree | 3 | Done |
| US-009 | Gate proposed drafts with vendored hook, caption, and phrase lints | 5 | Done |
| US-010 | Refuse a conflicting theme or niche re-creation | 2 | Done |
| US-011 | Send affiliate clicks to a real, operator-set offer URL | 5 | Done |
| US-012 | Include script and ids in the manual publish pack | 2 | Done |
| US-013 | Tell the operator when copying the tracking link failed | 1 | Done |
| US-014 | Record dashboard setup and the Python 3.14 warning; restore the archive dir | 1 | Done |
| US-015 | Creating an experiment can never damage an existing one | 5 | Done |
| US-016 | Validate tracked inputs at the API boundary | 5 | Done |
| US-017 | Score hook drafts without dead or over-eager rules | 3 | Done |
| US-018 | Renders finish or fail on their own | 5 | Done |
| US-019 | Open the lab's data from any directory | 1 | Done |
| US-020 | The daily render cap holds under concurrent requests | 5 | Done |
| US-021 | Dashboard form input correctness | 5 | Done |
| US-022 | Dashboard error and state hygiene | 3 | Done |
| US-023 | Saving an experiment never erases clicks or revenue | 1 | Done |
| US-024 | Every video gets its own tracking code | 5 | Done |
| US-025 | Clicks are a log the measurement window can read | 3 | Done |
| US-026 | Record payouts and revenue | 5 | Done |
| US-027 | The ranker learns honestly | 5 | Done |
| US-030 | Record the full snapshot and see the trend | 3 | Done |
| US-031 | Accepted drafts keep their parent and factor list | 3 | Done |
| US-032 | Faceless stills render speaks each beat | 5 | Done |
| US-033 | Burned-in captions from beat on-screen text | 3 | Done |
| US-034 | Public read-only click app | 3 | Done |
| US-035 | The window starts at the first post, on the server clock | 2 | Done |
| US-036 | Money paths are scored apart | 3 | Done |
| US-037 | Correct a payout with a reversal | 2 | Done |
| US-038 | Snapshots honest about gaps | 2 | Done |
| US-039 | Show which legacy codes the migration renamed | 1 | Done |
| US-040 | The Post tab never hides the live publication behind a stale one | 1 | Done |
| US-041 | Back up and export the whole lab | 3 | Done |
| US-042 | Public clicks count honestly and survive load | 5 | Done |
| US-043 | The fuzz harnesses never touch the real lab | 1 | Done |
| US-044 | render_cap has a settings surface | 2 | Done |
| US-045 | Faceless renders speak with any local engine | 2 | Done |
| US-046 | CI runs where the operator works | 3 | In progress |
| US-047 | Post tab coherence and honest readouts | 5 | Done |
| US-048 | Migrations hold the write lock and legacy snapshots sort truly | 3 | Done |
| US-049 | Close the wave-4 test debts | 5 | Done |

## Retired ids

US-028 and US-029 were never minted as story files in this repo; the ids
are retired so no future story can collide with references to them.

## Backlog (next waves, not yet started)

Wave 2 landed on main 2026-11-19: unique tracking codes with a legacy-safe
migration, a click log the measurement window reads, the revenue ledger
with routes and a dashboard form, the sample-floor ranker with one-factor
drafts and a window-guarded complete, and full snapshot fields with
readback. The claude-opus landing review (saved beside this register as
`opus-reflexion-2026-11-19-wave2.md`) found the loose ends and they were
fixed in the same landing: the LLM proposer path now respects the sample
floor and refuses parentless drafts, `/suggest` explains itself with a 422
when every cell is thin, the dashboard offers the complete-early override
and shows windowed clicks, the revenue route is one transaction, the click
counter and log are atomic (legacy counters backfilled at startup),
snapshots order by `captured_at`, clash errors name the tracking code, a
crashing renderer lands in `render_failed` instead of stranding `rendering`,
own-offer URLs must be http(s) and codes must be URL-safe on every creation
path, approve refuses an unparseable clock, and the test suite was
hardened (clock-independent flow test, window-boundary and factor-matrix
coverage, connection cleanup via `Store.close()` + conftest). The whole
operator loop was verified in the browser on a temp lab on 2026-11-19:
grid → board → render → approve → publish with a pasted URL → the 409
naming the window end answered with the override button (409 then 200 in
the server log) → payout ledger and the refreshed revenue column →
results with windowed clicks and the floor note → the 422 on thin
suggest. The snapshot recording form itself was not exercised in that
run; the history readback was (two GETs in the server log).

A closing opus audit (saved beside this register as
`opus-audit-2026-11-19-landing.md`) confirmed seven of ten landing claims,
found two real bugs the landing introduced (snapshots sorted as raw
strings, so mixed offsets order wrongly; codes validated stripped but
stored raw, so padded codes pass), and flagged four coverage debts (the
factor matrix, the thin-row exclusion from `list_finished`, failure
injection for the revenue/click transactions, the un-registered direct
`Store()` constructions). All of them were fixed in the next landing:
`captured_at` is normalised to UTC at the route, codes and offer URLs are
judged on their raw values (dot-only codes refused), the floor note shows
only on complete rows, a render crash answers with a 500 carrying the
reason, the override button appears only for the measurement-window 409,
the factor matrix, thin-row exclusion, and trigger-based failure
injection tests exist, and every test store is registered for conftest
cleanup. Deliberately accepted: the starter grid can abort half-built on
a mid-loop IO failure (no reachable input triggers it — codes are minted,
ids are UUIDs; a code comment documents it), and the override button
skips a confirm dialog (its label names the action).

Wave 3 opened on main 2026-11-19: US-031 (lineage on accepted drafts —
parents and server-derived factor lists stored and shown on Results),
US-032 and US-033 (the faceless render speaks each beat and burns in
`on_screen` captions, per-beat timing from the audio, env-gated TTS
mirroring the avatar stub, verified against real ffmpeg on this
machine). Caveat: no TTS provider is wired, so a live faceless render
lands `render_failed` naming `DEADINTERNET_TTS_API_KEY` until an
operator supplies a real speaker; the pipeline itself is verified with a
synthetic one. US-037 (payout reversals: a linked ledger row with a
required note, one transaction, the total never below zero, double
reversal refused, an inline Reverse affordance in the dashboard) and
US-034 (the public read-only click app: `python -m deadinternet
--public [port]` serves only `GET /r/{code}` on its own process against
the same lab database, with every admin route 404 and no store detail
leaking; the admin app keeps its /r route for local dev) also landed the
same day. The remaining backlog closed on main 2026-11-19: US-040 (the
Post tab picks the newest publication per platform, so a stale
manual_needed row can no longer hide the posted one's snapshot form and
history), US-035 (the measurement window anchors at the first posted
publication on the server clock — `first_posted_at`, legacy-safe column;
the guard and `_clicks_window` share one anchor, the later of the first
post and approval, so an experiment never posted falls back to the
approval stamp; Board and Post show the window end before the 409), US-036
(decision 3 enforced: suggest picks one parent per money kind and never
ranks kinds against each other, Results totals revenue per path and marks
platform_payout rows as settling after the window, and the dead
`payout_cents` copy is gone from the served payloads), US-038 (blank
snapshot counts are stored absent — nullable columns with a legacy
rebuild — and SnapshotHistory and percent viewed read "—" for them, while
recorded zeros keep their meaning), and US-039 (the duplicate-code
upgrade records every rename under the `tracking_code_renames` settings
key, a dismissable dashboard banner names the affected experiments, and
the Copy link button always reads the served current code). The whole
operator loop for these five was re-verified in the browser on a temp
lab, including the stale-publication pick, the window-end display on
Board and Post, the "—" snapshot cells beside legacy measured zeros, the
per-path revenue totals, the settles-after-the-window marks on Results
and Proposals, and the rename banner's dismiss-and-return lifecycle. The
four ResourceWarnings the landing noted (test_store tests constructing
Store directly) were closed in the same session — every test store now
registers with the conftest cleanup, verified with warnings-as-errors.
Explicitly deferred per the reflexion: auto-posting clients, the avatar
provider, a smarter LLM proposer, bandit statistics, stock-footage
clips, splitting App.jsx, an ORM, a scheduler. The cell not controlling
for hook and length (review finding G6) can now be revisited on the
stored lineage.

The local backlog is closed as of 2026-11-19: every story in this index
is Done, the suite stands at 288 passing with 95.5% coverage, and the
build is green. What remains needs the operator, not more local code: a
real TTS speaker behind `DEADINTERNET_TTS_API_KEY` (the render pipeline
is verified with a synthetic one and fails loudly without it), an avatar
provider behind `AVATAR_API_KEY` (same env-gated pattern), and platform
credentials before any auto-posting client — all deliberately deferred
in the backlog above.

## Wave 4 (2026-12-06)

A fresh hunt over the wave-2/3 landing found no P0/P1 (the money, click,
ranker, and render paths verified tight end to end); a new claude-opus
reflexion named what the closed backlog still lacked, and wave 4 landed
US-041..US-048 with its review folded in:

- US-041: `python -m deadinternet --backup` (SQLite backup API + media
  copy, keeps 14) and `GET /export` of every table. A real backup of the
  live lab was taken before the clicks-table migration first ran.
- US-042: the public click app rejects junk codes before any store call,
  resolves codes through a `tracking_codes` index (no more full-table
  scans per hit), counts only the first hit per code+salted-IP hash in
  30 minutes (replays logged `counted=0` for audit), redirects preview
  bots read-only, sheds writes (never redirects) under floods with
  bounded guard memory, runs the DB in WAL with a 30s busy timeout on
  both apps, trusts X-Forwarded-For only behind the
  `public_trust_proxy` setting and only the rightmost hop, and serves
  redirects with no-store/no-referrer.
- US-043: every fuzz harness rewritten against throwaway state; AST
  tests ban real-DB imports (main_fuzzer) and blanket exception
  swallowing. OPERATOR ACTION (GitHub settings, not code): enable
  branch protection before ClusterFuzz bot PRs auto-merge — the four
  harness commits on 2026-11-28 landed unreviewed, one of them opening
  the real lab database from a fuzzer.
- US-044: `PUT /settings/{key}` (allowlist, strict int) + a Catalog
  panel; the missing `/settings` vite proxy entry the review caught is
  fixed and the contract check now fails on any dashboard path no proxy
  prefix covers.
- US-045: `DEADINTERNET_TTS_COMMAND` — a local command (Windows SAPI,
  espeak-ng, Piper) reads the beat text on stdin and writes WAV on
  stdout; the timeout kills the whole process tree (proven with a real
  stuck grandchild on this machine); the README SAPI example is verified
  live including UTF-8 round-trip.
- US-046: CI is a 4-leg matrix (ubuntu/windows × 3.12/3.13) with ffmpeg
  on Windows and the contract check on every leg. Discovery: ubuntu
  runners never had ffmpeg either, so the real-ffmpeg render tests were
  silently skipped in CI until now. Stays In progress: the wave-4 push
  revealed the GitHub account is billing-locked (every job dies in ~3s
  with "account is locked due to a billing issue"; runs have failed this
  way since at least 2026-11-28). OPERATOR ACTION: resolve the GitHub
  billing issue, push any commit, and the matrix can be observed.
- US-047: the Post tab sequences its fetches (no stale clobber),
  prefills from the newest publication, the reversal input busy-guards,
  lineage parents render on Results, and `/results` serves null views
  for never-measured rows ("—" in the UI).
- US-048: startup migrations open with BEGIN IMMEDIATE (two-process
  first boots can no longer double-backfill the click log or duplicate
  renames — proven with real interleaving tests), legacy `captured_at`
  values are normalized so history and "latest views" sort by real
  time, and `_locked_write` recovers from a leaked open transaction.

The closing opus review (opus-audit-2026-12-06-wave4.md) returned
no-go with three P1s — the dead `/settings` proxy hidden by the green
contract check, the Windows timeout that killed only the shell while
the engine held the pipe, and leftmost-XFF trust minting fresh identities
— all three fixed in this landing, plus the flood-guard caps, the dedupe
index, and the admin app's busy timeout. Accepted and documented: the
IP salt ships beside the hashes in exports/backups (treat exports as
sensitive; salted IPv4 hashes are brute-forceable), and the live lab
holds no pre-US-024 unsafe tracking codes (checked 2026-12-06). US-049
closed the remaining test debts in the same session: the contract
rules run as a pytest suite (16 tests, each drift mode proven to fail
on a broken fixture), a generic AST ban protects every fuzz/*.py from
the real lab tree, a backup taken under an open WAL writer captures the
committed work and excludes the uncommitted, and web/ gained its first
test rig (vitest + jsdom, 8 tests over the extracted Post merge/prefill
helper, the reversal form's busy-guard, and the rendered Catalog cap
panel; the App.jsx extraction changed nothing — same behavior, build
green). The suite stands at 405 passing / 95.55% coverage.

## Collisions

- Resolved. The `vendor-ig-tools` worktree carried its own `US-001` ("Gate
  proposed drafts with vendored hook, caption, and phrase lints"); it was
  renumbered to `US-009` when that work landed on main (US-008). The worktrees
  and their branches were removed after recovery; only `main` remains.

## Pointers

- Definition of done: `definition-of-done.md`.
- Archive: `archive/` (empty). Never delete it.
- Landing reviews: `opus-reflexion-2026-11-19-wave2.md` (before the landing),
  `opus-audit-2026-11-19-landing.md` (closing audit of c6d7614),
  `opus-audit-2026-12-06-wave4.md` (closing audit of the wave-4 landing).
- No Scrum pack existed when this register was created, so there is no `docs/agile/`.
- Prior design docs live in `docs/superpowers/specs/`; the 2026-11-01 one drove the theme/niche/storyboard work already merged.
