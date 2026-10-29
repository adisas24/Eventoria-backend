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
| EventRequest, organizer email notification | planned |
| Organizer workspace: ClientContact, Note, Task, Planning feed, Employee | planned; specified with `/brief` before it is built |

Error codes below are marked the same way.

## Conventions

- **Base path:** `/api`. In development, Vite proxies these calls to the backend on port 8000.
- **Casing:** JSON keys are camelCase in requests and responses.
- **IDs:** integers assigned by the backend. Request bodies never contain `id`, `clientId`, `ownerId` or
  `createdById`.
- **Dates and times:** three different kinds of value, never mixed (ADR-020 in the backend `.claude/decisions.md`):

  | Kind | Format | Meaning | Fields |
  | --- | --- | --- | --- |
  | Calendar date | `YYYY-MM-DD`, no time, no zone | a day **in Europe/Podgorica**; stored as SQL `DATE` and never converted | `eventDate`, `preferredMeetingDate`; later task `date`, `noteDate`; planning `from`/`to` are query parameters in the same format, never stored |
  | Local wall time | `HH:mm` | Podgorica local time on a calendar date | task `startTime` |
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
  - **Owner**: the user whose id is on the record (`ownerId` on a listing; *planned:* `clientId` on a request)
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
  `RESTRICT` too. Implemented so far: `event_packages.created_by_id` is `RESTRICT`.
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
| 403 | Signed in, but the wrong role, or not the owner of a public record | `not_listing_owner`, `organizer_only` | `client_only`, `role_not_allowed` |
| 404 | Record does not exist or is not visible to this user; unknown route | `listing_not_found`, `package_not_found`, `http_error` | `request_not_found` |
| 405 | Method not allowed on this route | `http_error` | |
| 409 | Conflict with the current state | `email_already_registered` (with `fieldErrors.email`), `package_title_taken` (with `fieldErrors.title`) | `invalid_status_transition`, `request_not_editable`, `package_not_available` |
| 422 | Invalid input | `validation_error` (with `fieldErrors`) | |
| 429 | Too many requests from one client | | `too_many_requests` (with `Retry-After`) |
| 500 | Unexpected server error; no details are returned | `internal_error` | |

