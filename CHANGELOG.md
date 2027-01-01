# Changelog

Notable changes to AMRx Hub, newest first. The layout follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- **Suggest a tool or resource.** Signed-in users with a verified email can suggest a listing through a guided form with duplicate checks and a preview, then follow, edit or withdraw it under "My submissions". ([#37](https://github.com/ender-ma/AMRxHub/pull/37))
- Optional files with a suggestion: a logo and screenshot for tools, an image and PDF for resources. Files are checked before they are stored, and image metadata is removed. ([#37](https://github.com/ender-ma/AMRxHub/pull/37))
- A review queue in the admin, with accept, reject and "request more information" decisions, decision emails, and automatic reminders and closure when a request gets no reply. ([#37](https://github.com/ender-ma/AMRxHub/pull/37))
- An optional "Suggested by" credit on accepted listings, which the submitter can remove at any time. The public API and catalogue export include it as `suggested_by_name`. ([#37](https://github.com/ender-ma/AMRxHub/pull/37))
- A Flag button on tool and resource pages, with a choice of reasons and an optional comment. Flags are now saved for staff to resolve, as well as emailed. ([#37](https://github.com/ender-ma/AMRxHub/pull/37))
- "AMRx Hub in Numbers" on the About page: tools, resources, registered users, page views and countries. Staff upload the page view and country figures in the admin. ([#38](https://github.com/ender-ma/AMRxHub/pull/38))
- A release notes page, and the site version in the footer. ([#38](https://github.com/ender-ma/AMRxHub/pull/38))
- A `run_daily_jobs` command that runs the site's daily jobs from one scheduled service. ([#37](https://github.com/ender-ma/AMRxHub/pull/37), [#38](https://github.com/ender-ma/AMRxHub/pull/38))

### Changed

- Signing in returns people to the page they started from. ([#37](https://github.com/ender-ma/AMRxHub/pull/37))
- Tools in an inactive category no longer appear on tool pages or in site search. ([#37](https://github.com/ender-ma/AMRxHub/pull/37))
- The Curation Policy describes the suggestion form and the Flag button. ([#37](https://github.com/ender-ma/AMRxHub/pull/37))
- `run_daily_jobs` also runs the link checker once a week, so it no longer needs its own scheduled service.

### Fixed

- Suggestions could be lost between the form and Submit, with nothing saved and no email sent, when the site ran more than one server worker.

## [0.10.4] - 2026-12-11

### Added

- **Public API.** A read-only JSON API at `/api/v1/` for tools, resources, categories and organisms, with filters, search, pagination and rate limits. ([#34](https://github.com/ender-ma/AMRxHub/pull/34))
- API documentation: an OpenAPI schema, Swagger UI, ReDoc, and a guide with curl, Python and R examples. ([#34](https://github.com/ender-ma/AMRxHub/pull/34))
- Catalogue downloads in JSON and CSV at `/api/v1/export/`, and an `export_catalogue` command that prepares the files archived with each release. ([#34](https://github.com/ender-ma/AMRxHub/pull/34))
- Permanent, readable identifiers (slugs) for tools, resources and their categories. ([#34](https://github.com/ender-ma/AMRxHub/pull/34))
- **Link checker.** The `check_links` command, designed to run weekly, checks the external link of every public tool and resource. ([#36](https://github.com/ender-ma/AMRxHub/pull/36))
- Listings whose link is broken in two weekly checks go back to review, and are approved again when the link works. A safety stop prevents changes when unusually many links fail at once. ([#36](https://github.com/ender-ma/AMRxHub/pull/36))
- An email digest of link check results, and a "Link status" filter in the admin. ([#36](https://github.com/ender-ma/AMRxHub/pull/36))

## [0.10.3] - 2026-12-03

Includes the changes merged as 0.10.2 on the same day.

### Added

- A cookie consent dialog. Analytics load only after a visitor accepts them. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))
- Cookie, Sponsorship and Curation policies, and a record of which version of the Terms each new user accepted. ([#17](https://github.com/ender-ma/AMRxHub/pull/17), [#19](https://github.com/ender-ma/AMRxHub/pull/19))
- A `purge_old_data` command that deletes viewing history after 1 year, notifications after 90 days and consent records after 3 years. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))
- Sponsored tool placements, labelled with the sponsor's name and ended automatically on their last day. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))
- An advert board on the home page, which is hidden when there is nothing to show. Adverts can be image-only. ([#28](https://github.com/ender-ma/AMRxHub/pull/28), [#29](https://github.com/ender-ma/AMRxHub/pull/29))
- A page for each resource, and anonymous click statistics for resources. ([#27](https://github.com/ender-ma/AMRxHub/pull/27))
- Team members on the About page can be ordered or hidden from the admin. ([#27](https://github.com/ender-ma/AMRxHub/pull/27))

### Changed

- Redesigned Terms and Privacy Policy pages, with updated text. ([#17](https://github.com/ender-ma/AMRxHub/pull/17), [#19](https://github.com/ender-ma/AMRxHub/pull/19))
- Research update emails are now opt-in for new profiles. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))
- Faster pages: fewer database queries, long-lived caching of static files, several server workers, and emails sent in the background. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))
- Bootstrap and Font Awesome are served by the site itself. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))
- The sitemap is built from the database, so new tools appear in it automatically. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))

### Removed

- IP addresses and user accounts from tool click records, including existing ones. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))
- Unused views, commands and dependencies, and the virtual environment files that had been committed to the repository. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))

### Fixed

- Opening a resource from site search no longer shows a server error. ([#27](https://github.com/ender-ma/AMRxHub/pull/27))
- Search bars show one clear button instead of two. ([#27](https://github.com/ender-ma/AMRxHub/pull/27))
- Deployments no longer fail when another site record already holds the domain. ([#27](https://github.com/ender-ma/AMRxHub/pull/27))
- The X icon displays correctly, and social links behave better. ([#18](https://github.com/ender-ma/AMRxHub/pull/18))

### Security

- Limits on repeated failed logins, sign-ups and password reset requests. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))
- Stronger password checks, safer linking of Google sign-in to existing accounts, and Google access tokens no longer stored. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))
- Email addresses are no longer written to the sign-in logs. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))
- HTTPS enforced through HSTS, and a Content Security Policy in report-only mode. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))
- Dependency updates, with Dependabot set up to propose new ones. ([#19](https://github.com/ender-ma/AMRxHub/pull/19))

## [0.10.1] - 2026-11-10

### Changed

- The glossary is managed in the admin, with categories, an approval step, related terms, context and references. The existing terms and their links were kept. ([#9](https://github.com/ender-ma/AMRxHub/pull/9), [#10](https://github.com/ender-ma/AMRxHub/pull/10))

### Fixed

- A display bug with glossary terms. ([#14](https://github.com/ender-ma/AMRxHub/pull/14))

## [0.10.0] - 2026-11-10

### Added

- A form for signed-in users to flag a problem with a tool, emailed to the team.
- Anonymous tool click statistics in the admin.
- A record of who added, approved and last edited each tool and resource.
- "How to cite us" details on the site, and a `CITATION.cff` file.
- Branded error pages.
- Automated tests, run on PostgreSQL for every change by GitHub Actions. ([#7](https://github.com/ender-ma/AMRxHub/pull/7))
- Google Search Console verification. ([#5](https://github.com/ender-ma/AMRxHub/pull/5))

### Changed

- **Redesigned site.** A top navigation bar replaces the sidebar, with new page banners, cards, footer and search views, and updated account and resource pages. ([#8](https://github.com/ender-ma/AMRxHub/pull/8))
- Better layouts on phones.
- Updated sitemap, and `robot.txt` renamed to `robots.txt` so search engines find it. ([#2](https://github.com/ender-ma/AMRxHub/pull/2), [#3](https://github.com/ender-ma/AMRxHub/pull/3))
- Updated link to our X account. ([#6](https://github.com/ender-ma/AMRxHub/pull/6))

### Fixed

- The home page no longer fails when there are five or more announcements.
- The Change Password page no longer shows a server error.
- Email verification links are checked correctly.
- People can delete only their own history entries.

## [0.9.5] - 2026-08-30

The first release archived on Zenodo. Includes the work done under the
version numbers 0.9.2 to 0.9.4, which were not released separately.

### Added

- A documentation page with the taxonomy and admin staff system documents.
- Approval status and visibility settings for resources.
- A welcome email for new accounts.
- A link to the admin on staff profiles.

### Changed

- Email is sent through Brevo.
- Hosting moved to Railway.
- Updated tool category, resource, About, Help, Terms and Privacy Policy pages.

### Removed

- The unused analysis history feature.

### Fixed

- Google sign-in and password reset problems.

## [0.9.1] - 2026-07-10

The first tagged version, covering development since the public repository
opened on 3 June 2026.

### Added

- A curated catalogue of antimicrobial resistance tools and resources, organised by category, with search.
- Accounts with email or Google sign-in, profiles, viewing history and notifications.
- A glossary, announcements, and About, Help, collaborators and affiliations pages.

### Changed

- Resource categories are no longer nested, which makes them easier to browse.

[Unreleased]: https://github.com/ender-ma/AMRxHub/compare/3dd1082...main
[0.10.4]: https://github.com/ender-ma/AMRxHub/compare/e729274...3dd1082
[0.10.3]: https://github.com/ender-ma/AMRxHub/compare/v0.10.1...e729274
[0.10.1]: https://github.com/ender-ma/AMRxHub/compare/v0.10.0...v0.10.1
[0.10.0]: https://github.com/ender-ma/AMRxHub/compare/v0.9.5...v0.10.0
[0.9.5]: https://github.com/ender-ma/AMRxHub/compare/v0.9.1...v0.9.5
[0.9.1]: https://github.com/ender-ma/AMRxHub/releases/tag/v0.9.1
