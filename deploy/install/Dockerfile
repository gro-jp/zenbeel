# SPDX-License-Identifier: MIT OR Apache-2.0
# Build context is an extracted native Linux release, or artifacts/container.
FROM alpine:3.23
RUN apk add --no-cache ca-certificates && addgroup -g 10001 zenbeel && adduser -D -u 10001 -G zenbeel zenbeel && mkdir /data && chown zenbeel:zenbeel /data
COPY bin/zenbeel-server /usr/local/bin/zenbeel-server
COPY LICENSE LICENSE-MIT LICENSE-APACHE THIRD_PARTY_NOTICES.md /usr/share/licenses/zenbeel/
COPY licenses /usr/share/licenses/zenbeel/dependencies/
USER 10001:10001
ENV ZENBEEL_CONTAINER=1 ZENBEEL_DATA_DIR=/data ZENBEEL_PORT=7140
EXPOSE 7140
VOLUME ["/data"]
HEALTHCHECK --interval=10s --timeout=3s CMD ["/usr/local/bin/zenbeel-server", "--healthcheck"]
ENTRYPOINT ["/usr/local/bin/zenbeel-server"]
