# -*- coding:Utf-8 -*-
"""Helpers of update-latest.sh, run with the python of the PaSSHport venv.

    update_helper.py ini-set <file> <section> <key> <value>
    update_helper.py users-without-mfa
    update_helper.py mfa-choice <names>...
    update_helper.py user-exists <name>
    update_helper.py superadmin <name>
    update_helper.py cert-check
    update_helper.py ldap-check
    update_helper.py other-nodes  (run from the passhportd directory)
    update_helper.py db-find <database uri>
    update_helper.py pg-env <passhportd.ini>  (shell variables for psql...)
    update_helper.py pg-role <passhportd.ini>  (SQL: its user and password)

passhportd is reached as the passhport script reaches it (passhport.ini:
[Network] PASSHPORTD_HOSTNAME and PORT, [SSL] SSL and SSL_CERTIFICAT).
Exit status 0 on success, else 1 with a message on stderr.
"""
import configparser
import os
import re
import sys

CONF_DIR = os.environ.get("PASSHPORT_CONF_DIR", "/etc/passhport")

# The Debian 12 installer created the database without its revision (table
# alembic_version). Revision of each version concerned, newest first, with a
# column which only exists since it. Closed list: db_create.py is fixed.
UNMARKED = (("a6c9e3b7d1f4", "mfa_totp_spare", "secret"),
            ("b8d3f6a1c5e9", "logentry", "deleted_user"),
            ("e7a1c4b9d2f6", "mfa_session", "id"), # 4.0
            ("b9f2e6c9d1a3", "target_user", "expires_at"), # 3.0
            ("13746bb16d7b", "exttargetaccess", "proxy_pid")) # 2.5


def ini_set(path, section, key, value):
    """Set key = value in [section] of path, keeping the comments and the
       layout: the active line of the key is replaced, else its commented
       line (#KEY = ...), else the key is added at the end of the section
       (created at the end of the file if missing). Section names are
       case sensitive, as in configparser."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    newline = key + " = " + value
    header = re.compile(r"^\s*\[(.+?)\]\s*$")
    active = re.compile(r"^\s*" + re.escape(key) + r"\s*[=:]", re.I)
    commented = re.compile(r"^\s*[#;]\s*" + re.escape(key) + r"\s*[=:]", re.I)

    start, end = None, len(lines)
    for i, line in enumerate(lines):
        m = header.match(line)
        if m and start is None and m.group(1).strip() == section:
            start = i
        elif m and start is not None:
            end = i
            break

    if start is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", "[" + section + "]", newline]
    else:
        body = range(start + 1, end)
        found = [i for i in body if active.match(lines[i])]
        if not found:
            found = [i for i in body if commented.match(lines[i])]
        if found:
            lines[found[-1]] = newline
        else:
            last = start
            for i in body:
                if lines[i].strip():
                    last = i
            lines.insert(last + 1, newline)

    tmp = path + ".tmp"
    st = os.stat(path)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(tmp, st.st_mode & 0o7777)
    try:
        os.chown(tmp, st.st_uid, st.st_gid)
    except (AttributeError, PermissionError):
        pass
    os.replace(tmp, path)


def passhportd():
    """(base url, verify) of passhportd, from passhport.ini"""
    conf = configparser.ConfigParser()
    conf.read(os.path.join(CONF_DIR, "passhport.ini"))
    ssl = conf.getboolean("SSL", "SSL", fallback=True)
    host = conf.get("Network", "PASSHPORTD_HOSTNAME", fallback="localhost").strip()
    port = conf.get("Network", "PORT", fallback="5000").strip()
    cert = conf.get("SSL", "SSL_CERTIFICAT",
                    fallback="/home/passhport/certs/cert.pem").strip()
    verify = cert if cert and cert != "/dev/null" else True
    return "http" + ("s" if ssl else "") + "://" + host + ":" + port + "/", verify


def call(method, path, data=None):
    """Return (status, answer) of the REST API"""
    import requests
    base, verify = passhportd()
    r = requests.request(method, base + "api/v1/" + path, json=data,
                         headers={"X-Author": "update-latest.sh"},
                         verify=verify, timeout=60)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {"error": r.text}


def show_user(name):
    """This user, {} if there is none"""
    from urllib.parse import quote
    status, answer = call("GET", "users/" + quote(name, safe=""))
    return answer if status == 200 and name not in ("", ".", "..") else {}


def cert_check():
    """passhweb and the passhport script check the certificate of passhportd:
       it must be valid for PASSHPORTD_HOSTNAME"""
    import requests
    base, verify = passhportd()
    if not base.startswith("https"):
        print("passhportd is reached without TLS (SSL = False)")
        return 0
    try:
        requests.get(base, verify=verify, timeout=30)
    except requests.exceptions.SSLError as e:
        sys.stderr.write("certificate of passhportd refused for " + base +
                         ": " + str(e).split("(Caused")[0] + "\n")
        return 1
    except requests.exceptions.RequestException as e:
        sys.stderr.write("passhportd unreachable: " + str(e) + "\n")
        return 1
    print("certificate of passhportd valid for " + base)
    return 0


def ldap_check():
    """Can passhportd open the configured LDAP connection (LDAP_TLS)?
       Prints "disabled" when the passhweb login doesn't use LDAP."""
    conf = configparser.ConfigParser()
    conf.read(os.path.join(CONF_DIR, "passhportd.ini"))
    url = conf.get("LDAP", "LDAP_PROVIDER_URL", fallback="undefined").strip()
    # passhportd checks the htaccess file instead of LDAP when it is set
    htaccess = conf.get("MISC", "HTACCESSFILE", fallback="None").strip()
    if htaccess not in ("", "None") or url in ("", "undefined"):
        print("disabled")
        return 0
    port = conf.getint("LDAP", "LDAP_PORT", fallback=389)
    mode = conf.get("LDAP", "LDAP_TLS", fallback="starttls").strip().lower()
    cafile = conf.get("LDAP", "LDAP_CA_FILE", fallback="").strip()
    import ssl
    from ldap3 import Server, Connection, Tls
    tls = None
    if cafile:
        tls = Tls(validate=ssl.CERT_REQUIRED,
                  ca_certs_file=None if cafile == "system" else cafile)
    host = re.sub(r"^ldaps?://", "", url).split("/")[0].split(":")[0]
    try:
        server = Server(host, port=port, use_ssl=(mode == "ldaps"), tls=tls,
                        connect_timeout=10)
        conn = Connection(server)
        conn.open()
        if mode == "starttls" and not conn.start_tls():
            raise RuntimeError("STARTTLS refused")
        conn.unbind()
    except Exception as e:
        sys.stderr.write("LDAP " + host + ":" + str(port) + " (LDAP_TLS = " +
                         mode + "): " + str(e) + "\n")
        return 1
    print("LDAP " + host + ":" + str(port) + " OK (LDAP_TLS = " + mode + ")")
    return 0


