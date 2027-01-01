# -*-coding:Utf-8 -*-

"""Configuration file reader"""
import os, sys, configparser

# Reading configuration from /etc if possible else form the script directory
conf = configparser.ConfigParser()
conffile = "passhportd.ini"
# PASSHPORTD_CONFIG allows to use another file (tests, containers)
if os.environ.get("PASSHPORTD_CONFIG"):
    conf.read(os.environ.get("PASSHPORTD_CONFIG"))
elif os.path.isfile("/etc/passhport/" + conffile):
    conf.read("/etc/passhport/" + conffile)
else:
    conf.read(sys.path[0] + "/" + conffile)

# Reading the configuration
"""Database (SQLite by default)"""
SQLALCHEMY_TRACK_MODIFICATIONS  = conf.getboolean("Database", \
                                    "SQLALCHEMY_TRACK_MODIFICATIONS")
SQLALCHEMY_DATABASE_DIR         = conf.get("Database", \
                                    "SQLALCHEMY_DATABASE_DIR")
SQLALCHEMY_DATABASE_URI         = conf.get("Database", \
                                    "SQLALCHEMY_DATABASE_URI")
SQLALCHEMY_MIGRATE_REPO         = conf.get("Database", \
                                    "SQLALCHEMY_MIGRATE_REPO")
""" SALT for password storage """
SALT            = conf.get("Database", "SALT")
# Generated SALT, used when SALT keeps its default value (see app/salt.py)
SALT_FILE       = conf.get("Database", "SALT_FILE", fallback= \
                    os.path.join(SQLALCHEMY_DATABASE_DIR, "passhportd.salt"))

""" SSH Keyfile """
SSH_KEY_FILE    = conf.get("Environment", "SSH_KEY_FILE")

""" PaSSHport path """
OPEN_ACCESS_PATH= conf.get("Environment", "OPEN_ACCESS_PATH")
PASSHPORT_PATH  = conf.get("Environment", "PASSHPORT_PATH")
PYTHON_PATH     = conf.get("Environment", "PYTHON_PATH")

""" Server configuration """
HOST            =  conf.get("Network", "LISTENING_IP")

""" LDAP configuration """
LDAPURI         = conf.get("LDAP", "LDAP_PROVIDER_URL", fallback='undefined')
LDAPPORT        = conf.getint("LDAP", "LDAP_PORT", fallback='389')
LDAPBASE        = conf.get("LDAP", "LDAP_USER_BASEDN", fallback='undefined')
LDAPFIELD       = conf.get("LDAP", "LDAP_LOGIN_SEARCH_FIELD", fallback='undefined')
LDAPACC         = conf.get("LDAP", "LDAP_ACC", fallback='undefined')
LDAPPASS        = conf.get("LDAP", "LDAP_PASS", fallback='undefined')
# starttls (default), ldaps (TLS from the start) or none (passwords in clear)
LDAPTLS         = conf.get("LDAP", "LDAP_TLS", fallback='starttls').strip().lower()
# Check the certificate of the LDAP server: CA file, "system", or empty (any
# certificate is accepted)
LDAPCAFILE      = conf.get("LDAP", "LDAP_CA_FILE", fallback='').strip()
# Close the accounts which are not in the LDAP any more
LDAP_CHECK      = conf.getboolean("LDAP", "LDAP_CHECK", fallback=False)

""" SSL Configuration """
SSL             = conf.get("SSL", "SSL")
SSL_CERTIFICAT  = conf.get("SSL", "SSL_CERTIFICAT")
SSL_KEY         = conf.get("SSL", "SSL_KEY")


""" NOTIFICATIONS """
NOTIF_LOG_TYPE  = conf.get("NOTIFICATIONS", "NOTIF_LOG_TYPE", fallback='None')
NOTIF_TO        = conf.get("NOTIFICATIONS", "NOTIF_TO", fallback='root')
NOTIF_FROM      = conf.get("NOTIFICATIONS", "NOTIF_FROM", fallback='passhport@bastion')
# NOTIF_SMTP is the key of passhportd.ini, SMTP the one read until 2026
NOTIF_SMTP      = conf.get("NOTIFICATIONS", "NOTIF_SMTP",
                           fallback=conf.get("NOTIFICATIONS", "SMTP",
                                             fallback='127.0.0.1'))
# Tell the admins about a user who comes back after ALERT_UNUSED_DAYS (0:
# never) and about the first connection of a user to a target
ALERTS          = conf.getboolean("NOTIFICATIONS", "ALERTS", fallback=False)
ALERT_UNUSED_DAYS = conf.getint("NOTIFICATIONS", "ALERT_UNUSED_DAYS",
                                fallback=90)

""" MISC """
MAXLOGSIZE      = conf.get("MISC", "MAXLOGSIZE")
NODE_NAME       = conf.get("MISC", "NODE_NAME")
# Connections and session files deleted after this delay (0: never)
LOG_RETENTION_DAYS = conf.getint("MISC", "LOG_RETENTION_DAYS", fallback=0)
DB_SESSIONS_TO  = conf.get("MISC", "DB_SESSIONS_TO", fallback='12')
HTACCESSFILE    = conf.get("MISC", "HTACCESSFILE", fallback='None')

