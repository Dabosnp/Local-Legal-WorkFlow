"""Install or update our Open WebUI functions, active and global, at every container start.

Runs inside the open-webui container next to the server (see compose.yml). It uses Open WebUI's
own Python code, pinned with the image version: check it again when upgrading Open WebUI.
"""
import asyncio
import os
import sys
import time
import urllib.request
from pathlib import Path

FUNCTIONS_DIR = Path(__file__).parent / "functions"
BACKEND_DIR = Path("/app/backend")


def wait_for_server():
    """Wait until the server is up: by then the database exists and the secret key is set."""
    for _ in range(300):
        try:
            urllib.request.urlopen("http://localhost:8080/health", timeout=2)
            return
        except OSError:
            time.sleep(2)
    sys.exit("install_functions: Open WebUI did not start, functions not installed")


async def install(path):
    from open_webui.models.functions import FunctionForm, FunctionMeta, Functions
    from open_webui.models.users import Users
    from open_webui.utils.plugin import load_function_module_by_id

    function_id = path.stem
    content = path.read_text(encoding="utf-8")
    module, function_type, frontmatter, _ = await load_function_module_by_id(function_id, content)
    meta = {
        "description": frontmatter.get("description"),
        "manifest": frontmatter,
        # The chat shows the on/off switch only for filters marked like this.
        "toggle": function_type == "filter" and bool(getattr(module, "toggle", False)),
    }
    name = frontmatter.get("title", function_id)
    if await Functions.get_function_by_id(function_id) is None:
        admin = await Users.get_super_admin_user()
        form = FunctionForm(id=function_id, name=name, content=content, meta=FunctionMeta(**meta))
        await Functions.insert_new_function(admin.id if admin else "", function_type, form)
    await Functions.update_function_by_id(
        function_id,
        {"name": name, "content": content, "meta": meta, "is_active": True, "is_global": True},
    )
    print(f"install_functions: {function_id} installed, active and global", flush=True)


def main():
    wait_for_server()
    # The image defines the variable empty; start.sh fills it from this file only for the server.
    if not os.environ.get("WEBUI_SECRET_KEY"):
        os.environ["WEBUI_SECRET_KEY"] = (BACKEND_DIR / ".webui_secret_key").read_text().strip()
    sys.path.insert(0, str(BACKEND_DIR))
    for path in sorted(FUNCTIONS_DIR.glob("*.py")):
        try:
            asyncio.run(install(path))
        except Exception as error:  # One broken function must not block the others.
            print(f"install_functions: {path.stem} failed ({type(error).__name__}: {error})", flush=True)


if __name__ == "__main__":
    main()
