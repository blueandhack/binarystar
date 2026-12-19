# Grafana wearing the Binary Star logo: menu and login logo, login background, favicon, and the
# lockup the dashboard header shows (public/img/binarystar-lockup.svg), and each box's mark
# for its row (public/img/node-castor.svg, node-pollux.svg).
# Grafana's open-source build has no setting for these, so this copies brand/ over Grafana's own
# images. The globs also catch the hashed copies its web app loads (grafana_icon.8da070fb.svg and
# so on), so it keeps working across versions; the build stops if a target disappears.
# Images only: Grafana checks its scripts against integrity hashes, so its text stays as it is.
ARG GRAFANA_VERSION=13.4.0@sha256:0dcf4655bb133fe9f477dadc16c89b28d3da234b4598221ea693c391ac0d68b2
FROM grafana/grafana:${GRAFANA_VERSION}
USER root
# Every Alpine update the Grafana image lacks (Trivy, host/updates.py scan).
RUN apk upgrade --no-cache
# Grafana bundles a backend binary for each of its data sources (Tempo, Loki, InfluxDB, the clouds'
# and the databases'), each with its own Go libraries and their vulnerabilities. This Grafana reads
# only Prometheus, so every bundled plugin but Prometheus's and the canvas panel goes; the build
# stops if Prometheus's is no longer where it was.
RUN set -e; cd /usr/share/grafana/data/plugins-bundled; \
    [ -f prometheus/plugin.json ] || { echo "plugins: prometheus is gone from plugins-bundled" >&2; exit 1; }; \
    for d in */; do case "$d" in prometheus/|canvas/) ;; *) rm -r "$d" ;; esac; done
COPY brand/ /tmp/brand/
RUN set -e; cd /usr/share/grafana/public; \
    swap() { src=$1; shift; n=0; \
      for f in "$@"; do if [ -f "$f" ]; then cp "/tmp/brand/$src" "$f"; n=$((n+1)); fi; done; \
      [ "$n" -gt 0 ] || { echo "brand: nothing to replace with $src" >&2; exit 1; }; }; \
    swap icon.svg        img/grafana_icon.svg  build/img/grafana_icon.svg  build/static/img/grafana_icon.*.svg; \
    swap login-dark.svg  img/g8_login_dark.svg build/img/g8_login_dark.svg build/static/img/g8_login_dark.*.svg; \
    swap login-light.svg img/g8_login_light.svg build/img/g8_login_light.svg build/static/img/g8_login_light.*.svg; \
    swap fav32.png img/fav32.png build/img/fav32.png; \
    swap mask-icon.svg img/grafana_mask_icon.svg build/img/grafana_mask_icon.svg; \
    swap apple-touch-icon.png img/apple-touch-icon.png build/img/apple-touch-icon.png; \
    cp /tmp/brand/lockup.svg img/binarystar-lockup.svg; \
    cp /tmp/brand/node-castor.svg /tmp/brand/node-pollux.svg img/; \
    rm -rf /tmp/brand
USER 472
