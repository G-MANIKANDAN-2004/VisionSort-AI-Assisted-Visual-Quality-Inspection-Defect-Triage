# VisionSort authentication setup

Email and password sign-in work with the local database. Passwords are stored as PBKDF2 hashes. New passwords must contain at least eight characters, including an uppercase letter, a lowercase letter, and a number.

## Google sign-in

Google sign-in uses Google Identity Services and verifies the returned ID token on the backend. It needs a Google OAuth 2.0 **Web application** client ID:

1. Create a Web application OAuth client in Google Cloud Console and configure its consent screen.
2. Add `http://127.0.0.1:5500` and `http://localhost:5500` as authorized JavaScript origins.
3. Set `GOOGLE_CLIENT_ID` in the backend environment to the client ID.
4. Restart the backend. The sign-in page loads Google's official button when `/api/auth/google/config` reports the configured client ID.

The backend creates a VisionSort account on first verified Google sign-in, or links sign-in to an existing account with the same verified email. Google credentials are not stored.

## Password recovery email

Set SMTP credentials on the backend. For a local `.env`, configure:

```dotenv
FRONTEND_BASE_URL=http://127.0.0.1:5500
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USERNAME=your-smtp-user
SMTP_PASSWORD=your-smtp-app-password
SMTP_FROM=visionsort@example.com
SMTP_USE_SSL=false
```

Use port 465 with `SMTP_USE_SSL=true` if required by your provider. The API creates a random one-time token, stores only its SHA-256 hash, and expires it after 30 minutes. The reset link opens `/password-recovery/`; a successful reset invalidates all outstanding reset links for that account.

Password recovery returns a clear configuration error until SMTP is configured. The application does not claim an email was sent when delivery is unavailable.

## Redirects and local run

Run the frontend at `http://127.0.0.1:5500` and VisionSort backend at `http://127.0.0.1:8001`. The frontend defaults to port 8001 to avoid colliding with other local services. If either origin changes, update `FRONTEND_BASE_URL` and the backend CORS allow-list in `backend/app/main.py`.
