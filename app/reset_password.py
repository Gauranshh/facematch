"""Set a new password for an existing account, for when the old one is forgotten.

    python -m app.reset_password USERNAME

The password is typed twice at a hidden prompt. Only the password hash changes; the account, photos and face index stay.
Like a password change in the app, it signs the account out on other devices.
"""
import getpass
import sys

import psycopg
from psycopg.rows import dict_row

from . import config, security

MIN_LEN, MAX_LEN = 8, 200       # same limits as sign-up


def set_password(c, username: str, new: str):
    with c.transaction():
        u = c.execute("SELECT id FROM users WHERE lower(username)=lower(%s)", (username,)).fetchone()
        if not u:
            raise LookupError(username)
        c.execute("UPDATE users SET pw_hash=%s WHERE id=%s", (security.hash_password(new), u["id"]))
        c.execute("DELETE FROM sessions WHERE user_id=%s", (u["id"],))
        c.execute("DELETE FROM rate_events WHERE key=%s", (f"login:u:{username.lower()}",))   # lift a failed-login lockout


def main(argv) -> int:
    if len(argv) != 1:
        print("Usage: python -m app.reset_password USERNAME")
        return 2
    with psycopg.connect(config.DATABASE_URL, autocommit=True, row_factory=dict_row) as c:
        u = c.execute("SELECT username, role FROM users WHERE lower(username)=lower(%s)", (argv[0],)).fetchone()
        if not u:
            print(f"No account named {argv[0]}. Nothing was changed.")
            return 1
        print(f"New password for {u['username']} ({u['role']}). Nothing shows while you type.")
        while True:
            new = getpass.getpass("New password (8+ characters): ")
            if not MIN_LEN <= len(new) <= MAX_LEN:
                print(f"It must be {MIN_LEN} to {MAX_LEN} characters. Try again.")
            elif new != getpass.getpass("Type it again: "):
                print("Those did not match. Try again.")
            else:
                break
        set_password(c, u["username"], new)
    print("Done. Sign in with the new password.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled. Nothing was changed.")
        sys.exit(1)
