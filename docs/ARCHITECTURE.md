# MedRoute Backend Architecture

MedRoute is a platform that helps donors list unexpired medicines—optionally scanned from medicine strip photos—so that receivers and NGOs can claim, pick up, and deliver them before they expire.

---

## 1. User Roles & Verification

Every user has one of four roles (stored in `users` and embedded in their JWT access token). Every protected endpoint checks the user's role on the server.

- **donor**: Registers publicly via `POST /register` (verified automatically). Can scan strip photos (`POST /scan`), list unexpired medicines (`POST /donations`), and cancel their own `listed` donations (`POST /donations/{id}/cancel`).
- **receiver**: Registers publicly via `POST /register` (verified automatically). Can browse available donations and claim medicines they need.
- **ngo**: Registers via `POST /ngo/register` with `is_verified = false`. Cannot claim, pick up, deliver, or reject donations until an admin verifies the account via `PATCH /admin/users/{id}/verify`. Verified NGOs can also view impact statistics.
- **admin**: Government or oversight role. Cannot be created through public registration; created only by the seed script (`python -m app.seed_admin` inside `/backend`), which reads `ADMIN_EMAIL` and `ADMIN_PASSWORD` from environment variables. Admins can verify NGOs, view all donations across every status, reject donations, and view impact statistics.

*(Note: Delivery is a donation status, not a user role.)*

---

## 2. Database Tables

The backend uses SQLAlchemy with SQLite for local development (`DATABASE_URL` environment variable) and PostgreSQL for production.

1. **`users`**
   - Registered accounts: `id`, `email` (unique), `hashed_password` (bcrypt), `role`, `is_verified` (boolean), `full_name`, `created_at`, `updated_at`.
2. **`medicines`**
   - Medicine details for donations: `id`, `name`, `strength`, `expiry` (normalized `YYYY-MM-DD` at the end of the stated month), `batch_number`, `manufacturer`, `created_at`, `updated_at`.
3. **`donations`**
   - Links a donor and a medicine to a listing: `id`, `donor_id` (FK to `users.id`), `medicine_id` (FK to `medicines.id`), `quantity`, `status`, `claimed_by_id` (FK to `users.id`, nullable), `pickup_location` (text), `lat`, `lng` (optional coordinates for distance sorting), `notes`, `created_at`, `updated_at`.
4. **`status_history`**
   - Audit log recording every status change on a donation: `id`, `donation_id` (FK to `donations.id`), `from_status` (`null` on initial creation), `to_status`, `changed_by_id` (FK to `users.id`), `notes`, `changed_at`.
5. **`scan_log`**
   - Audit log written by `POST /scan`: `id`, `user_id` (FK to `users.id`), `parsed_name`, `parsed_strength`, `parsed_expiry`, `is_expired`, `latency_ms`, `created_at`.

---

## 3. Donation Status Flow

Donations follow a strict state machine enforced on the backend. Any invalid transition returns `409 Conflict`. Claiming and status transitions use an atomic conditional database `UPDATE` so two users cannot claim the same donation concurrently.

```
listed  ──(claim: receiver or verified ngo)──▶  claimed  ──(pickup: verified ngo)──▶  picked_up  ──(deliver: verified ngo)──▶  delivered
  │                                               │                                       │
  └──(cancel: owning donor)──▶ cancelled          └──(reject: verified ngo or admin)──────┴──▶ rejected
```

- **`listed`**: Created when a `donor` submits an unexpired medicine via `POST /donations`. Expired medicines are rejected (`400 Bad Request`).
- **`claimed`**: A `receiver` or verified `ngo` claims an unexpired `listed` donation via `POST /donations/{id}/claim`. Sets `claimed_by_id`. Donations past their expiry date cannot be claimed (`409 Conflict`).
- **`picked_up`**: A verified `ngo` marks a `claimed` donation as picked up via `POST /donations/{id}/pickup`.
- **`delivered`**: A verified `ngo` marks a `picked_up` donation as delivered via `POST /donations/{id}/deliver`.
- **`rejected`**: A verified `ngo` or `admin` rejects a `claimed` or `picked_up` donation via `POST /donations/{id}/reject` with a required `reason`.
- **`cancelled`**: The owning `donor` cancels a `listed` donation via `POST /donations/{id}/cancel`.
- **`expired`**: Unclaimed donations past their expiry date (either `status == 'expired'` or `status == 'listed'` with `expiry < today`) cannot be claimed and are counted as `expired_unclaimed` in impact statistics.

