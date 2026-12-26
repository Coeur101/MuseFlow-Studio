"""仅打包发布清单内的文件，不遍历运行目录。"""
from pathlib import Path
import re
import zipfile

root = Path(__file__).resolve().parent
files = set()
for pattern in (
    "README.md", ".gitignore", "requirements.txt", "launch.py", "start.bat", "start.sh",
    "package_release.py", "daily_report.py", "tests/*.py", "apps/api/*.py", "apps/api/LICENSE",
    "apps/api/version.json", "apps/api/admin.html", "apps/api/providers/*.py",
    "apps/api/extension/**/*", "apps/workflow/server.py", "apps/workflow/core/*.py", "apps/workflow/plugins/*.py",
    "apps/workflow/frontend/package*.json", "apps/workflow/frontend/tsconfig.json",
    "apps/workflow/frontend/vite.config.ts", "apps/workflow/frontend/index.html",
    "apps/workflow/frontend/src/**/*", "apps/workflow/web/dist/index.html",
    "apps/workflow/web/dist/assets/index-*.css", "apps/workflow/web/dist/assets/index-*.js"
):
    for file in root.glob(pattern):
        if not file.is_file():
            continue
        path = file.relative_to(root)
        if file.resolve() != file or set(path.parts) & {"data", "resources", "inputs", "outputs", "__pycache__", ".runtime"}:
            raise ValueError(path)
        if file.suffix.lower() not in {".js",".jsx",".py",".bat",".sh",".txt",".html",".json",".ts",".tsx",".css",".md",""}:
            raise ValueError(path)
        text = file.read_text(encoding="utf-8-sig")
        if re.search(r"\b(?:mf_|m2a_|sk-|AIza)[\w-]{23,}|[A-Z]:[\\/](?:coding|tiktok_fuke|Users[\\/]Administrator)[\\/]", text, re.I):
            raise ValueError(f"请检查敏感内容 {path}")
        files.add(path)
if not any(p.name.startswith("index-") and p.suffix==".js" for p in files):
    raise RuntimeError("请先构建工作台")
output = root/"MuseFlow-Studio.zip"
with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
    for path in sorted(files):
        archive.write(root/path, "MuseFlow-Studio/"+path.as_posix())
with zipfile.ZipFile(output) as archive:
    assert archive.testzip() is None
    print("发布包校验完成",len(archive.namelist()),"个文件",output.stat().st_size,"字节")

