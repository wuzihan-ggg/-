from browser_session import session

with session() as page:
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())

    def click(name):
        page.get_by_role("button", name=name, exact=True).first.click()

    def fits():
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), (
            page.locator("body").inner_text()[:100]
        )

    def form(title):
        page.get_by_label("故事点名称").fill(title)
        click("确认创建")
        page.get_by_role("heading", name=title, exact=True).wait_for()

    def create(label, title):
        page.get_by_role("button", name=label).first.click()
        form(title)

    page.goto("http://127.0.0.1:8000")
    page.get_by_placeholder("本机访问口令").fill("123456")
    click("进入工作台")
    page.get_by_placeholder("输入作品名称").fill("夜渡")
    click("创建作品")
    page.get_by_text("保存文风").wait_for()
    click("大纲")
    page.get_by_label("主线与全书走向").fill("找到丢失的船")
    page.get_by_label("世界观与各项设定").fill("夜里不可点灯")
    click("保存大纲")
    page.get_by_text("大纲已保存").wait_for()
    fits()
    click("模型设置")
    page.get_by_role("button", name="正文与重写").first.wait_for()
    fits()
    click("故事树")
    create("新建大故事", "归乡")
    create("创建分支", "风起")
    create("创建分支", "江中")
    click("返回故事树")
    create("新建大故事", "天明")
    click("返回故事树")
    create("在天明前插入日常", "饮茶")
    click("返回故事树")
    assert page.locator(".nodeText span").all_text_contents() == [
        "归乡",
        "风起",
        "江中",
        "饮茶",
        "天明",
    ]
    page.locator(".nodeText").filter(has_text="江中").click()
    page.get_by_role("button", name="进行创作").click()
    page.get_by_label("大概情节").fill("有人敲船舷")
    for k in ["人物", "环境", "装备", "技能", "功法", "特殊事物与备注"]:
        page.get_by_label(k, exact=True).fill("设定" + k)
    page.get_by_label("独立稿", exact=True).fill("我听见了。")
    fits()
    page.get_by_label("创作要求").fill("保留船上的声音")
    click("保存故事点")
    page.get_by_text("故事点已保存，章节未改动").wait_for()
    click("知道了")
    assert page.get_by_label("创作要求").input_value() == "保留船上的声音"
    received = []

    def model(route):
        received.append(route.request.post_data_json)
        route.fulfill(
            status=200,
            content_type="text/event-stream",
            body='event: delta\ndata: {"text":"第'
            + str(len(received))
            + '版"}\n\nevent: done\ndata: {"generation_id":"test"}\n\n',
        )

    page.route("**/tree/*/generate", model)
    for i, mode in enumerate(("起稿", "修改", "润色")):
        click(mode)
        preview = page.locator(".promptReview pre").inner_text()
        assert all(
            v in preview
            for v in (
                "夜里不可点灯",
                "找到丢失的船",
                "有人敲船舷",
                "设定装备",
                "设定功法",
            )
        )
        if i:
            assert "第" + str(i) + "版" in preview
        fits()
        click("确认生成")
        page.locator(".compare .candidate").get_by_text(
            "第" + str(i + 1) + "版"
        ).wait_for()
        assert page.get_by_label("独立稿", exact=True).input_value() == "我听见了。"
    click("采纳为独立稿")
    page.get_by_text("故事点已保存，章节未改动").wait_for()
    assert page.get_by_label("独立稿", exact=True).input_value() == "第3版"
    page.set_viewport_size({"width": 1366, "height": 900})
    click("知道了")
    fits()
    base = page.evaluate(
        "fetch('/api/projects').then(r=>r.json()).then(a=>'/api/projects/'+a[0].id)"
    )
    v = page.request.post(base + "/volumes", data={"title": "卷一"}).json()
    c = page.request.post(
        base + "/chapters",
        data={"volume_id": v["id"], "title": "夜航", "content": "原文"},
    ).json()
    click("选择目标章")
    page.get_by_label("目标章", exact=True).select_option(c["id"])
    click("追加到章末")
    page.get_by_text("已放入第 1 章「夜航」", exact=True).wait_for()
    assert (
        page.request.get("/api/chapters/" + c["id"]).json()["content"]
        == "原文\n\n第3版"
    )
    page.reload()
    page.locator(".nodeText").filter(has_text="江中").click()
    page.get_by_role("button", name="进行创作").click()
    assert page.get_by_label("独立稿", exact=True).input_value() == "第3版"
    assert not errors, errors
    print(
        "PASS: outline, models, tree, daily, three mock iterations, explicit adoption and placement"
    )
