# The image the JavaScript check runs (scripts/check-js.sh): Node, with prettier and eslint as
# package-lock.json pins them; a Dockerfile, so Dependabot keeps Node's pin current, and the
# packages beside it.
FROM node:26.15.1-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33
WORKDIR /tools
COPY package.json package-lock.json eslint.config.mjs ./
RUN npm ci --ignore-scripts --no-audit --no-fund && npm cache clean --force
ENV PATH=/tools/node_modules/.bin:$PATH
WORKDIR /repo
