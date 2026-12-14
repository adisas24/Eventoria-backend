# Entities

> This file is the contract between the frontend and the backend.
> For each entity: fields with types, relations, validation, and who is allowed to do what.
> It follows the conventions of the AI-DEV backend starter (`PavleDz/ai-dev-backend`).
> When an entity changes, this file, the frontend `types.ts` and the API files change in the same PR.
> Two identical copies exist (ADR-001): `Eventoria-backend/docs/entities.md` is edited first, together with the
> code, and copied unchanged to `Eventoria/docs/entities.md` in the paired frontend change.

## Implementation status

A **planned** section is the agreed target for a later phase, not an API that exists today: the frontend keeps
its mock for it until the backend phase lands, and the section may still change when it is specified.

| Area | Status |
| --- | --- |
| Auth: `register`, `login`, `me`; User `id`, `email`, `displayName`, `role`, `createdAt` | implemented |
| User `phone`, `active`; `account_inactive` | planned |
| Rate limits and abuse protection (`register`, `login`, `POST /api/requests`) | planned |
| Listing (starter example) | implemented; removed when the Eventoria domains replace it |
| EventPackage (public catalogue, organizer management, the 9 seeded packages) | implemented |
| EventRequest (send, organizer list/detail, status, colour, read) | implemented |
| EventRequest owner edit (`PATCH /api/requests/:requestId`); organizer email delivery | planned |
| Task, TaskReport, Planning feed (organizer assigns, staff work and report) | implemented |
| Organizer workspace: ClientContact, meeting notes, Employee (team, `active`) | planned; specified with `/brief` before it is built |

Error codes below are marked the same way.

## Conventions

- **Base path:** `/api`. In development, Vite proxies these calls to the backend on port 8000.
- **Casing:** JSON keys are camelCase in requests and responses.
- **IDs:** integers assigned by the backend. Request bodies never contain `id`, `clientId`, `ownerId` or
  `createdById`.
- **Dates and times:** three different kinds of value, never mixed (ADR-020 in the backend `.claude/decisions.md`):

  | Kind | Format | Meaning | Fields |
  | --- | --- | --- | --- |
  | Calendar date | `YYYY-MM-DD`, no time, no zone | a day **in Europe/Podgorica**; stored as SQL `DATE` and never converted | `eventDate`, `preferredMeetingDate`, task `date`; later `noteDate`; planning `from`/`to` are query parameters in the same format, never stored |
  | Local wall time | `HH:mm` | Podgorica local time on a calendar date | task `startTime`, `preferredMeetingTime` |
  | Timestamp | ISO 8601 in UTC with `Z` (`2026-10-12T09:30:00Z`) | an instant, assigned by the backend; the UI shows it in Europe/Podgorica | `createdAt`, `updatedAt`, `statusChangedAt`, `seenByOrganizerAt` |

  "Today" in every date rule ("after today") is the current date in Europe/Podgorica, not in UTC.
- **Money:** number in EUR, at most 2 decimals, `0`–`99 999 999.99`; an amount outside that is `422`.
- **Enums:** `UPPER_SNAKE_CASE` strings (the starter Listing `category` is the exception: lowercase).
- **Auth:** `register` and `login` return a JWT. Protected routes require `Authorization: Bearer <token>`.
  The current user, and therefore ownership, always comes from the token, never from the body.
  Only a **missing** `Authorization` header counts as no token. A header that is present but not a well-formed
  `Bearer <token>` (another scheme such as `Token` or `Basic`, `Bearer` without a token, an empty header), or a
  Bearer token that is invalid or expired, is `401 invalid_token` on every route that reads the caller: never a
  silent guest on a route that also accepts guests, and never `not_authenticated` on a protected route.
- **Access terms.** Access rules below use:
  - **Public**: no token needed
  - **Signed in**: any valid token
  - **Owner**: the user whose id is on the record (`ownerId` on a listing, `clientId` on a request)
- **Roles**: every user has one role, `CLIENT`, `STAFF` or `ORGANIZER`, stored on the user and read from the
  database on every request (never from the token, so a role change applies at once). Access rules add:
  - **Client**: role `CLIENT`
  - **Staff**: role `STAFF` (Eventoria employees)
  - **Organizer**: role `ORGANIZER`
  - **Team**: `STAFF` or `ORGANIZER`

  Role checks name the roles that are allowed (`role == ORGANIZER`), never the ones that are not
  (`role != CLIENT`), so a new role gets no access by accident.
- **Users are never deleted** (ADR-019): accounts are deactivated (`active: false`, *planned*). A foreign key to a
  user that must stay valid (author, assignee, creator) is `RESTRICT`; `event_requests.client_id` is `SET NULL`,
  so a request keeps its own contact snapshot. Packages are archived, never deleted, so `package_id` is
  `RESTRICT` too. Implemented so far: `event_packages.created_by_id`, `event_requests.package_id`, `tasks.assignee_id`,
  `tasks.request_id`, `task_reports.author_id` and `task_reports.task_id` (ADR-022) and every
  `task_report_attachments` key are `RESTRICT`.
- **Success codes:** `GET`/`PATCH` return `200`. A `POST` that creates a record returns `201` with it; action
  routes such as `POST /api/packages/:packageId/archive` return `200`.
  `DELETE` returns `204` with no body.
- **Pagination:** list endpoints take `page` (default `1`, `1`–`1 000 000`) and `size` (default `50`, `1`–`500`)
  and return `{ "total": number, "items": T[], "pages": number }`, newest first unless stated otherwise.
  A `page` or `size` outside its range is `422 validation_error` with `fieldErrors.page` / `fieldErrors.size`.
