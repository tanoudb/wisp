# Wisp sur un serveur Linux (x86-64 ou arm64). Guide : docs/serveur.md.
#
#   docker build -t wisp .
#   docker run --rm --shm-size=1g -v "$PWD/sortie:/opt/wisp/outputs" wisp "titre et prix de chaque livre" \
#       https://books.toscrape.com/ --oui --autorisation "<en vertu de quoi>" --pages-max 1
#
# Navigateur : Google Chrome n'existe pas pour Linux arm64, et le moteur `navigateur` demande `channel: chrome`. L'image
# embarque donc le Chromium que Patchright installe (`patchright install chromium`), et Wisp le prend de lui-même quand
# Chrome est absent (`wisp.moteur.canal_disponible`), en le disant au rapport. Un navigateur avec interface (méthode M8,
# identités) tourne sur un écran virtuel : le point d'entrée est `tini -- xvfb-run … wisp`.
#
# Taille visée : moins de 1,5 Go (Python slim, Chromium et sa coquille sans interface, bibliothèques système du
# navigateur, dépendances Python). Le moteur `http` seul n'en a pas besoin ; une image sans navigateur serait trois fois
# plus petite. À mesurer avec `docker image ls wisp` : le chiffre réel va dans docs/serveur.md.

FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=0 \
    UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/navigateurs \
    PATH=/opt/wisp/.venv/bin:$PATH

# tini (processus 1 : sans lui, `xvfb-run` attend pour toujours le signal d'Xvfb et Python ne démarre jamais),
# l'écran virtuel (Xvfb, xauth pour `xvfb-run`), puis un utilisateur sans droits.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tini xvfb xauth \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 wisp

WORKDIR /opt/wisp

# 1. Les dépendances Python seules : cette couche ne change que si pyproject.toml ou uv.lock changent.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# 2. Le Chromium de Patchright et ses bibliothèques système (dans un dossier lisible par l'utilisateur non root).
# `--no-shell` : pas de « headless shell » en double (Wisp lance le Chromium complet, même sans interface).
RUN patchright install --with-deps --no-shell chromium \
    && rm -rf /var/lib/apt/lists/* /root/.cache

# 3. Wisp lui-même, installé depuis le dépôt en mode éditable : il lit ses seuils de qualité (docs/essais/) et écrit
#    outputs/ à côté de src/, comme décrit dans le README.
COPY . /opt/wisp
RUN uv sync --frozen --no-dev \
    && mkdir -p /opt/wisp/outputs \
    && chown -R wisp:wisp /opt/wisp/outputs

USER wisp
VOLUME ["/opt/wisp/outputs"]
ENTRYPOINT ["tini", "--", "xvfb-run", "-a", "--server-args=-screen 0 1920x1080x24", "wisp"]
CMD ["--help"]
