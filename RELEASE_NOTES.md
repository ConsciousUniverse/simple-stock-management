# Release Notes

## v5.5.0-beta (2026-11-30)

This release acts on a further security review: it removes every address, page and API action the app does not use, adds a three-strikes lockout to the change password pages, stops notification emails being written to the log file, adds a limit on the size of spreadsheet uploads, keeps every quantity within what the database and spreadsheets store exactly, names a missing environment variable at startup instead of crashing, and fixes two timing problems with cancelling and sending transfer requests. A further review of this release's own changes found no new issues. It changes the database and removes several addresses, so read the [upgrade notes](#upgrade-notes-for-deployers) before deploying.

### Security

- **Unused addresses and pages removed.** Every route was served twice (also under `/api/api/`), and the app also answered at addresses its page never uses: the browsable API (HTML pages for every API endpoint) and its login page at `/api/auth/login/`, an index of the API at `/api/`, format suffix addresses such as `/api/items.json`, descriptions of each endpoint in answer to OPTIONS requests, single-item addresses for items, shop stock and transfer requests, PATCH on items, and Django's built-in password reset by email pages. All are gone; outside the admin section, the app now answers only the 18 addresses its page uses. The password reset by email pages came with Django's account pages, were not linked from anywhere in the app, and let a password be reset by email even with password changes switched off. The app's own change password page and the `ALLOW_PW_CHANGE` setting are unchanged.
- **Three strikes on the change password pages.** The app's change password page and the admin section's both allowed unlimited guesses at the current password from a logged-in session. A wrong current password on either now counts as a failed login for the user, so after three (`AXES_FAILURE_LIMIT`) the user is logged out and the account is locked for the cool-off time (`AXES_COOLOFF_TIME`), as at the login page; strikes on all three pages add up. The password fields are masked in the record django-axes keeps of each failed attempt.
- **Notification emails no longer written to the log file.** With email notifications switched off, each email that would have been sent, including the managers' and the shop user's email addresses and the order lines, was written to the log file. The log now only says that no email was sent.

### Fixed

- **Cancelling at the same moment as a send or a dispatch.** A cancel read the transfer request, checked it, and then deleted it, so a cancel that overlapped a dispatch reported success even though the stock had moved, and a shop user's cancel that overlapped their own send could remove a request that had just been sent. The cancel is now a single conditional delete, so the database settles which one wins.
- **Sending transfer requests.** The managers were emailed before the requests were marked as sent, so a cancel or amendment made while the email was going out went through, leaving the email out of step with the requests, and a request added during the send was marked as sent without being in the email. The requests are now marked as sent first, and the email lists exactly those.
- **Very large quantities.** Quantities up to 9,223,372,036,854,775,807 were accepted, but spreadsheets store numbers as floating point, so values above about 9 quadrillion did not survive the app's own export and re-import; a dispatch that pushed a shop's stock past the database's limit turned it into an inexact decimal; and an upload with an oversized quantity failed with only a general error, while negative quantities were stored and fractions silently cut to whole numbers. Every quantity is now a whole number from 0 to 2,147,483,647: item edits, transfer requests and dispatches refuse anything larger, and an upload containing a quantity outside that range, a fraction, text or an empty quantity cell is refused with a message naming the row.
- **Missing environment variables.** A missing or empty required variable in the `.env` file crashed the app at startup with an unrelated error, or, for `DJANGO_ALLOWED_HOSTS`, made every request fail with a 400. Startup now stops with a message naming the variable.

### Added

- **'Maximum upload size (MB)' setting**, under SSM > App Configuration > Configuration Options, 2 MB by default. Larger spreadsheets are refused before they are opened, because loading a spreadsheet takes roughly 85 times its file size in memory, which could exhaust a server with little memory.

### Upgrade notes for deployers

