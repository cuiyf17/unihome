# syntax=docker/dockerfile:1
# Build from the repository root:  docker build -t unihome .
# Optionally bundle local binaries: place *.abi3.so in custom_components/unihome/_native/ (or _dist_native/)
# or *.whl in dist/wheels/, or pass --build-arg UNIHOME_CORE_VERSION=<ver> / UNIHOME_CORE_WHEEL_URL=<url>.
FROM python:3.12-slim AS build
ARG PIP_EXTRA_INDEX_URL=""
ARG TARGETARCH=""
ARG TARGETVARIANT=""
ARG UNIHOME_CORE_VERSION=""
ARG UNIHOME_CORE_WHEEL_URL=""
ARG UNIHOME_CORE_WHEEL_SHA256=""
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
WORKDIR /src
COPY pyproject.toml LICENSE ./
COPY third_party/miot/LICENSE third_party/miot/NOTICE.md ./third_party/miot/
COPY third_party/xg3/LICENSE.md third_party/xg3/NOTICE.md ./third_party/xg3/
COPY unihome ./unihome
RUN pip install --prefix=/install .

RUN --mount=type=bind,source=.,target=/ctx \
    set -eu; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "${arch}${TARGETVARIANT}" in \
      amd64|x86_64) tag="linux_x86_64_gnu"; wtag="cp312-abi3-manylinux_2_28_x86_64" ;; \
      arm64|arm64v8|aarch64) tag="linux_aarch64_gnu"; wtag="cp312-abi3-manylinux_2_28_aarch64" ;; \
      arm*) echo "ERROR: Debian glibc arm/v7 is not supported for prebuilt unihome_core; use addon/Dockerfile (Alpine musl)." >&2; exit 1 ;; \
      *) echo "ERROR: Unsupported TARGETARCH=${arch}${TARGETVARIANT}" >&2; exit 1 ;; \
    esac; \
    if [ -n "$UNIHOME_CORE_VERSION" ]; then \
      ver="${UNIHOME_CORE_VERSION#v}"; \
      ver="${ver#V}"; \
      if ! printf '%s' "$ver" | grep -Eq '^[0-9]+(\.[0-9]+)*((a|b|rc|\.?dev|\.post)[0-9]+)?$'; then \
        echo "ERROR: Invalid UNIHOME_CORE_VERSION=${UNIHOME_CORE_VERSION} (must be strict PEP 440)" >&2; \
        exit 1; \
      fi; \
    fi; \
    if [ -n "$UNIHOME_CORE_WHEEL_URL" ] && ! printf '%s' "$UNIHOME_CORE_WHEEL_URL" | grep -Eq '^https://[^[:space:]]+\.whl$'; then \
      echo "ERROR: UNIHOME_CORE_WHEEL_URL must be an https:// URL ending with .whl" >&2; \
      exit 1; \
    fi; \
    if [ -n "$UNIHOME_CORE_WHEEL_SHA256" ] && ! printf '%s' "$UNIHOME_CORE_WHEEL_SHA256" | grep -Eq '^[0-9a-fA-F]{64}$'; then \
      echo "ERROR: Invalid UNIHOME_CORE_WHEEL_SHA256 (must be 64 hex chars)" >&2; \
      exit 1; \
    fi; \
    mkdir -p /install/opt/unihome_native; \
    found=""; \
    for d in /ctx/custom_components/unihome/_native /ctx/_dist_native; do \
      if [ -f "${d}/${tag}.abi3.so" ]; then \
        cp -f "${d}/${tag}.abi3.so" "/install/opt/unihome_native/${tag}.abi3.so"; \
        chmod 755 "/install/opt/unihome_native/${tag}.abi3.so"; \
        found="${d}/${tag}.abi3.so"; \
        break; \
      fi; \
    done; \
    if [ -z "$found" ] && [ -d /ctx/dist/wheels ]; then \
      for whl in /ctx/dist/wheels/unihome_core-*-"${wtag}".whl; do \
        if [ -f "$whl" ]; then \
          pip install --prefix=/install --no-deps -- "$whl"; \
          found="$whl"; \
          break; \
        fi; \
      done; \
    fi; \
    if [ -z "$found" ]; then \
      url="$UNIHOME_CORE_WHEEL_URL"; \
      if [ -z "$url" ] && [ -n "$UNIHOME_CORE_VERSION" ]; then \
        ver="${UNIHOME_CORE_VERSION#v}"; \
        ver="${ver#V}"; \
        url="https://github.com/elvin-li/unihome/releases/download/v${ver}/unihome_core-${ver}-${wtag}.whl"; \
      fi; \
      if [ -n "$url" ]; then \
        whl_name="${url##*/}"; \
        if ! printf '%s' "$whl_name" | grep -Eq '^[A-Za-z0-9._-]+\.whl$'; then \
          echo "ERROR: Unsafe wheel filename: ${whl_name}" >&2; \
          exit 1; \
        fi; \
        dl_dir="$(mktemp -d)"; \
        whl_local="${dl_dir}/${whl_name}"; \
        _U="$url" _O="$whl_local" python -c "import os, urllib.request; r = urllib.request.urlopen(os.environ['_U'], timeout=60); assert r.geturl().startswith('https://'), r.geturl(); open(os.environ['_O'], 'wb').write(r.read())"; \
        expected_sha="$(printf '%s' "$UNIHOME_CORE_WHEEL_SHA256" | tr '[:upper:]' '[:lower:]')"; \
        if [ -z "$expected_sha" ]; then \
          sums_url="${url%/*}/SHA256SUMS.txt"; \
          expected_sha="$(_U="$sums_url" _F="$whl_name" python -c "import os, re, urllib.request; r = urllib.request.urlopen(os.environ['_U'], timeout=30); assert r.geturl().startswith('https://'), r.geturl(); pat = re.compile(r'^\s*([0-9a-fA-F]{64})\s+[*]?(?:.+/)?' + re.escape(os.environ['_F']) + r'\s*$'); hits = [m.group(1).lower() for line in r.read().decode('utf-8').splitlines() if (m := pat.match(line))]; print(hits[0] if hits else '')")"; \
        fi; \
        if [ -z "$expected_sha" ]; then \
          echo "ERROR: Missing SHA-256 checksum for ${whl_name}; pass UNIHOME_CORE_WHEEL_SHA256 or ensure SHA256SUMS.txt is published." >&2; \
          rm -rf "$dl_dir"; \
          exit 1; \
        fi; \
        printf '%s  %s\n' "$expected_sha" "$whl_local" | sha256sum -c -; \
        pip install --prefix=/install --no-deps -- "$whl_local"; \
        rm -rf "$dl_dir"; \
        found="$url"; \
      fi; \
    fi; \
    if [ -z "$found" ]; then \
      echo "ERROR: Missing unihome_core native kernel for ${tag}. Stage ${tag}.abi3.so in _dist_native/, stage a wheel in dist/wheels/, or pass --build-arg UNIHOME_CORE_VERSION=<ver>." >&2; \
      exit 1; \
    fi

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UNIHOME_HTTP_HOST=0.0.0.0 \
    UNIHOME_NATIVE_DIR=/opt/unihome_native
