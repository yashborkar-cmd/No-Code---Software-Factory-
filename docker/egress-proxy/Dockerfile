# Egress proxy for dependency installs: a forward proxy that allows only the package
# registries in allowlist.txt. Test containers have no network at all; only install steps
# and image builds are attached to the internal `factory-egress` network, and this proxy is
# their single way out.
FROM alpine:3.20
RUN apk add --no-cache tinyproxy
COPY tinyproxy.conf /etc/tinyproxy/tinyproxy.conf
COPY allowlist.txt /etc/tinyproxy/allowlist.txt
EXPOSE 3128
USER tinyproxy
CMD ["tinyproxy", "-d", "-c", "/etc/tinyproxy/tinyproxy.conf"]
