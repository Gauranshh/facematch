# Security

FaceMatch stores photos, videos and face signatures (biometric data). Treat a deployment accordingly.

**Built in:** scrypt password hashing, hashed server-side sessions in an HttpOnly SameSite cookie, login and sign-up
throttling shared across all processes, Origin checks on every state-changing request, a strict Content-Security-Policy
(no inline scripts), per-account isolation on every query, upload size / type / quota / disk-space limits, and full
account deletion.

**You must:** serve it over HTTPS (set `FM_SECURE_COOKIE=1`, `FM_TRUST_PROXY=1` behind a proxy), set a strong
`POSTGRES_PASSWORD`, set `FM_SETUP_CODE` before the first start of a public server, keep the database port private,
back up `pgdata` and the data folder, and fill in the operator and contact lines in `web/privacy.html`.

Report vulnerabilities privately with **Security → Report a vulnerability** on the GitHub page rather than in a public issue.
