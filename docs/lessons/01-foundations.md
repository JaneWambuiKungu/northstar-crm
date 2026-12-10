# Lesson 1: Foundations

**Goal of this lesson:** by the end you will have Northstar running on your
own Windows laptop, you will have run its automated tests, and you will be
able to explain to Bob what every moving part is and why it is there.

**Time:** about 2 hours, including installs.

---

## Part 1. What a web app actually is

When Mary opens Northstar in her browser, four things are involved:

```
 Browser (Mary's laptop)
     |  1. HTTP request: "GET /pipeline"
     v
 Web server (gunicorn)  --->  Application (our Python code, Flask)
                                    |  2. SQL query: "SELECT ... FROM opportunity WHERE ..."
                                    v
                               Database (Postgres in Azure, SQLite on your laptop)
                                    |  3. rows come back
                                    v
                               Application turns rows into an HTML page
     ^  4. HTTP response: the HTML page
     |
 Browser draws the page
```

- **The browser** only ever sees HTML, CSS and JavaScript. It never sees the
  database, the passwords or the code that decides who sees what. That is why
  access rules live on the server (`app/rbac.py`), never in the page.
- **The application** is the code in the `app/` folder. It receives a
  request, checks who you are, asks the database for the rows you are allowed
  to see, and builds a page.
- **The database** is where the truth lives. Excel had seven copies of the
  truth (one per tab), which is why the numbers never reconciled. Northstar
  has exactly one.
- **HTTP** is the language browser and server speak. Every click is a
  request with a *method* (`GET` to read, `POST` to change something) and a
  *path* (`/pipeline`, `/opportunities/42`). The server answers with a
  *status code*: `200` OK, `302` go somewhere else (for example the sign-in
  page), `403` you are not allowed, `404` not found, `500` the server broke.

**Check yourself:** when a specialist opens a deal from another solution
area by typing its number into the address bar, which status code should
come back? (Answer at the end.)

## Part 2. The tools you will install, and why

| Tool | What it is | Why Northstar needs it |
|---|---|---|
| **Windows Terminal + PowerShell** | A text window where you type commands | Every developer tool is driven from here. Faster and more exact than clicking. |
| **Git** | Version control: a full history of every change to every file | You can see who changed what and when, undo mistakes, and work on a change without breaking the live app. |
| **GitHub** | A website that hosts Git repositories | The single shared copy of the code. Azure deploys from it automatically (stage 5). |
| **Python 3.12** | The programming language Northstar is written in | It is also the main language of data and AI engineering, so it is your core skill. |
| **VS Code** | A code editor | Reads the code with colours, finds things, and runs a terminal inside it. |

We use Python **3.12** because that is the version the app runs on in Azure
(see `Dockerfile`). Matching versions everywhere avoids "works on my
machine" bugs.

## Part 3. Install everything (Windows)

Open **PowerShell** (press the Windows key, type `PowerShell`, press Enter)
and run these one at a time. `winget` is Windows' built-in app installer.

```powershell
winget install --id Git.Git -e
winget install --id Python.Python.3.12 -e
winget install --id Microsoft.VisualStudioCode -e
```

Close PowerShell and open it again so it picks up the new programs, then
check each one answers:

```powershell
git --version
py -3.12 --version
code --version
```

If a command says "not recognized", close every PowerShell window and open
a new one. If it still fails, restart the laptop.

Tell Git who you are (this name appears on every change you make):

```powershell
git config --global user.name "Jane Wambui Kungu"
git config --global user.email "the email on your GitHub account"
```

## Part 4. Get the code

```powershell
cd $HOME
mkdir code
cd code
git clone https://github.com/JaneWambuiKungu/northstar-crm.git
cd northstar-crm
```

Windows will open a GitHub sign-in window the first time. Sign in, and Git
remembers it.

What just happened: `git clone` copied the whole repository, **including
its full history**, to your laptop. Try:

```powershell
git log --oneline
```

Each line is one *commit*: a saved snapshot with a message explaining why.
Read them from the bottom up and you have the story of the build so far.

## Part 5. A private Python environment

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell refuses with "running scripts is disabled", run this once and
try again:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Your prompt now starts with `(.venv)`. A *virtual environment* is a private
copy of Python just for this project, so the exact library versions in
`requirements.txt` cannot clash with anything else on your laptop. Install
them:

```powershell
pip install -r requirements.txt pytest
```

Open `requirements.txt` in VS Code (`code .` opens the whole folder). Every
line is a library with an exact version, pinned with `==`. Pinning is what
makes the app behave the same on your laptop, in GitHub and in Azure.

## Part 6. Run the tests first

Professional teams run the tests before touching anything, so they know
the starting point is healthy.

```powershell
python -m pytest tests -v
```

You should see every test pass (8 when this lesson was written; the number grows each stage). Read `tests/test_rbac.py`: each test builds a
tiny fake world (one AI deal, one Security deal, Mary, Ted, an AM, Bob) and
proves Mary cannot see Ted's deal. `tests/test_dev_auth.py` proves the
local sign-in page from Part 7 can never be switched on in production.