A record that exists but is private to someone else (another client's request) is `404`, not `403`, so ids
cannot be probed. `403` is for the wrong role, or for a non-owner changing a record everyone can read
(a listing). `organizer_only` and `client_only` are for routes open to exactly one role; `role_not_allowed`
is for a route that some roles may call and the caller's role may not (staff on `GET /api/requests`).
The organizer workspace sections add their codes when they are specified.

Example error:

```json
{
  "detail": "Guest count must be between 50 and 150 for this package.",
  "code": "validation_error",
  "fieldErrors": { "guestCount": "Must be between 50 and 150" }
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
| Task reports (notes on a task) | no | write on own tasks; read own | read all |
| Team: list, add, (de)activate employees | no | no | yes |
| Create, edit, archive packages; see drafts | no | no | yes |

*Changed: STAFF no longer reads requests or changes their status. Staff see only what their assigned work
needs (client name, event name and D-DAY, package title) — never client email, phone or budget.*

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

**NotificationStatus** *(planned)*: `QUEUED` | `SENT` | `FAILED` | `NOT_CONFIGURED` (see Organizer email notification)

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

**Relations:** a user has many listings (`ownerId`); an organizer creates event packages (`createdById`).
*Planned:* a client has many event requests.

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

## EventRequest *(planned)*

Code: `frontend/src/features/event-requests/` (`types.ts`, `api/event-requests-api.ts`, `api/use-event-requests.ts`).

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| id | number | yes | backend-assigned |
| clientId | number or `null` | yes | the signed-in client who sent it (from the token), or `null` for a guest request |
| packageId | number or `null` | no | `null` means a custom event without a package; on create the package must be `PUBLISHED` (otherwise `409 package_not_available`); stays valid if the package is archived later |
| eventType | `EventType` | yes | must match the package's `eventType` when `packageId` is set |
| eventDate | calendar date `YYYY-MM-DD` | yes | must be after today (Europe/Podgorica) |
| preferredMeetingDate | calendar date `YYYY-MM-DD` | yes | the client's preferred day for the first consultation; after today (Europe/Podgorica) and before `eventDate`. A preference only: nothing is booked, the organizer confirms the appointment. *Added.* |
| guestCount | integer, 1–2000 | yes | within the package's `minGuests`–`maxGuests` when `packageId` is set |
| location | string, 2–120 characters | yes | city or venue |
| budget | money or `null` | no | the client's estimated budget |
| contactName | string, 1–60 characters | yes | part of the request's contact snapshot; defaults to the user's `displayName` in the form |
| contactEmail | valid email string | yes | part of the snapshot; stored lowercase; defaults to the user's `email` in the form |
| contactPhone | string, 6–20 characters | yes | part of the snapshot; digits, spaces, `+`, `-` |
| message | string, up to 2000 characters | no | defaults to empty string; the client's wishes |
| privacyConsent | `true` | yes | consent to store and use the details to answer the request; anything else is `422` |
| status | `RequestStatus` | yes | backend-assigned; `PENDING` on create |
| organizerNote | string, up to 2000 characters, or `null` | no | message from the organizer to the client; required when the status is set to `NEEDS_INFO` or `REJECTED` |
| statusChangedAt | timestamp | yes | backend-assigned; equals `createdAt` on create |
| createdAt | timestamp | yes | backend-assigned |
| updatedAt | timestamp | yes | backend-assigned |
| package | `{id, title, eventType, coverImageUrl}` or `null` | yes | read-only summary, included in every response |
| notification | `{ email: NotificationStatus }` or `null` | yes | read-only. The `POST` response always has `{email: 'QUEUED'}`. Afterwards, organizers see the delivery state; for everyone else it is `null`. See Organizer email notification |

**Organizer-only fields.** These keys are left out of the response (not just `null`) for guests, clients and
staff; the organizer view is a separate response schema (ADR-021):

| Field | Type | Notes |
| --- | --- | --- |
| client | `{id, displayName, email}` or `null` | the account that sent it; `null` for guest requests |
| clientContactId | number or `null` | the ClientContact an organizer linked this request to; always `null` on create (see below) |
| planningColor | `PlanningColor` or `null` | organizer's colour for planning; defaults to `null` |
| seenByOrganizerAt | timestamp or `null` | first time an organizer opened it; `null` = unread |

**Contact snapshot and ClientContact (ADR-021).** Emails are not verified, so a submitted `contactEmail`
proves nothing about who the sender is:
- The contact fields are the request's own snapshot. A request never creates, changes or links a
  ClientContact, so it cannot overwrite a real client's details or claim a real client's email first.
- Every request arrives unlinked (`clientContactId: null`). An organizer creates a ClientContact from the
  snapshot or links the request to an existing one. This applies to signed-in clients too, and an owner's
  `PATCH` (even of `contactEmail`) never changes the link.
- Nothing in the response depends on whether the email is already known, so it reveals nothing about it.
- Automatic linking may come only with a verified-email flow, decided separately.

**Relations:** a request belongs to zero or one client account (guest requests have none), to zero or one
package and to zero or one ClientContact. Requests are never deleted; users are deactivated, not deleted, and
`clientId` is `SET NULL` if an account is ever removed by an administrator (ADR-019).

**Status flow:**

```
PENDING ──► IN_REVIEW ──► ACCEPTED
   │            │  ▲
   │            ▼  │ (client updates the request)
   │        NEEDS_INFO
   │            │
   └────────────┴──────► REJECTED
```

| From | Allowed to | Who |
| --- | --- | --- |
| `PENDING` | `IN_REVIEW` | Organizer |
| `PENDING` | `REJECTED` | Organizer |
| `IN_REVIEW` | `NEEDS_INFO` | Organizer |
| `IN_REVIEW` | `ACCEPTED`, `REJECTED` | Organizer |
| `NEEDS_INFO` | `IN_REVIEW` | automatically, when the owner updates the request; or Organizer |
| `NEEDS_INFO` | `REJECTED` | Organizer |
| `ACCEPTED`, `REJECTED` | none (final) | |

Any other transition returns `409 invalid_status_transition`. Every status change updates `statusChangedAt`.

**Access rules:**

| Caller | `POST /api/requests` | `GET` list | `GET /:id` | `PATCH /:id` | `PATCH /:id/status` |
| --- | --- | --- | --- | --- | --- |
| Guest (no token) | yes, `clientId: null` | `401` | `401` | `401` | `401` |
| Client | yes, `clientId` from the token | own requests only | own: `200`; anyone else's: `404` | own: `200`; anyone else's: `404` | `403 organizer_only` |
| Staff | `403 client_only` | `403 role_not_allowed` | `403 role_not_allowed` | `403 client_only` | `403 organizer_only` |
| Organizer | `403 client_only` | all, including guest requests | `200` | `403 client_only` | `200` |

- Guest requests are visible only to organizers; they do not appear in any client's list.
- For a client, a request that is not theirs does not exist: `GET` and `PATCH` return `404 request_not_found`.
  Ownership is checked before editability, so `409 request_not_editable` is only ever returned to the owner.
- The owner can edit a request only while it is `PENDING` or `NEEDS_INFO` (otherwise `409 request_not_editable`).
  Editing a `NEEDS_INFO` request moves it to `IN_REVIEW`.
- Requests cannot be withdrawn, cancelled or deleted in the MVP. Cancellation will come later
  with its own status and workflow.
- The organizer sees all requests and changes the status as allowed above, never the client's fields.
- *Changed (guest requests): visitors can request an event before accounts exist; the contact fields were
  already part of the request, so only `clientId` became nullable and `privacyConsent` was added.*

**Abuse protection** (see Conventions; required before `POST /api/requests` is public):
- the rate limit per client IP and per `contactEmail`, `429 too_many_requests` with `Retry-After`;
- the body size is bounded by the field limits above; unknown fields are ignored;
- a burst of requests must not turn into a burst of organizer emails. ADR-018 currently sends one email per
  request; whether and how emails are coalesced (and what `notification.email` then means per request) is
  decided with the EventRequest phase, as a change to ADR-018.

| Route | Auth | Body | Response |
| --- | --- | --- | --- |
| `GET /api/requests?status=&eventType=&packageId=&search=&page=&size=` | Client (own) or Organizer | none | `200 {total, items, pages}`; `401`, `403 role_not_allowed` (staff) |
| `GET /api/requests/:id` | Owner or Organizer | none | `200` request; `401`, `403 role_not_allowed` (staff), `404 request_not_found` |
| `POST /api/requests` | Public or Client | `{packageId?, eventType, eventDate, preferredMeetingDate, guestCount, location, budget?, contactName, contactEmail, contactPhone, message?, privacyConsent}` | `201` request with `notification: {email: 'QUEUED'}`; `401 invalid_token`, `403 client_only`, `404 package_not_found`, `409 package_not_available`, `422`, `429` |
| `PATCH /api/requests/:id` | Owner | any subset of the create fields except `packageId` and `privacyConsent` | `200` request; `401`, `403 client_only`, `404 request_not_found`, `409 request_not_editable`, `422` |
| `PATCH /api/requests/:id/status` | Organizer | `{status, organizerNote?}` | `200` request; `401`, `403 organizer_only`, `404`, `409 invalid_status_transition`, `422` |

List query parameters:
- `status`: one `RequestStatus`
- `eventType`: one `EventType`
- `packageId`: number
- `search`: organizers only; case-insensitive match on `contactName` or `contactEmail`
- Sorted by `createdAt`, newest first.

## Frontend status display

Every `RequestStatus` maps to a token pair in `frontend/src/index.css` and an icon. The full table
is in `frontend/DESIGN.md` under "Statuses":
`PENDING` → `status-pending`, `IN_REVIEW` → `status-in-review`, `NEEDS_INFO` → `status-needs-info`,
`ACCEPTED` → `status-accepted`, `REJECTED` → `status-rejected`.

## Organizer email notification *(planned)*

The organizer email goes through a transactional outbox (ADR-018): `POST /api/requests` saves the request and
one outbox row in the same transaction, and the email is sent only after the commit, with retries. The request
is saved even when the email is never sent. Sending happens only on the server; the browser never holds
provider keys.

| `NotificationStatus` | Meaning | Who sees it |
| --- | --- | --- |
| `QUEUED` | saved, not sent yet; the only value a `POST` response can have | everyone, in the `POST` response; organizers afterwards, until it is sent or fails |
| `SENT` | the provider accepted the email | organizers |
| `FAILED` | retries are exhausted | organizers |
| `NOT_CONFIGURED` | no provider is configured on the server | organizers |

The `notification` key is in every request response (ADR-018): `{email: 'QUEUED'}` in the `POST` response
for every caller; afterwards the current state for organizers and `null` for everyone else. The create
response never claims an email was sent: the UI says the request was received and the team will be notified.

Settings, retry policy and the template are specified with the EventRequest phase.
The frontend mock currently returns `NOT_CONFIGURED`; it switches to `QUEUED` in the paired frontend change.

## Organizer workspace (dashboard) *(planned)*

Everything in this section is a draft: each part is specified with `/brief` (routes with bodies, codes,
pagination and constraints, as for EventRequest) before it is built. All of it is **organizer only** unless
stated. Server-side role checks are required; the frontend guards are only a convenience.

**Extra request routes:** `PATCH /api/requests/:id/color` `{color}` · `POST /api/requests/:id/seen`.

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

### Note (meeting notes and task reports, one model)

| Field | Type | Notes |
| --- | --- | --- |
| id | number | backend-assigned |
| clientContactId | number or `null` | the client the note belongs to; required for `MEETING` notes; for a `TASK_REPORT` it is the request's ClientContact, `null` while the request is unlinked (ADR-021) and filled in when an organizer links it |
| requestId | number or `null` | related event |
| taskId | number or `null` | set for task reports; `null` again if the task is deleted |
| kind | `MEETING` \| `TASK_REPORT` | |
| title | string 2–120 | reports: "Task report: {task title}" |
| body | string 2–4000 | |
| noteDate | calendar date | meeting date / report day |
| authorId, authorName | number, string | from the token; `authorId` is `RESTRICT` (ADR-019) |
| createdAt | timestamp | backend-assigned |

`POST /api/notes` (organizer, `MEETING`) · `POST /api/tasks/:id/reports` (assigned STAFF only, `TASK_REPORT`) ·
`GET /api/tasks/:id/reports` (organizer or assignee). A report appears in the task history and, once its
request is linked to a ClientContact, on that client's timeline, from the same record.

### Task

| Field | Type | Notes |
| --- | --- | --- |
| id | number | backend-assigned |
| requestId | number | not a rejected request |
| title | string 2–120 | |
| description, notes | string ≤ 2000 | |
| date | calendar date | |
| startTime | `HH:mm` or `null` | |
| durationHours | 0.5–24, half hours | |
| assigneeId | number | an active STAFF employee; `RESTRICT` (ADR-019) |
| status | `TODO` \| `IN_PROGRESS` \| `DONE` | |
| createdAt, updatedAt | timestamp | |

Responses also include, derived from the request at read time: `color`, `clientContactId` (or `null`), `clientName`,
`eventLabel`, `eventDate`, `requestStatus`, `assigneeName` (so a colour change shows on every task).
Staff get a separate response schema without client contact details or organizer-only fields.
Routes: `POST /api/tasks`, `PATCH /api/tasks/:id`, `DELETE /api/tasks/:id` (organizer);
`PATCH /api/tasks/:id/status` (organizer or assignee).

### Planning feed

`GET /api/planning?from=&to=` → `{ tasks, markers }`. Markers are **derived, never stored**:
`D_DAY` on each non-rejected request's `eventDate` ("D-DAY — {package or event}", `tentative` until
`ACCEPTED`) and `MEETING` on `preferredMeetingDate` (always tentative; organizer only). Staff receive only
their tasks and the D-DAYs of those events. `GET /api/planning/options` (organizer): requests and active
employees for the task form. Dates are calendar dates in Europe/Podgorica.

### Employee (team)

`{ id, name, email, role: 'STAFF', active, createdAt }`. `GET /api/team`, `POST /api/team` `{name, email}`,
`PATCH /api/team/:id` `{active}`. Only active employees can sign in or be assigned. Accounts and passwords are
provisioned by the backend, never through this API; a password is never returned in a response or written to
a log.