- **Database migrations needed.** This release adds a column for the new setting and a limit on item quantities. Back up the database, then run `python manage.py makemigrations stock_manager` and `python manage.py migrate` before starting the new code; until then, every request that reads the app configuration, including the stock lists, fails with a server error.
- **Addresses removed.** Anything other than the app's own page that used the removed addresses stops working: `/api/api/...`, `/auth/user/` (now only at `/api/auth/user/`), `/api/` and the `.json` addresses, single-item reads such as `/api/items/<sku>/`, PATCH on items, OPTIONS requests, the browsable API and its login page, and Django's built-in password reset by email pages (`/accounts/password_reset/` and the pages it led to). The app's own change password page and the `ALLOW_PW_CHANGE` setting are unchanged.
- **Reverse proxy.** The README now states that the app must not be run without a TLS-terminating reverse proxy in front of it, with gunicorn listening only on a Unix socket or on localhost. Check that the proxy sets the `X-Forwarded-Proto` header itself rather than passing on the client's (in NGINX, `proxy_set_header X-Forwarded-Proto $scheme;`).
- **Required environment variables.** `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `DB_NAME`, `AXES_FAILURE_LIMIT`, `AXES_COOLOFF_TIME`, `ALLOW_PW_CHANGE` and `LOG_FILE` must all be set and not empty; a working `.env` already sets them all.
- **Spreadsheet quantities.** Uploads containing negative or fractional quantities, which were previously accepted, are now refused; correct the named row and upload again.

## v5.4.0-beta (2026-11-29)

This release tightens the transfer rules, adds a setting for shop user cancellations, and fixes two low-risk issues found in a further security review. It changes the database and renames one dependency, so read the [upgrade notes](#upgrade-notes-for-deployers-1) before deploying.

### Security

- **List sorting limited to the page's columns.** The warehouse, shop and transfer lists accepted any database field as a sort order, including fields reached through other tables, which let a shop user work out which items other shops had requested and roughly how much stock they held (password hashes could be sorted on, but not read). An unknown field also caused a server error. The lists now accept only the columns the page sorts by, and ignore anything else.
- **Deprecated `dotenv` package replaced.** The Pipfile named `dotenv`, a deprecated package from a different publisher that contains no code and only pulls in `python-dotenv`, so every install trusted an extra PyPI account for no benefit. The Pipfile now names `python-dotenv` directly.

### Fixed

- **Dispatch needs a sent transfer request.** A manager could dispatch stock when no transfer request existed, dispatch a request the shop user had not yet sent, or dispatch the same request twice from a page that had not been refreshed, moving the stock twice. Dispatch now uses up the sent request in the same database transaction as the stock move, and is refused when there is no sent request to use.
- **Stock can only be dispatched to shop users.** Dispatching to a user outside the 'shop_users' group is now refused.
- **Cancelling a request that has gone.** Cancelling a request that had already been dispatched or cancelled returned a generic error, and logged it as unexpected; it now says there is nothing to cancel.
- **Deleted items.** A deleted item could still be requested and dispatched; both are now refused. Deleting an item also removes its pending transfer requests, and a request left over for a deleted item can still be cancelled.
- **Maintenance mode values.** Switching maintenance mode with a value the database could not read as true or false, such as `"abc"`, `null` or the lowercase string `"true"`, caused a server error. The API now accepts only true or false, sent as JSON booleans or as strings in any case, and answers anything else with a clear error; that includes `1`, `0`, `"t"` and `"f"`, which were previously read as true or false. The page sends JSON booleans, so it is unaffected.
- **Transfer quantities.** The API accepted quantities such as `" 5 "`, `"+5"`, `"1_0"` or digits from other writing systems; it now accepts only whole numbers written with the digits 0 to 9, and the page refuses anything else before sending it.
- **Shop user cancellations enforced by the API.** The page greys out a shop user's Cancel button once a request has been sent, but the API still accepted the cancel. The API now refuses it too, unless the new 'Allow shop user cancellations' setting is switched on. Managers can always cancel.
- **One transfer request per shop user and item.** Two simultaneous first requests from a shop user for the same item could create two requests; the database now allows only one, and the second request amends the first.

### Added

- **'Allow shop user cancellations' setting**, under SSM > App Configuration > Configuration Options. It is off by default, because managers may be emailed a request and dispatch it before they see a cancellation in the app.

### Upgrade notes for deployers

- **Database migrations needed.** This release adds a column for the new setting to the app configuration table, and allows only one transfer request per shop user and item. Back up the database, then run `python manage.py makemigrations stock_manager` and `python manage.py migrate`. If the database already holds two transfer requests for the same shop user and item, `migrate` stops without changing anything; delete one of them and run it again.
- **Dependency renamed.** `python-dotenv` replaces `dotenv` in the Pipfile. It was already installed, as the only thing `dotenv` pulled in, so nothing changes when the app runs; `pipenv run pip uninstall dotenv` removes the old package from an existing install.
- **Shop users can no longer cancel a sent request through the API.** Switch on 'Allow shop user cancellations' to allow it, as before.

## v5.3.1-beta (2026-11-29)

This release fixes one bug in the transfer API. It adds no dependencies and changes no settings or database tables.

### Fixed

- **Cancel flag sent as a JSON boolean.** The complete-transfer endpoint treated only the string `"true"` as a cancel, so a client that sent the flag as a JSON boolean had a manager's cancel treated as a dispatch (which moved the stock to the shop whenever a valid quantity came with it) and a shop user's cancel refused. A JSON `true` now cancels, as do the strings `"true"` and `"True"`. The app's own frontend sends the string, so it was not affected.

## v5.3.0-beta (2026-07-06)

This release adds a full automated test suite, fixes a batch of functional
bugs surfaced by that suite, and completes a focused security review whose
findings have all been fixed. It introduces no new runtime dependencies; the
test tooling is a development-only dependency.

> **Versioning note:** this version number was chosen to signal a significant
> security-and-testing milestone. Adjust it to your own scheme if preferred.

### Security

A focused security review was carried out for this release. All identified
issues have been fixed, and several defence-in-depth measures added. This is
not a substitute for a professional third-party audit; continue to deploy
with the precautions in the README.

- **Stored cross-site scripting (XSS) fixed.** Item SKUs and descriptions
  (and shop usernames) were rendered into the dashboard without escaping, so a
  hostile value stored in the database executed as script in the browser of
  every user who viewed it. All server-supplied values are now HTML-escaped on
  render, and the transfer/delete action buttons no longer build inline
  `onclick` handlers from the SKU (they use delegated handlers reading data
  attributes).
- **Broken access control on item creation fixed.** `POST /api/items/` had
  no manager check (unlike update and delete), letting any authenticated user
  create or silently reactivate warehouse items. It is now restricted to the
  `managers` group.
- **Insecure direct object reference (IDOR) on transfer cancellation fixed.**
  The complete-transfer endpoint trusted the `shop_user_id` in the request
  body, so a shop user could cancel another user's pending transfer.
  Non-managers may now only cancel their own transfers.
- **Excel/CSV formula injection on export fixed.** Exported spreadsheet
  cells beginning with a formula trigger (`= + - @`) are now neutralised so
  they are not executed when a manager opens the downloaded file.
- **HTTPS/cookie hardening added.** When `DEBUG` is off, the app now sets
  `Secure` session and CSRF cookies, `SESSION_COOKIE_HTTPONLY`, HSTS,
  `SECURE_SSL_REDIRECT`, and content-type nosniff, and trusts the reverse
  proxy's `X-Forwarded-Proto` header (`SECURE_PROXY_SSL_HEADER`). See the
  upgrade notes below.
- **Content-Security-Policy added.** A new middleware
  (`ssm.middleware.ContentSecurityPolicyMiddleware`) sets a CSP that
  allow-lists script/style sources to the app's own origin and the jQuery /
  Bootstrap CDNs, restricts outbound connections to same-origin, and forbids
  `eval`/WebAssembly. As defence-in-depth this blocks an injected payload from
  loading an external cryptominer or malware script and from exfiltrating data
  to an external server.
- **Read-only stock/transfer API hardened.** The `shop_items` and
  `transfer_items` endpoints are now read-only (stock is only ever moved via
  the dedicated transfer/complete endpoints), removing unused write verbs.

A follow-up review pass added further defence-in-depth:

- **API error messages no longer leak internals.** The transfer, submit and
  complete-transfer endpoints returned the raw text of any caught exception,
  so an unexpected internal error could disclose implementation detail
  (CWE-209). Unexpected errors are now logged server-side and answered with a
  generic message; intentional business-rule messages (e.g. "Not enough
  stock") are unchanged.
- **Notification email output escaped.** Item SKU/description and the
  requesting user's name and email are now HTML-escaped in the notification
  email body, preventing markup injection into the message sent to managers
  (CWE-116).
- **Dashboard greeting escaped.** The username shown in the header greeting was
  interpolated via `.html()` without escaping; it is now escaped, consistent
  with the rest of the frontend.

### Fixed

- **Brute-force lockout was global.** The django-axes lockout keyed on a
  deliberately-nulled client IP as well as username, so three failed logins by
  anyone locked out every user. Lockout is now per-username.
- **Single-sheet spreadsheet uploads.** A workbook containing only a
  "Warehouse Stock" or only a "Shop Stock" sheet now imports correctly instead
  of returning an error, and per-sheet deletions no longer touch data governed
  by the absent sheet.
- **Unstable pagination.** The shop-item and transfer-item lists now have a
  deterministic default ordering, so rows no longer shift between pages.
- **Transfer request robustness.** A missing or non-string transfer quantity
  now returns a clean validation error instead of a 500, and a JSON numeric
  quantity is accepted.
- **Fresh-install crashes.** The app configuration accessors no longer raise
  when the configuration row does not yet exist (e.g. immediately after
  install); they fall back to defaults.
- **Edit-lock status endpoint.** `GET /api/get_edit_lock_status/` now requires
  authentication (it was open and CSRF-exempt).
- **Pagination page size.** The page size is now capped at the configured
  maximum and falls back sanely for invalid or non-positive values.
- **Email notifications.** An empty recipient address no longer aborts the
  whole notification send.
- **Logging config.** Removed a duplicate logging handler definition in
  settings.
- **Transfer dispatch quantity/stock integrity.** Dispatch now requires a
  positive integer quantity (a negative value previously inflated warehouse
  stock), and the warehouse decrement is a single atomic conditional update,
  so concurrent dispatches cannot oversell.
- **Removed a dead API endpoint.** The unused `auth/token/` token-auth
  endpoint (token authentication was never configured) has been removed.

### Added: automated tests

- A full **pytest** suite covering models, serializers, pagination, the REST
  API and permissions, the transfer lifecycle, Excel import/export and the
  custom-schema converter, the email service, authentication and lockout, and
  the management commands.
- **Playwright** browser-based end-to-end tests driving the real jQuery
  frontend (login, search, the transfer request/dispatch/cancel flow,
  maintenance mode) plus explicit XSS and CSP regression tests.
- New development dependencies: `pytest`, `pytest-django`, `pytest-playwright`.

### Upgrade notes for deployers

- **No new runtime dependencies.** Deploying with `pipenv install --deploy`
  (without dev packages) requires no changes.
- **Behind a reverse proxy (production, `DEBUG=False`):** the app now enables
  `SECURE_SSL_REDIRECT` and `Secure` cookies and reads
  `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")`. Ensure your
  TLS-terminating proxy sets/forwards `X-Forwarded-Proto: https`, otherwise
  you may see redirect loops or cookies that fail to set.
- **Content-Security-Policy:** the policy allow-lists the jQuery and Bootstrap
  CDN hosts used by the templates. If you change those CDN URLs, update
  `CONTENT_SECURITY_POLICY` in `ssm/settings.py` to match, or the resources
  will be blocked.
- **CSRF cookie is intentionally readable by JavaScript** (not `HttpOnly`),
  because the frontend reads the token from it; this is by design, not a
  regression.

### Running the tests

```bash
pipenv install --dev
pipenv run playwright install chromium   # one-time, for the browser tests
pipenv run pytest                        # full suite (includes browser e2e)
pipenv run pytest -m "not e2e"           # backend only, no browser needed
```