- **Errors:** every error is `{ "detail": string, "code": string, "fieldErrors"?: Record<string, string> }`
  with a snake_case `code`. `401` responses also include `WWW-Authenticate: Bearer`. `fieldErrors` keys are
  the camelCase name of a body field or of a query or path parameter (`title`, `eventType`, `minPrice`,
  `packageId`); an item inside a list is `<list>.<index>[.<field>]` (e.g. `includedServices.0.price`); the
  first error per key wins. A body that is missing, not valid JSON or not a JSON object is `422` with
  `fieldErrors.body`.
- **Path ids:** an integer from `1` to `2 147 483 647`; anything else is `422 validation_error`, keyed by the
  camelCase parameter (`packageId`). The starter listings still use `listing_id` and no range (tracked in
  `docs/phase-1-prerequisites.md`).
- **No enumeration:** responses never reveal whether an email belongs to an account or a client, except
  `409 email_already_registered` on `register`, which the sign-up form needs (and which the rate limit below
  throttles). Login answers one `invalid_credentials` for a wrong email and a wrong password, with the same
  body and status, and runs one bcrypt check either way (against a dummy hash for an unknown email), so its
  timing does not tell them apart either.
- **Abuse protection** *(planned; required before the frontend goes public)*: the public writes
  `POST /api/auth/register`, `POST /api/auth/login` and `POST /api/requests` are rate-limited per client IP and
  per submitted email. Over the limit the answer is `429 too_many_requests` with `Retry-After`, the same for a
  known and an unknown email, so the limit is not an account oracle either. Repeated failed logins for one
  email slow down further attempts without locking the real owner out for good. The mechanism is chosen in the
  first phase that needs it; a rate-limiting dependency is proposed for approval first (ADR-013).

| Status | Meaning | Implemented codes | Planned codes |
| --- | --- | --- | --- |
| 401 | No `Authorization` header (`not_authenticated`); a malformed header or an invalid or expired token (`invalid_token`); wrong email or password (`invalid_credentials`); inactive account | `not_authenticated`, `invalid_token`, `invalid_credentials` | `account_inactive` |
| 403 | Signed in, but the wrong role, or not the owner of a public record | `not_listing_owner`, `organizer_only`, `client_only`, `staff_only`, `role_not_allowed` | |
| 404 | Record does not exist or is not visible to this user; unknown route | `listing_not_found`, `package_not_found`, `request_not_found`, `task_not_found`, `report_not_found`, `attachment_not_found`, `http_error` | |
| 405 | Method not allowed on this route | `http_error` | |
| 409 | Conflict with the current state | `email_already_registered` (with `fieldErrors.email`), `package_title_taken` (with `fieldErrors.title`), `invalid_status_transition`, `package_not_available` (with `fieldErrors.packageId`), `task_has_reports`, `too_many_attachments` | `request_not_editable` |
| 422 | Invalid input | `validation_error` (with `fieldErrors`) | |
| 429 | Too many requests from one client | | `too_many_requests` (with `Retry-After`) |
| 500 | Unexpected server error; no details are returned | `internal_error` | |

A record that exists but is private to someone else (another client's request, another staff member's task) is `404`, not `403`, so ids
cannot be probed. `403` is for the wrong role, or for a non-owner changing a record everyone can read
(a listing). `organizer_only`, `client_only` and `staff_only` are for routes open to exactly one role;
`role_not_allowed` is for a route that some roles may call and the caller's role may not (staff on
`GET /api/requests`, a client on the planning routes).
The organizer workspace sections add their codes when they are specified.

Example error:

```json
{
  "detail": "Validation failed",
  "code": "validation_error",
  "fieldErrors": { "guestCount": "This package is designed for 50-150 guests" }
}
```

## Shared enums

**Role**: `CLIENT` | `STAFF` | `ORGANIZER` (implemented; a database CHECK allows only these three)

*Added `STAFF` (Eventoria employees). Permissions (each row applies once its feature is implemented):*

| Permission | CLIENT | STAFF | ORGANIZER |
| --- | --- | --- | --- |
| Sign in to the team dashboard (`/login`) | no | yes | yes |
| Send an event request | yes (guests too) | no | no |
| See event requests | own only | no | all |
| Change a request's status, planning colour; mark it read | no | no | yes |
| Clients: records, preferences, meeting notes | no | no | yes |
| Tasks: create, edit, reassign, move, delete | no | no | yes |
| Tasks: see | no | own (assigned) only | all |
| Tasks: update status | no | own only | yes |
| Task reports (written reports on a task) | no | write and read on tasks currently assigned to them (all reports on the task) | read all |
| Team: list, add, (de)activate employees | no | no | yes |
| Create, edit, archive packages; see drafts | no | no | yes |

*Changed: STAFF no longer reads requests or changes their status. Staff see only what their assigned work
needs (on their own tasks and D-DAY markers: client name, event or package name, D-DAY, the request's status and
planning colour) — never client email, phone, budget or message.*

Staff and organizer accounts are never created by `register`. In development, `poetry run seed` (which refuses
to run outside `ENVIRONMENT=dev`) creates one organizer, `organizer@example.com`, and one staff member,
`staff@example.com`, each with a random password printed once in the terminal; it never changes an existing
account, so a client who registered one of those emails first stays a client. Elsewhere an administrator
provisions team accounts through a path specified with Employee.

**EventType:**

| Value | Label |
| --- | --- |
| `WEDDING` | Wedding |
| `BIRTHDAY` | Birthday |
| `ANNIVERSARY` | Anniversary |
| `CORPORATE` | Corporate event |
| `CHRISTENING` | Christening |
| `PRIVATE` | Private celebration |

**PackageStatus:** `DRAFT` | `PUBLISHED` | `ARCHIVED` (see EventPackage)

