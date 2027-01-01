# Sidebar page: pairing and closed files

**Goal:** an administrator can pair a device and see which files agents cannot open, from the sidebar page (#12, #13).

**Design:** "Sidebar page" in the [first design](../specs/2026-12-29-t3-code-app-design.md).

The user decided on 2027-01-01: a QR code, yes. The list has YAML files and folders in `/config` only.

- [x] **The list.** `config_access.py` notes private YAML files and folders, except hidden ones, in `rules.json`.
- [x] **Pairing.** `page/pair.mjs` takes the code from T3's command, and makes the link and the QR code itself. `t3.mjs` and `server.mjs` offer `POST /api/pair`.
- [x] **The address.** The option `external_url`, or the machine's address if port 3773 is open. `init` writes it to `/run/t3-app/address`.
- [x] **The page.** Two new sections. Links for the T3 Code app (`t3code://pair`, as `t3 pair` prints it) and for the browser.
- [x] **Checks.** `tests/lint.sh`, `tests/run.sh`, `tests/container.sh`; the QR code in a screenshot of the page was read back.
- [x] **ASK**, then push, open the pull request with `Closes #12` and `Closes #13`, and merge when the checks pass.
- [x] **ASK**, then release (0.8.0).
- [ ] **On the real Home Assistant:** pair from a computer with the QR code, and from a phone. (Done by copying the link. The app link opened T3's phone app with "Route not found": its source has no such route, so the page offers it on computers only.) Compare the list with what an agent can open. With an account that is not an administrator, try to open the page (#20).
