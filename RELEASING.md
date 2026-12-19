# Releasing AMRx Hub

Each release archives the code **and** a snapshot of the public catalogue on
Zenodo. The snapshot is made by `export_catalogue`, which writes three files
to `data/exports/`:

| File | Contents |
|---|---|
| `amrx-catalogue-vX.Y.Z.json` | Header (release, generation time in UTC, metadata licence, API version, record counts), then every public category, tool and resource |
| `amrx-tools-vX.Y.Z.csv` | One row per public tool |
| `amrx-resources-vX.Y.Z.csv` | One row per public resource |

The export is built from the same code as the public API, so it holds exactly
what `/api/v1/` serves: approved, active records in active categories, with no
personal data. Records are sorted by slug, so `git diff` between two releases
shows what changed in the catalogue.

## Why the order matters

Zenodo's GitHub integration archives the repository **as it is at the tag**
when a GitHub release is published. It does not include files attached to the
GitHub release, and files can't be added to a Zenodo record once it is
published (that needs a new version, with a new DOI). So the export files must
be **committed before the tag is created**; otherwise the Zenodo record for
that release will never contain them.

## Checklist

These steps are for a maintainer to run by hand. Step 3 reads the production
database.

1. **Get production to the release.** Merge everything for the release into
   `main`, wait for CI to pass, and let Railway deploy it, so production's
   database has every migration and runs the release's code.

2. **Prepare a release branch** from the deployed commit:

   ```sh
   git switch main && git pull
   git switch -c release/vX.Y.Z
   ```

   Then, before anything is tagged:

   - **Release notes.** In `CHANGELOG.md`, move the items under
     `## Unreleased` into a new heading with the version and today's date, for
     example `## [X.Y.Z] - YYYY-MM-DD`, and leave an empty `## Unreleased`
     heading above it for the next changes. The site's release notes page
     (`/release-notes/`) shows this file.
   - **Version.** The version in the site's footer comes from `main/version.py`,
     which reads the newest numbered heading in `CHANGELOG.md`, so the step
     above updates it and `main/version.py` itself needs no edit. Check the
     heading uses one of the formats it reads: `## [X.Y.Z] - YYYY-MM-DD`,
     `## vX.Y.Z` or `## X.Y.Z`.
   - **Citation.** Update `version` and `date-released` in `CITATION.cff`, and
     the version in `README.md`.

   Then follow the export and tagging steps below.

3. **Export the catalogue from production.** Check that the Railway CLI is
   linked to the production environment (`railway status`), then run:

   ```sh
   railway run python manage.py export_catalogue --version vX.Y.Z
   ```

   `railway run` runs your **local checkout** with production's environment
   variables, so make sure the checkout is the commit production is running
   (step 2). The command only reads from the database.

   Notes:
   - Values in your local `.env` fill in any variable Railway doesn't set, so
     the command may pick up local settings such as `DEBUG`. If it refuses to
     start, compare the two.
   - If it can't connect because `DATABASE_URL` uses Railway's private network
     (a `*.railway.internal` host), point it at the database's public URL for
     this one command, for example
     `railway run sh -c 'DATABASE_URL="$DATABASE_PUBLIC_URL" python manage.py export_catalogue --version vX.Y.Z'`,
     after adding `DATABASE_PUBLIC_URL` as a reference variable on the web
     service.
   - The command refuses to run if files for that release already exist, and
     refuses to write anything that looks like an email address, naming the
     record so it can be fixed first.

4. **Check the files.** The command prints the record counts; compare them
   with the site. Look at the change since the last release:

   ```sh
   git diff --no-index data/exports/amrx-tools-vPREVIOUS.csv data/exports/amrx-tools-vX.Y.Z.csv
   ```

   Check that `licence` in the JSON header is right (it comes from
   `METADATA_LICENCE` in `main/settings.py`).

5. **Commit and merge.** `main` is protected, so open a pull request:

   ```sh
   git add data/exports/*-vX.Y.Z.* CITATION.cff README.md
   git commit -m "Release vX.Y.Z: catalogue export"
   git push -u origin release/vX.Y.Z
   ```

   Wait for CI, then merge.

6. **Tag the merge commit and publish the release.**

   ```sh
   git switch main && git pull
   git tag -a vX.Y.Z -m "AMRx Hub vX.Y.Z"
   git push origin vX.Y.Z
   ```

   Then publish a GitHub release from the tag. Publishing the release (not
   just pushing the tag) is what makes Zenodo archive it.

7. **Check Zenodo.** Open the new Zenodo record and check that its archive
   contains `data/exports/` with the three files for vX.Y.Z.

## If something is wrong after publishing

Don't change or `--force` the files of a published release: they are what
Zenodo archived. Fix the data, then make a new release (for example vX.Y.Z+1)
with a new export.
