# Lesson 6: Data entry screens (HTTP, forms, validation, UX)

**Goal of this lesson:** understand how a web form travels from the browser
to the database and back, why every rule is checked on the server, and how
the new screens replace typing into the Excel workbook.

**What you need:** the app running on your laptop (Lesson 1), signed in on
the laptop-only page as different dev users. About 90 minutes.

---

## Part 1. What was built

| Screen | Address | Who can use it |
|---|---|---|
| New deal | `/opportunities/new` | Specialists and account managers (AMs) |
| Edit deal | `/opportunities/<id>/edit` | Anyone who can edit that deal |
| Plan an activity, mark it done or cancelled | on the deal page, "Coming up" panel | Same as edit |
| Change history | on the deal page | Anyone who can see the deal |
| Customers list and customer page | `/accounts`, `/accounts/<id>` | Everyone, scoped to the deals they can see |
| Rename or merge customers | customer page | Management only |
| Search | box at the top of every page | Everyone, scoped |

Two fixes came with it:

- **Currency is USD, not KES.** Every money cell in the workbook is
  formatted `"$"#,##0.00`, so the app was mislabelling the numbers. The
  label now comes from one setting, `CURRENCY`, so it can't drift again.
- **Logging a TOR or a gap analysis failed.** The form sent the internal
  name (`TORS`) instead of the value the API expects (`TOR'S`). Found while
  testing this stage in a real browser.

## Part 2. HTTP in five minutes

Every click is a **request** from the browser and a **response** from the
server. A request has a method, an address, headers and sometimes a body.

| Method | Meaning | Example in Northstar |
|---|---|---|
| `GET` | "Show me". Must never change data | Open `/opportunities/new` to see the empty form |
| `POST` | "Do this". Changes data | Submit the form to create the deal |

The response has a **status code**:

| Code | Meaning | When Northstar sends it |
|---|---|---|
| 200 | OK | A page or a form shown |
| 302 | Go to another address | After a successful save |
| 400 | Your input is wrong | Form errors, or a missing CSRF token |
| 403 | You aren't allowed | Mary trying to merge customers |
| 404 | Not found | A deal that doesn't exist |

Try it in PowerShell while the app runs:

```powershell
Invoke-WebRequest http://localhost:5000/healthz | Select-Object StatusCode, Content
```

Then open your browser's developer tools (F12), go to the **Network** tab,
and save a deal. You'll see the `POST`, then a `302`, then a `GET` of the
deal page.

## Part 3. Post, Redirect, Get

After a successful save the server doesn't return a page. It returns a 302
that sends the browser to the deal page. This pattern is called
**Post/Redirect/Get (PRG)**.

Why: if the server returned the page straight from the `POST`, pressing
refresh would send the `POST` again and create a second deal. With PRG,
refresh only repeats the harmless `GET`.

When the form has errors, there is no redirect. The server returns the
form again with status **400**, the user's typing kept, and a message under
each wrong field.

## Part 4. Never trust the browser

The browser is under the user's control. Anyone can open developer tools,
edit a drop-down, and send any value. So every rule lives on the server,
in `app/forms.py` and `app/routes/records.py`:

| Rule | Where it's checked |
|---|---|
| Revenue is a number of zero or more | `OpportunityForm.revenue` validators |
| Expected close is a real date | `DateField` |
| A specialist can only pick their own solution areas | `_fill_choices` limits the list, and WTForms rejects any value not in the list |
| The chosen specialist must cover the chosen area | `validate_specialist_id` |
| An AM can only put themselves as the AM | `_fill_choices` |
| An edit can't hide the deal from the person making it | `_keeps_access` |
| Only management can merge customers | `can_manage_accounts` |

The drop-downs in the browser are only for convenience. The test file
`tests/test_data_entry.py` sends forged values on purpose to prove the
server refuses them.

**Exercise:** sign in as Mary, open the new deal form, press F12, and change
the value of the "Security" option in the solution-area list to the
Security id. Submit. You get a 400 with "Not a valid choice".

## Part 5. Matching customers without duplicates

The workbook had "KCB", "Kcb" and "KCB Bank " as different rows. When you
type a customer name, `_find_or_create_account` works like this:

1. Make a **key**: lower-case, keep letters and numbers, single spaces.
   `account_key("KCB Bank ")` gives `kcb bank`. The same function,
   `app/naming.py`, is used by the importer, so both agree.
2. Look for a customer whose name or any known alias has that key.
3. Use it if found. Create a new customer only if not.

Management can still merge two customers who are really the same, for
example "KCB" and "KCB Bank". The merge moves every deal and task, keeps
the old name as an alias so future typing finds it, and writes the move
into each deal's change history.

## Part 6. Planned versus actual

The "Coming up" panel is what makes "exactly when was the demo done"
answerable:

- **Plan**: "Demo on 15 January". Stored in `planned_activity` with the
  plan date.
- **Done**: the button records the real completion time and writes an
  `activity_log` row automatically. Overdue plans are shown in red.
- **Cancel**: kept, marked cancelled, never deleted.

Stage 8's management view is built on these two tables.

## Part 7. Change history you don't have to remember to write

Every edit appears in "Change history" with who, when, the field, the old
value and the new value. No route writes it by hand. The audit hook from
Lesson 2 (`app/audit.py`) sees every change just before it is saved. A
stage change also adds a `STAGE_CHANGE` entry to the activity timeline.

## Part 8. Usability choices

- **Labels a user knows**: "Customer", not `account_id`.
- **Errors next to the field**, in words, with the user's input kept.
- **Only allowed choices are shown**, so most mistakes can't be made.
- **One success message** after a save, such as "Deal created."
- **Search** covers customer names, deal descriptions, products and use
  cases, and only shows what you are allowed to see.

## Part 9. What changed in this stage

| File | Change |
|---|---|
| `app/forms.py` | New: every form and its rules |
| `app/routes/records.py` | New: create, edit, plan, customers, merge, search |
| `app/naming.py` | New: one shared `account_key` |
| `app/templates/_macros.html` | New: reusable form field, money and stage badge |
| `app/templates/opportunities/form.html`, `accounts/`, `search.html` | New screens |
| `app/rbac.py` | `scoped_accounts`, `can_manage_accounts` |
| `migrations/.../199d21b187d9_stage_6_deal_created_by.py` | Records who created each deal |
| `tests/test_data_entry.py` | 15 new tests. 114 tests in total |

## Exercises

1. Sign in as an AM. Create a deal for a new customer. Then sign in as Bob
   and find it in Customers.
2. Plan a demo for yesterday. Check it shows as overdue. Mark it done and
   find it in the timeline.
3. Change a deal's stage and read its change history.
4. Run `flask sql "SELECT field_name, old_value, new_value, changed_at FROM field_change ORDER BY id DESC LIMIT 5"`.
5. Run only this stage's tests: `pytest tests/test_data_entry.py -v`.

## Words to know

- **Request / response**: one round trip between browser and server.
- **Status code**: the three-digit result of a request.
- **PRG**: Post/Redirect/Get, which stops double submissions.
- **Server-side validation**: checking input on the server, where users
  can't change the rules.
- **Entity resolution**: deciding that two spellings are the same thing.
- **Alias**: another name that leads to the same customer.
