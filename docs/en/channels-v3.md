# JiETNG channel API v3

This interface connects trusted server-side gateways to the core. Keep `/internal/` private. Third-party apps should use [OAuth](./oauth-v3.md).

## Identity and requests

Verify the platform signature or login before reading the sender, conversation and mentions. Send POST requests under `/internal/v3/channels/{provider}` with the gateway's own `Authorization: Bearer <CHANNEL_KEY>` header. Each of `line`, `discord`, `qq` and `wechat` uses a different key. Keep keys on the server.

Use the verified sender ID as `subject`. The core looks up the account by platform and ID. A guest search leaves the account database unchanged. Link an existing account using a one-time code.

Send commands to `/commands`. Group and room requests also require a conversation ID.

```json
{"subject":"example-openid","scope":"user","operation":"command","text":"calc 100 10 20 30 5"}
```

## Responses

With HTTP 200, render the ordered messages in the returned language. An empty list needs no reply. Keep private links out of logs and group conversations.

With HTTP 202, send the same subject and returned job ID to `/result`. Poll while the result is pending, without resending the command. A result can be collected once. HTTP 410 indicates expiry, replay or a different sender. Wait up to 150 seconds. Drain outstanding requests before restarting the core.

Use `/access` for verified private conversations only. Do not cache temporary links. Send `/disconnect` when a player unfollows the bot. Their account and scores are retained.
