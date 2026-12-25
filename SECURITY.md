# Security

FaceMatch stores photos, videos and face signatures (biometric data). Treat a deployment accordingly.

**Built in:** scrypt password hashing, hashed server-side sessions in an HttpOnly SameSite cookie, login and sign-up
throttling shared across all processes, Origin checks on every state-changing request, a strict Content-Security-Policy
(no inline scripts), per-account isolation on every query, upload size / type / quota / disk-space limits, and full
account deletion.

**Without a login** (a new install on one PC): the port is published on `127.0.0.1` only, and the app refuses requests that use another
host name (DNS rebinding), come through a proxy or tunnel, or come from another website or another page on `localhost`. It never
opens an install that has more than one account, or whose `FM_BIND` is not this PC. Anyone who can use the PC can see the library,
and so can programs running on it. On Linux use Docker Engine 28 or newer: older versions could let machines on the same network
reach ports published on `127.0.0.1`.

**When other people can reach it, you must:** set `FM_LOGIN=1`, serve it over HTTPS (set `FM_SECURE_COOKIE=1`, `FM_TRUST_PROXY=1` behind a proxy), set a strong
`POSTGRES_PASSWORD`, set `FM_SETUP_CODE` before the first start of a public server, keep the database port private,
back up `pgdata` and the data folder, and fill in the operator and contact lines in `web/privacy.html`.

Report vulnerabilities privately with **Security → Report a vulnerability** on the GitHub page rather than in a public issue.