These tests run automatically on GitHub every time code is pushed (see
`.github/workflows/deploy.yml`). That is **continuous integration**: a
broken change is caught minutes after it is written, not by Bob.

## Part 7. Run the app on your laptop

```powershell
copy .env.example .env
```

`.env` holds settings for *your* laptop. It is listed in `.gitignore`, so
it can never be pushed to GitHub. That matters later when it holds real
secrets. Open it in VS Code and read the comments.

Now build the database, import the workbook, and create test users. Put
the workbook into a `data` folder inside the project first (the `data`
folder is also git-ignored, so client data never reaches GitHub):

```powershell
mkdir data
# copy the Northstar workbook into the data folder, then:
flask db upgrade
python -m scripts.seed_from_excel "data\<the workbook file name>.xlsx"
flask dev-users
flask run
```

What each line does:

1. `flask db upgrade` runs the **migrations** in `migrations/versions/`:
   step-by-step scripts that create the tables. Lesson 2 goes deep on these.
2. `seed_from_excel` reads all seven specialist tabs and loads them into
   one set of tables. It prints a line per specialist and writes
   `data_quality_report.csv` listing the rows it refused to trust. Open that
   file: those are the rows that made Excel not reconcile.
3. `flask dev-users` creates one local test user per role.
4. `flask run` starts the web server. Leave this window open.

Open <http://localhost:5000> in your browser. You land on a local sign-in
page that only exists on your laptop. Sign in as **Test specialist: Mary
Mutiso**, open Pipeline, and count her deals. Then go back to
<http://localhost:5000/dev/login>, sign in as **Test Management user**, and
compare. This is the access model working, live.

Results measured when this lesson was written:

| Signed in as | Deals visible |
|---|---|
| Management | 546 (all) |
| Mary (AI, FastTrack) | 90 |
| Ted (Security) | 182 |
| Anne Njoroge (account manager) | 112 |
| New user with no role yet | 0 |

The seven specialists' counts add up to exactly 546. No deal is lost and
none is counted twice. That is reconciliation, and it is the property Excel
could not guarantee.

Stop the server with `Ctrl + C`.

## Part 8. A map of the code

```
northstar-crm/
  app/
    models.py        the tables, as Python classes (lesson 2)
    rbac.py          who can see what: the single enforcement point (lesson 4)
    auth.py          sign-in with Microsoft Entra ID (lesson 4)
    dev_auth.py      laptop-only sign-in, refuses to run in production
    routes/          one file per area: what happens for each URL
    templates/       the HTML pages
    static/          CSS and JavaScript (the drag-and-drop pipeline board)
    excel_export.py  rebuilds an Excel file from the database (lesson 9)
  migrations/        database change scripts (lesson 2)
  scripts/           the one-time workbook import (lesson 3)
  tests/             automated proofs that the rules hold
  infra/main.bicep   the Azure resources, written as code (lesson 5)
  Dockerfile         how the app is packaged for Azure (lesson 5)
  .github/workflows/ what GitHub runs on every push (lesson 5)
```

## Part 9. What changed in this stage, and why

| Change | Why |
|---|---|
| Local sign-in page (`app/dev_auth.py`), off by default | You can run and test the app before IT registers the Entra app. Guarded three ways and tested, because a forgotten debug login is one of the most common real-world security holes. |
| `.env.example` now defaults to SQLite and needs no database server | A beginner-friendly laptop setup. Azure still uses Postgres. |
| `psycopg2-binary` 2.9.9 to 2.9.10 | The old version would not install on Python 3.13. Found by actually installing, not by reading. |
| `data/` and `*.xlsx` git-ignored | Client data must never be pushed to GitHub, even to a private repo. |
| Lorraine Cheruiyot merge | "Lorainne Tich" and "Lorraine Cheruiyot" were one person typed two ways. Account managers went from 15 to 14. |

## Exercises

1. Run `git log --stat -3`. For each of the last three commits, explain in
   one sentence what changed and why.
2. In `.env`, set `FLASK_ENV=production` and run `flask run`. Read the
   error. Which file and line stopped it, and why is that a good thing?
   Set it back to `development`.
3. Sign in as Ted and open <http://localhost:5000/opportunities/1>. What
   status code do you get, and which function in `app/rbac.py` produced it?
4. Open `data_quality_report.csv`. Pick one flagged row, find it in the
   original workbook, and write down what was wrong with it.

**Answer to the Part 1 question:** `403 Forbidden`. The server knows who
you are but you are not allowed to see that record. `require_can_view` in
`app/rbac.py` enforces this on every single-record page, so guessing a
number in the URL does not get around the rules.

## Words to know

| Term | Meaning |
|---|---|
| Repository (repo) | A project folder tracked by Git, with its full history |
| Commit | One saved, described snapshot of changes |
| Push / pull | Send your commits to GitHub / fetch others' commits from it |
| Virtual environment | A private Python install for one project |
| Dependency | A library the code relies on, listed in `requirements.txt` |
| Migration | A script that changes the database structure step by step |
| Seed | Load starting data into a fresh database |
| Status code | The server's three-digit answer to a request |
| Continuous integration (CI) | Running the tests automatically on every push |
