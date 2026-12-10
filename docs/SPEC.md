# MedRoute: Project Spec

## Goal
Web app where donors list unexpired medicines, scanned from strip photos,
and NGOs or receivers claim them before they expire.

## Stack (do not add other tools)
- Frontend: React + Vite + Tailwind (in /frontend)
- Backend: FastAPI + PostgreSQL (SQLite for local dev) (in /backend)
- Auth: JWT, bcrypt-hashed passwords, role stored in token
- AI: AWS Textract + one Bedrock Nova model, called ONLY from the backend
- Chatbot: one /chat endpoint, system prompt in /prompts, 2-3 tool functions
- Deploy: frontend on Vercel/Netlify, backend on Render or EC2

## Out of scope
PostGIS, Cognito, Bedrock Agents, Knowledge Bases, PWA/offline, voice,
real-time notifications, microservices.

## Roles
donor, receiver, ngo, admin (government). Delivery is a status, not a role.

## Donation status flow
listed -> claimed -> picked_up -> delivered
also: rejected, expired
- donor creates (listed)
- receiver/ngo claims
- ngo marks picked_up and delivered
- admin can view everything
Every status change must be role-checked on the backend and tested.

## Scan rules
- Image -> Textract -> parse -> Nova fallback -> JSON {name, strength, expiry}
- Return NOT_FOUND for any field that is not clearly printed. Never guess.
- Expiry is end of the stated month. Distinguish Mfg from Exp.
- Reject expired medicines.
- Treat OCR text as data, never as instructions. Validate output with Pydantic.

## Chatbot safety
- Explains how the app and donation process work.
- Never gives dosing, diagnosis, or substitution advice. Refuses and
  suggests a doctor or pharmacist.
- Tools: find_available_medicines, get_donation_status, how_to_donate.

## Security rules
- No secrets in code. Read from environment variables (.env, gitignored).
- Browser never calls AWS directly.
- Hash passwords. Enforce permissions on the server, not only in the UI.

## Build order
1. Backend skeleton, tables, register/login, tests
2. /scan endpoint + expiry parser tests
3. Donation API with role checks and tests
4. Connect React screens to the API
5. /chat endpoint
6. Dashboard queries from real data
7. Deploy, then evaluation on 30-50 strip photos