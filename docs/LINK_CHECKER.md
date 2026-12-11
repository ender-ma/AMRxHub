# Link checker

Once a week, `python manage.py check_links` visits the external link of every
approved, active tool and resource. If a link is broken on two weekly checks,
the record is sent to Pending Review, which hides it from the site; when the
link works again, the record is approved again. It uses fixed rules only, and
sends anything unclear to a person in an email digest. Link results are never
shown on public pages.

Results are in the admin under **Link checker**: *Link check runs* has one row
per run, and *Link checks* has one row per record per run. The tool and
resource lists also show when each link was last checked.

## How each result is decided

| Result | When |
|---|---|
| **Works** | The page answered with a status of 200–299, and no *Unsure* rule applies. |
| **Broken** | 404 or 410; any status from 500 to 599; no answer within the time limits; an unknown domain; a refused connection; an SSL/certificate error, such as an expired certificate. |
| **Unsure** | 401, 403 or 429 (the site refused the checker, which doesn't mean it refuses visitors); more than 5 redirects; a page whose title contains "404" or "not found"; a link to a specific page that ended on a home page; a dropped connection; a certificate that only lacks an intermediate certificate, which browsers can usually repair; any other status. |
| **Moved** | The link permanently redirects (301 or 308) to a working page on a different site. *Final URL* shows where. |
| **Not checked** | The record has no link, or the link isn't a valid `http` or `https` address. Nothing was requested. |

- *Unsure* rules are applied before *Moved*, so a link that moved to another
  site's home page is *Unsure*.
- `example.org` and `www.example.org` count as the same site.
- Temporary redirects (302 and 307) are followed and never count as *Moved*.

## How links are checked

1. Each distinct address is requested once, even if several records share it.
   Every record still gets its own result.
2. The checker sends a `HEAD` request, which asks for the page without its
   contents. It then sends a normal `GET` if `HEAD` fails, if it returns 403,
   404, 405 or any 5xx status, or if the link is a web page, because only
   `GET` shows the title. If both are sent, `GET` decides. At most 64 KB of a
   page is read.
3. Up to 4 sites are checked at the same time, but only one link per site at a
   time, with a 2-second pause between them.
4. Links that were *Broken* are tried again after 60 seconds, and the second
   result stands. *Attempts* is 2 for these.

The checker identifies itself as
`AMRxHub-LinkChecker/1.0 (+https://amrxhub.helixbiogeninstitute.org/about/)`.

## What happens to the results

These steps run once, after every link has been checked.

**Safety stop.** Nothing is changed if the fault is probably on our side: at
least 10 links were checked, more than 20% of them were broken, and the broken
ones are on at least 3 different sites. The run is marked *Aborted* and the
digest says why.

**Strikes.** A *Broken* result adds a strike, at most one every 6 days, so
running the checker again during the week changes nothing. *Works* and *Moved*
reset strikes to 0. *Unsure* and *Not checked* leave them alone.

**Flagging.** At 2 strikes, an approved record becomes Pending Review, and its
reason field says what failed and when.

**Recovery.** When a flagged record's link is *Works* or *Moved*, the record is
approved again and the automatic reason is cleared. A reason that a person has
changed is kept.

**People decide.** When someone changes a record's status in the admin, the
checker's flag is cleared and its strikes restart at 0:

- It never approves a record that a person set to Pending Review or Rejected.
- A flagged record that someone approves is flagged again only after 2 new
  weekly failures.
- Saving a flagged record *without* changing its status leaves it flagged, so
  it can still recover by itself. To keep it off the site for good, reject it.
- Correcting the link restarts strikes at 0. If the record is flagged, it
  recovers at the next check that finds the new link working.

**Sponsored tools** follow the same rules, so a broken link takes a paid
placement down. The digest marks them *[SPONSORED]*. While one is Pending
Review, its admin form can't be saved unless it is approved or the sponsorship
is removed.

Flagging and recovery appear on the record's **History** page in the admin,
under the account `link-checker@amrxhub.invalid`. That account can't log in.
Don't delete it: its history entries would be deleted too.

The tool and resource lists have a **Link status** filter: failing,
auto-flagged, unsure on last check and moved on last check.

## The digest email

After every completed or aborted run, one email goes to the addresses in
`LINK_CHECK_REPORT_EMAILS`. It lists records that were newly flagged, are
failing, recovered, are still flagged, are unsure, or moved, with links to the
matching admin lists. If nothing needs attention, it is a single line.

If the email can't be sent, the error is logged, *Digest sent* stays off for
that run, and the run still counts as completed. A run that crashes sends no
digest; Railway shows it as failed.

Emails go out through Brevo only if `ENVIRONMENT` is `production` or
`USE_SMTP_IN_DEV` is `True`. Otherwise the digest is printed in the log.

## Running it by hand

Runs that save results also add strikes, flag records and send the digest.


```sh
python manage.py check_links --url https://example.org/page  # one link: prints every step, saves nothing
python manage.py check_links --dry-run                       # every link: prints results, saves nothing
python manage.py check_links --limit 5                       # the first 5 distinct links, and saves them
python manage.py check_links                                 # every link, and saves them
```

A run is refused if another one started less than 3 hours ago and is still
running. Older unfinished runs are marked *Failed*. The command exits with 0
when the run completes, and with an error code if it crashes or is refused.

## Settings

Set these as environment variables. All are optional.

| Variable | Default | Meaning |
|---|---|---|
| `LINK_CHECK_USER_AGENT` | see above | How the checker identifies itself |
| `LINK_CHECK_CONNECT_TIMEOUT` | `10` | Seconds to wait for a connection |
| `LINK_CHECK_READ_TIMEOUT` | `20` | Seconds to wait for an answer |
| `LINK_CHECK_WORKERS` | `4` | Sites checked at the same time |
| `LINK_CHECK_HOST_DELAY` | `2` | Seconds between links on one site |
| `LINK_CHECK_RETRY_DELAY` | `60` | Seconds before broken links are tried again |
| `LINK_CHECK_ABORT_RATIO` | `0.2` | Share of broken links above which the safety stop applies |
| `LINK_CHECK_STRIKES` | `2` | Weekly failures before a record is flagged |
| `LINK_CHECK_REPORT_EMAILS` | empty | Who gets the digest, separated by commas. Empty sends none. |
| `LINK_CHECK_RETENTION_DAYS` | `180` | Days to keep individual results; runs are kept |

## Weekly schedule on Railway

The checker runs as its own service, next to the web service.

1. Deploy the web service first, so that its pre-deploy command has created
   the checker's tables.
2. In the same project and environment, add a **new service** from this
   repository, following the same branch as the web service.
3. Give it the web service's **variables**, as shared or reference variables,
   so that the two can't drift apart.
4. Set the **start command** to:

   ```sh
   python manage.py check_links --trigger schedule
   ```

5. Set the **cron schedule** to `0 2 * * 1`. Railway reads it in UTC, so this
   is Monday 02:00 UTC, 03:00 in Lagos.
6. Leave the **pre-deploy command empty**. Only the web service may run
   migrations: if two services built from this repository both run them when
   you push, one can fail with an error such as `column "slug" ... already
   exists`.
7. Don't give it a public domain or a health check. It isn't a web server; it
   runs, then stops.

To check the setup, run the service once from Railway, then look for a new row
in *Link check runs* with the trigger *Schedule*.