**RequestStatus:**

| Value | Label | Meaning |
| --- | --- | --- |
| `PENDING` | Pending | sent by the client, nobody has looked at it yet |
| `IN_REVIEW` | In review | an organizer is working on it |
| `NEEDS_INFO` | Needs info | the organizer asked the client for more details |
| `ACCEPTED` | Accepted | the agency takes the event (final) |
| `REJECTED` | Rejected | the agency cannot take the event (final) |

**NotificationStatus**: `NOT_CONFIGURED` (implemented, the MVP value); *planned:* `QUEUED` | `SENT` | `FAILED` (see Organizer email notification)

## User

Code: backend `app/auth/`, `app/users/`; frontend `frontend/src/features/auth/` (`types.ts`, `api/auth-api.ts`,
`api/use-auth.ts`).

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| id | number | yes | backend-assigned |
| email | valid email string | yes | unique, stored lowercase |
| displayName | string, 1–60 characters | yes | *planned:* surrounding whitespace trimmed |
| phone | string, 6–20 characters, digits, spaces, `+`, `-` | no | *planned*; `null` when not set |
| role | `Role` | yes | backend-assigned; `register` always creates a `CLIENT` (a `role` in the body is ignored) |
| createdAt | timestamp | yes | backend-assigned |

`active` (boolean, *planned*, ADR-019) is stored on every user but returned only in the team views
(Employee); an inactive account gets `401 account_inactive`.

The password is accepted only on register (8–72 characters) and login (1–72 characters, so login does not
reveal the password rules) and is never returned. Login checks the password before `active`, so
`account_inactive` is only ever shown to someone who knows the password.

**Relations:** a user has many listings (`ownerId`); an organizer creates event packages (`createdById`); a client
has many event requests (`clientId`).

**Access rules:** anyone can register, always as a `CLIENT`; there is no public way to become staff or an
organizer. A user can read only their own profile.

| Route | Auth | Body | Response |
| --- | --- | --- | --- |
| `POST /api/auth/register` | Public | `{email, password, displayName}`; *planned:* `phone?` | `201 {token, user}`; `409 email_already_registered` (with `fieldErrors.email`), `422` |
| `POST /api/auth/login` | Public | `{email, password}` | `200 {token, user}`; `401 invalid_credentials`, `422`; *planned:* `401 account_inactive` |
| `GET /api/auth/me` | Signed in | none | `200` user; `401` |

## Listing (starter example, implemented)

The reference domain from the starter. It stays documented while its routes are served, and is removed from
the code and from this file in the same commit.

Code: `app/listings/` (`models/listing.py`, `schemas/listing.py`, `repositories/listing.py`, `services/listing.py`, `api/listing.py`, `exceptions/listing.py`, `routes.py`).

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| id | number | yes | assigned by the backend |
| title | string, 3–80 characters | yes | |
| description | string, up to 2000 characters | no | defaults to `""` |
| price | number ≥ 0, EUR | yes | |
| category | `games` \| `consoles` \| `accessories` | yes | |
| city | string, 1–80 characters | yes | |
| imageUrl | string up to 500 characters, or `null` | no | |
| createdAt | timestamp | yes | assigned by the backend |
| ownerId | number | yes | the signed-in user who created it; assigned by the backend |

**Relations:** a listing belongs to one user (the seller, `ownerId`). `owner_id` is `ON DELETE CASCADE`
(starter only; there is no delete-user route, and the ADR-019 policy applies to the Eventoria tables).

**Access rules:** everyone can see listings; only a signed-in user can create one; only the owner can edit or delete it.

| Route | Auth | Body | Response |
| --- | --- | --- | --- |
| `GET /api/listings?search=&page=&size=` | Public | none | `200 {total, items, pages}`, newest first; `search` (≤ 80 characters) matches the title, case-insensitive; `422` |
| `GET /api/listings/:id` | Public | none | `200` listing; `404 listing_not_found` |
| `POST /api/listings` | Signed in | `{title, description?, price, category, city, imageUrl?}` | `201` listing; `401`, `422` |
| `PATCH /api/listings/:id` | Owner | any subset of the fields above | `200` listing; `401`, `403 not_listing_owner`, `404`, `422` |
| `DELETE /api/listings/:id` | Owner | none | `204`; `401`, `403 not_listing_owner`, `404` |

## EventPackage

Code: backend `app/packages/` (seed: `app/seeds/`); frontend `frontend/src/features/event-packages/` (`types.ts`,
`api/event-packages-api.ts`, `api/use-event-packages.ts`). Spec: `docs/specs/event-package.md`.

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| id | number | yes | backend-assigned |
| title | string, 3–80 characters after trimming | yes | stored trimmed; unique case-insensitively (`409 package_title_taken`) |
| summary | string, 10–200 characters after trimming | yes | stored trimmed; one sentence for cards |
| description | string, up to 5000 characters | no | defaults to empty string; plain text with line breaks |
| eventType | `EventType` | yes | |
| priceFrom | money | yes | **read-only**: the sum of `includedServices[].price`, computed by the backend; the price of the package for `minGuests`, shown as "from €X" |
| minGuests | integer, 1–2000 | yes | |
| maxGuests | integer, 1–2000 | yes | `≥ minGuests` |
| includedServices | `IncludedService[]`, 1–20 items | yes | what the starting price covers, each with its share of it; order kept |
| extras | `PackageExtra[]`, 0–20 items | no | defaults to `[]`; optional paid services on top of the starting price; order kept |
| coverImageUrl | https URL (see below), ≤ 500 characters, or `null` | no | used on cards and the hero of the detail page |
| galleryImageUrls | https URL[] (same rule, each ≤ 500 characters), 0–12 items | no | defaults to `[]`; order kept; errors are keyed `galleryImageUrls.<index>` |
| status | `PackageStatus` | no | defaults to `DRAFT`; only `PUBLISHED` packages are public |
| createdAt | timestamp | yes | backend-assigned |
| updatedAt | timestamp | yes | backend-assigned; changes on every successful PATCH and archive |

