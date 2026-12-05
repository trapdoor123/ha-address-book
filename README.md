# Address Book: Home Assistant add-on

A private address book for friends and family. It runs as a Home Assistant add-on and appears in the sidebar, including in the mobile app.

It covers:
- households, people and pets
- the Christmas card list, with tick-offs and Royal Mail last posting dates
- birthdays
- Avery J8163 address labels

See [`address_book/DOCS.md`](address_book/DOCS.md) for how to use it.

## Installing on Home Assistant OS

### Option A: from GitHub (recommended)
1. The repository is <https://github.com/trapdoor123/ha-address-book>.
2. In Home Assistant, go to **Settings → Add-ons → Add-on Store → ⋮ → Repositories**, add `https://github.com/trapdoor123/ha-address-book`, then close the dialog.
3. Find **Address Book** in the store and choose **Install**. The first build takes a few minutes, because the Supervisor builds the image on your machine.
4. Choose **Start**, and turn on **Show in sidebar**.

Updates: when a new version is pushed, Home Assistant offers **Update** on the add-on (Add-on Store → ⋮ → Check for updates to look straight away).

### Option B: as a local add-on
1. Install the **Samba share** or **Advanced SSH & Web Terminal** add-on.
2. Copy the `address_book` folder into the `addons` share, so you end up with `/addons/address_book/config.yaml`.
3. Go to **Settings → Add-ons → Add-on Store → ⋮ → Check for updates**. The add-on appears under **Local add-ons**.
4. Install and start it, and turn on **Show in sidebar**.

## Development

```bash
pip install -r address_book/requirements.txt pytest
python -m pytest tests

# Run locally on http://127.0.0.1:8099 (outside HA the ingress-only check must be relaxed)
cd address_book
DATA_DIR=./data ADDRESSBOOK_ALLOW_ALL=1 python -m uvicorn addressbook.main:app --port 8099 --reload
```

The stack is Python (FastAPI), SQLite, Jinja templates and a little plain JavaScript, with no external CDNs. Labels are generated with ReportLab.

Layout of `address_book/addressbook/`:

| File | What it does |
|---|---|
| `main.py` | App, ingress-only middleware, weekly background jobs |
| `db.py`, `audit.py` | Schema; every change recorded with the HA user, plus undo |
| `repo.py`, `christmas.py`, `birthdays.py` | Domain logic |
| `posting.py` | Royal Mail posting dates, bank holidays, post-by dates |
| `labels.py` | PDF label sheets |
| `importers/` | Excel and birthday CSV imports |
| `routes_*.py`, `templates/`, `static/` | Web UI |

`tools/todoist_birthdays_to_csv.py` converts recurring Todoist birthday tasks into the birthdays CSV. It was used once, for the migration.

### Rules for changes

1. Run the whole suite (`python -m pytest tests`) before every commit, and never weaken an assertion to make it pass (no `or True`, no deleted checks).
2. Never put user- or database-controlled text into SQL table or column names, URLs (`SUPERVISOR_URL` service paths, redirects) or `| safe` template output. Use `audit._check` / column checks, `web.safe_redirect_path`, `ha.valid_service_name` and plain autoescaped templates.
3. Check and bound every outside input where it enters: form fields, query parameters and imports. That means real calendar dates, allow-listed choices, finite numbers, integer ranges and upload sizes (`web.read_upload`).
4. Test deletions that cross foreign keys (such as emptying the Bin) with child rows filled in, and test undo on batches with several steps.
5. Write help text (in the app and in `DOCS.md`) for someone using the add-on for the first time. Describe how things work, never how they used to work or what changed in which version; that belongs in `CHANGELOG.md` only. Add help text where a new user would need it, and nowhere else.

When `static/app.js` or `static/app.css` changes, bump its `?v=` number in `templates/base.html` so the Home Assistant app doesn't keep an old copy. Bump `version` in `config.yaml` (and `__init__.py`) and add a `CHANGELOG.md` entry for every release.
