"""Readable JSON for public API documents and their download links."""

import json

from flask import Response, request


def json_document(data, filename):
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    response = Response(content.encode("utf-8"), content_type="application/json; charset=utf-8")
    if request.args.get("download") == "1":
        response.headers.set("Content-Disposition", "attachment", filename=filename)
    return response


def pretty(data):
    return json.dumps(data, ensure_ascii=False, indent=2)


def samples(origin, method, endpoint):
    """Build copyable examples with the API origin for this deployment."""
    media = endpoint["responses"]["200"]["content"]["application/json"]
    for item in endpoint["x-requests"]:
        lines = [f"curl -sS '{origin}{item['url']}'", '  -H "Authorization: Bearer $ACCESS_TOKEN"']
        if method == "post":
            body = endpoint.get("requestBody", {}).get("content", {})
            if not body:
                lines.append("  -X POST")
            elif "multipart/form-data" in body:
                lines.append("  -F 'image=@score.png'")
            else:
                payload = json.dumps(body["application/json"]["example"], ensure_ascii=False)
                lines.extend(["  -H 'Content-Type: application/json'", f"  --data '{payload}'"])
        if "response" in item:
            response = pretty(media["examples"][item["response"]]["value"])
        else:
            lines.append("  -o scores.png")
            response = None
        yield " \\\n".join(lines), response


def oauth_examples(web, api):
    return dict(
        start='''import base64, hashlib, os, secrets
from urllib.parse import urlencode, urlsplit, parse_qs

client = os.environ["CLIENT_ID"]
redirect = os.environ["REDIRECT_URI"]
state = secrets.token_urlsafe(24)
verifier = secrets.token_urlsafe(64)
digest = hashlib.sha256(verifier.encode("ascii")).digest()
challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
params = dict(response_type="code", client_id=client,
    redirect_uri=redirect, scope="records", state=state,
    code_challenge=challenge, code_challenge_method="S256")
print("'''
        + web
        + '''/oauth/authorize?" + urlencode(params))''',
        callback='''query = parse_qs(urlsplit(callback_url).query)
if query.get("state") != [state]:
    raise ValueError("Invalid state")
if "error" in query or len(query.get("code", [])) != 1:
    raise ValueError("Authorization failed")
code = query["code"][0]''',
        token=f"""curl -sS '{api}/oauth/token' \\
  -d grant_type=authorization_code \\
  --data-urlencode "client_id=$CLIENT_ID" \\
  --data-urlencode "redirect_uri=$REDIRECT_URI" \\
  --data-urlencode "code=$CODE" \\
  --data-urlencode "code_verifier=$CODE_VERIFIER" """.strip(),
        response=pretty(
            dict(
                token_type="Bearer",
                access_token="<access_token>",
                expires_in=3600,
                refresh_token="<refresh_token>",
                scope="records",
            )
        ),
        records=f"""curl -sS '{api}/api/v3/me/records?kind=b50&limit=1' \\
  -H "Authorization: Bearer $ACCESS_TOKEN" """.strip(),
        refresh=f"""curl -sS '{api}/oauth/token' \\
  -d grant_type=refresh_token \\
  --data-urlencode "client_id=$CLIENT_ID" \\
  --data-urlencode "refresh_token=$REFRESH_TOKEN" """.strip(),
        revoke=f"""curl -sS '{api}/oauth/revoke' \\
  --data-urlencode "client_id=$CLIENT_ID" \\
  --data-urlencode "token=$REFRESH_TOKEN" """.strip(),
    )
