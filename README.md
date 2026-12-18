# LibreTV 飞牛 FPK 自动构建

上游 [LibreSpark/LibreTV](https://github.com/LibreSpark/LibreTV) 发布新版本时，由 **GitHub Actions 免费云端编译**，
自动产出可直接在飞牛应用中心手动安装的 `libretv-<版本>-all.fpk`。

本仓库只存放三样东西：**改造补丁**、**FPK 应用包骨架**、**构建流水线**，不含上游源码。

---

## 一、为什么必须自己编译

Next.js 的 `basePath`（统一网关 `/app/libretv`）是**构建期**注入产物里的，官方 Release 里的
`standalone.tar.gz` 无法直接加子路径；本项目还带有一批稳定性修复补丁，也必须在源码层应用。
因此流程固定为：**拉上游源码 → 重放补丁 → `npm run build` → 组装 standalone → 打 fpk**。

---

## 二、免费额度够不够

| 平台 | 免费额度 | 适配度 |
|---|---|---|
| **GitHub Actions（本方案）** | **公开仓库完全免费、不限时长**；私有仓库 2000 分钟/月 | 单次构建约 4–6 分钟，私有仓库每天构建一次约 180 分钟/月，够用 |
| Cloudflare Workers Builds | 免费版每次构建上限 20 分钟 | Next.js 构建可行，但不出成品 `.fpk` 附件，需另找存储 |
| Gitee Go | 有免费额度，镜像/runner 受限 | 需自行配置 Node 22 + Python，维护成本高 |
| 阿里云效 / 腾讯 CODING | 有免费额度 | 同上，且产物发布链路要自建 |

> 结论：**把本仓库设为 Public，GitHub Actions 就完全免费且不限分钟**，这是最省心的组合。

---

## 三、部署与迁移

本仓库已创建并跑通一次云端构建：[Lee-CodePorter/LibreTV-Fpk](https://github.com/Lee-CodePorter/LibreTV-Fpk)，
首个产物为 `fpk-v2.24.3`，可直接在 Releases 里下载安装包。

若需要换到自己的账号、或重建一份副本，按下面步骤操作：

1. 在 GitHub 新建一个仓库（**建议 Public**，Actions 免费无限）。
2. 把本目录内容推上去：

   ```bash
   cd libretv-fpk-ci
   git init -b main
   git add -A
   git commit -m "feat: LibreTV fpk 自动构建流水线"
   git remote add origin https://github.com/<你的账号>/libretv-fpk.git
   git push -u origin main
   ```

3. 仓库 **Settings → Actions → General** 确认允许 Actions（默认已开启）；
   下方 **Workflow permissions** 选 **Read and write permissions**（发布 Release 需要）。
4. 首次构建：**Actions → Build LibreTV FPK → Run workflow**。
   第一次会把当前上游最新版本构建一遍，产物出现在仓库 **Releases**（tag 形如 `fpk-v2.24.3`）。

之后每天 UTC 03:17（北京时间 11:17）自动检查上游新版本；有新版且补丁指纹变化时才会重新构建，
不会重复消耗额度。

---

## 四、触发方式与参数

| 触发 | 说明 |
|---|---|
| `schedule` | 每天定时检查上游最新 Release，已构建过的版本直接跳过 |
| `workflow_dispatch` | 手动触发；可填 `upstream_tag`（如 `v2.24.4`）指定版本，勾选 `force` 强制重建 |
| `repository_dispatch` | 可选。上游仓库加 Webhook 指向本仓库 `/dispatches`，`event_type=upstream-release`，可做到发布即构建 |

不想点网页时，用自带脚本做完同样的事（需要 `GITHUB_TOKEN` 环境变量，classic PAT 勾 `repo` 即可）：

```bash
export GITHUB_TOKEN=ghp_xxx
python3 scripts/bootstrap-repo.py --repo <owner>/<repo> --init            # 设 Actions 写权限并列出工作流
python3 scripts/bootstrap-repo.py --repo <owner>/<repo> --dispatch        # 触发一次构建
python3 scripts/bootstrap-repo.py --repo <owner>/<repo> --status --wait   # 等构建结束并打印各步骤结果
```

「已构建过」的判定依据是 Release 正文里的 `patch-sha`：**补丁没变就跳过，补丁改了就自动重建同版本**。

---

## 五、产物与安装

Release 附件：

- `libretv-<版本>-all.fpk` —— 飞牛应用中心手动安装包（x86_64 / ARM64 通用）
- `libretv-<版本>-all.fpk.sha256` —— 校验文件

安装后：

- 桌面图标直达统一网关 `http://<NAS_IP>:5666/app/libretv`
- 也可用安装时自定义的端口直连 / Nginx 反代
- 数据与缓存目录在安装向导里选择，支持中文与空格的绝对路径
- 页面登录密码在安装向导设置；升级保留密码与 `PROXY_SECRET`

---

## 六、仓库结构

```
.github/workflows/build-fpk.yml   # 主流水线：解析版本→拉源码→打补丁→构建→打 fpk→发 Release
patches/
  0001-fnos-gateway-basepath.patch  # 子路径/统一网关/Cookie 作用域/中文路径等部署适配（基础层）
  0002-libretv-bugfix.patch         # 与网关无关的上游 Bug 修复（依赖 0001 的 base-path.ts）
fpk/                              # FPK 应用包骨架（manifest、生命周期脚本、向导、网关启动器；图标构建期生成）
scripts/
  build-fpk.py                    # 参数化打包：注入版本号并生成 fpk
  make-standalone.sh              # standalone + .next/static + public → tar.gz
  make-icons.py                   # 从上游 artwork 生成 64/256 图标（仓库因此保持纯文本）
  verify-fpk.py                   # 校验 fpk 结构、JSON、脚本 LF 行尾与可执行位
  validate-workflow.py            # 自检：workflow 步骤齐全、fpk 骨架完整
  selftest.sh                     # 端到端自测：构建 → 图标 → 组装 → 打包 → 校验
  bootstrap-repo.py               # 运维：设置 Actions 写权限 / 触发构建 / 查看运行结果
```

---

## 七、上游冲突了怎么办

补丁按文件匹配上下文，上游改动同一文件时会 `git apply` 失败。流水线此时会：

1. 上传 `patch-conflicts` 工件（含 `.rej` 冲突片段）；
2. 自动开一条 Issue「上游 x.y.z 与飞牛补丁冲突，需要人工 rebase」。

处理办法：

```bash
git clone --depth 1 --branch v新版本 https://github.com/LibreSpark/LibreTV.git upstream
cd upstream

# 逐个尝试，先看哪些文件冲突
for p in ../patches/*.patch; do git apply --verbose "$p" || git apply --reject "$p"; done

# 手工修掉 *.rej 对应位置后，重新导出补丁
git diff > ../patches/0001-fnos-gateway-basepath.patch   # 按上面两个补丁的文件分组分别导出
```

修好后推上去，再手动 Run workflow 即可。

> 经验：`0001` 涉及的文件（`next.config.ts`、`layout.tsx`、`manifest.ts`、`client-api.ts` 等）上游很少大改；
> `0002` 的修复项较多，上游若已自行修掉某项，可以把对应 hunk 从补丁里删掉再重放。

---

## 八、本地复现（不依赖云端）

```bash
git clone --depth 1 --branch v2.24.3 https://github.com/LibreSpark/LibreTV.git upstream
cd upstream
for p in ../patches/*.patch; do git apply "$p"; done
npm ci && npm run typecheck && npm test -- --testTimeout=15000
DOCKER_BUILD=1 NEXT_PUBLIC_BASE_PATH=/app/libretv npm run build
cd ..

python3 -m pip install pillow
python3 scripts/make-icons.py --source upstream/public/icons/icon-512.png --fpk-dir ./fpk
bash scripts/make-standalone.sh upstream out/libretv-standalone.tgz
python3 scripts/build-fpk.py --fpk-dir ./fpk --standalone out/libretv-standalone.tgz \
    --app-version 2.24.3 --upstream-tag v2.24.3 --out out/libretv-2.24.3-all.fpk
python3 scripts/verify-fpk.py out/libretv-2.24.3-all.fpk 2.24.3
```

> 若不需要统一网关子路径，把 `NEXT_PUBLIC_BASE_PATH` 设为空即可构建原生根路径版本，
> 补丁无需改动（`withBasePath()` 在空前缀下是恒等函数）。
