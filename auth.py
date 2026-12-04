"""Login gate for the Streamlit dashboard (added 4 Dec 2026, user request).

One user. The credentials are NOT in the repo: `APP_USERNAME` and `APP_PASSWORD_HASH` come from Streamlit secrets (or the environment / .env for
local runs). The hash is `pbkdf2$<iterations>$<salt hex>$<hash hex>` (PBKDF2-HMAC-SHA256); make one with `python auth.py hash`.

The dashboard reloads itself every 5 minutes with a meta refresh, which starts a fresh Streamlit session, so the session alone would log the
user out every 5 minutes. After a successful login the page therefore also keeps a signed token in the URL (`?t=<expiry>.<hmac>`, 12 hours; the
HMAC key is the stored password hash, so it cannot be forged without the secrets and stops working the moment the password is changed). If no
credentials are configured the dashboard stays locked and says how to configure them (fails closed).
"""

import getpass
import hashlib
import hmac
import os
import secrets
import sys
import time

TOKEN_HOURS = 12
PBKDF2_ITERATIONS = 200_000
MAX_FAILED_ATTEMPTS = 5  # per browser session, then the form is locked until the page is reloaded


def make_hash(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2${iterations}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_hex, hash_hex = stored.split("$")
        if scheme != "pbkdf2":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(digest.hex(), hash_hex)
    except Exception:
        return False


def hash_well_formed(stored: str) -> bool:
    """True if `stored` looks like `pbkdf2$<iterations>$<salt hex>$<hash hex>` (a pasted secret that lost characters or got quotes/line breaks fails this)."""
    try:
        scheme, iterations, salt_hex, hash_hex = stored.split("$")
        int(iterations)
        bytes.fromhex(salt_hex)
        bytes.fromhex(hash_hex)
        return scheme == "pbkdf2" and len(hash_hex) == 64
    except Exception:
        return False


def _token(username: str, stored_hash: str, expires: int) -> str:
    mac = hmac.new(stored_hash.encode("utf-8"), f"{username}|{expires}".encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{expires}.{mac}"


def token_valid(token: str | None, username: str, stored_hash: str, now: float | None = None) -> bool:
    try:
        expires_text, mac = (token or "").split(".", 1)
        expires = int(expires_text)
    except ValueError:
        return False
    if expires < (now if now is not None else time.time()):
        return False
    return hmac.compare_digest(_token(username, stored_hash, expires), f"{expires}.{mac}")


def _credentials(st) -> tuple[str | None, str | None]:
    def get(key: str) -> str | None:
        if os.environ.get(key):
            return os.environ[key]
        try:
            return st.secrets[key] if key in st.secrets else None
        except Exception:  # no secrets.toml at all (local run)
            return None

    return get("APP_USERNAME"), get("APP_PASSWORD_HASH")


def require_login() -> None:
    """Call right after st.set_page_config(): returns when the user is logged in, otherwise draws the login form and stops the script."""
    import streamlit as st

    username, stored_hash = _credentials(st)
    if not username or not stored_hash:
        st.title("Goldo")
        st.error("Login is not configured. Add APP_USERNAME and APP_PASSWORD_HASH to the app's secrets (see auth.py).")
        st.stop()

    username, stored_hash = username.strip(), stored_hash.strip().strip('"').strip("'")
    if not hash_well_formed(stored_hash):
        st.title("Goldo")
        st.error("The APP_PASSWORD_HASH secret is malformed (it must be one line starting with pbkdf2$, with no quotes or line breaks inside). Paste it again.")
        st.stop()

    if st.session_state.get("auth_ok"):
        return
    if token_valid(st.query_params.get("t"), username, stored_hash):
        st.session_state["auth_ok"] = True
        return

    st.title("Goldo")
    failed = st.session_state.get("auth_failed", 0)
    if failed >= MAX_FAILED_ATTEMPTS:
        st.error("Too many failed attempts. Reload the page to try again.")
        st.stop()
    with st.form("login"):
        entered_user = st.text_input("Username")
        entered_password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Log in")
    if submitted:
        # Phone keyboards often add a trailing space or capitalise the first letter, so the username is compared trimmed and case-insensitively;
        # the password is tried exactly and, failing that, without surrounding spaces.
        user_ok = hmac.compare_digest(entered_user.strip().lower().encode("utf-8"), username.lower().encode("utf-8"))
        pass_ok = check_password(entered_password, stored_hash) or check_password(entered_password.strip(), stored_hash)  # always computed
        if user_ok and pass_ok:
            st.session_state["auth_ok"] = True
            st.query_params["t"] = _token(username, stored_hash, int(time.time()) + TOKEN_HOURS * 3600)
            st.rerun()
        st.session_state["auth_failed"] = failed + 1
        time.sleep(1)
        st.error("Wrong username or password.")
    st.stop()


def logout() -> None:
    import streamlit as st

    st.session_state.pop("auth_ok", None)
    if "t" in st.query_params:
        del st.query_params["t"]
    st.rerun()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "hash":
        password = sys.argv[2] if len(sys.argv) > 2 else getpass.getpass("Password: ")
        print(make_hash(password))
    else:
        print("usage: python auth.py hash [password]")
