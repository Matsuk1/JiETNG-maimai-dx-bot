# JiETNG Documentation

This directory contains the VitePress documentation site for JiETNG.

## Commands

```bash
cd docs
npm install
npm run docs:dev
npm run docs:build
npm run docs:preview
```

The production build is generated in:

```text
docs/.vitepress/dist/
```

## Site and API ownership

The core serves the login page, player dashboard, [guide](https://jietng.org/player/guide), bookmarklet and [API reference](https://jietng.org/player/api). The [privacy notice](https://jietng.org/player/privacy) is rendered by the core from languages/privacy.py. VitePress serves standalone documents such as the license page. See [site deployment](../deploy/SITE.md) for routing and build order.

- [OAuth v3](oauth-v3.md) covers external apps. Update the route definitions, [OpenAPI generator](../scripts/openapi_v3.py), generated [specification](../assets/openapi.json) and contract tests together.
- [Gateway protocol](channels-v3.md) covers internal services. Never expose gateway keys or internal routes to browsers.
- The only v1/v2 route still mounted is `POST /api/v2/import/records`. It accepts a personal upload token.
