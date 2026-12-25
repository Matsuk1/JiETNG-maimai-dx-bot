# JiETNG

[简体中文](README.md) · [English](README_EN.md) · [日本語](README_JP.md)

JiETNG manages JP and INTL scores, friends, image generation, screenshot recognition and data transfers. The web app and messaging gateways share one account UUID and score history.

[Player portal](https://jietng.org) · [Guide](https://jietng.org/player/guide) · [API reference](https://jietng.org/player/api) · [Dashboard](https://dashboard.jietng.org)

## Deployment and development

- Follow the [platform deployment guide](deploy/PLATFORM.md) for MySQL, catalog snapshots, secrets and containers. Back up existing accounts and files before migration.
- Run the [core](modules/README.md) and [gateways](docs/en/channels-v3.md) separately. Configure LINE, [Discord](discord_bot/README.md), [QQ](deploy/QQ.md) and WeChat as needed. Keep internal routes private. See [site routing](deploy/SITE.md).
- External apps use [OAuth v3](docs/en/oauth-v3.md) with PKCE. See the [Python SDK](client/README.md). Personal import tokens are for uploads only.
- Test with `modules.application.create_app()`. Importing `main` starts services. Run `ruff check .` and `python -m pytest tests -q`. Integration tests require an isolated `JIETNG_TEST_MYSQL_SOCKET`. Set `JIETNG_RENDER_TESTS=1` to include Chromium.

## Contributing

Contributions are welcome! Please submit Issues and Pull Requests.

### Development Workflow

1. Fork this repository
2. Create feature branch: `git checkout -b feature/your-feature`
3. Commit changes: `git commit -am 'Add some feature'`
4. Push branch: `git push origin feature/your-feature`
5. Submit Pull Request

### Code Standards

- Follow PEP 8 coding standards
- Add type annotations
- Write docstrings
- Run tests before submission (if available)

---

## License

**Copyright © 2025 - 2026 Matsuki. All Rights Reserved.**

This software is proprietary. Copying, modification, distribution, or use of this software is strictly prohibited without express written permission from the copyright holder.

See [LICENSE](LICENSE) for details.

---

## Acknowledgments

- [LINE Messaging API](https://developers.line.biz/) - Messaging platform
- [Maimai DX](https://maimai.sega.jp/) - Original game by SEGA
- [DXRating](https://github.com/gekichumai/dxrating) - Song data source
- [arcade-songs](https://arcade-songs.zetaraku.dev) - Arcade game song database
- All contributors and users

---

## Contact

- **Repository**: https://github.com/Matsuk1/JiETNG
- **Issues**: https://github.com/Matsuk1/JiETNG/issues
- **LINE Bot**: [@299bylay](https://line.me/R/ti/p/@299bylay)

---

<div align="center">

**If you find this project helpful, please give it a star!**

Made by [Matsuk1](https://github.com/Matsuk1)

</div>
