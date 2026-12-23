# Platform statistics (roadmap 5.1)

The About page shows five numbers: page views, registered users, tools,
resources and countries.

| Number | Where it comes from |
|---|---|
| Registered users | Active accounts, verified or not, except staff, superusers and system accounts (emails ending in `.invalid`) |
| Tools, Resources | Public records only: approved, active and in an active category |
| Page views | The total across all uploaded analytics periods that include page views |
| Countries | Countries with at least 1 visitor in any upload, each counted once |

Page views and countries come from Umami Cloud. The free plan has no API, so
staff copy the figures out of Umami and upload them in the admin. Nothing
calls Umami.

The numbers are worked out when the About page is read and cached for 10
minutes in the shared cache. Any upload, edit or deletion, and any change to a
statistic, clears the cache straight away. `run_daily_jobs` also runs
`recalculate_stats` each night.

## Uploading figures

Admin › Platform statistics › Analytics uploads › **Upload analytics figures**
(needs the "add analytics upload" permission).

1. In Umami, choose one period, for example last month. Note the total page
   views and visitors.
2. Enter the period (start and end, inclusive) and, if you have them, the
   total page views and visitors. Both are optional: page views stay hidden
   on the site until at least one upload includes them, and the note gives the
   last period that has them.
3. For the countries, open Umami's Countries table, select its rows, copy, and
   paste them into "Or paste the countries". You can also upload a CSV file
   ("Download CSV template" shows the format): one country per line, a name or
   a two-letter code, then the number of visitors.
4. Press **Check and preview**. Lines that can't be read and names that can't
   be matched are listed with their line numbers. Fix them, or tick "Leave out
   the lines listed". A country listed twice is an error.
5. Check the preview and any warnings (page views of 0, a period longer than 92
   days, countries adding up to more visitors than the total), then
   **Confirm**.

Periods may not overlap. Two staff saving at the same moment can't both get
in: uploads save one at a time, and the overlap check runs again while
saving. The list shows the period the figures cover, and warns about any
calendar month between the first and last upload that no upload covers.

An upload can be edited (same checks) or deleted from its page. The numbers
update straight away. Every upload, edit and deletion is in the admin log.

Kosovo has no ISO 3166-1 code, so it is reported as unrecognised; leave it
out.

## Adjusting a number

Admin › Platform statistics › Platform statistics. For each number:

- **Adjustment** is added to the automatic value, for example page views from
  before tracking began.
- **Mode: Manual** shows the **manual value** instead.
- **Show on the site:** untick to hide a number, for example page views, without
  deleting any figures. It can also be changed straight from the list.
- **Note** is for staff.

Recalculating never changes the mode, the adjustment or the manual value.
Changes are in the admin log.

## On the page

`{% load platform_stats %}{% platform_stats %}` shows the numbers, rounded
(1,240 shows as "1.2k", 12,400 as "12k", always rounded down), with the exact
number in the markup. Two short lines below them explain the sources: "Live
counts: registered users, tools and resources." and "From our analytics up to
<latest period end>, counting only visitors who allow analytics: page views and
countries." (listing only the numbers shown). Page views and countries stay
hidden until there is an upload or a manual value, so they never show as 0.
