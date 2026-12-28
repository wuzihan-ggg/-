from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import Popen
import time, secrets, socket

with socket.socket() as probe:
    probe.bind(("127.0.0.1", 8000))
from playwright.sync_api import sync_playwright

with TemporaryDirectory() as td, sync_playwright() as p:
    root = Path(td)
    (root / ".env").write_text(
        "LOCAL_ACCESS_PIN=123456\nJWT_SECRET=" + secrets.token_hex(32)
    )
    (root / "frontend").symlink_to(Path.cwd() / "frontend")
    proc = Popen(
        [
            ".venv/bin/python",
            "-c",
            f'from backend.app.main import create_app;from pathlib import Path; import uvicorn;uvicorn.run(create_app(Path("{td}")),host="127.0.0.1",port=8000,log_level="error")',
        ]
    )
    try:
        b = p.chromium.launch(
            executable_path="/usr/bin/chromium", args=["--no-sandbox"]
        )
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError("test server exited")
            try:
                with socket.create_connection(("127.0.0.1", 8000), timeout=0.1):
                    break
            except OSError:
                time.sleep(0.1)
        page = b.new_page(viewport={"width": 375, "height": 812})
        page.set_default_timeout(7000)
        page.on("pageerror", lambda e: print(e))
        page.goto("http://127.0.0.1:8000")
        page.locator("input").fill("123456")
        page.get_by_text("进入工作台").click()
        page.get_by_placeholder("输入作品名称").fill("青灯")
        page.get_by_text("个人文风锚定样本").first.click()
        page.locator("article textarea").fill("松枝折了。")
        page.get_by_text("创建作品").click()
        page.get_by_text("保存文风").wait_for()
        assert page.evaluate("document.body.scrollWidth<=innerWidth")

        page.on("dialog", lambda d: d.accept())

        def click(label):
            page.get_by_text(label, exact=True).first.click()

        click("进入创作")

        def add(label, title):
            click(label)
            page.locator(".shade textarea").first.fill(title)
            page.locator(".shade button.primary").click()
            page.locator(".shade").wait_for(state="hidden")

        add("＋ 卷", "卷一")
        add("＋ 章", "章一")
        add("＋ 场景", "茶楼")
        page.get_by_placeholder("从矛盾开始，写下最后一个节拍…").fill("茶凉了")
        click("保存场景")
        click("预览扩写")
        page.get_by_text("上下文透视镜").wait_for()
        click("审稿")
        page.locator(".manuscript").fill("陈砚收起铜钥匙。")
        click("保存正文")
        page.get_by_text("正文已保存").wait_for()
        print("mobile", page.evaluate("document.body.scrollWidth"))
        page.set_viewport_size({"width": 1366, "height": 900})
        click("缓存到手机")
        page.get_by_text("已缓存最近打开的章节细纲和设定").wait_for()
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        page.reload()
        click("进入创作")
        click("审稿")
        assert page.locator(".manuscript").input_value() == "陈砚收起铜钥匙。"
        page.context.set_offline(True)
        page.reload()
        click("打开个人设备离线副本")
        page.get_by_placeholder("记下刚想到的画面…").fill("灵感甲")
        click("保存灵感")
        page.get_by_text("已保存到本机").wait_for()
        page.context.set_offline(False)
        page.reload()
        click("进入创作")
        page.wait_for_timeout(2000)
        assert 1 == page.evaluate(
            "fetch('/api/projects').then(r=>r.json()).then(a=>fetch('/api/sparks?project_id='+a[0].id)).then(r=>r.json()).then(a=>a.length)"
        )
        print("PASS: create, save, preview, offline, sync")
    except Exception:
        print(page.locator("body").inner_text()[:500])
        raise
    finally:
        proc.terminate()
        proc.wait()