**Organizer-only field.** Left out of the response (the key is absent, not `null`) for guests, clients and staff:

| Field | Type | Notes |
| --- | --- | --- |
| createdById | number | the organizer who created it; backend-assigned from the token |

`IncludedService`: `{ name: string 2–120 after trimming (stored trimmed), description?: string 0–300 (default ""), price: money }`.
`PackageExtra`: `{ name: string 2–120 after trimming (stored trimmed), description?: string 0–300 (default ""), price: money, unit: 'PER_EVENT' | 'PER_GUEST' }`;
a `PER_GUEST` extra costs `price × guestCount`.

**https URL:** starts with lowercase `https://`, followed only by the characters `A–Z a–z 0–9 - . _ ~ : / ? # [ ] @ ! $ & * + , ;
= %`; anything else (spaces, `'`, `(`, `)`, non-ASCII) must be percent-encoded. It is not trimmed; otherwise `422`.
An image field may instead hold exactly a photo this server stored: `/api/package-images/<32 hex>.jpg|png|webp`,
as returned by the upload route below; nothing else (no `http://`, no other path).

**Uploaded photos.** `POST /api/packages/images` (organizer, `multipart/form-data` with one `file`) stores one JPG,
PNG or WebP of at most 5 MB (decided from the content) and answers `201 {url}`; `401`, `403 organizer_only`,
`422` (`fieldErrors.file`). `GET /api/package-images/:name` returns the photo to anyone once a `PUBLISHED`
package uses it (cover or gallery); any other photo (a draft's, an archived package's, or one not saved yet) is
`404 image_not_found` for everyone but organizers. Files live in `PACKAGE_IMAGE_DIR` (default
`./data/package-images`, Git-ignored, separate from the private report attachments); bytes are never stored in
the database. Removing a photo from a package only removes the reference: files are never deleted, so an
uploaded but unsaved photo stays on disk (back up the folder with the database).

`?` and "Required: no" describe request bodies. In responses every field above is always present
(`coverImageUrl` may be `null`; `description`, `extras` and `galleryImageUrls` are `""` / `[]` when empty).

`id`, `priceFrom` and `createdById` are set by the server; a request body that sends them is not rejected, the
values are ignored.

**Pricing model:** starting price = Σ included service prices (for `minGuests`). Extras are never part of the
starting price, so nothing is counted twice. The sum must fit Money (≤ 99 999 999.99), otherwise `422` with
`fieldErrors.includedServices`. Larger guest counts and the final total are quoted by the organizer after a
request; the website shows prices, it does not take bookings.

**Relations:** a package is created by one organizer and will have many event requests.
Packages are never deleted; they are archived, so existing requests keep their `packageId`.

**Status:**

| Status | Meaning |
| --- | --- |
| `DRAFT` | being prepared; visible only to organizers |
| `PUBLISHED` | in the public catalog; clients can request it |
| `ARCHIVED` | withdrawn from the catalog; visible only to organizers; existing requests keep pointing to it, new requests cannot select it |

Organizers can move a package between any of the three statuses (`PATCH {status}`), including
restoring an archived package to `DRAFT` or `PUBLISHED`. `POST /:packageId/archive` is a shortcut for archiving;
archiving an archived package again is a plain `200`.

**Access rules:**
- Guests, clients and staff see only `PUBLISHED` packages; a `DRAFT`, `ARCHIVED` or unknown id returns the same
  `404 package_not_found` body, so hidden ids cannot be probed.
- Organizers see all packages and can create, edit, change the status of and archive any package
  (the agency shares its catalog, so there is no per-organizer ownership).
- Writes check the role before looking the package up: a non-organizer with a valid request gets
  `403 organizer_only` for every id.
- Visibility is decided by the backend from the authenticated user's role (the frontend mock's
  `scope: 'public' | 'organizer'` argument goes away with the integration).

| Route | Auth | Body | Response |
| --- | --- | --- | --- |
| `GET /api/packages?search=&eventType=&minPrice=&maxPrice=&guests=&status=&page=&size=` | Public (optional token) | none | `200 {total, items, pages}`; `401 invalid_token` (bad token); `422` |
| `GET /api/packages/:packageId` | Public (optional token) | none | `200` package; `401 invalid_token`; `404 package_not_found`; `422` |
| `POST /api/packages` | Organizer | `{title, summary, description?, eventType, minGuests, maxGuests, includedServices, extras?, coverImageUrl?, galleryImageUrls?, status?}` | `201` package; `401`, `403 organizer_only`, `409 package_title_taken`, `422` |
| `PATCH /api/packages/:packageId` | Organizer | any subset of the create fields | `200` package; `401`, `403 organizer_only`, `404`, `409 package_title_taken`, `422` |
| `POST /api/packages/:packageId/archive` | Organizer | none | `200` package with `status: ARCHIVED`; `401`, `403 organizer_only`, `404`, `422` |

There is no `DELETE /api/packages/:packageId`. Writes answer in the order role (`403`) → lookup (`404`) → rules
that need the stored package (`422`) → title conflict (`409`).

**PATCH:** a field that is sent replaces the stored value and an omitted field is kept; a sent list replaces the
whole list (its order is kept); an explicit `null` is `422` for every field except `coverImageUrl`. The update is
merged with the stored values, so a `maxGuests` below the stored `minGuests` (or the reverse) is `422` with
`fieldErrors.maxGuests`, as is `maxGuests < minGuests` in a create body.

