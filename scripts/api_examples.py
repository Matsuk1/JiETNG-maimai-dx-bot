"""Illustrative payloads and public response fields for the JiETNG v3 reference."""

PROFILE_ID = "00000000-0000-4000-8000-000000000002"
PROFILE = dict(
    id=PROFILE_ID,
    label="Main",
    region="jp",
    name="Player",
    rating=14200,
    updated="2026-01-10 12:00:00",
    syncable=True,
    bound=True,
)
SONG = dict(id="000008", title="True Love Song", artist="Kai", type="std", bpm=150)
RECORD = dict(
    song_id=SONG["id"],
    name=SONG["title"],
    type="std",
    difficulty="master",
    score="100.5000%",
    internalLevelValue=12.4,
    ra=279,
    dx_star=3,
    dx_score="1234 / 1350",
)
FRIEND = dict(key="example_friend_key", name="Player B", rating=13000)
BASE64 = dict(
    success=True,
    format="base64",
    image="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
)
IMPORT = dict(
    profile=dict(name="Player", rating=14200),
    records=dict(best=[dict(title=SONG["title"], type="std", difficulty="master", achievement=100.5)]),
)
VOTE = dict(notice_id="example_notice_id", vote="support")
PAGE = dict(profile_id=PROFILE_ID, offset=0, limit=100, total=1)
SCORES = dict(**PAGE, kind="b50", groups=[1, 0], records=[RECORD])

# Query examples are already encoded. Never include real credentials, user IDs or live results.
# Each variant carries its own response, so formats and conditional fields stay together.
EXAMPLES = {
    "me": [("", dict(sub="00000000-0000-4000-8000-000000000001", profile=PROFILE))],
    "me/history": [("", dict(profile_id=PROFILE_ID, history=[dict(day="2026-01-10", rating=14200)]))],
    "me/records": [("kind=b50&limit=1", dict(SCORES, limit=1))],
    "me/export": [
        ("format=json", dict(profile=PROFILE, version="jp", records=dict(best=[RECORD], recent=[])))
    ],
    "me/import": [("", dict(version="jp", best_count=1, recent_count=0))],
    "me/sync": [("", dict(success=True))],
    "me/image": [("kind=b50&format=png", None), ("kind=b50&format=base64", BASE64)],
    "songs": [("q=True%20Love%20Song", dict(**PAGE, songs=[SONG]))],
    "songs/{song_id}/charts": [
        (
            "",
            dict(
                song=dict(SONG, sheets=[dict(difficulty="master", level="12+", internalLevelValue=12.4)]),
                noteshub=[dict(id=SONG["id"], title=SONG["title"], charts=[
                    dict(difficulty="MASTER", level="12+", constant=12.4),
                ])],
            ),
        )
    ],
    "me/progress": [
        (
            "level=13%2B&rank=sss",
            dict(
                **PAGE,
                stats=dict(total=1, achieved=1, unachieved=0, unplayed=0),
                entries=[
                    dict(
                        song_id="010001",
                        title="Example",
                        difficulty="master",
                        level="13+",
                        achieved=True,
                        achievement_rate=100.21,
                    )
                ],
            ),
        )
    ],
    "me/friends": [
        ("", dict(**PAGE, timestamp=1768046400, friends=[FRIEND])),
        ("key=example_friend_key&kind=b50", dict(SCORES, friend=FRIEND, timestamp=1768046400)),
    ],
    "calculate": [
        ("constant=13.7", dict(type="rating", level=13.7, items=[[97.0, 265]])),
        (
            "notes=321%2045%2067%208%2012",
            dict(
                type="calculation",
                items=[
                    dict(
                        notes=dict(tap=321, hold=45, slide=67, touch=8, **{"break": 12}),
                        scores={"tap_great": 0.0294118, "tap_good": 0.0735294, "tap_miss": 0.1470588},
                    )
                ],
            ),
        ),
    ],
    "ranking": [
        (
            "region=jp",
            dict(
                type="ranking",
                region="jp",
                leaders=[dict(name="Player", rank=1, rating=14200, is_user=True)],
                nearby=[],
            ),
        )
    ],
    "recognition": [
        (
            "mode=ocr&format=json",
            dict(
                type="recognition",
                items=[
                    dict(
                        parsed=dict(title=SONG["title"], achievement=100.5),
                        validation=dict(song_id="000008", difficulty="master"),
                    )
                ],
                needs_correction=False,
            ),
        ),
        ("mode=title", dict(title=SONG["title"])),
    ],
    "notices": [
        (
            "limit=1",
            dict(PAGE, limit=1, notices=[dict(id=VOTE["notice_id"], content="Example", voting_enabled=True)]),
        )
    ],
    "notices/vote": [("", dict(success=True))],
}
NOTES = {
    "me": "sub 是统一账号 UUID，profile.id 是档案 ID。请按 sub 识别玩家。",
    "me/history": "history 按日期升序排列，最多返回 365 个有记录的日期。缺失日期不补零。",
    "me/records": "groups 是分页前两组的条数。score 包含百分号，ra 是单曲 Rating。下架曲或无法区分左右谱面的成绩，其 song_id 为 null。",
    "me/export": "JSON 的 records.best 和 records.recent 分别为最佳和最近成绩。format=xml 直接返回 XML。",
    "me/import": "仅导入模式可用。提交会替换数据，请先备份。records 至少包含 best 或 recent 一组，每组 1–20000 条。",
    "me/sync": "省略 song_id 同步全部成绩，指定时只更新单曲。成功后重新查询成绩。",
    "me/image": "PNG 返回图片字节。Base64 返回 JSON，请解码 image 字段。",
    "songs": "songs[].id 与 NotesHub 一致，按字符串原样传入。可用 q 精确查找，例如 000008 或 111355_L。下架曲不在列表中。图片格式要求 random=1 或仅按版本查询。",
    "songs/{song_id}/charts": "保留曲目 ID 的前导零。noteshub 为 null 表示数据源不可用，空数组表示没有唯一匹配。",
    "me/progress": "level 与 plate 二选一。stats 为筛选前统计，entries 为当前页。图片格式还需 profile。",
    "me/friends": "用 friends[].key 获取好友成绩。timestamp 是缓存时间，单位为 Unix 秒。",
    "calculate": "song_id、constant、notes 三选一。定数返回 [达成率, Rating]，其余返回判定分值。",
    "ranking": "leaders 为榜首玩家，nearby 为当前玩家附近的排名。is_user 标记本人。",
    "recognition": "上传 image 文件。needs_correction 表示需要校正。title 只返回曲名，crop 返回图片，ai 还需 recognition.ai。",
    "notices": "仅 voting_enabled 为 true 时可以使用该公告的 id 投票。",
    "notices/vote": "用公告列表中的 id 替换 notice_id。support 表示支持，oppose 表示反对。",
}