""" MFA """
# Method given to users created without an explicit one
# (none|choice|totp|fido2)
DEFAULT_MFA_METHOD    = conf.get("MFA", "DEFAULT_MFA_METHOD",
                                 fallback='none').strip().lower()
# fido2 users: require PIN + touch (True) or touch only (False)
FIDO2_VERIFY_REQUIRED = conf.getboolean("MFA", "FIDO2_VERIFY_REQUIRED",
                                        fallback=True)

# TOTP: Fernet key file (0600, one key per line, the first one encrypts, all
# of them decrypt). Never generated automatically, never the [Database] SALT.
TOTP_KEY_FILE         = conf.get("MFA", "TOTP_KEY_FILE",
                                 fallback='/etc/passhport/mfa.key')
TOTP_ISSUER           = conf.get("MFA", "TOTP_ISSUER", fallback='PaSSHport')
TOTP_DIGITS           = conf.getint("MFA", "TOTP_DIGITS", fallback=6)
TOTP_PERIOD           = conf.getint("MFA", "TOTP_PERIOD", fallback=30)
TOTP_VALID_WINDOW     = conf.getint("MFA", "TOTP_VALID_WINDOW", fallback=1)
TOTP_MAX_FAILURES     = conf.getint("MFA", "TOTP_MAX_FAILURES", fallback=5)
TOTP_LOCKOUT_MINUTES  = conf.getint("MFA", "TOTP_LOCKOUT_MINUTES", fallback=15)
TOTP_ENROLL_HOURS     = conf.getint("MFA", "TOTP_ENROLL_HOURS", fallback=72)
MFA_SESSION_MAX_HOURS = conf.getint("MFA", "MFA_SESSION_MAX_HOURS", fallback=12)
GRACE_MINUTES         = conf.getint("MFA", "GRACE_MINUTES", fallback=60)
FIDO2_GRACE_MINUTES   = conf.getint("MFA", "FIDO2_GRACE_MINUTES", fallback=0)

""" Remote desktop """
RDP          = conf.getboolean("RDP", "RDP", fallback=False)
RDP_PORT     = conf.getint("RDP", "PORT", fallback=3389)
# Port of the relay on this machine, if the users see another one (Docker, NAT)
RDP_LISTENING_PORT = conf.getint("RDP", "LISTENING_PORT", fallback=RDP_PORT)
# Written by the relay when it starts, readable by the user passhport only
RDP_SECRET_FILE = "/run/passhport-rdp/secret"
RDP_HOSTNAME = conf.get("RDP", "HOSTNAME", fallback="").strip()

""" SSH keys of the users """
# Older than SSH_KEY_MAX_DAYS: shown on the dashboard (0: never).
# SSH_KEY_REMINDER: tell the user when they connect, and the admins by mail
SSH_KEY_MAX_DAYS = conf.getint("SSHKEYS", "SSH_KEY_MAX_DAYS", fallback=730)
SSH_KEY_REMINDER = conf.getboolean("SSHKEYS", "SSH_KEY_REMINDER",
                                   fallback=False)
# The users add and remove their own keys: ssh -t bastion passh-add-key, passh-rm-key
SSH_KEY_SELF_SERVICE = conf.getboolean("SSHKEYS", "SSH_KEY_SELF_SERVICE",
                                       fallback=False)

""" SSH keys of the targets """
# Each target gets its own SSH key, changed at the end of a session when it is
# older than TARGET_KEY_DAYS (0: at each session). Nothing is
# changed while there is no rescue key (tools/bin/passhport-rescue-key.sh).
TARGET_KEY_ROTATION = conf.getboolean("TARGETKEYS", "TARGET_KEY_ROTATION",
                                      fallback=True)
TARGET_KEY_DAYS = conf.getint("TARGETKEYS", "TARGET_KEY_DAYS", fallback=30)
RESCUE_KEY_FILE = conf.get("TARGETKEYS", "RESCUE_KEY_FILE",
                           fallback="/home/passhport/.ssh/rescue.pub")
# Files read by ssh, written again from the database if they are missing
TARGET_KEY_DIR = conf.get("TARGETKEYS", "TARGET_KEY_DIR",
                          fallback="/home/passhport/var/target-keys")

""" API access """
# none: no authentication (default, the API must stay on localhost)
# token: requests from outside TRUSTED_NETWORKS need an API token given by
#        "ssh passhport@bastion passh-api-token" (superadmins only)
API_AUTH              = conf.get("API", "AUTH", fallback='none').strip().lower()
# Clients allowed without token (the passhport script, passhweb on the bastion)
API_TRUSTED_NETWORKS  = [n.strip() for n in conf.get("API", "TRUSTED_NETWORKS",
                         fallback='127.0.0.0/8, ::1/128').split(",") if n.strip()]
# Default and maximum lifetime of an API token, in hours
API_TOKEN_HOURS       = conf.getint("API", "TOKEN_HOURS", fallback=12)
API_TOKEN_MAX_HOURS   = conf.getint("API", "TOKEN_MAX_HOURS", fallback=720)
# Werkzeug debugger (standalone passhportd only, never on a public address)
DEBUG                 = conf.getboolean("Network", "DEBUG", fallback=False)
