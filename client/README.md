# JiETNG Python SDK

本仓库的 0.4.0 面向 [OAuth API v3](https://jietng.org/player/api)。旧版开发者令牌、按 LINE ID 查询和 `jietngClient` 系列接口已移除。升级时需要注册 OAuth 应用并让玩家授权。导入令牌仅供独立的成绩上传接口使用。

从项目根目录安装本地版本 `python -m pip install ./client`。应用的回调地址必须与开发者中心登记的一致。

```python
from jietng import OAuthClient

client = OAuthClient("https://endpoint.jietng.org", client_id, redirect_uri)
url, session["state"], session["verifier"] = client.authorize("profile records")
# 跳转到 url，将 state 和 verifier 保存在本次登录的私有会话中。
# 回调成功后，用返回的 code 和 state 换取令牌。
tokens = client.exchange(query["code"], query["state"], session.pop("state"), session.pop("verifier"))
records = client.request(tokens["access_token"], "me/records", params={"kind": "b50"})
```

`AsyncOAuthClient` 的参数相同。生成授权链接用同步方法 `authorize()`，其余方法使用 `await`。参见 [同步示例](examples/basic_sync.py) 和 [异步示例](examples/basic_async.py)。

- `request` 接受相对资源路径。查询参数用 `params`，JSON 用 `body`，上传识别图片用 `image` 传入字节。图片和 XML 返回字节，JSON 返回解析后的对象。
- `refresh(refresh_token)` 返回新的令牌组，请保存最新的刷新令牌。`revoke(token)` 撤销令牌。
- 状态不匹配或参数无效会抛出 `ValueError`。HTTP 错误会抛出 `httpx.HTTPStatusError`。请勿记录令牌、授权码或完整回调地址。
