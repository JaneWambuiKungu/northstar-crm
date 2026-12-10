# Northstar admin guide

For admins (Bob and Jane at launch). Admin is a permission, not a role: it
lets you manage people, and it doesn't change which deals you see.

![People and access](../images/admin-users.png)

## People

| To... | Do this in **Admin → Users** |
|---|---|
| Give a new person access | They sign in once and appear as **Pending**. Choose their **Role**, then their **Specialist** (for specialists) or **Account manager** name (for AMs), and **Save role** |
| Set someone up before their first sign-in | **Add a person before they sign in**: name, work email, role. Their access is ready when they first sign in |
| Make someone an admin | **Make admin**. You can't remove your own admin, and the last admin can't be removed |
| Someone leaves | **Deactivate**. They're signed out on their next click; their history stays |
| Someone changes job | Change their role and link, then **Save role**. Their view changes immediately |

Every change on this page is recorded with who made it and when.

### Matching people to the workbook names

A specialist must be linked to their **Specialist** name, and an AM to their
**Account manager** name, or they'll see no deals. The names come from the
workbook import (for example "Lorraine Cheruiyot", which also covers the
spelling "Lorainne Tich").

## Customers

Management can **rename** a customer or **merge** a duplicate into the right
one (Customers → open the duplicate). A merge moves every deal and task,
keeps the old name as an alias so typing it still finds the right customer,
and is recorded in each deal's history. It can't be undone in one click, so
check the names first.

## Monthly checks

- Deactivate leavers; check who's an admin.
- Look at **Team → Quiet 30+ days**: deals nobody has touched.

## Training environment

To practise or train people without real data, run Northstar on a laptop
with made-up data (Lesson 1 sets up the laptop):

```powershell
$env:DATABASE_URL = "sqlite:///training.db"
$env:DEV_LOGIN_ENABLED = "true"
flask db upgrade
flask demo-data
flask run
```

Open <http://localhost:5000/dev/login> and pick a test person. To start
again, delete `instance\training.db` (Flask keeps SQLite files in the
`instance` folder) and repeat the commands.

## Technical operations

Monitoring, alerts, backups, secrets and incidents are in the
[runbook](../runbook.md). Data protection duties are in
[data-protection.md](../data-protection.md).