def obj(**fields):
    return {
        "type": "object",
        "properties": {k: {"type": v} if isinstance(v, (str, list)) else v for k, v in fields.items()},
    }


def array(item):
    return {"type": "array", "items": item}


def ref(name):
    return {"$ref": "#/components/schemas/" + name}


def page(**fields):
    return obj(profile_id="string", total="integer", offset="integer", limit="integer", **fields)


def schemas():
    text = ["string", "null"]
    numeric = ["integer", "string", "null"]
    record = obj(
        song_id=text,
        name="string",
        type=text,
        difficulty=text,
        score=text,
        ra=numeric,
        internalLevelValue=["number", "string", "null"],
        dx_score=text,
        dx_star=numeric,
        new_song=["boolean", "null"],
        score_icon=text,
        combo_icon=text,
        sync_icon=text,
        cover_name=text,
        version=text,
    )
    song = obj(
        id="string",
        title="string",
        artist=text,
        type="string",
        version=text,
        bpm=["number", "string", "null"],
        category=text,
        cover_name=text,
        sheets=array({"type": "object"}),
        matches=array({"type": "object"}),
    )
    profile = obj(
        id="string",
        label="string",
        region="string",
        name="string",
        rating=numeric,
        updated=text,
        syncable="boolean",
        bound="boolean",
    )
    friend = obj(
        key="string",
        name=text,
        rating=numeric,
        icon_url=text,
        course_rank_url=text,
        class_rank_url=text,
        nameplate_url=text,
        trophy_content=text,
        trophy_url=text,
    )
    return dict(
        Profile=profile,
        Song=song,
        Record=record,
        Friend=friend,
        Scores=page(kind="string", groups=array({"type": "integer"}), records=array(ref("Record"))),
        PlayerRank=obj(rank="integer", name="string", rating=numeric, is_user="boolean"),
        EncodedImage=obj(
            success="boolean",
            format={"const": "base64"},
            image={"type": "string", "contentEncoding": "base64"},
        ),
        Error=obj(error="string", message="string"),
    )


