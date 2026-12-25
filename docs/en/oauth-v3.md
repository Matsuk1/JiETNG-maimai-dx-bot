# JiETNG Player API v3

<a href="/player/developer" target="_self">Describe your project and apply for developer access</a> and wait for approval. Register your app and save the client ID. The redirect URI must exactly match the registered HTTPS URL. Omit query strings, fragments and wildcards. Local development on localhost also supports HTTP.

Read-only apps do not require manual review. For `notices.vote`, `sync` or `records.write`, <a href="/player/developer" target="_self">request write access</a> and describe your use case. Each scope is reviewed separately per app. Players must still authorize access.

## Request access

1. Read the endpoint URLs from `https://endpoint.jietng.org/.well-known/oauth-authorization-server`.
2. Generate fresh random values for `state` and the PKCE `code_verifier`. Store both in the user's private session. Open `https://jietng.org/oauth/authorize` in a browser with `response_type=code`, `client_id`, `redirect_uri`, space-separated `scope`, `state`, `code_challenge` and `code_challenge_method=S256`.
3. Verify the returned state before processing the callback. Stop on `error=access_denied`. Each authorization code expires after 90 seconds and can be used once.

## Exchange, refresh and revoke

Send these requests to `https://endpoint.jietng.org`. Use form encoding for token requests.

- Submit `grant_type=authorization_code`, `client_id`, `redirect_uri`, `code` and `code_verifier` to `POST /oauth/token`.
- Send `Authorization: Bearer <access_token>` on resource requests. Access tokens last up to one hour.
- To refresh, submit `grant_type=refresh_token`, `client_id` and `refresh_token` to the same token endpoint. Replace both tokens together. Serialize refreshes because reusing a spent refresh token revokes the grant. A grant lasts up to 30 days.
- Submit `client_id` and the current `token` to `POST /oauth/revoke` to disconnect. Players can also revoke access in their account.

## Work with scores

The <a href="/player/api" target="_self">API reference</a> lists the scopes and parameters for each route. For example, request `records` to read `GET /api/v3/me/records?kind=b50`. Personal Import Tokens only work with `POST /api/v2/import/records`. Apps need `records.write` to submit JSON to `POST /api/v3/me/import`. This replaces player details and best scores for accounts in import mode.

Use friends for game friends and recognition for screenshot uploads. AI recognition additionally needs recognition.ai. The catalog scope includes announcements. Chat controls are private to messaging gateways.

## Score groups and filters

Use `kind` to select a group such as `b50` for your records, a score image or a friend's scores. For friends, include the `key` from the friends list. Pass `options` once as a single string of up to 256 characters. Separate flags and values with spaces. Filters apply together. Omit `options` for `best` and `recent`.

For example, `-diff master -lv 13+ -page 2` selects the second page of MASTER 13+ scores. Encode spaces as `%20` and literal plus signs as `%2B`. The OpenAPI fields `x-score-options` and `x-score-kinds` list the syntax and aliases.

```http
GET /api/v3/me/records?kind=b50&options=-diff%20master%20-lv%2013%2B%20-page%202
```
