# PaSSHport: SSH, passhportd and passhweb. The database is in another
# container, see compose.yaml and
# docs/installation-and-configuration/docker.rst
FROM debian:13-slim AS python
# psutil is compiled: the compiler stays here
RUN apt-get update && \
    apt-get install -y --no-install-recommends gcc libc6-dev python3-dev python3-venv
COPY requirements.txt /tmp/
RUN python3 -m venv /home/passhport/passhport-run-env && \
    /home/passhport/passhport-run-env/bin/pip install --no-cache-dir -r /tmp/requirements.txt

FROM debian:13-slim
# The keys of the SSH server belong to each installation, not to the image
RUN apt-get update && \
    apt-get install -y --no-install-recommends apache2 bash-completion \
        ca-certificates libapache2-mod-wsgi-py3 nano openssh-client \
        openssh-server openssl postgresql-client procps python3 tini tzdata && \
    rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_* && \
    useradd --create-home --shell /bin/bash passhport && \
    chmod 755 /home/passhport

COPY --from=python /home/passhport/passhport-run-env /home/passhport/passhport-run-env
COPY . /home/passhport/passhport

# Empty directories with the right owner: the volumes start with them
RUN cd /home/passhport/passhport/tools && \
    chmod -R a+rX /home/passhport/passhport && \
    chmod +x bin/* docker/start.sh docker/setup.sh docker/systemctl && \
    /home/passhport/passhport-run-env/bin/python3 -m compileall -q /home/passhport/passhport && \
    install -d /etc/passhport /etc/systemd/system /run/systemd/system && \
    install -d -m 700 -o passhport -g passhport /home/passhport/.ssh /home/passhport/certs && \
    install -d -o passhport -g passhport /home/passhport/var /var/log/passhport && \
    cp confs/passhport-admin.bash_completion /etc/bash_completion.d/passhport-admin && \
    cp docker/sshd.conf /etc/ssh/sshd_config.d/passhport.conf && \
    cp docker/apache.conf /etc/apache2/sites-available/passhport.conf && \
    ln -s "$PWD/bin/passhport-admin.sh" /usr/local/bin/passhport-admin && \
    ln -s "$PWD/bin/passhport-backup.sh" /usr/local/bin/backup && \
    ln -s "$PWD/bin/passhport-restore.sh" /usr/local/bin/restore && \
    ln -s "$PWD/docker/setup.sh" /usr/local/bin/setup && \
    ln -s "$PWD/docker/systemctl" /usr/local/bin/systemctl && \
    a2dissite -q 000-default && \
    a2enmod -q wsgi ssl proxy proxy_http proxy_wstunnel && \
    a2ensite -q passhport && \
    ln -sf /proc/1/fd/1 /var/log/apache2/access.log && \
    ln -sf /proc/1/fd/2 /var/log/apache2/error.log && \
    echo "LANG=C.UTF-8" > /etc/environment

LABEL passhport=1
ENV LANG=C.UTF-8
EXPOSE 22 443
HEALTHCHECK --start-period=60s CMD ["/home/passhport/passhport-run-env/bin/python3", "/home/passhport/passhport/tools/bin/passhportd-call", "user/list"]
ENTRYPOINT ["tini", "--", "/home/passhport/passhport/tools/docker/start.sh"]