COPY --from=build /install /usr/local
COPY --from=build /src/LICENSE /usr/local/share/licenses/unihome/LICENSE
COPY --from=build /src/third_party/miot/LICENSE /src/third_party/miot/NOTICE.md /usr/local/share/licenses/unihome/miot/
COPY --from=build /src/third_party/xg3/LICENSE.md /src/third_party/xg3/NOTICE.md /usr/local/share/licenses/unihome/xg3/
RUN mkdir -p /opt/unihome_native \
    && if [ -d /usr/local/opt/unihome_native ]; then cp -f /usr/local/opt/unihome_native/* /opt/unihome_native/ 2>/dev/null || true; fi \
    && python -c "from unihome.core.native import get_native_core; m = get_native_core(); assert m.BACKEND == 'rust-native-abi3'" \
    && useradd --system --uid 10001 --user-group --no-create-home unihome \
    && mkdir -p /config \
    && chown unihome:unihome /config
USER 10001:10001
WORKDIR /config
VOLUME /config
EXPOSE 8099
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import os,sys,urllib.request as u; sys.exit(0 if u.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('UNIHOME_HTTP_PORT','8099'), timeout=4).status==200 else 1)"]
ENTRYPOINT ["unihome"]
CMD ["run", "--config", "/config/unihome.json"]
