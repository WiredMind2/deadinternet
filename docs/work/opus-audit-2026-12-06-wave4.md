## 1. Per-story verdicts

| Story | Verdict | Evidence |
|---|---|---|
| US-041 backup/export | **VERIFIED** (one register issue) | `__main__.py:106-108`: the copy uses `Connection.backup`. `:117`: media is copied with `copytree`. `:125`: the prune keeps the newest 14. `db.py:1410` plus `_EXPORT_TABLES`: 15 tables, including `tracking_codes`. `app.py:359`: 503 when the file is missing. All of these have tests in `tests/test_backup_export.py:52-152`. The register disagrees with itself: `US-041.md:4` says **Status: Done**, not "In progress", and `docs/work/README.md` lists the story as Ready. |
| US-042 click hardening | **PARTIAL** | The door 404 is real (`public_app.py:85`), as are the `tracking_codes` index (`db.py:687-761`), the salt plus hash plus agent fields, dedupe (`db.py:1176`), bots, the no-store/no-referrer headers, WAL (`db.py:403`) and the 30s busy timeout (`public_app.py:130`), all with tests. Two gaps: the "30s busy timeout" does not survive on the admin app (P2 below), and the XFF handling trusts the leftmost entry (P1 below). |
| US-043 fuzzers | **PARTIAL** | All 13 rewritten. No blanket except survives (AST test at `test_fuzz_harnesses.py:190`). Each harness runs against temp state, and a test checks that `data/` size and mtime don't change. The claimed AST ban on **real-DB imports** only covers `main_fuzzer` (uvicorn, `__main__`, `main_public`; `:178-186`). Nothing generic bans `_db_path` or `data/`. AC4 is checked, but the branch-protection note only lives in `US-043.md:14`; it was never folded into `docs/work/README.md`. The story file also says Done. |
| US-044 settings | **PARTIAL** | Backend VERIFIED: allowlist (`app.py:244`), strict int ge=0, 404 on an unknown key, and `test_settings.py` covers 1.5, "five", None and True. **The dashboard panel is broken in the documented dev setup:** `App.jsx:1879` sends PUT `/settings/render_cap`, but `web/vite.config.js` has no `/settings` proxy entry. AC4 has no test (`web/` has no test runner), and the story file says Done. |
| US-045 TTS command | **PARTIAL** | Stdin text, stdout bytes, timeout passed, the command wins over the key stub, and a real-subprocess test exists (`faceless.py:52-85`, `test_faceless.py`). The "RENDER_TIMEOUT_SEC bound" claim is **false on Windows** (P1 below). The timeout test monkeypatches `subprocess.run`, so it never sees the problem. |
| US-046 CI | **PARTIAL (as declared)** | The matrix, choco ffmpeg and the contract step are present (`ci.yml`). ACs 1, 2 and 4 are unchecked and honestly labelled. AC3's "fails 3 drift modes" claim rests on a manual fixture run (status note in `US-046.md`); no test in `tests/` exercises the script. The script does not check that every dashboard path is covered by a vite proxy prefix, which is how it passed while the US-044 bug is live. |
| US-047 Post/Results | **PARTIAL** | Views-null is VERIFIED (`app.py:849-865`, 5 tests in `test_views_honesty.py`, 2 flipped tests). The sequencing token, newest-wins prefill, busy guard and `parent_ids` rendering are in `App.jsx`, and the code reads correctly. All four frontend ACs are untested: there is no web test runner, only the build. |
| US-048 locked migrations | **VERIFIED** | `_locked_write` (`db.py:431`) wraps click_log, unique_codes, snapshot_time_order, tracking_code_index, click_audit and click_salt (double-checked under the lock). There is a mechanism test (first statement is BEGIN IMMEDIATE) and two-boot race tests. Normalization is tested with mixed offsets, the space separator and an unparseable value, and `add_snapshot` stores canonical time. |

## 2. New bugs