def other_nodes():
    """Do other nodes write in the same database? Prints True or False: a
       connection of another NODE_NAME started during the last 30 days"""
    from datetime import datetime, timedelta
    sys.path.insert(0, os.getcwd())
    import config
    from app import app
    from app.models_mod.logentry import Logentry
    since = (datetime.now() - timedelta(days=30)).strftime("%Y%m%dT%H%M%S")
    with app.app_context():
        print(Logentry.query.filter(
            Logentry.connectiondate >= since,
            Logentry.logfilename.notlike(config.NODE_NAME + "-%")
            ).first() is not None)
    return 0


def db_find(uri):
    """Print the revision of a database which doesn't know it"""
    from sqlalchemy import create_engine, inspect
    with create_engine(uri).connect() as c:
        tables = inspect(c)
        names = tables.get_table_names()
        for revision, table, column in UNMARKED:
            if table in names and \
               column in [k["name"] for k in tables.get_columns(table)]:
                print(revision)
                return 0
    sys.stderr.write("database older than PaSSHport 2.5\n")
    return 1


def pg_url(path):
    from sqlalchemy.engine import make_url
    conf = configparser.ConfigParser()
    conf.read(path)
    return make_url(conf.get("Database", "SQLALCHEMY_DATABASE_URI"))


def pg_env(path):
    """Access to the database of this file: a password given as an argument
       would be seen by every account of the machine"""
    from shlex import quote
    url = pg_url(path)
    values = {"PGHOST": url.host, "PGPORT": url.port, "PGUSER": url.username,
              "PGPASSWORD": url.password, "PGDATABASE": url.database}
    values.update({"PG" + name.upper(): url.query[name] for name in
                   ("host", "port", "sslmode", "sslrootcert")
                   if isinstance(url.query.get(name), str)})
    for name, value in values.items():
        print("unset " + name if value is None else
              "export " + name + "=" + quote(str(value)))


def pg_role(path):
    """For a new machine, whose installer chose another password"""
    url = pg_url(path)
    if url.host not in (None, "", "localhost", "127.0.0.1", "::1") or \
       not url.username or not url.password:
        sys.stderr.write("the database is on another machine\n")
        return 1
    print("ALTER ROLE \"" + url.username.replace('"', '""') +
          "\" WITH LOGIN PASSWORD '" + url.password.replace("'", "''") + "';")
    return 0


def main(argv):
    if not argv:
        sys.stderr.write(__doc__)
        return 1
    cmd, args = argv[0], argv[1:]
    if cmd == "ini-set" and len(args) == 4:
        ini_set(*args)
        return 0
    if cmd in ("users-without-mfa", "mfa-choice", "superadmin"):
        if cmd == "users-without-mfa":
            status, answer = call("GET", "users")
        elif cmd == "mfa-choice":
            status, answer = call("PATCH", "users", {
                "mfa_method": "choice", "names": args})
        elif not show_user(args[0]):
            status, answer = 404, {"error": "no user " + args[0]}
        else:
            from urllib.parse import quote
            status, answer = call("PATCH", "users/" + quote(args[0], safe=""),
                                  {"superadmin": True})
        if status != 200:
            sys.stderr.write(answer["error"] + "\n")
            return 1
        if cmd == "users-without-mfa":
            print(" ".join(u["name"] for u in answer["items"]
                           if u["mfa_method"] == "none"))
        return 0
    if cmd == "user-exists" and len(args) == 1:
        return 0 if show_user(args[0]) else 1
    if cmd == "pg-env" and len(args) == 1:
        pg_env(args[0])
        return 0
    if cmd == "pg-role" and len(args) == 1:
        return pg_role(args[0])
    if cmd == "cert-check":
        return cert_check()
    if cmd == "ldap-check":
        return ldap_check()
    if cmd == "other-nodes":
        return other_nodes()
    if cmd == "db-find" and len(args) == 1:
        return db_find(args[0])
    sys.stderr.write(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
