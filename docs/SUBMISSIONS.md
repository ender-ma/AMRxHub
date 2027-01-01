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

## Files people can upload

All optional.

| For | File | Required | Formats and size |
|---|---|---|---|
| Tool | Logo | Square (1:1), from 200 × 200 to 1000 × 1000 pixels | PNG, JPEG or WebP, up to 1 MB |
| Tool | Screenshot | Landscape 16:9 (within 1%, so 1366 × 768 passes), from 1280 × 720 to 3840 × 2160 pixels | PNG, JPEG or WebP, up to 2 MB |
| Resource | Image | As the screenshot | PNG, JPEG or WebP, up to 2 MB |
| Resource | PDF file | A complete PDF with no active content | PDF, up to 10 MB |

SVG and GIF are refused. Every image is re-encoded before it is stored, which
removes metadata (such as a photo's location) and anything hidden in the file.
The dimensions are checked from the file's header before any pixels are
decoded.

A PDF is stored as it was sent, so it is checked instead: it must start like a
PDF and end with `%%EOF`, and it is refused if it contains JavaScript, launch
actions, embedded files, rich media or XFA forms (names written with `#xx`
escapes are caught too). This is a byte-level check, not a full PDF parser, so
reviewers should still open a PDF before approving it. As before, a resource
with a PDF shows "Download PDF" on its listing in place of its link.

The rules are in `feedback/uploads.py` (`RULES`).

A file that passes is stored at once, so it survives an error elsewhere on the
form and the preview step. The form carries a signed reference to it that only
its uploader can use. When the suggestion is saved, the file is attached to the
record. Replacing or removing a file when editing deletes the old one, but only
if a submitter uploaded it; a reviewer's file is never deleted. Spam deletes
the submitter's files with the record.

**Storage limits:**

- Each person may upload `SUBMISSION_UPLOAD_USER_DAILY_MB` (20 MB) in 24 hours.
- All stored submission files together may not pass
  `SUBMISSION_UPLOAD_TOTAL_MB` (500 MB). When it's full, the form asks people to
  send their suggestion without files.
- The daily job deletes files that were never attached to a suggestion, after
  a day.

Staff can see every upload, and how much of the total is used, under Feedback ›
Submission uploads.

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

## Deciding (roadmap 3.3)

On the submission's page, press **Decide** (also linked as "Decide this
submission" from the record's own admin page). Choose the outcome, then edit the
email, which is prefilled from the standard wording with the name, page link,
URL and criteria link filled in. Preview it, then confirm.

| Outcome | Record | Submission |
|---|---|---|
| A1 Accept | Approved and active; approved by and at are set; "Suggested by" set if the submitter agreed | Accepted |
| A2 Accept as a resource (tools only) | A new, approved resource in the category you choose (name → title, detailed description → description, URL → link, link text "Visit <name>"); the tool is set to Rejected, "Moved to resources." | Accepted as a resource, linked to the new resource |
| R1–R7 Reject (R4–R6 tools only, R7 resources only) | Rejected; the rejection reason holds the code and its wording | Not accepted |
| R8 More information | Stays Pending Review; what's missing goes into the email | More information requested |
| Spam | Deleted; no email | Spam |

Every rejection email ends by saying the person is welcome to send a new
suggestion. Decision emails have the official inbox as their reply-to address.

Each decision is one transaction, conditional on the status you saw, with an
audit entry naming you. Nobody can decide their own submission. The email is
sent after the decision is saved; if it fails, the decision stands, the
submission shows "The decision email was not sent" and a **Resend** button.

## "Suggested by" credit

If the submitter ticked "Show 'Suggested by' with my name", an accepted listing
shows a small badge, "Suggested by <name>", on the tool page and on resource
listings and pages, and the API and export include `suggested_by_name`. Nothing
else about the submitter is ever shown, and never their email address (the form
refuses a name containing "@"). The badge disappears when they press **Remove
credit** or delete their account.

## Daily housekeeping

`python manage.py process_submissions`, for submissions waiting for more
information (R8), counting from the request:

- **Day 10:** one reminder to the submitter.
- **Day 14:** the submission is closed, its record set to Rejected with the
  reason "Closed: no reply within 14 days.", and the submitter is told politely.
- **Uploads:** files never attached to a suggestion are deleted after a day.

The admin log shows these actions as the "Submissions housekeeping" account,
which can't sign in. Running the command twice changes nothing extra.

`python manage.py run_daily_jobs` runs every daily job (`process_submissions`
and `recalculate_stats`, see [STATISTICS.md](STATISTICS.md)), and once a week the
[link checker](LINK_CHECKER.md). If a job fails, the others still run and the command
exits with an error, so Railway shows the run as failed.

### Daily schedule on Railway

1. Deploy the web service first, so that its pre-deploy command has applied
   the migrations.
2. In the same project and environment, add a **new service** from this
   repository, following the same branch as the web service.
3. Give it the web service's **variables**, as shared or reference variables,
   including `DEFAULT_FROM_EMAIL`, `BREVO_API_KEY`, `SITE_BASE_URL`,
   `LINK_CHECK_REPORT_EMAILS` and the `SUBMISSIONS_*` variables.
4. Set the **start command** to:

   ```sh
   python manage.py run_daily_jobs
   ```

5. Set the **cron schedule** to `0 1 * * *`. Railway reads it in UTC, so this
   is 01:00 UTC, 02:00 in Lagos, every day.
6. Leave the **pre-deploy command empty**: only the web service may run
   migrations.
7. Don't give it a public domain or a health check. It runs, then stops.

To check the setup, run the service once from Railway and look for
"Daily jobs finished." in its log.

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
| `SUBMISSION_UPLOAD_USER_DAILY_MB` | `20` | Uploads each person may make in 24 hours, in MB |
| `SUBMISSION_UPLOAD_TOTAL_MB` | `500` | All stored submission files together, in MB |

Absolute links in emails use `SITE_BASE_URL`.
