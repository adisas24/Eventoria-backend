# EventPackage: implementation notes

How to build `docs/specs/event-package.md` (the contract). These notes come from the reviews of the spec during
Phase 1. They are build decisions, not new behaviour: where a note and the spec disagree, the spec wins and the note
is corrected. MVP steps (`docs/phase-1-prerequisites.md`): **Step 1** roles and the dev organizer; **Step 2** this
domain, the shared fixes its code needs (P8, P11, P14, P15, P16) and the seed.

## Order of errors (verified against FastAPI 0.115.14)
Measured with the TestClient on the listings routes (writes and a public GET with `get_optional_user`):
| request | answer |
| --- | --- |
| body is not valid JSON, with no or a bad token | `422 validation_error` (the body is decoded before dependencies run) |
| valid JSON but invalid body, query or path id, with no or a bad token | `401` (`not_authenticated` / `invalid_token`) |
| valid request, no token | `401 not_authenticated` |
Why: FastAPI decodes the JSON body first, then resolves dependencies in declaration order (a raising dependency stops
the rest), and only then raises the collected path/query/body errors. This is framework behaviour, not a documented
guarantee, so the contract does not promise it. What we own and test: the service runs only for an authenticated,
validated request, and inside it the order is role (403) → lookup (404) → rules that need stored data (422) → write (409).

## Errors and validation (Step 2)
- **`fieldErrors` keys.** The handler in `app/app.py` joins `loc[1:]` with `.` and keeps the first error per key, so a
  body field is `title`, a list item `includedServices.0.price` or `galleryImageUrls.3`, a query parameter its alias.
  An error with no field in `loc` (a model-level validator, invalid JSON after P16) is keyed `body`.
- **422 from our own code.** `InvalidRequestException` maps to **400**, and the handler takes the first `isinstance`
  match in `STATUS_BY_EXCEPTION`. Step 2 adds `UnprocessableException(AppBaseException)`, extending `AppBaseException`
  **directly** (never `InvalidRequestException`), maps it to `HTTP_422_UNPROCESSABLE_ENTITY`, and adds it to
  ADR-005's list of bases. Its subclass uses `code="validation_error"` and `field_errors`, so the body matches a
  Pydantic 422.
- **Rules by where they run** (the DB CHECKs stay as the guarantee behind each, ADR-007):
  - *Body schemas* (422 before any role check): every field limit, item counts, https URLs, explicit `null` on a
    non-nullable PATCH field; Σ included prices ≤ Money max (`field_validator("included_services")`, key
    `includedServices`); `maxGuests ≥ minGuests` when the body has both: `field_validator("max_guests")` comparing
    with `info.data.get("min_guests")` (declare `min_guests` before `max_guests`; skip when `min_guests` is missing,
    `None` or failed). Not a `model_validator`: its error has no field and would be keyed `body` (probed).
  - *List dependency*: `minPrice` and `maxPrice` stay scalar `Query` parameters with those aliases (a query model would
    report `query` or `max_price`, probed). A dependency compares them and raises
    `UnprocessableException(field_errors={"maxPrice": ...})`. It is declared **after** the user dependency, so a bad
    token is still answered `401` first.
  - *Service*, after the role check and the lookup: a PATCH that sends only one guest limit is merged with the stored
    value, then `maxGuests ≥ minGuests` (key `maxGuests`) through `UnprocessableException`.
- **Server-controlled fields.** `CamelCaseModel` uses Pydantic's default `extra="ignore"`, so `id`, `priceFrom`,
  `createdById` in a body are dropped: the service always sets `created_by_id = current_user.id` and recomputes
  `price_from`.
- **Title.** The schema trims whitespace before the 3–80 check; the model hook below trims again as a backstop.
- **Path parameter.** `package_id: Annotated[int, Path(ge=1, le=2_147_483_647, alias="packageId")]` with the route
  template `/{packageId}`; with `/{package_id}` every request would be `422 fieldErrors.packageId` (probed).
- **Money type** (P8): `Money = Annotated[Decimal, ...]` in `app/utils/schemas.py` (≥ 0, ≤ 99 999 999.99,
  ≤ 2 decimals) with `PlainSerializer(float, return_type=float, when_used="json")`, so responses carry JSON numbers.

## Models and migration (Step 2)
- **`title_key` in one place.** A `@validates("title")` hook trims `title` and sets `title_key = title.casefold()`.
  `title` changes only by ORM attribute assignment (PATCH uses `setattr`), never by a Core `update()`, which would skip
  the hook; no portable CHECK can express casefold, so this is accepted on purpose. No Unicode normalisation (NFKC can
  grow one character by more than 3, which would break the `String(240)` bound).