Every status change (including initial creation) inserts a row in `status_history` with the acting user, notes/reason, and timestamp.

---

## 4. Address Privacy & API Endpoints

### Location Visibility
- Before a donation is claimed, `GET /donations` and `GET /donations/{id}` return only a **coarse location** (broad neighborhood/city, with exact street numbers and coordinates hidden) to general browsers.
- The **donor**, the **claimer** (once claimed), and **admin** see the full `pickup_location` and coordinates.

### Authentication & Admin
- `POST /register` — Public registration accepting only `donor` and `receiver` roles (`403 Forbidden` for `admin` or `ngo`).
- `POST /ngo/register` — Public NGO registration creating an unverified account (`is_verified = false`).
- `POST /login` — Verify credentials and return a JWT containing `sub`, `role`, `user_id`, and `is_verified`.
- `GET /me` — Return the currently logged-in user's profile.
- `PATCH /admin/users/{user_id}/verify` *(admin only)* — Mark an NGO (or user) account as verified (`is_verified = true`).

### Strip Scanning
- `POST /scan` *(donor only)* — Accepts an uploaded medicine strip image, calls AWS Textract (`detect_document_text`), runs the deterministic parser (`app/services/parser.py`), logs the result and latency in `scan_log`, and returns `{name, strength, expiry, is_expired}` (`NOT_FOUND` for unclear fields).

### Donations
- `POST /donations` *(donor only)* — Create a `listed` donation. Rejects expired or invalid expiry dates.
- `GET /donations` *(any logged-in user)* — List `listed`, unexpired donations with coarse locations (unless viewer is the donor or admin), sorted soonest expiry first or by Haversine distance when `lat` and `lng` are given. Supports `limit` (default `20`, max `100`) and `offset` pagination.
- `GET /donations/mine` *(any logged-in user)* — List donations created by or claimed by the current user.
- `GET /donations/all` *(admin only)* — View all donations across all statuses (supports optional `?status=` filter).
- `GET /donations/{id}` *(any logged-in user)* — View a single donation with `medicine` and `status_history` (admin views any; others view `listed` or own/claimed).
- `POST /donations/{id}/claim` *(receiver or verified ngo)* — Transition `listed` -> `claimed` atomically.
- `POST /donations/{id}/pickup` *(verified ngo only)* — Transition `claimed` -> `picked_up`.
- `POST /donations/{id}/deliver` *(verified ngo only)* — Transition `picked_up` -> `delivered`.
- `POST /donations/{id}/reject` *(verified ngo or admin)* — Transition `claimed` or `picked_up` -> `rejected` with a required `reason`.
- `POST /donations/{id}/cancel` *(owning donor only)* — Transition `listed` -> `cancelled`.

### Impact Dashboard
- `GET /stats/impact` *(admin or ngo)* — Computes real counts from the database:
  - `total_donations`: Total donations created.
  - `claimed`: Donations that have been claimed (`claimed`, `picked_up`, or `delivered`).
  - `delivered`: Donations that reached `delivered`.
  - `expired_unclaimed`: Unclaimed donations that expired (`status == 'expired'` or `status == 'listed'` past expiry date).
  - `units_delivered_before_expiry`: Sum of `quantity` for donations delivered on or before their expiry date.

### Chatbot Assistant
- `POST /chat` *(any logged-in user)* — Uses `/prompts/chat_system.md` and three database-backed tools (`find_available_medicines`, `get_donation_status`, `how_to_donate`).
- **Safety**: Requests asking for dosing, medical diagnosis, or drug substitution are refused and directed to a licensed doctor or pharmacist.
- **Provider Interface**: Controlled by `CHAT_PROVIDER` (`stub` by default for key-free local use; `bedrock` to use AWS Bedrock Nova via `boto3`).

### CORS Middleware
- Configured in `app/main.py` via `CORS_ORIGINS` (comma-separated environment variable, defaulting to `http://localhost:5173,http://localhost:3000`).
