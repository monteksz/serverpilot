# Host B for the real SSH-fallback test: a plain Linux box with sshd and NO ServerPilot agent.
#
# It is a container, not a rented VPS - it is used to exercise the real SSH transport
# (real TCP, real host keys, real key auth, real remote command execution) when no second
# physical host is available. See docs/SSH-FALLBACK-TESTING.md for the real-VPS procedure.
FROM alpine:3.20

RUN apk add --no-cache openssh python3 docker-cli sudo procps coreutils findutils \
 && adduser -D -s /bin/sh pilot \
 && mkdir -p /home/pilot/.ssh \
 && chmod 700 /home/pilot/.ssh

COPY authorized_keys /home/pilot/.ssh/authorized_keys
RUN chown -R pilot:pilot /home/pilot/.ssh \
 && chmod 600 /home/pilot/.ssh/authorized_keys

# `adduser -D` leaves the account locked ("!"), and sshd refuses locked accounts even for
# key auth ("User pilot not allowed because account is locked"). Clearing the password field
# keeps key-only access while making the account usable.
RUN passwd -d pilot

# Restricted sudo: only the docker CLI, for container management over SSH.
RUN printf 'pilot ALL=(root) NOPASSWD: /usr/bin/docker\n' > /etc/sudoers.d/pilot \
 && chmod 0440 /etc/sudoers.d/pilot

# Host keys are generated at build time so the pinned fingerprint is stable across restarts.
RUN ssh-keygen -A \
 && mkdir -p /run/sshd \
 && printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\n' \
      > /etc/ssh/sshd_config.d/99-serverpilot.conf

EXPOSE 22
CMD ["/usr/sbin/sshd", "-D", "-e"]