List query parameters (all optional, combined with AND); each out of range is `422` with its key:
- `search`: up to 80 characters; case-insensitive match on `title`; `%` and `_` match literally
- `eventType`: one `EventType`
- `minPrice`, `maxPrice`: money; inclusive range on `priceFrom`; `minPrice > maxPrice` is `422` (`fieldErrors.maxPrice`)
- `guests`: integer 1–2000; packages where `minGuests ≤ guests ≤ maxGuests`
- `status`: one `PackageStatus`, validated for every caller, honored only for organizers; everyone else always
  gets `PUBLISHED`
- Sorted by `createdAt`, newest first, then `id` descending.

**Seed data (development only):** `poetry run seed` creates the 9 packages of the frontend mock (frontend commit
`2707a4d`) verbatim: 7 `PUBLISHED`, 1 `DRAFT`, 1 `ARCHIVED`, owned by the dev organizer. A ledger records each one
once, so running the seed again, renaming or removing a seeded package never creates a duplicate or restores it.

## EventRequest

Code: backend `app/requests/`; frontend `frontend/src/features/event-requests/` (`types.ts`,
`api/event-requests-api.ts`, `api/use-event-requests.ts`).

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| id | number | yes | backend-assigned |
| clientId | number or `null` | yes | the signed-in client who sent it (from the token, never the body), or `null` for a guest request |
| packageId | integer `1`–`2 147 483 647`, or `null` | no | `null` means a custom event without a package; on create a `DRAFT` or unknown package is `404 package_not_found` and an `ARCHIVED` one `409 package_not_available`; stays valid if the package is archived later |
| eventType | `EventType` | yes | must match the package's `eventType` when `packageId` is set (otherwise `422`, `fieldErrors.eventType`) |
| eventDate | calendar date `YYYY-MM-DD` | yes | must be after today (Europe/Podgorica) |
| preferredMeetingDate | calendar date `YYYY-MM-DD` | yes | the client's preferred day for the first consultation; after today (Europe/Podgorica) and before `eventDate`. A preference only: nothing is booked, the organizer confirms the appointment |
| preferredMeetingTime | `HH:mm` (`00:00`–`23:59`, 24-hour) | yes on create | the preferred time of that first consultation, a wall time in Europe/Podgorica; also a preference, never a booking. `null` in responses for requests sent before the time was asked for (no time is invented) |
| guestCount | integer, 1–2000 | yes | within the package's `minGuests`–`maxGuests` when `packageId` is set (otherwise `422`, `fieldErrors.guestCount`) |
| location | string, 2–120 characters after trimming | yes | city or venue |
| budget | money, at most 10 000 000, or `null` | no | the client's estimated budget |
| contactName | string, 1–60 characters after trimming | yes | part of the request's contact snapshot; defaults to the user's `displayName` in the form |
| contactEmail | valid email string | yes | part of the snapshot; stored lowercase; defaults to the user's `email` in the form |
| contactPhone | string, 6–20 characters: digits, spaces, `+`, `-` | yes | part of the snapshot; trimmed |
| message | string, up to 2000 characters after trimming | no | defaults to empty string; the client's wishes |
| privacyConsent | `true` | yes | consent to store and use the details to answer the request; anything else is `422` |
| status | `RequestStatus` | yes | backend-assigned; `PENDING` on create |
| organizerNote | string, up to 2000 characters, or `null` | yes | message from the organizer to the client; required when the status is set to `NEEDS_INFO` or `REJECTED` |
| statusChangedAt | timestamp | yes | backend-assigned; equals `createdAt` on create; updated on every status change |
| createdAt | timestamp | yes | backend-assigned |
| updatedAt | timestamp | yes | backend-assigned; changes with the status and the colour |
| package | `{id, title, eventType, coverImageUrl}` or `null` | yes | read-only summary, included in every response |
| notification | `{ email: 'NOT_CONFIGURED' }` or `null` | yes | read-only; see Organizer email notification. `{email: 'NOT_CONFIGURED'}` in the `POST` response and for organizers; `null` when a client reads their own request |

`id`, `clientId`, `status` and the timestamps are server-set; a request body that sends them is not rejected, the
values are ignored. An explicit `null` is `422` for every create field except `packageId` and `budget`.

**Organizer-only fields.** These keys are left out of the response (not just `null`) for guests and clients;
the organizer view is a separate response schema (ADR-021):

| Field | Type | Notes |
| --- | --- | --- |
| client | `{id, displayName, email}` or `null` | the account that sent it; `null` for guest requests |
| clientContactId | `null` | always `null` until ClientContact is built (see below) |
| planningColor | `PlanningColor` or `null` | organizer's colour for planning; defaults to `null` |
| seenByOrganizerAt | timestamp or `null` | first time an organizer opened it; `null` = unread |

**Contact snapshot (ADR-021).** Emails are not verified, so a submitted `contactEmail` proves nothing about who
the sender is. The contact fields are the request's own snapshot; a request is never linked to an account or a
client record by its email. Nothing in the response depends on whether the email is already known.
ClientContact (one record per client, linked by an organizer) is *planned*; until then `clientContactId` is
`null`.

**Relations:** a request belongs to zero or one client account (guest requests have none) and to zero or one
package. Requests are never deleted; `clientId` is `SET NULL` if an account is ever removed by an administrator,
and `packageId` is `RESTRICT` (packages are archived, never deleted) (ADR-019).

**Status flow:**

```
PENDING ──► IN_REVIEW ──► ACCEPTED
   │            │  ▲
   │            ▼  │
   │        NEEDS_INFO
   │            │
   └────────────┴──────► REJECTED
```

