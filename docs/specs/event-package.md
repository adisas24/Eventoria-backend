# EventPackage
## Goal
Visitors browse the agency's published packages from the database instead of the frontend mock; organizers create,
edit, publish, unpublish and archive them. Seeded with the 9 frontend packages verbatim (frontend `2707a4d`:
7 PUBLISHED, 1 DRAFT, 1 ARCHIVED). Out of scope: requests, planning, tasks, notes, team, image uploads (URLs only),
deleting packages. MVP order: Step 1 roles → Step 2 this domain (with P8/P11/P14/P15/P16) and its seed. How to build it, and the
`docs/entities.md` changes it brings: `docs/specs/event-package-implementation-notes.md`.

## Entities & fields
`event_packages` (CHECK/UNIQUE names follow the `Base` convention, e.g. `ck_event_packages_guests_range`)
| field | type | required | limits | notes |
| --- | --- | --- | --- | --- |
| id | int PK | yes | | backend-assigned |
| title | String(80) | yes | 3–80, checked after trimming | stored trimmed |
| title_key | String(240) | yes | | `casefold(title)`, backend-only, never in the API; UNIQUE `uq_event_packages_title_key` → 409 (A) |
| summary | String(200) | yes | 10–200 | |
| description | Text | no | ≤ 5000 | default `""` |
| event_type | String(20) | yes | `EventType` | CHECK `event_type_known` |
| price_from | Numeric(10,2) | yes | 0–99 999 999.99 | read-only = Σ included prices, same transaction; CHECK `price_from_range`; indexed |
| min_guests, max_guests | int | yes | 1–2000 | CHECK `guests_range`: `min_guests >= 1 AND min_guests <= max_guests AND max_guests <= 2000` |
| cover_image_url | String(500) | no | https URL | `null` allowed |
| status | String(20) | no | `PackageStatus` | default `DRAFT`; CHECK `status_known` |
| created_by_id | int FK users | yes | | RESTRICT, indexed (ADR-019); from the token; organizer responses only (F) |
| created_at, updated_at | TIMESTAMP(tz) | yes | | `server_default=now()`; `updated_at` advances on every successful PATCH and archive, also when only lists change |

Children: `package_id` (FK CASCADE, indexed), `position` (CHECK `position_not_negative`), UNIQUE(`package_id`, `position`):
- `package_included_services`: name 2–120, description 0–300 (optional, default `""`), price Money (CHECK `price_range`); 1–20 items.
- `package_extras`: as above plus unit (CHECK `unit_known`: `PER_EVENT` | `PER_GUEST`); 0–20 items.
- `package_gallery_images`: url (https, ≤ 500); 0–12 items.
`applied_seeds` (seed, Step 2): dev seed ledger, a model so Alembic sees it; `id`, unique `seed_key`, `created_at`; no FK, not in the API.
- Money: `Decimal` (≥ 0, ≤ 99 999 999.99, ≤ 2 decimals), a JSON number; Σ included above the max fails request validation (D).
- Lists keep their order; PATCH replaces a sent list fully (old rows first, one transaction, B), keeps an omitted one. Relations: package → organizer (RESTRICT), → children (CASCADE); never deleted.

## Routes
| method | path | auth | body | responses |
| --- | --- | --- | --- | --- |
| GET | `/api/packages?search=&eventType=&minPrice=&maxPrice=&guests=&status=&page=&size=` | Public (optional token) | – | 200 `Page`; 401 bad token; 422 |
| GET | `/api/packages/:packageId` | Public (optional token) | – | 200; 401 bad token; 404; 422 |
| POST | `/api/packages` | Organizer | create fields (`id`, `priceFrom`, `createdById` are server-set; ignored if sent) | 201; 401; 403; 409; 422 |
| PATCH | `/api/packages/:packageId` | Organizer | any subset of the create fields | 200; 401; 403; 404; 409; 422 |
| POST | `/api/packages/:packageId/archive` | Organizer | – | 200, `status: ARCHIVED` (idempotent); 401; 403; 404; 422 |

No DELETE. Newest first (`created_at desc, id desc`). Query bounds (G), each out of range → 422: `search` ≤ 80
(title, case-insensitive, `%`/`_` literal); `eventType` one `EventType`; `status` one `PackageStatus`, validated for
every caller and honored only for organizers; `minPrice`/`maxPrice` Money with `minPrice ≤ maxPrice`; `guests`
1–2000; `page` 1–1 000 000 (P14); `size` 1–500. `:packageId` is an integer 1–2 147 483 647; anything else is
422 with `fieldErrors.packageId` (P11, P15).

## Access rules
- Guests, clients and staff see PUBLISHED only; a DRAFT, ARCHIVED or unknown id gives the same `404` body.
- Organizers see every status and may create, edit, change the status of and archive any package.
- Writes check the role **before** the lookup (E): a non-organizer with a valid request gets `403` for every id.
- `createdById` is only in organizer responses; for guests, clients and staff the key is left out (F).
- Missing `Authorization` header → guest; malformed or invalid → `401 invalid_token` (P2). Role re-read on every request.
- Guaranteed order: role check (403) → lookup (404) → rules needing stored data (422) → write (409); the service runs
  only for a request that passed authentication and validation. Which comes first among 401 and a validation 422 is
  framework behaviour, not part of the contract (see the notes); clients act on the `code`, not on the order.

## Error cases
| status | when | detail | code |
| --- | --- | --- | --- |
| 401 | no token on a write route | Authentication required | `not_authenticated` |
| 401 | malformed, invalid or expired token on any route | Invalid or expired token | `invalid_token` |
| 403 | signed in but not ORGANIZER, on a write route | Only organizers can manage packages | `organizer_only` |
| 404 | unknown id, or a package the caller may not see | Package not found | `package_not_found` |
| 409 | `title_key` already used | Package title is already used | `package_title_taken` (+ `fieldErrors.title`) |
| 422 | invalid JSON (`fieldErrors.body`, P16); invalid path, query or body; explicit `null` for a non-nullable field; Σ included > Money max (`fieldErrors.includedServices`); `minPrice > maxPrice` (`fieldErrors.maxPrice`); `maxGuests < minGuests` in a create body, or in a PATCH merged with the stored values (`fieldErrors.maxGuests`) | per field | `validation_error` |

## Done when
- [ ] Each route has a unit test (service mocked) and integration tests, where they apply: happy path, 401 (none and bad token), 403, 404, 409, 422; archive twice → 200
- [ ] `priceFrom` = Σ included (Decimal-exact, JSON number) after create and PATCH; order kept; omit/replace lists, same-length replace
- [ ] Partial PATCH against stored guests → 422; `updatedAt` advances after a lists-only PATCH and after archive
- [ ] Non-organizer PATCH/archive with a valid body: 403 for a DRAFT id and an unknown id; GET: same 404 for DRAFT, ARCHIVED, unknown
- [ ] `createdById` absent for guest, client and staff on list and detail; present for organizers
- [ ] Each query bound and each named DB constraint tested; a failed write leaves no partial children
- [ ] Migration read, tried on a copy of `data/app.db` and on an empty database; `alembic check` clean; no reset
- [ ] Seed: the 9 packages pass the create schema, idempotent through `applied_seeds`, dev only; rerun, rename, removal tested
- [ ] Every `docs/entities.md` change in the notes' checklist is made; the frontend copy follows in its paired change (ADR-001)
- [ ] `poetry run lint && poetry run typecheck && poetry run test` green; `/review-changes` APPROVED
