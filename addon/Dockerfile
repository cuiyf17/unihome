# syntax=docker/dockerfile:1
# Home Assistant add-on image. Build from the REPOSITORY ROOT so the source is in the context:
#   docker build -f addon/Dockerfile --build-arg BUILD_FROM=ghcr.io/home-assistant/amd64-base:3.20 .
# Multi-arch: docker buildx build --platform linux/amd64,linux/arm64,linux/arm/v7 -f addon/Dockerfile \
#   --build-arg BUILD_FROM=<per-arch base from addon/build.yaml> -t ghcr.io/elvin-li/unihome-<arch> --push .
ARG BUILD_FROM=ghcr.io/home-assistant/amd64-base:3.20
FROM ${BUILD_FROM}
ARG TARGETARCH=""
ARG TARGETVARIANT=""
ARG UNIHOME_CORE_VERSION=""
ARG UNIHOME_CORE_WHEEL_URL=""
ARG UNIHOME_CORE_WHEEL_SHA256=""
# Distro wheels avoid compiling cryptography/aiohttp on armv7; libgcc is needed by musl Rust abi3 extensions.
RUN apk add --no-cache python3 py3-pip py3-aiohttp py3-cryptography libgcc
COPY pyproject.toml LICENSE /src/
COPY third_party/miot/LICENSE third_party/miot/NOTICE.md /src/third_party/miot/
COPY third_party/xg3/LICENSE.md third_party/xg3/NOTICE.md /src/third_party/xg3/
COPY unihome /src/unihome
RUN python3 -m venv --system-site-packages /opt/unihome \
    && /opt/unihome/bin/pip install --no-cache-dir --no-deps /src \
    && mkdir -p /usr/local/share/licenses/unihome/miot /usr/local/share/licenses/unihome/xg3 \
    && cp /src/LICENSE /usr/local/share/licenses/unihome/LICENSE \
    && cp /src/third_party/miot/LICENSE /src/third_party/miot/NOTICE.md /usr/local/share/licenses/unihome/miot/ \
    && cp /src/third_party/xg3/LICENSE.md /src/third_party/xg3/NOTICE.md /usr/local/share/licenses/unihome/xg3/ \
    && rm -rf /src