| From | Allowed to | Who |
| --- | --- | --- |
| `PENDING` | `IN_REVIEW`, `REJECTED` | Organizer |
| `IN_REVIEW` | `NEEDS_INFO`, `ACCEPTED`, `REJECTED` | Organizer |
| `NEEDS_INFO` | `IN_REVIEW`, `REJECTED` | Organizer (*planned:* also automatically when the owner edits the request) |
| `ACCEPTED`, `REJECTED` | none (final) | |

Any other transition returns `409 invalid_status_transition`. `NEEDS_INFO` and `REJECTED` need a non-empty
`organizerNote` (otherwise `422`, `fieldErrors.organizerNote`); for other statuses a note is optional and an
empty one keeps the previous note. Every status change updates `statusChangedAt`.

**Access rules:**

| Caller | `POST /api/requests` | `GET` list | `GET /:requestId` | status, colour, seen |
| --- | --- | --- | --- | --- |
| Guest (no token) | yes, `clientId: null` | `401` | `401` | `401` |
| Client | yes, `clientId` from the token | own requests only | own: `200`; anyone else's: `404` | `403 organizer_only` |
| Staff | `403 client_only` | `403 role_not_allowed` | `403 role_not_allowed` | `403 organizer_only` |
| Organizer | `403 client_only` | all, including guest requests | `200` | `200` |

- Guest requests are visible only to organizers; they do not appear in any client's list.
- For a client, a request that is not theirs does not exist: `GET` returns `404 request_not_found`, the same as
  for an unknown id.
- Writes check the role before looking the request up: a non-organizer with a valid request gets
  `403 organizer_only` for every id.
- A malformed or invalid token on `POST` is `401 invalid_token`, never a silent guest request.
- Requests cannot be withdrawn, cancelled or deleted in the MVP.
- The organizer changes the status, colour and read state, never the client's fields.

**Abuse protection** (*planned*, see Conventions and P17; required before `POST /api/requests` is public): a
rate limit per client IP and per `contactEmail`, `429 too_many_requests` with `Retry-After`.

| Route | Auth | Body | Response |
| --- | --- | --- | --- |
| `POST /api/requests` | Public or Client | `{packageId?, eventType, eventDate, preferredMeetingDate, preferredMeetingTime, guestCount, location, budget?, contactName, contactEmail, contactPhone, message?, privacyConsent}` | `201` request with `notification: {email: 'NOT_CONFIGURED'}`; `401 invalid_token`, `403 client_only`, `404 package_not_found`, `409 package_not_available`, `422` |
| `GET /api/requests?status=&eventType=&packageId=&search=&page=&size=` | Client (own) or Organizer | none | `200 {total, items, pages}`; `401`, `403 role_not_allowed` (staff), `422` |
| `GET /api/requests/:requestId` | Owner or Organizer | none | `200` request; `401`, `403 role_not_allowed` (staff), `404 request_not_found`, `422` |
| `PATCH /api/requests/:requestId/status` | Organizer | `{status, organizerNote?}` | `200` request; `401`, `403 organizer_only`, `404`, `409 invalid_status_transition`, `422` |
| `PATCH /api/requests/:requestId/color` | Organizer | `{color}`: a `PlanningColor` or `null` (clears it); the key is required | `200` request; `401`, `403 organizer_only`, `404`, `422` |
| `POST /api/requests/:requestId/seen` | Organizer | none | `200` request; idempotent, the first `seenByOrganizerAt` is kept; `401`, `403 organizer_only`, `404`, `422` |
| `PATCH /api/requests/:requestId` *(planned)* | Owner | any subset of the create fields except `packageId` and `privacyConsent`; only while `PENDING` or `NEEDS_INFO` (otherwise `409 request_not_editable`); editing a `NEEDS_INFO` request moves it to `IN_REVIEW` | `200` request |

`:requestId` is an integer from `1` to `2 147 483 647` (`fieldErrors.requestId`).

List query parameters (all optional, combined with AND); each out of range is `422` with its key:
- `status`: one `RequestStatus`
- `eventType`: one `EventType`
- `packageId`: integer `1`–`2 147 483 647`
- `search`: up to 80 characters; organizers only (ignored for clients); case-insensitive match on `contactName`
  or `contactEmail`; `%` and `_` match literally
- Sorted by `createdAt`, newest first, then `id` descending.

## Task and TaskReport

Code: backend `app/tasks/` (`models/task.py`, `models/task_report.py`, `api/task.py`, `api/planning.py`);
frontend `frontend/src/features/planning/` (`types.ts`, `api/planning-api.ts`, `api/use-planning.ts`).

The organizer plans the work for an event request and assigns each task to a staff member; the staff member
moves it along and writes reports on it; the organizer reads them.

### Task

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| id | number | yes | backend-assigned |
| requestId | integer `1`–`2 147 483 647` | yes | an existing request that is not `REJECTED` when the task is created or moved to it (otherwise `422`, `fieldErrors.requestId`); `RESTRICT` |
| title | string, 2–120 characters after trimming | yes | stored trimmed |
| description | string, up to 2000 characters | no | defaults to `""`; what needs to be done |
| date | calendar date `YYYY-MM-DD` | yes | the working day (Europe/Podgorica); may be any day |
| startTime | `HH:mm` (`00:00`–`23:59`) or `null` | no | local wall time; defaults to `null` |
| durationHours | number, `0.5`–`24` in half hours | yes | estimated time |
| assigneeId | integer `1`–`2 147 483 647` | yes | a user with role `STAFF` (otherwise `422`, `fieldErrors.assigneeId`); `RESTRICT` (ADR-019) |
| status | `TaskStatus` | no | defaults to `TODO` |
| notes | string, up to 2000 characters | no | defaults to `""` |
| createdAt, updatedAt | timestamp | yes | backend-assigned; `updatedAt` changes on every edit and status change |

