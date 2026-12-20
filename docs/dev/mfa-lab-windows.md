# Testing PaSSHport (and MFA) from a Windows workstation

A development lab: the bastion runs in a dedicated **WSL Debian** distribution, the client is the
**OpenSSH bundled with Windows** (≥ 9.5, FIDO2 through the WebAuthn API: a YubiKey works without
extra driver). The code deployed in the lab is a branch of the Windows checkout: nothing has to be
pushed.

> DEV ONLY. `tools/dev-tools/mfa-lab-wsl.sh` refuses to run outside WSL. `.gitattributes` keeps
> the `.sh` files in LF, so the script can run from the Windows checkout.

## Requirements

- Windows 10/11 with WSL 2, a YubiKey (firmware ≥ 5.2.3 for `ed25519-sk`), a phone with a TOTP app
  (for the TOTP lots).
- Use **PowerShell** for the client commands: in Git Bash, `ssh` is MSYS OpenSSH, which has no FIDO
  support on Windows. Check with `ssh -V` → `OpenSSH_for_Windows_9.5…` or later.

## 1. Add a Debian distribution to WSL (once)

WSL itself is already installed; this only adds a Debian distribution next to the existing ones
(an existing Ubuntu is not touched). The PaSSHport install scripts target Debian.

```powershell
wsl --install -d Debian
```

Choose a Unix user and password when asked.

## 2. Install the lab (once)

In Debian:

```bash
LAB=/mnt/c/Users/<you>/Documents/PaSSHport/tools/dev-tools/mfa-lab-wsl.sh
sudo bash $LAB install
```

The first run may enable systemd and ask for `wsl --shutdown` (PowerShell), then run the same
command again. `install` adds `openssh-server` listening on ports 22 (target) and 2222 (clients
from Windows), runs the official `tools/install/install_debian_<version>.sh` (PaSSHport cloned from
GitHub, Apache, certificates, `root@localhost` target), then deploys `feature/mfa`.

With `core.autocrlf=true` the tracked files of the Windows checkout have CRLF line endings and fail
in bash: the script reads the installer and the code through git (LF), never from the working tree.

## 3. Deploy new commits

Commit on Windows (only committed changes are deployed), then in Debian:

```bash
sudo bash $LAB update            # feature/mfa
sudo bash $LAB update master     # another branch
```

`update` fetches the Windows checkout, checks the branch out in `/home/passhport/passhport`,
installs the requirements, upgrades the database (Alembic) and restarts Apache.

## 4. Scenario: fido2 user with a YubiKey (lot 1)

In PowerShell, create a key on the YubiKey (PIN asked, then touch):

```powershell
ssh-keygen -t ed25519-sk -O verify-required -f $HOME\.ssh\id_passhport_sk
Get-Content $HOME\.ssh\id_passhport_sk.pub
```

In Debian, create the user with this key (the CLI option comes with lot 5, the API already accepts
it), give them the local target:

```bash
KEY='sk-ssh-ed25519@openssh.com AAAA... you@pc'     # content of the .pub file
curl -sk https://localhost:5000/user/create -d name=alice -d comment= \
     -d mfa_method=fido2 --data-urlencode "sshkey=${KEY}"
sudo -u passhport passhport-admin target adduser alice root@localhost
sudo grep alice /home/passhport/.ssh/authorized_keys     # ,verify-required is there
```

Back in PowerShell:

```powershell
ssh -p 2222 -i $HOME\.ssh\id_passhport_sk passhport@localhost
```

Expected: PIN prompt, touch the key, PaSSHport menu. Other checks:

- `FIDO2_VERIFY_REQUIRED = False` in `/etc/passhport/passhportd.ini`, `systemctl restart apache2`,
  then edit the user (`curl … /user/edit -d name=alice -d new_name= -d new_sshkey= -d new_comment=
  -d new_mfa_method=fido2`) → touch only;
- a classic `ed25519` key with `mfa_method=fido2` → `ERROR: fido2 MFA requires…`;
- `-d new_mfa_method=none` → the `authorized_keys` line is back to the historical one.

## Useful commands (Debian)

```bash
sudo tail -f /var/log/apache2/error.log            # passhportd logs (app.logger)
sudo -u passhport passhport-admin user show alice
curl -sk https://localhost:5000/user/generate/authorized_keys
sudo bash /home/passhport/passhport/tools/install/install_debian_13.sh -p   # purge (destroys the lab)
```
