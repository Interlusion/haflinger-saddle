# The image the JavaScript check runs (scripts/check-js.sh): Node, with prettier and eslint as
# package-lock.json pins them; a Dockerfile, so Dependabot keeps Node's pin current, and the
# packages beside it.
FROM node:26.15.0-alpine@sha256:86e5f875d14818ce8131f24a3e8936c20694140045b8f03b645e60534852424e
WORKDIR /tools
COPY package.json package-lock.json eslint.config.mjs ./
RUN npm ci --ignore-scripts --no-audit --no-fund && npm cache clean --force
ENV PATH=/tools/node_modules/.bin:$PATH
WORKDIR /repo
