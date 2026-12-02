# Sprint 6: Real inventory

**Dates:** 2026-11-05 – 2026-11-18
**Roadmap goal:** Real inventory: add watches, image pipeline, photo upload.
**Sprint goal:** The owners can list a real watch from the admin, with fast-loading photos stored
somewhere that survives a deploy.

## Stories

| Story | Issue | Points | Status |
| --- | --- | --- | --- |
| Add watches from the admin | [#67], split from [#23] | 2 | Done |
| Optimized images | [#28] | 3 | Done |
| Photo upload | [#68], split from [#23] | 3 | Done |
| Catalog listing (pulled in 2026-11-11) | [#25] | 3 | Done |

**Committed: 8 points**, against a velocity of about 8.5 (9 in Sprint 4, 8 in Sprint 5). Add
watches comes first, since it's the smallest and the other two attach photos to the watches it
creates. Photo upload depends on the image pipeline, so it goes last.

### Add watches from the admin ([#67])

As an owner, I want to add a watch from the admin so that a new piece can be listed without
touching code.

Acceptance criteria:

- `/admin` has an **Add** action for watches, with every catalog field. A blank price means price
  on request.
- The slug comes from the brand and model through `slugify` and `unique_slug` ([#52]), never typed.
- Required fields, a sensible year and a positive whole-dollar price are validated beside the field.
- A featured watch appears on the landing page right after it's saved.
- The audit log records who added it.

### Optimized images ([#28])

As a buyer on a phone, I want images that load fast so that browsing feels smooth.

Acceptance criteria:

- A pipeline in `app/services/` turns one photo into 4:5 WebP files at 400, 800 and 1200 px, with
  metadata (GPS included) stripped.
- Non-images and oversized files are refused with a clear error.
- Each 1200 px file stays under a set budget (about 250 KB).
- Output names match what `responsive_img` already serves, so templates don't change.

### Photo upload ([#68])

As an owner, I want to add, order and remove a watch's photos from the admin so that every listing
shows the real piece.

Acceptance criteria:

- The admin edit page accepts uploads, which go through the image pipeline ([#28]).
- Files live in storage that survives a deploy (a Railway bucket or volume, decided in this story).
- Alt text is required before a photo saves.
- Owners can reorder and delete photos, and the first photo is what cards show.
- Works from a phone.

## Decisions

- **Two-factor login ([#65]) stays below the cut line.** Agreed for Sprint 6 on 2026-10-28, but
  taking it would push every MVP story back a sprint and the inquiry stories out of the semester.
  The admin holds no personal data until inquiries arrive, and per-owner passwords plus the login
  throttle protect it until then.
- **The catalog page ([#25]) starts this sprint, behind a feature flag.** It's Sprint 7's story,
  but building it in small commits that merge as they go means it lands on `main`, and Railway
  deploys `main`, before it's finished. `MAKARIOS_CATALOG_PAGE_ENABLED` is off unless set, so
  production keeps it hidden until the story is done; the flag is removed then.
- **Re-planned for the 2026-12-09 final presentation (2026-11-10).** Two-week sprints would end
  Sprint 8 a week after it, so Sprint 8 is one week (12-03 to 12-09) and the work moves earlier:
  catalog listing ([#25]) is pulled into this sprint once the three stories above are done, and
  Sprint 7 takes the detail page and the inquiry form. See `docs/BACKLOG.md`.
- **The board's Sprint 6 was set up late.** The Sprint 6–8 iterations were added to the board, and
  this sprint's stories moved into Sprint 6, on 2026-11-10 rather than at planning on 11-05, so
  the start-of-sprint screenshot is from that day. Nothing had started before it.
- **The admin form shows labels and takes prices as people type them ([#67]).** The condition,
  box and papers, and status selects show "Very Good", not `VERY_GOOD`, though the database still
  stores the name. A price can be typed `12500`, `12,500` or `$12,500`. Both are for the
  non-technical partner, who adds watches from a phone.
- **The image pipeline crops, and doesn't take HEIC ([#28]).** Photos are cropped to the centre
  4:5, not padded, so every card has the same edge-to-edge look; owners frame the watch in the
  middle. iPhone HEIC files are refused with a message pointing to the camera's "Most Compatible"
  setting, since Pillow needs an extra library to read them and Safari usually sends JPEG anyway.
  A photo must be at least 1200×1500, so nothing is enlarged into blur.
- **Photos live on a Railway volume, not a bucket ([#68]).** Railway's buckets can't be public, so
  every image would go through the app or an expiring signed URL, which defeats the browser cache;
  from a volume the app serves `/media` with a year-long cache. The costs are no replicas and a
  few seconds of downtime per redeploy. The app runs as a non-root user and Railway mounts volumes
  owned by root, so production sets `RAILWAY_RUN_UID=0`, Railway's documented fix, at the cost of
  running as root inside the container (`docs/DEPLOY.md`, "Photo storage"). Until the volume is
  set, the admin refuses uploads instead of accepting photos a deploy would erase.
- **Photo upload verified live (2026-11-18), and the outage before it.** Merging #79 took the site
  down: Pillow was a dev-only dependency, so the production image (`uv sync --no-dev`) lacked it
  and the app crashed at startup (`No module named 'PIL'`), while CI, which installs the dev group,
  stayed green. The Nov 8 deployment was redeployed to restore the site, and #80 made Pillow a
  runtime dependency, adding `tests/test_dependencies.py` so CI now fails on an import that
  production wouldn't have. The owner then chose `RAILWAY_RUN_UID=0` and set it with
  `MAKARIOS_MEDIA_DIR=/data/media`, uploaded a Rolex Submariner's photo from a phone, redeployed,
  and the photo was still there: it lives on the volume, not in the container.
- **Catalog listing ([#25]) pulled in on 2026-11-11, and its flag removed with it.** With the three
  committed stories built, refinement pulled #25 forward from Sprint 7 (3 points, 11 in all). The
  page was finished in one commit, so it ships without the flag: the flag existed to hide a
  half-built page, and there no longer is one.
- **Both pages score 100 on mobile (2026-11-18).** PageSpeed Insights on the live site, with the
  real hero and three real watches listed: the landing page and `/watches` each scored 100 for
  Performance, Accessibility, Best Practices and SEO. Landing page: FCP 0.8 s, LCP 1.5 s, TBT
  0 ms, CLS 0. `/watches`: FCP 0.8 s, LCP 1.7 s, TBT 0 ms, CLS 0. The improvements it suggested
  (static cache lifetimes, hero delivery, render-blocking CSS, and on `/watches` a lazy-loaded
  first card that's the largest paint) are recorded on the performance budget story, [#36].
- **The watch detail page ([#27]) starts this sprint, behind a feature flag (2026-11-15).** It's
  Sprint 7's first story, started early because Sprint 8 is only one week long. Its commits merge
  into `main`, which production deploys, before the page is finished.
  `MAKARIOS_WATCH_DETAIL_PAGE_ENABLED` is off unless it's set, so `/watches/<slug>` is a 404 in
  production until the commit that closes #27 removes the flag. Cards link to the page only then.

## What shipped (sprint review, 2026-11-18)

**Sprint goal met.** The owners list real watches from the admin, with photos stored on a volume
that survives a deploy, and buyers browse them on the live site. Three real watches were listed
from a phone on the last day.

**Delivered: 11 points**, all four stories done and verified on production: the 8 committed
([#67], [#28], [#68]) and [#25] (3), pulled in from Sprint 7. Also shipped: a real hero photo and
`scripts/build_hero_image.py`, owner accounts created through `railway ssh`, and fixes found in
use: Pillow missing in production (outage, [#80]), the photos page's move buttons, and the
`dnspython` security update ([#78]). Carried into Sprint 7: the detail page ([#27]), already
started behind its flag. Filed for after the MVP: managing the hero from the admin ([#81]).

## After the sprint (2026-11-19)

Sprint 6 was the semester's last sprint. The review above carries the detail page ([#27]) into a
Sprint 7 that didn't happen, so it stays behind its flag, off in production, and the inquiry
stories stay in the backlog. See [`BACKLOG.md`](../BACKLOG.md#end-of-the-sprints).

## Sprint review and retrospective

Kept out of the repository, in `docs/sprints/local/` (gitignored), because they are the owner's
written reflection and feed coursework submissions rather than the codebase. The board
screenshots are there too.

[#23]: https://github.com/zarekcodes/makarios-luxury/issues/23
[#25]: https://github.com/zarekcodes/makarios-luxury/issues/25
[#27]: https://github.com/zarekcodes/makarios-luxury/issues/27
[#28]: https://github.com/zarekcodes/makarios-luxury/issues/28
[#52]: https://github.com/zarekcodes/makarios-luxury/issues/52
[#65]: https://github.com/zarekcodes/makarios-luxury/issues/65
[#67]: https://github.com/zarekcodes/makarios-luxury/issues/67
[#68]: https://github.com/zarekcodes/makarios-luxury/issues/68
[#36]: https://github.com/zarekcodes/makarios-luxury/issues/36
[#78]: https://github.com/zarekcodes/makarios-luxury/pull/78
[#80]: https://github.com/zarekcodes/makarios-luxury/pull/80
[#81]: https://github.com/zarekcodes/makarios-luxury/issues/81