**TaskStatus:** `TODO` (To do) \| `IN_PROGRESS` (In progress) \| `DONE` (Done). Any status may follow any other
(it is a dropdown, so a mistake can be undone).

Responses also include, read from the request and the assignee at read time (so a colour or date change shows
on every task):

| Field | Type | Notes |
| --- | --- | --- |
| assigneeName | string | the staff member's `displayName` |
| color | `PlanningColor` or `null` | the request's planning colour |
| clientContactId | `null` | always `null` until ClientContact is built |
| clientName | string | the request's `contactName` |
| eventLabel | string | the package title, or "{EventType label} (custom)" for a request without a package |
| eventDate | calendar date | the request's `eventDate` (D-DAY) |
| requestStatus | `RequestStatus` | |

Organizers and staff get the same shape: it carries no client email, phone, budget or message.

**When the request is rejected later:** nothing is deleted. Its tasks and reports stay; tasks show
`requestStatus: REJECTED` on the board and remain editable (the unchanged `requestId` may be sent again), staff
can still change their status and write reports, and a task with reports still cannot be deleted. The request
loses its D-DAY marker, leaves `GET /api/planning/options`, and new tasks cannot be created for it or moved to it.

### TaskReport

| Field | Type | Notes |
| --- | --- | --- |
| id | number | backend-assigned |
| taskId | number | the task; `RESTRICT`, so a task with reports is never deleted |
| title | string | backend-assigned: "Task report: {task title}" (first 120 characters) |
| body | string, 2–4000 characters after trimming | the only request field; stored trimmed |
| authorId | number | the staff member who wrote it, from the token, never the body (a body value is ignored) |
| authorName | string | the author's `displayName` |
| createdAt | timestamp | backend-assigned |
| attachments | `ReportAttachment[]` | the report's files, oldest first; `[]` for a text-only report |

`ReportAttachment`: `{ id, originalName, contentType, sizeBytes, createdAt }`, metadata only. The file is private:
it is downloaded only through the authenticated route below, never through a public URL. Up to 5 per report;
each one JPG, PNG, WebP, PDF or DOCX (decided from the file's content, not its name; macro-enabled Word files are
refused), 1 byte to 10 MB. `originalName` is the uploader's file name without any folder, for display only; the
server stores the bytes outside the database under its own random name (`UPLOAD_DIR`, default
`./data/uploads`, Git-ignored; a deployment needs persistent storage there).

Reports and their attachments cannot be edited or deleted in the MVP.

### Access rules

| Caller | create, edit, delete a task | read a task, its reports; change its status | write a report | planning feed | planning options |
| --- | --- | --- | --- | --- | --- |
| Guest | `401` | `401` | `401` | `401` | `401` |
| Client | `403 organizer_only` | `403 role_not_allowed` | `403 staff_only` | `403 role_not_allowed` | `403 organizer_only` |
| Staff | `403 organizer_only` | own (assigned) tasks; anyone else's: `404` | own tasks; anyone else's: `404` | own tasks | `403 organizer_only` |
| Organizer | yes | every task | `403 staff_only` | everything | yes |

- For a staff member, another worker's task does not exist: every route answers `404 task_not_found`, the same as
  for an unknown id.
- Role checks come before the lookup: a caller with a valid request and the wrong role gets the same `403` for
  every id.
- Order of answers: no or bad token (`401`), request validation (`422`), role (`403`), lookup (`404`), rules on
  stored data (`422`), then `409`.
- Reassigning a task moves it, with all its reports, to the new assignee; the previous one no longer sees it.

### Routes

`:taskId` is an integer from `1` to `2 147 483 647` (`fieldErrors.taskId`).

| Route | Auth | Body | Response |
| --- | --- | --- | --- |
| `POST /api/tasks` | Organizer | `{requestId, title, description?, date, startTime?, durationHours, assigneeId, status?, notes?}` | `201` task; `401`, `403 organizer_only`, `422` |
| `GET /api/tasks/:taskId` | Organizer or assignee | none | `200` task; `401`, `403 role_not_allowed`, `404 task_not_found`, `422` |
| `PATCH /api/tasks/:taskId` | Organizer | any subset of the create fields; an explicit `null` is `422` except `startTime` (clears it) | `200` task; `401`, `403 organizer_only`, `404`, `422` |
| `DELETE /api/tasks/:taskId` | Organizer | none | `204`; `401`, `403 organizer_only`, `404`, `409 task_has_reports` (the task has reports and is kept), `422` |
| `PATCH /api/tasks/:taskId/status` | Organizer or assignee | `{status}` | `200` task; `401`, `403 role_not_allowed`, `404`, `422` |
| `GET /api/tasks/:taskId/reports` | Organizer or assignee | none | `200` `TaskReport[]`, newest first (not paginated: a task has few reports); `401`, `403 role_not_allowed`, `404`, `422` |
| `POST /api/tasks/:taskId/reports` | Assignee (staff) | `{body}` | `201` report; `401`, `403 staff_only`, `404`, `422` |
| `POST /api/tasks/:taskId/reports/:reportId/attachments` | Assignee (staff) | `multipart/form-data` with one `file` | `201` `ReportAttachment`; `401`, `403 staff_only`, `404 task_not_found` / `report_not_found`, `409 too_many_attachments`, `422` (`fieldErrors.file`: type, empty or over 10 MB) |
| `GET /api/tasks/:taskId/reports/:reportId/attachments/:attachmentId` | Organizer or assignee | none | `200` the file (`Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`); `401`, `403 role_not_allowed`, `404 task_not_found` / `attachment_not_found`, `422` |
| `GET /api/planning?from=&to=` | Organizer or staff | none | `200 {tasks, markers}`; `401`, `403 role_not_allowed`, `422` |
| `GET /api/planning/options` | Organizer | none | `200 {requests, employees}`; `401`, `403 organizer_only` |

