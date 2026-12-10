# MedRoute Backend Architecture

MedRoute is a platform that helps donors list unexpired medicines—optionally scanned from medicine strip photos—so that receivers and NGOs can claim, pick up, and deliver them before they expire.

---

## 1. User Roles

Every user registers with one of four roles (stored in the `users` table and embedded in their JWT access token). Every protected endpoint checks the user's role on the server.

- **donor**: Lists unexpired medicines for donation and can scan medicine strip photos (`POST /scan`).
- **receiver**: Browses available donations and claims medicines they need.
- **ngo**: Browses available donations, claims medicines, coordinates pickup and final delivery, and views impact statistics.
- **admin**: Government or oversight role. Can view all donations across every status, inspect any donation's full audit trail, and view impact statistics.

*(Note: Delivery is a donation status, not a user role.)*

---

## 2. Database Tables

The backend uses SQLAlchemy with SQLite for local development (`DATABASE_URL` environment variable) and PostgreSQL for production.

1. **`users`**
   - Stores registered accounts: `id`, `email` (unique), `hashed_password` (bcrypt), `role`, `full_name`, `created_at`, `updated_at`.
2. **`medicines`**
   - Stores medicine details for donations: `id`, `name`, `strength`, `expiry` (normalized `YYYY-MM-DD` at the end of the stated month), `batch_number`, `manufacturer`, `created_at`, `updated_at`.
3. **`donations`**
   - Links a donor and a medicine to a listing: `id`, `donor_id` (FK to `users.id`), `medicine_id` (FK to `medicines.id`), `quantity`, `status`, `claimed_by_id` (FK to `users.id`, nullable), `pickup_location` (text), `lat`, `lng` (optional coordinates for distance sorting), `notes`, `created_at`, `updated_at`.
4. **`status_history`**
   - Audit log recording every status change on a donation: `id`, `donation_id` (FK to `donations.id`), `from_status` (`null` on initial creation), `to_status`, `changed_by_id` (FK to `users.id`), `notes`, `changed_at`.

---

## 3. Donation Status Flow

Donations follow a strict linear lifecycle enforced on the backend. Any invalid transition returns `409 Conflict`.

```
listed  ──(claim: receiver or ngo)──▶  claimed  ──(pickup: ngo)──▶  picked_up  ──(deliver: ngo)──▶  delivered
```

- **`listed`**: Created when a `donor` submits an unexpired medicine via `POST /donations`. Expired medicines are rejected (`400 Bad Request`).
- **`claimed`**: A `receiver` or `ngo` claims a `listed` donation via `POST /donations/{id}/claim`. Sets `claimed_by_id`.
- **`picked_up`**: An `ngo` marks a `claimed` donation as picked up via `POST /donations/{id}/pickup`.
- **`delivered`**: An `ngo` marks a `picked_up` donation as delivered via `POST /donations/{id}/deliver`.
- **`rejected`** / **`expired`**: Additional terminal states supported by the data model (`expired` unclaimed donations and `listed` donations past their expiry date are counted in impact stats).

Every transition (including initial creation) inserts a row in `status_history` with the acting user and timestamp.

---

## 4. API Endpoints

### Authentication
- `POST /register` — Create a user account with a bcrypt-hashed password and role (`donor`, `receiver`, `ngo`, `admin`).
- `POST /login` — Verify credentials and return a JWT containing `sub`, `role`, and `user_id`.
- `GET /me` — Return the currently logged-in user's profile.

### Strip Scanning (Build Step 2)
- `POST /scan` *(donor only)* — Accepts an uploaded image of a medicine strip, calls AWS Textract (`detect_document_text`), and runs a deterministic parser (`app/services/parser.py`) to extract `name`, `strength`, `expiry` (end of month, never confusing `Mfg` with `Exp`), and `is_expired`. Unclear fields return `NOT_FOUND`.

### Donations (Build Step 3)
- `POST /donations` *(donor only)* — Create a new `listed` donation (medicine name, strength, expiry, quantity, pickup location, optional `lat`/`lng`). Rejects expired or invalid expiry dates.
- `GET /donations` *(any logged-in user)* — List `listed` unexpired donations sorted soonest expiry first. If `lat` and `lng` query parameters are provided, sorts by Haversine distance in kilometers first.
- `GET /donations/mine` *(any logged-in user)* — List donations created by or claimed by the current user.
- `GET /donations/all` *(admin only)* — View all donations across all statuses (supports optional `?status=` filter).
- `GET /donations/{id}` *(any logged-in user)* — View a single donation with its `medicine` and `status_history`. `admin` can view any donation; other users can view `listed` donations or donations they donated/claimed.
- `POST /donations/{id}/claim` *(receiver or ngo)* — Transition `listed` -> `claimed`.
- `POST /donations/{id}/pickup` *(ngo only)* — Transition `claimed` -> `picked_up`.
- `POST /donations/{id}/deliver` *(ngo only)* — Transition `picked_up` -> `delivered`.

### Impact Dashboard (Build Step 6)
- `GET /stats/impact` *(admin or ngo)* — Computes real counts from the database:
  - `total_donations`: Total donations created.
  - `claimed`: Donations that have been claimed (`claimed`, `picked_up`, or `delivered`).
  - `delivered`: Donations that reached `delivered`.
  - `expired_unclaimed`: Unclaimed donations that expired (`status == 'expired'` or `status == 'listed'` past expiry date).
  - `units_delivered_before_expiry`: Sum of `quantity` for donations delivered on or before their expiry date.

### Chatbot Assistant (Build Step 5)
- `POST /chat` *(any logged-in user)* — Answers questions using the system prompt in `/prompts/chat_system.md` and three database-backed tools:
  - `find_available_medicines` — Queries `listed`, unexpired donations.
  - `get_donation_status` — Checks status of a donation or the user's donations while respecting access rules.
  - `how_to_donate` — Explains the MedRoute donation steps.
- **Safety**: Requests asking for dosing, medical diagnosis, or drug substitution are refused and directed to a licensed doctor or pharmacist.
- **Provider Interface**: Controlled by the `CHAT_PROVIDER` environment variable (`stub` by default for key-free local use; `bedrock` to use AWS Bedrock Nova via `boto3`).
