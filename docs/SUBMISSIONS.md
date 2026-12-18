# Public submissions ("Suggest a tool or resource")

Signed-in users with a verified email address can suggest a tool or resource.
The rules follow the team's *Review Procedure for Public Submissions* (task 3.2).

## How a suggestion is stored

Submitting creates a real tool or resource record with approval status
**Pending Review**, so reviewers complete and check it in the usual admin. The
review workflow lives in a separate **Submission** (Feedback › Submissions),
linked one-to-one to that record. Every save by the submitter adds a
**revision**, so reviewers can see what changed.

A Pending Review record never appears on a public page, in search, the sitemap,
the API, the export or the link checker. Only Approved, active records in an
active category are public.

## Workflow status

| Status | Meaning | Submitter can |
|---|---|---|
| Waiting for a reviewer (`submitted`) | Nobody has started yet | Edit, withdraw |
| In review (`in_review`) | A staff member pressed **Start review** and is the reviewer | Withdraw |
| More information requested (`info_requested`) | The reviewer chose R8 | Edit, send back to the reviewer, withdraw |
| Accepted, Accepted as a resource, Not accepted, Withdrawn, Closed, Spam | Final | Remove their credit |

Every status change only applies if the status is still what the action
expects, so a submitter's edit and a reviewer's action can never overwrite each
other. If the status changed in the meantime, the person sees a message instead.

## Reviewing

- Any active staff member or superuser can review, except the person who
  submitted it (superusers included).
- The queue (Feedback › Submissions) shows each submission's age in working days
  (Monday to Friday). Ones not started after 2 working days, or not decided
  after 10, are highlighted.
- On a submission's page: a link to the record, the revisions with changed
  fields highlighted, **Start review**, and **Check link now** (the link
  checker's single-URL check; the result is shown, not saved).
- While a record has an open submission, its approval status is read-only in
  the tool and resource admin, bulk approve/reject skips it, and the record
  can't be deleted. Decide it from its submission, so the submitter is told.

## Emails

On submission, after the database transaction commits:

- **To the submitter:** a summary, what happens next (a decision normally within
  10 working days), a link to edit it while it's waiting and a link to withdraw.
- **To the official inbox** (`SUBMISSIONS_INBOX_EMAIL`): the kind, the name, the
  submitter's display name (never their email address) and a link to the
  submission in the admin. Organism-specific tools copy in
  `SUBMISSIONS_CC_ORGANISM_TOOLS`; general-use tools and resources copy in
  `SUBMISSIONS_CC_OTHER`. Without an inbox, the curator is emailed directly.

The assigned reviewer is emailed when the submitter edits, withdraws or sends a
submission back.

## Limits and spam protection

- A hidden honeypot field, and forms sent within 3 seconds of loading are refused.
- At most 5 new submissions a day per user and per IP address (X-Real-IP).
- Duplicates: URLs are compared after normalising (lower-case host, no `www.`,
  trailing slash, `#fragment` or `utm_*` parameters) against every tool and
  resource in any status, and names case-insensitively. A match is shown and the
  person must tick "Mine is different" to continue.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `SUBMISSIONS_INBOX_EMAIL` | empty | The official inbox for new submissions |
| `SUBMISSIONS_CC_ORGANISM_TOOLS` | empty | Copied in on organism-specific tools (comma separated) |
| `SUBMISSIONS_CC_OTHER` | empty | Copied in on general-use tools and resources (comma separated) |

Absolute links in emails use `SITE_BASE_URL`.
