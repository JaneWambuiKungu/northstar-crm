# Lesson 4: Access control and security

**Goal of this lesson:** understand how Northstar decides *who you are*
and *what you may do*, why each rule lives where it does, and how to prove
the rules hold with tests instead of hoping they do.

**Before you start:**

```powershell
cd $HOME\code\northstar-crm
.\.venv\Scripts\Activate.ps1
git pull
pip install -r requirements.txt     # one new library this stage: Flask-WTF
flask db upgrade
flask dev-users
python -m pytest tests -q           # expect 90 passed
```

---

## Part 1. Two different questions

| Question | Name | Northstar's answer |
|---|---|---|
| Who are you? | **Authentication** (AuthN) | Microsoft Entra ID. You sign in with your CRAG account. Northstar never sees or stores a password. |
| What may you do? | **Authorization** (AuthZ) | Northstar's own rules in `app/rbac.py`, based on your role. |

Mixing these up is the root of many real breaches. Entra proves you are
Mary. It knows nothing about Northstar deals, so it must not decide what
Mary sees. Northstar decides that.

## Part 2. How Microsoft sign-in works (OpenID Connect)

```mermaid
sequenceDiagram
    participant B as Browser
    participant N as Northstar
    participant E as Microsoft Entra ID
    B->>N: GET /auth/login
    N->>N: create random state, nonce, PKCE secret, keep in session
    N-->>B: redirect to Microsoft, with state and PKCE challenge
    B->>E: sign in (password, MFA: all on Microsoft's side)
    E-->>B: redirect to /auth/callback?code=...&state=...
    B->>N: GET /auth/callback
    N->>N: state matches the one we stored? if not, refuse
    N->>E: swap code + PKCE secret + client secret for tokens
    E-->>N: ID token (oid, name, email, groups), signed by Microsoft
    N->>N: find or create the user (resolve_user), check active
    N-->>B: signed-in session cookie
```

Three protections, each blocking a real attack:

- **state:** a random value Northstar invents and checks on return. It
  stops an attacker tricking your browser into finishing *their* sign-in
  (login CSRF). Added this stage by switching to MSAL's
  `initiate_auth_code_flow`.
- **PKCE:** a one-time secret that proves the code is being redeemed by the
  same app that asked for it, so a stolen code is useless.
- **The client secret** lives only on the server (in Azure Key Vault from
  stage 5), never in the browser or in Git.

Users are matched by Entra's **object id** (`oid`), not by email. Emails
can change. The oid never does.

## Part 3. Roles, and the one place they are enforced

| Role | Sees | Can edit |
|---|---|---|
| Management (Bob) | every deal | every deal |
| Solution specialist | deals in their solution areas (Mary: AI and FastTrack) | the deals they see |
| Account manager | deals on their own accounts | the deals they see |
| Pending (new, no role yet) | nothing | nothing |

**Admin is separate from role.** An admin can add people, assign roles and
grant admin. Being an admin does **not** widen what deals you see. Jane can
run the admin screen without seeing every deal, unless Bob gives her the
management role. This is the principle of **least privilege**: every person
gets exactly the access their job needs, and power over the system
(admin) is kept apart from access to its data (role).

Every query for deals goes through `scoped_opportunities(user)`, and every
single-deal page calls `require_can_view` or `require_can_edit`. There is
exactly one place to read, review and test. Never filter in a template or
in JavaScript: anything the browser receives, the user can read.

## Part 4. Admins without hardcoding

The first admin is granted once, from the command line, by whoever runs
the server:

```powershell
flask grant-admin bob@crag.co.ke
```

If Bob hasn't signed in yet, he's added as pending and becomes admin on
first sign-in. After that, admins manage each other on **Admin > People and
access**. Changing who is an admin never needs a code change or a deploy.

Guard rails stop a lockout:

- You cannot remove your own admin rights or deactivate yourself.
- The last active admin can never lose admin.
- A specialist role must be linked to a specialist record, or it is refused.

