# -*-coding:Utf-8 -*-

"""Configuration file reader"""
import ipaddress
import os
import sys
import secrets
import configparser

# Reading configuration from /etc if possible else form the script directory
conf = configparser.ConfigParser()
conffile = "passhweb.ini"
if os.path.isfile("/etc/passhport/" + conffile):
    conf.read("/etc/passhport/" + conffile, encoding="utf-8")
else:
    conf.read(sys.path[0] + "/" + conffile, encoding="utf-8")


""" Server configuration """
HOSTNAME =  conf.get("Network", "LISTENING_IP")
PORT =  conf.get("Network", "PORT")
PASSHPORTD_HOSTNAME =  conf.get("Network", 'PASSHPORTD_HOSTNAME')
PASSHPORTD_PORT =  conf.get("Network", "PASSHPORTD_PORT")

""" SSL Configuration """
SSL            = conf.getboolean("SSL", "SSL")
SSL_CERTIFICAT = conf.get("SSL", "SSL_CERTIFICAT")

url_passhportd = "http" + SSL*"s" + "://" + \
                               PASSHPORTD_HOSTNAME + ":" + PASSHPORTD_PORT +"/"
certificate_path = conf.get("SSL", "SSL_CERTIFICAT")

""" Misc """
DEBUG = conf.getboolean("Misc", "DEBUG", fallback=False)
# Allow a username to connect without the right password when LDAP enabled
LOGINNOPWD  = conf.get("Misc", "LOGINNOPWD", fallback=False)
SECRET = conf.get("Misc", "SECRET", fallback="").strip()
# Secret given in the sources: anybody could sign a session cookie with it
PUBLIC_SECRETS = ("", "bsqdttyqiuceccmcmpgg")
SECRET_FILE = conf.get("Misc", "SECRET_FILE",
                       fallback="/home/passhport/var/passhweb.secret")


# Session cookies sent over HTTPS only. False only for a plain HTTP test
# setup (run.py): the session could be stolen on the network.
COOKIE_SECURE = conf.getboolean("Misc", "COOKIE_SECURE", fallback=True)


def persistent_secret(path):
    """Return the secret stored in path, created (0600) if needed"""
    try:
        with open(path) as f:
            secret = f.read().strip()
        if len(secret) >= 32:
            return secret
    except OSError:
        pass
    secret = secrets.token_hex(32)
    try:
        # The directory doesn't exist on every installation
        os.makedirs(os.path.dirname(path), mode=0o750, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(fd, 0o600) # an existing file keeps its mode otherwise
        with os.fdopen(fd, "w") as f:
            f.write(secret)
    except OSError:
        print("WARNING: cannot write " + path + ": sessions will not " +
              "survive a restart.", file=sys.stderr)
    return secret


if SECRET in PUBLIC_SECRETS:
    SECRET = persistent_secret(SECRET_FILE)

# Address of the bastion in the commands of the guides (default: the address
# of this page and 22)
SSH_HOSTNAME = conf.get("Misc", "SSH_HOSTNAME", fallback="").strip()
SSH_PORT     = conf.get("Misc", "SSH_PORT", fallback="22").strip()

""" Login page, all optional """
NOTICE, CONTACT, LOGO, ENVIRONMENT = (
    conf.get("Login", key, fallback="", raw=True).strip()
    for key in ("NOTICE", "CONTACT", "LOGO", "ENVIRONMENT"))

""" Module configuration """
# To enable LDAP you must configure passhportd
LDAP           = conf.getboolean("Modules", "LDAP", fallback=False)
# Without LDAP (passhportd authentication), passhweb has no login at all and
# every visitor is superadmin: only allowed if explicitly set to True
ANONYMOUS_ADMIN = conf.getboolean("Modules", "ANONYMOUS_ADMIN", fallback=False)
# Second factor after the password: off, superadmins or all. TOTP code of the
# user, or code given by "ssh passhport@bastion passh-login"
WEB_MFA = conf.get("Modules", "WEB_MFA", fallback="off").strip().lower()
if WEB_MFA not in ("off", "superadmins", "all"):
    raise ValueError("passhweb.ini: WEB_MFA must be off, superadmins or all")
# SSH in the browser, needs the service of tools/bin/passhport-webssh.sh and
# a login: without one, nobody has a second factor
WEB_SSH = LDAP and conf.getboolean("Modules", "WEB_SSH", fallback=False)
# Page Files (tools/bin/passhport-webssh.sh files on)
WEB_FILES = WEB_SSH and conf.getboolean("Modules", "WEB_FILES", fallback=False)
# Remote desktop of the Windows servers (tools/bin/passhport-rdp.sh)
RDP = conf.getboolean("Modules", "RDP", fallback=False)
# The users can read their own sessions. Without login, there is no "own"
OWN_SESSIONS = LDAP and conf.getboolean("Modules", "OWN_SESSIONS",
                                        fallback=False)
# Longest session, in hours. 0 = until the browser is closed
SESSION_HOURS = conf.getint("Modules", "SESSION_HOURS",
                            fallback=0 if WEB_MFA == "off" else 8)
# Databases protection module is reserved for enterprise version
DBP            = conf.getboolean("Modules", "DBP",
                            fallback=os.path.exists("/home/passhport/passhdb"))

""" Login with the SSO of the company (app/sso.py) """
# Written by tools/bin/passhport-sso.sh. Without login (LDAP = False), no SSO
SSO = LDAP and conf.getboolean("SSO", "ENABLED", fallback=False)
SSO_DIR = "/etc/passhport"
SSO_SECRET_FILE = os.path.join(SSO_DIR, "passhweb-sso.secret")
# Settings an admin is trying, and what the SSO answered
SSO_TRIAL = os.path.join(SSO_DIR, "passhweb-sso-trial.json")
SSO_RESULT = os.path.join(os.path.dirname(SECRET_FILE),
                          "passhweb-sso-result.json")


def sso_settings():
    """What is in [SSO], and the secret which is in its own file"""
    try:
        with open(SSO_SECRET_FILE, encoding="utf-8") as f:
            secret = f.read()
    except OSError:
        secret = ""
    return dict({key.lower(): conf.get("SSO", key, fallback="", raw=True)
                 for key in ("ISSUER", "CLIENT_ID", "URL", "FIELD", "ACR",
                             "CA_FILE")}, secret=secret)


""" Questions of an AI chatbot (app/mcp.py) """
# SHA-256 of its key, written by tools/bin/passhport-mcp.sh. Empty: off
MCP_KEY_HASH = conf.get("MCP", "KEY_HASH", fallback="").strip().lower()
# The AI is in the company: it can read the sessions too
MCP_SESSIONS = conf.getboolean("MCP", "SESSIONS", fallback=False)
# Every user can ask about their own accesses and sessions
MCP_USERS = conf.getboolean("MCP", "USERS", fallback=False)
MCP_ALLOWED_IPS = [ipaddress.ip_network(n.strip(), strict=False) for n in
                   conf.get("MCP", "ALLOWED_IPS", fallback="").split(",")
                   if n.strip()]