- **Unique, not indexed.** `title_key: mapped_column(String(240), unique=True)` without `index=True`, so the
  constraint is `uq_event_packages_title_key`. The service maps an `IntegrityError` to `409 package_title_taken` only
  when it names `title_key` (SQLite: `UNIQUE constraint failed: event_packages.title_key`; Postgres: `e.orig`).
- **Named CHECKs** with short `name=` values (`event_type_known`, `status_known`, `price_from_range`, `guests_range`,
  `position_not_negative`, `price_range`, `unit_known`); the `IN (...)` lists come from the `StrEnum`s.
- **Server defaults:** `status` `server_default="DRAFT"`; `description` `server_default=""` on `event_packages`,
  `package_included_services` and `package_extras`.
- **Money columns** are `Numeric(10, 2)` with `Mapped[Decimal]`; SQLite warns that it has no native Decimal (accept
  or filter it on purpose).
- **Read each generated migration by hand** (`alembic check` compares neither CHECKs nor their later changes): every
  `sa.CheckConstraint(..., name=op.f("ck_..."))` and `uq_...` is there, and `downgrade()` drops the child tables before
  `event_packages` (never `pass`). Apply it to a copy of `data/app.db` (row counts, demo user and listings unchanged)
  **and** to a new empty SQLite file (CI's case), then `alembic check`.
- **Migration order:** Step 1 (roles) → Step 2 packages (`down_revision` = roles) → Step 2 `applied_seeds`
  (`down_revision` = packages); one head at every step.
- `alembic/env.py` stays without the SQLite FK pragma, so batch rebuilds never trip `RESTRICT` or fire `CASCADE`.

## Repository and service (Step 2)
- **Replacing a child list (B):** relationships use `cascade="all, delete-orphan"` and `order_by=position`;
  `package.<list>.clear()`, `db.flush()`, assign the new list (positions 0..n-1), `db.flush()`. A bulk `delete()` would
  leave the loaded collection stale (`expire_on_commit=False`); if ever used, `db.expire(package, ["<list>"])` first.
- **`updated_at`** is set to `func.now()` (SQL side, never `datetime.now()`) on every successful PATCH and archive,
  including `{}` and archiving an archived package.
- **Visibility in one query:** for non-organizers, list and detail add `status = PUBLISHED` to the `WHERE`, so hidden
  and unknown ids share one path and one `404` body; the list `total` uses the same filter.
- **Response schemas:** a public one without `createdById` (guest, client, staff) and an organizer one with it; POST,
  PATCH and archive return the organizer one. `title_key` is in neither.
- **Search:** `EventPackage.title.icontains(search, autoescape=True)` (the P7 pattern).

## Seed (Step 2)
- **Owner:** every seeded package's `created_by_id` is the dev-only organizer created by Step 1's seed (random
  password shown once after the commit, never in code or git, refused outside `ENVIRONMENT=dev`).
- **Ledger model and migration:** `app/seeds/models/applied_seed.py`: `id` PK, `seed_key` String(100) UNIQUE,
  `created_at` `TIMESTAMP(timezone=True)` with `server_default=func.now()`. Written by
  `app/seeds/repositories/applied_seed.py` (`IAppliedSeedRepository`, `@inject`, `add(seed_key)` + `flush()`). Its own
  migration, verified like the packages one (read by hand, copy of `data/app.db`, empty database, `alembic check`,
  `downgrade()` drops `applied_seeds`).
- **Transactions:** one `db_session_handler` call per package (package, children and ledger row together). A title
  clash raises `package_title_taken`, caught in the seed loop outside that call: skip, log a warning, no ledger row.
  No `begin_nested` (SAVEPOINTs are unreliable on pysqlite).
- **Duplicates:** a SELECT on the ledger decides "already applied → skip" (keeps renames and edits; a removed package is
  not restored); the UNIQUE on `seed_key` guards against a race.
- Each package goes through the same create schema as the API. All frontend image URLs are
  `https://images.unsplash.com/...` (checked at `2707a4d`). Insert in the mock's `createdAt` order.

## Future test requirements (verifiable once the code exists)
- `clean_tables` in `tests/integration/conftest.py` deletes `EventPackage` (children by CASCADE) and `AppliedSeed`
  before `Listing` and `User` (the RESTRICT would otherwise block it).
- **Deterministic timestamps:** SQLite's `CURRENT_TIMESTAMP` has one-second resolution. A test sets the stored
  `updated_at` to a fixed past instant through `SessionFactory`, then PATCHes or archives, and asserts that **both** the
  response `updatedAt` and the re-read stored `updated_at` are later than that instant.
- `priceFrom` and each item `price` are JSON **numbers**; the `UnprocessableException` 422 has status 422 and the exact body.
- Exact `fieldErrors` keys: `{"maxPrice": ...}` for `minPrice > maxPrice`; `{"maxGuests": ...}` (no `body` key) for a
  create body, or a PATCH with both limits, where `maxGuests < minGuests`; a PATCH with only `{"maxGuests": 10}` passes
  the schema and the service merge answers `maxGuests`; `{"includedServices": ...}` alone for Σ above the max;
  `includedServices.0.name`, `extras.0.unit` and `galleryImageUrls.0` for bad list items.
- POST/PATCH with `createdById: 999, priceFrom: 1, id: 5` creates the package with `createdById` = the token user and
  `priceFrom` = Σ included.
- `GET /api/packages/abc` and `/2147483648` → 422 `fieldErrors.packageId`; a happy-path GET by id passes (route template).
- `search=%` and `search=_` match literally; a guest's or client's `status=DRAFT` still returns PUBLISHED only.
- Both GETs: a malformed or invalid token with a Pydantic-invalid query (e.g. `guests=0`) → `401 invalid_token`,
  labelled a framework canary (observed behaviour, not contract); no header → the guest view.
- Non-organizer PATCH/archive tests send a **valid** body (403 for every id). Invalid JSON is pinned **with an organizer
  token** → `422` with `fieldErrors.body` (P16); a no-token variant only as a labelled framework canary.
- RESTRICT is tested through `SessionFactory` (FK pragma on).

## `docs/entities.md` changes (the frontend copy follows in Step 4, ADR-001)
**Step 1** (roles): Role and User `role` marked implemented; `register` always creates `CLIENT`.

**Step 2, shared conventions** (P8, P11, P14, P15, P16):
- Money convention gets its maximum, 99 999 999.99.
- Path ids: integer 1–2 147 483 647, camelCase `fieldErrors` key through the alias (`packageId`).
- `fieldErrors` keys: a list item is `<list>.<index>[.<field>]` (e.g. `includedServices.0.price`); the first error per
  key wins; invalid JSON is `422` with `fieldErrors.body`.
- Pagination: `page` 1–1 000 000.

**Step 2, EventPackage:**
1. `createdById` moves to an "Organizer-only fields" table: the key is left out for guest, client and staff (F).
2. `title` is stored trimmed, 3–80 after trimming, unique case-insensitively: `409 package_title_taken` with
   `fieldErrors.title` on POST and PATCH, listed under the **implemented** 409 codes.
3. Σ included prices above the Money max is `422` with `fieldErrors.includedServices`.
4. `coverImageUrl` and each `galleryImageUrls` item: https URL, ≤ 500 characters.
5. `IncludedService.description` and `PackageExtra.description` are optional (default `""`); `id`, `priceFrom` and
   `createdById` are server-set and ignored if sent.
6. Routes: both GETs add `401 invalid_token` and (detail) `422`; POST/PATCH add `409`; archive is idempotent and adds
   `422`; path parameter `:packageId` (1–2 147 483 647, `fieldErrors.packageId`). Writes answer in the order role
   (403, before the id, so a non-organizer with a valid request gets `403` for every id) → lookup (404) → rules that
   need stored data (422) → write conflict (409).
7. List query: `search` ≤ 80 with `%`/`_` literal; `minPrice ≤ maxPrice` (`fieldErrors.maxPrice`); `guests` 1–2000;
   `status` validated for every caller (unknown value → 422), honored only for organizers.
8. Sort: `createdAt` desc, then `id` desc.
9. PATCH and lists: array order is kept; a sent list replaces the old one, an omitted list is kept; explicit `null` on
   a non-nullable field is `422`; `maxGuests < minGuests` in a create body, or in a PATCH merged with the stored values,
   is `422` (`fieldErrors.maxGuests`); `updatedAt` changes on every PATCH and archive.
10. Status: EventPackage heading and implementation-status row planned → implemented (split the row it shares with
    EventRequest and the organizer email); move `organizer_only` (403) and `package_not_found` (404) to the implemented
    codes; add the backend `app/packages/` path to the section's "Code:" line.

**Seed:** no contract change; the seed and `applied_seeds` are dev-only and never in the API.
