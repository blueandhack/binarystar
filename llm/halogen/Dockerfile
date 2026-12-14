# halogen-ctl (ctl.py): the Docker command line and Python, nothing else.
FROM docker:29-cli@sha256:7033d6e9290fd5ef08d3844decb87257ec87670a62865d5be57f8fa10bbb3a08
# The Docker plugins (buildx, compose) aren't needed to start containers, and carry their own
# vulnerable libraries.
RUN apk add --no-cache python3 && rm -rf /usr/local/libexec/docker/cli-plugins
COPY ctl.py /usr/local/bin/halogen-ctl
ENTRYPOINT ["python3", "-u", "/usr/local/bin/halogen-ctl"]
