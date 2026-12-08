# BingVBox Studio · AI 图书带货工作台

Web 前端（Vite）+ Python FastAPI 本地后端（`127.0.0.1:8765`）+ Tauri v2 桌面壳的一体化工作台。

---

## 1. 一键启动桌面版（无需安装 Rust，推荐）

直接双击根目录下的：

- [`启动新版工作台.bat`](./启动新版工作台.bat)（内部调用 [`launch_studio.ps1`](./launch_studio.ps1)）

启动流程：
1. 检测 `http://127.0.0.1:8765/api/health` 的工作台标识，若未运行则静默拉起 `backend/start_backend.py`。启动脚本优先使用 `BINGVBOX_PYTHON`，其次是项目的 `.venv\Scripts\python.exe`，最后使用本机 Python。
2. FastAPI 后端直接托管已构建的 `frontend/dist` 静态资源。
3. 以 Microsoft Edge App 模式（`msedge --app=http://127.0.0.1:8765 --window-size=1180,780`）打开无地址栏的独立桌面窗口。

> 后端日志输出到 `tmp/backend_stdout.log` 与 `tmp/backend_stderr.log`。

---

## 2. 开发模式（前后端热重载）

在干净的 Windows 源码目录里，可用 Python 3.13 单独安装后端依赖。锁定清单在本机的独立虚拟环境完成了全部后端回归。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-windows.lock.txt
```

**终端 1 — 启动 Python FastAPI 后端：**
```powershell
.\.venv\Scripts\python.exe backend\start_backend.py
```

**终端 2 — 启动前端开发服务器（默认 `http://localhost:5173`）：**
```powershell
npm run dev
```
> 若 `package.json` 位于 `frontend/` 目录，则先 `cd frontend` 再执行 `npm run dev`（构建静态包执行 `npm run build` 生成 `frontend/dist`）。

---

## 3. 打包 Tauri v2 原生桌面 `.exe`

Tauri 桌面壳位于 `src-tauri/`，启动时会自动检测并静默拉起 `backend/start_backend.py`（Windows 下无黑框 `CREATE_NO_WINDOW`），关闭窗口时自动回收后端子进程。

### 前置依赖（仅首次）
```powershell
winget install Rustlang.Rustup
```
安装完成后**重启终端**，确保 `cargo` 与 `rustc` 已加入 `PATH`（并确保已安装 Visual Studio C++ Build Tools）。

### 本地联调与打包
```powershell
# Tauri 开发模式（自动执行 beforeDevCommand 并加载 http://localhost:5173）
npx tauri dev

# 生产打包（自动执行 beforeBuildCommand，产出 .exe / MSI / NSIS 安装包）
npx tauri build
```
打包产物位于 `src-tauri\target\release\` 与 `src-tauri\target\release\bundle\`。

---

## 4. 关键文件一览

| 文件 | 说明 |
| --- | --- |
| `启动新版工作台.bat` / `launch_studio.ps1` | Windows 一键启动脚本（后端自启 + Edge App 窗口） |
| `src-tauri/Cargo.toml` | Tauri v2 Rust 工程配置（`bingvbox-studio`） |
| `src-tauri/tauri.conf.json` | 窗口尺寸（1180×760）、构建命令与前端产物配置 |
| `src-tauri/src/main.rs` | 自动检测/静默启动 FastAPI 后端并在退出时清理进程 |
| `src-tauri/build.rs` | Tauri v2 构建脚本 |