- **[P1] `web/vite.config.js` (no `/settings` key)**: the US-044 "Save render cap" call (`App.jsx:1879`) goes to the vite dev server, which proxies only the 13 listed prefixes. Vite's SPA fallback only covers GET and HEAD, so the PUT should come back 404 and the panel shows an error. Nothing is stored. The contract check passes because it only checks proxy→route, never dashboard-path→proxy.
- **[P1] `render/faceless.py:62-70` (Windows timeout)**: `subprocess.run(..., shell=True, capture_output=True, timeout=…)`. On timeout, CPython kills only `cmd.exe`, then on Windows calls `process.communicate()` with **no timeout**. The grandchild (the README's own `powershell …` SAPI example) still holds the stdout pipe, so the render thread blocks until the engine exits, possibly forever. On POSIX the engine is orphaned but `run()` returns. Quoting is fine: the text goes through stdin and is never interpolated, and the command comes from the operator's environment.
- **[P1] `public_app.py:144` (XFF leftmost)**: with `public_trust_proxy` on, the code takes `split(",")[0]`, which is the client-controlled end. A standard proxy appends, so an attacker who sends `X-Forwarded-For: <random>` gets a fresh dedupe identity and a fresh flood bucket on every request. That defeats both the 30-minute dedupe and the flood guard, and grows the guard's table. Use the rightmost entry, or the entry at a configured hop count.
- **[P2] `public_app.py:58` (flood guard memory)**: `hits.append(now)` runs even once the address is over the limit, so one address's deque holds every timestamp from the last 60s (unbounded per address under a fast hammer). The 1024-call sweep only drops quiet addresses. With many addresses (IPv6 rotation, or the XFF spoof above) the dict grows without bound inside each 60s window. Fix: cap each deque at limit+1 and cap the number of addresses tracked.
- **[P2] `db.py:1176` (dedupe scan)**: the dedupe query filters on `tracking_code, ip_hash, created_at`, but the only clicks index is `clicks_experiment`. Every public hit full-scans `clicks` while holding the write lock (BEGIN IMMEDIATE), so cost grows with the log. That works against "survive load". Add an index on `clicks(tracking_code, ip_hash, created_at)`.
- **[P2] `api/app.py:277` (WAL plus `_share_sqlite`)**: WAL survives the reopen because it lives in the file. The Store's `timeout=30.0` (`db.py:397`) does not: the admin app's reopened connection falls back to the 5s default, and only the public app raises it again. If an admin `_write` hits SQLITE_BUSY after its implicit BEGIN, the transaction stays open, and every following `_locked_write` (insert, save, add_click) fails with "cannot start a transaction within a transaction" until some later `_write` commits. `_locked_write` never checks `in_transaction`. Fix: pass `timeout=30.0` in `_share_sqlite`, and rollback or assert at the top of `_locked_write`.
- **[P2] `public_app.py:85` (legacy codes)**: the door regex now 404s any stored code containing characters outside `[A-Za-z0-9._~-]`. A code minted before US-024 and already published would stop redirecting, and no migration renames such codes. I didn't check whether any real row qualifies.
- **[P2] `db.py:744` with `/export` and backups (salt next to hashes)**: `click_ip_salt` sits in `settings`, beside `clicks.ip_hash`, in both the export and every backup. A salted SHA-256 over the IPv4 space can be reversed by brute force in minutes, so "never stores the raw IP" is weaker than the docs suggest.
- **[P2] README SAPI example**: `[Console]::In.ReadToEnd()` decodes stdin with the console code page, while the adapter writes UTF-8. Accented beat text will likely be mis-spoken. Not verified.
- **Hot spots with nothing found:**
  - **Deadlock or nesting under `_ThreadSafeStore`:** none. No locked unit calls `_write` or `set_setting`; the only nested calls are `get_setting` reads. Every store method takes the per-call lock once, and BEGIN IMMEDIATE rules out read-to-write upgrade deadlocks across processes.
  - **`tracking_codes` drift:** none material. The sync runs in the same transaction as the `money_json` write, the boot rebuild runs after the US-024 dedupe, and the `UNIQUE` index on experiments fires first on duplicates. One theoretical edge: legacy JSON numeric codes, where 5 and "5" would collide in the TEXT primary key.
  - **Views-null blast radius:** contained. The only Python consumer is `/results` (`app.py:618`). Frontend `viewsOf` and `show` already treat null as "—".
  - **WAL plus `Connection.backup`:** consistent, because the backup reads WAL frames.

## 3. Coverage debts (follow-up story)

1. A contract-check test suite: the 3 drift modes as pytest fixtures, plus a new rule that fails when a dashboard path has no proxy prefix.
2. Web tests (vitest or RTL) for the US-047 sequencing and prefill, the busy guard, and the US-044 panel.
3. A real stuck-child timeout test for `command_speaker` (shell spawning a grandchild that sleeps), run on the Windows CI leg.
4. A backup taken while a writer holds an open WAL transaction (the test closes the store first).
5. Flood guard: memory bounds and many addresses; XFF spoofing with trust on.
6. `_locked_write` entered with a leftover open transaction.
7. A dedupe performance or index assertion.
8. A generic AST/import ban on `_db_path` and `data/` across all harnesses, which is what US-043 claims.

## 4. Go / no-go

**No-go as it stands, but close.** The backend core is sound and well tested: the US-048 locking, the US-042 index and dedupe, the US-041 backup and export, and the views-null change. Two P1s block the landing. The US-044 dashboard panel looks shipped but is dead in the only documented dashboard setup, and the green contract check hides that. The TTS timeout, the safety bound US-045 advertises, does not hold on the operator's own platform. The XFF leftmost-trust P1 only bites when the opt-in setting is on, but it is a one-line fix and belongs in this landing. Fix those three: add `/settings` to the vite proxy and add the missing contract rule; kill the process tree on timeout (`Popen` plus `taskkill /T /F`, or `CREATE_NEW_PROCESS_GROUP`) instead of `run(timeout=)`; take the rightmost XFF hop. Also reconcile the register: three stories say Done, the index says Ready, and the US-043 note is not in the README. After that this is a go. The P2s can become follow-up stories.

## WHAT I COULD NOT CHECK

- Running anything: the suite, the web build, the contract script, or the 369 passed / 95.60% claim. Plan mode is read-only, so I did not execute code.
- The vite 404 on PUT `/settings/...` is inferred from how Vite's proxy and SPA fallback behave, not observed live.
- The Windows `subprocess.run` timeout hang is inferred from CPython's `run()` source (Windows path calls `communicate()` again after `kill()`), not reproduced.
- Whether the backup file inherits WAL mode from the source header, and whether sqlite resets it.
- Any GitHub Actions run of the 4-leg matrix (US-046 ACs 1, 2 and 4), and whether choco ffmpeg works on the runner.
- Whether the live lab has legacy tracking codes outside the safe regex, or numeric JSON codes.
- Whether the SAPI example garbles accented text, and the espeak-ng/Piper commands (both cited, not run).
- Real atheris runs of the harnesses. I only saw them driven by a stub FuzzedDataProvider in the tests.
- The frontend behaviour of the US-047 changes in a browser.

Model: claude-opus-5-5