And because `is_admin` and `role` are tracked fields, every grant and
removal lands in `field_change` with who did it and when (Lesson 2).

**Adding people before they sign in.** An admin can add "Fresiah,
fresiah@crag..., Management" today. When Fresiah first signs in with
Microsoft, `resolve_user` matches her email and she sees the right things
from her very first click.

**When someone leaves**, deactivate them. They are signed out on their next
click (`load_user` in `app/__init__.py` refuses inactive users), and
everything they did stays in the history.

## Part 5. Cross-site request forgery (CSRF)

Your browser sends Northstar's cookie with *every* request to Northstar,
even one triggered by a different website. Without protection, a
malicious page could include a hidden form that POSTs to
`/admin/users/7/admin` while Bob is signed in, and Bob's browser would
happily send it with his cookie.

The fix: every page Northstar renders includes a secret token. Every POST
must send it back, either as a hidden form field or as the `X-CSRFToken`
header that the JavaScript reads from `<meta name="csrf-token">`. Another
site cannot read our pages, so it cannot know the token. `Flask-WTF`'s
`CSRFProtect` rejects any POST without it, with status 400. Try it:

```powershell
python -m pytest tests -q -k csrf
```

## Part 6. Proving the rules: the access matrix

`tests/test_access_control.py` writes the whole policy as a table: 10
routes and actions against 6 kinds of user (Bob, an admin with no role,
Mary, an AM, a pending user, a deactivated user). That's 60 checks, each
one a test.

```
                  bob  jane  mary  anne  pending  left
ai deal page      OK   403   OK    OK    403      login
sec deal page     OK   403   403   403   403      login
admin screen      OK   OK    403   403   403      login
...
```

**How do you know the tests would catch a mistake?** Break the code on
purpose and check they fail. This is called **mutation testing**. When
this stage was built, the admin check was deliberately weakened to "any
signed-in user", and 4 tests failed straight away. Then it was put back.
A test suite that still passes when the code is broken is worse than none,
because it gives false confidence.

## Part 7. What changed in this stage

| Change | Why |
|---|---|
| `is_admin` permission, admin screen and `flask grant-admin` | Admins are data, not code: Bob and Jane now, anyone later |
| Upgrade makes existing management users admins | Upgrading must not silently remove anyone's abilities |
| Specialists and AMs can edit the deals they see; pending and deactivated users can't edit | Decided with Jane on 10 Dec |
| Deactivate and reactivate, enforced on every request | Leavers lose access immediately, history stays |
| Add people before first sign-in | They get the right access from the first click |
| CSRF protection on every POST, forms and JavaScript | Blocks forged requests from other sites |
| MSAL auth-code flow with state, nonce and PKCE | Blocks login CSRF and stolen codes |
| 70 new tests, including the 60-cell access matrix | The policy is proven, not described |

## Exercises

1. Sign in locally as "Test admin with no role". Open Admin and Pipeline.
   Why is the pipeline empty? Is that right?
2. As the Bob test user, make Mary an admin, then look at `field_change`
   with `flask sql`. What does the row say?
3. Try to remove admin from the Bob test user while signed in as Bob. Read
   the message. Which line of `app/routes/admin.py` produced it?
4. In `tests/test_access_control.py`, change one cell of `EXPECTED` to a
   wrong value and run the tests. Read the failure message. Change it back.
5. Explain to an imaginary Bob, in three sentences, why being an admin
   doesn't let Jane see every deal.

## Words to know

| Term | Meaning |
|---|---|
| Authentication | Proving who you are |
| Authorization | Deciding what you may do |
| OpenID Connect (OIDC) | The sign-in standard Entra ID uses, built on OAuth 2.0 |
| ID token | Microsoft's signed statement of who signed in |
| PKCE | A one-time secret that makes a stolen sign-in code useless |
| Role-based access control (RBAC) | Access decided by a person's role |
| Least privilege | Give each person only the access their job needs |
| CSRF | A forged request sent from another site using your cookie |
| Mutation testing | Breaking code on purpose to check the tests notice |
