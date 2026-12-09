# halogen-ctl (ctl.py): the Docker command line and Python, nothing else.
FROM docker:29-cli
RUN apk add --no-cache python3
COPY ctl.py /usr/local/bin/halogen-ctl
ENTRYPOINT ["python3", "-u", "/usr/local/bin/halogen-ctl"]