ENV UNIHOME_NATIVE_DIR=/opt/unihome_native
RUN --mount=type=bind,source=.,target=/ctx \
    set -eu; \
    arch="${TARGETARCH:-$(uname -m)}"; \
    case "${arch}${TARGETVARIANT}" in \
      amd64|x86_64) tag="linux_x86_64_musl"; wtag="cp312-abi3-musllinux_1_2_x86_64" ;; \
      arm64|arm64v8|aarch64) tag="linux_aarch64_musl"; wtag="cp312-abi3-musllinux_1_2_aarch64" ;; \
      armv7|arm/v7|armv7l|armhf) tag="linux_armv7l_musl"; wtag="cp312-abi3-musllinux_1_2_armv7l" ;; \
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
    mkdir -p /opt/unihome_native; \
    found=""; \
    for d in /ctx/custom_components/unihome/_native /ctx/_dist_native; do \
      if [ -f "${d}/${tag}.abi3.so" ]; then \
        cp -f "${d}/${tag}.abi3.so" "/opt/unihome_native/${tag}.abi3.so"; \
        chmod 755 "/opt/unihome_native/${tag}.abi3.so"; \
        found="${d}/${tag}.abi3.so"; \
        break; \
      fi; \
    done; \
    if [ -z "$found" ] && [ -d /ctx/dist/wheels ]; then \
      for whl in /ctx/dist/wheels/unihome_core-*-"${wtag}".whl; do \
        if [ -f "$whl" ]; then \
          /opt/unihome/bin/pip install --no-cache-dir --no-deps -- "$whl"; \
          found="$whl"; \
          break; \
        fi; \
      done; \
    fi; \
    if [ -z "$found" ]; then \
      url="$UNIHOME_CORE_WHEEL_URL"; \
      if [ -z "$url" ]; then \
        ver="$UNIHOME_CORE_VERSION"; \
        if [ -z "$ver" ] && [ -f /ctx/addon/config.yaml ]; then \
          ver="$(/opt/unihome/bin/python -c "import pathlib, re; m = re.search(r'(?m)^version:[ \t]*([^\s#]+)', pathlib.Path('/ctx/addon/config.yaml').read_text(encoding='utf-8')); print(m.group(1).strip(chr(34) + chr(39)) if m else '')")"; \
        fi; \
        if [ -n "$ver" ]; then \
          ver="${ver#v}"; \
          ver="${ver#V}"; \
          if ! printf '%s' "$ver" | grep -Eq '^[0-9]+(\.[0-9]+)*((a|b|rc|\.?dev|\.post)[0-9]+)?$'; then \
            echo "ERROR: Invalid UNIHOME_CORE_VERSION=${ver} (must be strict PEP 440)" >&2; \
            exit 1; \
          fi; \
          url="https://github.com/elvin-li/unihome/releases/download/v${ver}/unihome_core-${ver}-${wtag}.whl"; \
        fi; \
      fi; \
      if [ -n "$url" ]; then \
        whl_name="${url##*/}"; \
        if ! printf '%s' "$whl_name" | grep -Eq '^[A-Za-z0-9._-]+\.whl$'; then \
          echo "ERROR: Unsafe wheel filename: ${whl_name}" >&2; \
          exit 1; \
        fi; \
        dl_dir="$(mktemp -d)"; \
        whl_local="${dl_dir}/${whl_name}"; \
        _U="$url" _O="$whl_local" /opt/unihome/bin/python -c "import os, urllib.request; r = urllib.request.urlopen(os.environ['_U'], timeout=60); assert r.geturl().startswith('https://'), r.geturl(); open(os.environ['_O'], 'wb').write(r.read())"; \
        expected_sha="$(printf '%s' "$UNIHOME_CORE_WHEEL_SHA256" | tr '[:upper:]' '[:lower:]')"; \
        if [ -z "$expected_sha" ]; then \
          sums_url="${url%/*}/SHA256SUMS.txt"; \
          expected_sha="$(_U="$sums_url" _F="$whl_name" /opt/unihome/bin/python -c "import os, re, urllib.request; r = urllib.request.urlopen(os.environ['_U'], timeout=30); assert r.geturl().startswith('https://'), r.geturl(); pat = re.compile(r'^\s*([0-9a-fA-F]{64})\s+[*]?(?:.+/)?' + re.escape(os.environ['_F']) + r'\s*$'); hits = [m.group(1).lower() for line in r.read().decode('utf-8').splitlines() if (m := pat.match(line))]; print(hits[0] if hits else '')")"; \
        fi; \
        if [ -z "$expected_sha" ]; then \
          echo "ERROR: Missing SHA-256 checksum for ${whl_name}; pass UNIHOME_CORE_WHEEL_SHA256 or ensure SHA256SUMS.txt is published." >&2; \
          rm -rf "$dl_dir"; \
          exit 1; \
        fi; \
        printf '%s  %s\n' "$expected_sha" "$whl_local" | sha256sum -c -; \
        /opt/unihome/bin/pip install --no-cache-dir --no-deps -- "$whl_local"; \
        rm -rf "$dl_dir"; \
        found="$url"; \
      fi; \
    fi; \
    if [ -z "$found" ]; then \
      echo "ERROR: Missing unihome_core native kernel for ${tag}. Stage ${tag}.abi3.so in _dist_native/, stage a wheel in dist/wheels/, or pass --build-arg UNIHOME_CORE_VERSION=<ver>." >&2; \
      exit 1; \
    fi; \
    /opt/unihome/bin/python -c "from unihome.core.native import get_native_core; m = get_native_core(); assert m.BACKEND == 'rust-native-abi3'"

ENV PATH="/opt/unihome/bin:${PATH}"
COPY addon/run.sh /run.sh
RUN chmod +x /run.sh
CMD ["/run.sh"]
