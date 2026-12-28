from getpass import getpass
from secrets import token_hex

import uvicorn

from app.main import ROOT, create_app

if __name__ == "__main__":
    path = ROOT / ".env"
    if not path.exists():
        pin = getpass("首次使用，请设置至少六位数字本机口令：")
        if not pin.isascii() or not pin.isdigit() or len(pin) < 6 or pin != getpass("再次输入："):
            raise SystemExit("口令无效或两次输入不一致")
        with path.open("x", encoding="utf8") as f:
            path.chmod(0o600)
            f.write(f"LOCAL_ACCESS_PIN={pin}\nJWT_SECRET={token_hex(32)}\n")
    uvicorn.run(create_app(), host="127.0.0.1", port=8000)