### Planning feed

`GET /api/planning?from=&to=`: `from` and `to` are calendar dates, both required and inclusive; `to` before
`from`, or a range longer than 42 days (both ends counted), is `422` with `fieldErrors.to`.

- `tasks`: tasks whose `date` is in the range, ordered by `date`, then `startTime` (tasks without a time last),
  then `id`. Staff get only their own.
- `markers`: derived from requests, never stored: `{key, kind, requestId, date, title, clientName, color, tentative}`.
  - `D_DAY` (`key` `dday-{requestId}`) on the `eventDate` of each request that is not `REJECTED`:
    "D-DAY — {eventLabel}", `tentative` until the request is `ACCEPTED`.
  - `MEETING` (`key` `meeting-{requestId}`) on the `preferredMeetingDate` of each request that is not `REJECTED`:
    "First meeting (preferred, {HH:mm}) — {eventLabel}" (without the time when the request has none), always `tentative`; organizers only.
  - Ordered by `requestId`, a request's `D_DAY` before its `MEETING`; the board places them by `date`.
  - Staff get only the `D_DAY` markers of requests they have at least one task for.

`GET /api/planning/options` (organizer): what the task form can link to, not paginated (MVP):
`requests`: `{id, label, clientName, color, eventDate}[]` for every request that is not `REJECTED`, by `eventDate`
then `id` (`label` is the `eventLabel`); `employees`: `{id, name}[]` for every `STAFF` user, by name then `id`
(`name` is the `displayName`; the `active` flag is planned with Employee).

## Frontend status display

Every `RequestStatus` maps to a token pair in `frontend/src/index.css` and an icon. The full table
is in `frontend/DESIGN.md` under "Statuses":
`PENDING` → `status-pending`, `IN_REVIEW` → `status-in-review`, `NEEDS_INFO` → `status-needs-info`,
`ACCEPTED` → `status-accepted`, `REJECTED` → `status-rejected`.

## Organizer email notification

**MVP (implemented):** no email is sent. Every request reports `notification: {email: 'NOT_CONFIGURED'}` in the
`POST` response and in the organizer views, so the UI can say the request was received without claiming that
anyone was emailed; a client reading their own request gets `notification: null`.

*Planned (ADR-018):* a transactional outbox. `POST /api/requests` saves the request and one outbox row in the
same transaction, and the email is sent only after the commit, with retries. The request is saved even when the
email is never sent; sending happens only on the server. The statuses will then be:

| `NotificationStatus` | Meaning | Who sees it |
| --- | --- | --- |
| `QUEUED` | saved, not sent yet; the only value a `POST` response can have once the outbox exists | everyone, in the `POST` response; organizers afterwards, until it is sent or fails |
| `SENT` | the provider accepted the email | organizers |
| `FAILED` | retries are exhausted | organizers |
| `NOT_CONFIGURED` | no provider is configured on the server (the MVP value) | organizers |

Settings, retry policy and the template are specified when the outbox is built.

## Organizer workspace (dashboard) *(planned)*

Everything in this section is a draft: each part is specified with `/brief` (routes with bodies, codes,
pagination and constraints, as for EventRequest) before it is built. All of it is **organizer only** unless
stated. Server-side role checks are required; the frontend guards are only a convenience.

**Request colour and read state** are implemented with EventRequest (`PATCH /api/requests/:requestId/color`,
`POST /api/requests/:requestId/seen`); tasks, task reports and the planning feed are implemented (see Task
and TaskReport).

**PlanningColor:** `CHAMPAGNE` | `SAGE` | `SKY` | `ROSE` | `LAVENDER` | `SAND` (fixed palette, contrast-checked).

### ClientContact

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| id | number | yes | backend-assigned |
| fullName | string, 1–60 | yes | taken from a request snapshot by the organizer who creates the record; changed only by an organizer |
| email | email, lowercase | yes | unique; a request with this email never changes or links the record by itself (ADR-021) |
| phone | string, 6–20 | yes | taken from a request snapshot by the organizer; changed only by an organizer |
| preferences | `{flowers?, decorationStyle?, seating?, venue?, catering?, music?, other?}` | yes | each optional, ≤ 500 chars |
| createdAt, updatedAt | timestamp | yes | backend-assigned |

Created only by an organizer, from an unlinked request's snapshot; `POST /api/requests` never creates, updates
or links one (ADR-021). Separate from user accounts. Organizers link unlinked requests to a contact, or merge
contacts.
Routes: `GET /api/clients?search=` (with `requestCount`, `nextEventDate`, `noteCount`), `GET /api/clients/:id`
(with `requests` and `notes`, newest first), `PATCH /api/clients/:id/preferences`.

### Meeting notes

Organizer notes on a client (`MEETING`), with `clientContactId`, `requestId`, `title` (2–120), `body`
(2–4000), `noteDate` and the author from the token; `POST /api/notes`. Specified with ClientContact. Task
reports are their own implemented table (see Task and TaskReport) and join the client timeline then.

### Employee (team)

`{ id, name, email, role: 'STAFF', active, createdAt }`. `GET /api/team`, `POST /api/team` `{name, email}`,
`PATCH /api/team/:id` `{active}`. Only active employees can sign in or be assigned. Accounts and passwords are
provisioned by the backend, never through this API; a password is never returned in a response or written to
a log.
