# TestForge AI

**Vikash Anand** · Browser-based HTML lab, Windows test studio and private team workspace · 2.0 beta

[**Open TestForge AI in your browser →**](https://testforge-team-staging.up.railway.app)

## Try it without signing in

1. In **HTML lab**, open the failing login example. Expand a failed check to see the markup and a suggested fix. Use **Go to line** when an exact match is available.
2. Click **Load fixed sample** to compare the pass rate, or edit the code and click **Run checks**. Product and blog examples are also available.
3. Paste your own HTML or drop a file up to 200 KB into the editor. Add optional checks, one per line, such as `Button says Sign in`, `Input named email`, `Title contains Store` or `Page contains Checkout`.
4. Download JSON results or visit **My results** for session history and desktop summaries. Check exported files for sensitive markup before sharing. Refreshing clears the session.
5. Try **Checkout** for a separate pricing regression demo.

The lab uses deterministic checks for static markup, including form labels, heading order, duplicate IDs, image alternatives and fragment targets. HTML stays in the tab. The lab does not execute page scripts, check external URLs or certify accessibility compliance.

Anyone can use the public studio. **Team sign in** is for invited members who share results in the private workspace.

## Test your own app

Run tests against a trusted local app in Edge, Chrome or Firefox. Record actions, compare runs, schedule suites and inspect failures. The desktop app stores account workspaces locally and supports optional Qwen drafts.

## Start on Windows

Install Python 3.11 and Edge, extract the project and run Start.cmd. Create a local account and run the Northstar demo with both checkout builds. SetupWindows.cmd adds Firefox. SetupAI.cmd installs the optional local model. Use disposable test data and review generated actions before running them.

## Share a result

After a run, click **Team summary** and choose a safe title. Open **Team portal**, sign in with your personal access key and preview the JSON before sharing. The file includes the chosen title, outcome, browser, viewport, duration and step count. Team summaries are user-supplied, not verified evidence.

Owners can create and revoke viewer or editor keys. Editors can upload summaries. All members can read the single shared workspace. Keys remain valid until revoked. Sessions expire after eight hours or on a new sign-in. Keep keys out of source control.

## Staging service

The hosted component is a standalone Railway Bun function in cloud/index.tsx. Use one replica with a persistent volume at /data. Configure OWNER_HASH with the SHA-256 hex digest of a randomly generated 32-byte key encoded as lowercase hex. Hash the text without a trailing newline. Configure PORT and a Railway-generated HTTPS domain. Keep the key itself private. Use a fresh volume for a separate organization.

Only Stripe test keys are accepted. STRIPE_TEST_KEY and STRIPE_PRICE are optional. Test subscriptions use hosted Checkout and the customer portal. Active test subscriptions raise the stored summary limit from 100 to 1,000. Live billing is disabled. The sandbox integration requires merchant test credentials for end-to-end verification.

## Verification

- python -m unittest test_queue test_repository
- python smoke.py
- python cloud/test_cloud.py PATH_TO_BUN_EXECUTABLE

Run the commands with the desktop virtual environment. Cloud tests use a temporary in-memory database. Desktop tests create temporary accounts. GitHub Actions runs Windows checks. Railway source updates are separate from Git pushes.

The public demo runs in your browser. Playwright jobs for your own apps run on the local computer. Commercial launch still requires payment validation, operational recovery testing, privacy and licensing review, and production security review.