def responses():
    scores = ref("Scores")
    ranking = array(ref("PlayerRank"))
    return {
        "me": obj(sub="string", profile=ref("Profile")),
        "me/history": obj(profile_id="string", history=array(obj(day="string", rating="integer"))),
        "me/records": scores,
        "me/export": obj(
            profile=ref("Profile"),
            version="string",
            records=obj(best=array(ref("Record")), recent=array(ref("Record"))),
        ),
        "me/import": obj(best_count="integer", recent_count="integer", version="string"),
        "me/sync": obj(success="boolean"),
        "me/image": ref("EncodedImage"),
        "songs": page(songs=array(ref("Song"))),
        "songs/{song_id}/charts": obj(
            song=ref("Song"), noteshub={"type": ["array", "null"], "items": {"type": "object"}}
        ),
        "me/progress": page(
            stats=obj(total="integer", achieved="integer", unachieved="integer", unplayed="integer"),
            entries=array(
                obj(
                    song_id=["string", "null"],
                    title="string",
                    difficulty="string",
                    level="string",
                    achieved="boolean",
                    achievement_rate="number",
                )
            ),
        ),
        "me/friends": {
            "anyOf": [
                page(friends=array(ref("Friend")), timestamp="number"),
                {"allOf": [scores, obj(friend=ref("Friend"), timestamp="number")]},
            ]
        },
        "calculate": {
            "anyOf": [
                obj(type={"const": "rating"}, level="number", items=array(array({"type": "number"}))),
                obj(
                    type={"const": "calculation"},
                    items=array(
                        obj(
                            notes="object",
                            scores="object",
                            difficulty=["string", "null"],
                            level=["string", "null"],
                        )
                    ),
                ),
            ]
        },
        "ranking": obj(region="string", leaders=ranking, nearby=ranking),
        "recognition": {
            "anyOf": [
                obj(title=["string", "null"]),
                obj(
                    type="string",
                    items=array(obj(parsed="object", raw_parsed="object", validation="object")),
                    needs_correction="boolean",
                ),
            ]
        },
        "notices": page(
            notices=array(obj(id="string", content=["string", "object"], voting_enabled="boolean"))
        ),
        "notices/vote": obj(success="boolean"),
    }


ERRORS = {
    400: "invalid_request",
    401: "invalid_token",
    403: "insufficient_scope",
    429: "rate_limited",
    413: "payload_too_large",
    422: "recognition_failed",
}


def enrich(spec):
    spec["components"]["schemas"] = schemas()
    models = responses()
    for name, examples in EXAMPLES.items():
        path = "/api/v3/" + name
        operation = next(iter(spec["paths"][path].values()))
        operation["x-usage"] = NOTES[name]
        operation["x-requests"] = []
        success = operation["responses"]["200"]["content"]
        media = success["application/json"]
        model = models[name]
        if "image/png" in success and name != "me/image":
            model = {"anyOf": [model, ref("EncodedImage")]}
        media["schema"] = model
        media["examples"] = {}
        for index, (query, result) in enumerate(examples):
            url = path.replace("{song_id}", "000008") + ("?" + query if query else "")
            item = dict(url=url)
            if result is not None:
                key = "example" + str(index + 1)
                media["examples"][key] = {"value": result}
                item["response"] = key
            operation["x-requests"].append(item)
        codes = [400, 401, 403, 429]
        if name == "recognition":
            codes.extend((413, 422))
        for status in codes:
            error = ERRORS[status]
            response = operation["responses"].setdefault(str(status), {"description": error})
            response["content"] = {"application/json": {"schema": ref("Error"), "example": {"error": error}}}
        if name in ("me/import", "notices/vote", "recognition"):
            body = operation["requestBody"]["content"]["application/json"]
            body["example"] = {
                "me/import": IMPORT,
                "notices/vote": VOTE,
                "recognition": dict(correction="True Love Song\n100.5000%\n" + "100/0/0/0/0\n" * 5),
            }[name]
            if name == "me/import":
                props = body["schema"]["properties"]
                props["profile"].update(
                    obj(
                        name={"type": "string", "minLength": 1, "maxLength": 80}, rating=["integer", "string"]
                    )
                )
                for group in props["records"]["properties"].values():
                    group["items"] = obj(
                        title="string",
                        name="string",
                        achievement=["string", "number"],
                        score=["string", "number"],
                        type="string",
                        difficulty="string",
                        dx_score=["string", "integer"],
                    )
                    group["items"]["allOf"] = [
                        {"anyOf": [{"required": [field]} for field in pair]}
                        for pair in (("title", "name"), ("achievement", "score"))
                    ]
    return spec
