# 读书无禁区 · 网站与同步说明

本仓库（`SayangChun/Reading`，**公开**）用来展示阅读书架网站与脱敏后的公开数据。

- **唯一数据源**：`SayangChun/weread_backup`（**私有**，存了微信读书全部划线、想法、笔记）。
  不再从 `yuedujilu_backup` 或任何其他渠道（含 Google Books API、`BOOK.db`）取数据。
- **主展示入口是在线网站**，README 只是指向网站的简介和聚合阅读概览（不罗列具体书目），**不再有书评区**。
- **隐私红线**：网站上不出现私密或受限可见范围（仅自己 / 仅互相关注 / 屏蔽好友 / 仅本书可见）的想法与书评、纯个人划线书签（`markText`）、笔记、个人评分、签名头像、私密书架书籍。唯一例外是用户于 2026-12-31 明确要求的「**每日一句**」：只展示微信读书「**公开 · 所有人可见**」的划线想法及其一同公开的划线原文，并标注书名、作者、章节、日期出处。

---

## 目录结构

```
Reading/
├── .github/workflows/sync.yml     # 云端全链路同步工作流（Reading + 博客 reading/，定时/手动/上游触发）
├── scripts/
│   ├── sync_weread.py             # 核心构建器：白名单 + 私密书架剔除 + 血缘/泄露自检 + 封面
│   ├── finish_date_overrides.json # 读完日期手动校正表（bookId → YYYY-MM-DD，只覆盖公开 finishDate）
│   ├── auto_sync_publish.py       # 全链路编排：拉源 → 自检构建 → 推 Reading → 推博客 reading/（幂等）
│   ├── update_local.py            # 本机一键拉取最新 weread_backup 并重建（自动处理代理）
│   ├── publish_to_blog.py         # 把脱敏静态站同步到博客仓库 reading/ 子目录
│   └── test_sync_weread.py        # 隐私过滤、时区、分组状态、泄露拦截单元测试
├── README.md                      # 自动生成的网站入口与聚合概览（无书评、不列书目，勿手改）
└── web/                           # 网站（零第三方 npm 依赖）
    ├── package.json               # npm start / npm test
    ├── server.js                  # Node HTTP 服务（读本地脱敏快照，运行时不出外网）
    ├── tests/api.test.js          # API 与字段白名单测试
    ├── tests/ui.test.js           # 热力图未来日期截断与系统主题联动测试
    └── public/                    # 前端 + 静态可托管产物（可直接静态部署）
        ├── index.html
        ├── styles.css
        ├── js/                    # api.js / store.js / render.js / theme.js / daily.js / app.js
        ├── covers/                # 封面图片（文件名 = 书籍 bookId，不含任何文本）
        └── data/books.json        # 脱敏公开快照（唯一的网站数据源）
```

---

## 隐私边界：展示什么、绝不展示什么

**绝不展示（硬编码过滤，无开关）**
- 受限可见范围的 `myReviews`：任何 `isPrivate != 0`（私密·仅自己可见，`flag=8`）、`friendship != 0`（关注·仅互相关注可见）、`notVisibleToFriends != 0`（屏蔽好友·仅未关注你的人可见）、`onlyVisibleOneBook != 0`（仅本书可见，`flag=1073741824`）、`flag != 0` 或 `atUserVids` 非空的想法/书评；`htmlContent`、`title`、`star` 永不输出；
- `highlights.markText` 纯个人划线书签原文（接口本身无公开标记，绝不输出）、书签、`data/notes/*.md` 笔记文件（根本不读）；
- `review_details/` 里除 5 个数值可见性标记之外的任何内容（详情正文、评论、点赞、作者资料都不读）；
- `popularHighlights`（`/book/bestbookmarks`）：其 `userVid` 是「代表用户」（实测命中的划线 `userVid` 均非本人），不能当作本人的公开划线，不使用；
- 个人评分 `newRatingDetail.myRating`（`good/fair/poor`）；
- 个人身份与资料：`userVid`、`reviewId`（含 `userVid` 前缀，绝不输出）、`bookmarkId`、微信昵称、头像、签名 `signature / vDesc`；
- `progress.book.summary`（当前阅读位置的上下文摘录）；
- 微信读书「私密书架」标记 `secret == 1` 的书（整本剔除，连统计计数、封面和每日一句出处都不进）。

**会展示（公开或纯量化信息）**
- 公开书目信息：书名、作者、译者、出版社、出版时间、ISBN、分类、封面、**出版社官方简介 `info.intro`**（页面上明确标注「出版社公开简介」）；
- 微信读书**社区公开推荐值**（`newRating / 10` 百分比、`newRatingDetail.title` 标签、社区点评人数），不是个人评分；
- 公开主页收录书的阅读状态（已读完 / 在读）、进度百分比、单本阅读时长、读完日期、最近阅读日期（「闲置」书不进入公开快照与封面）；
- 聚合统计：累计阅读时长、阅读天数、年度每日阅读热力图、月度阅读时长、一级分类阅读时长分布；
- **每日一句 `dailyQuotes`（2026-12-31 起）**：严格满足下列全部条件的 `type == 1`（划线想法）：
  1. 书籍当前在 `shelf.json` 中**显式 `secret == 0`** 且不在 `secret_ids` 中；`bookId` 为纯数字正规电子书（排除 `CB_` 导入文件与 `MP_` 公众号）。已移出当前书架的书因无法确认当前 `secret` 状态而不取（哪怕在公开主页的书架卡片里也不作为每日一句来源）；
  2. 想法的 `flag == 0` 且 `isPrivate` / `friendship` / `notVisibleToFriends` / `onlyVisibleOneBook` 全部为 0 或缺省（proto 默认 0），`atUserVids` 为空；
  3. 若 `review_details` 有该 `reviewId`，详情中的这 5 个数值标记也必须全为 0（防列表与详情不一致）；
  4. 产物字段固定为 `id`（`q001` 顺序编号）/ `kind`（`划线` 或 `想法`）/ `text` / `passage` / `bookId` / `bookTitle` / `author` / `chapter` / `date` / `bookUrl`：`划线` 的 `text` 取该公开想法的 `abstract`（发表公开想法时一同公开的划线原文）；`想法` 的 `text` 取 `content`、`passage` 取同一公开想法的 `abstract`。
- **前端每日抽取与自动纳入新内容**（`web/public/js/daily.js`）：
  - 候选池随每次数据同步从最新备份全量重建，**没有任何写死的句子**；之后在微信读书新增的想法/关联划线，只要是「公开 · 所有人可见」，备份同步进 `weread_backup` 后就会被云端 `sync.yml` 自动构建进 `dailyQuotes` 参与抽取；
  - 抽取采用「东八区日历日哈希 + 从锚点递推去重」的确定性随机：同一东八区一天内刷新不变、相邻两天绝不重复，且候选池条数或内容变化后新条目**立即按概率被抽中**（不会因取模位移跳过新条目）；
  - 页面上「换一句」按钮只在当前页面会话内顺延预览，刷新页面回到当日默认结果；跨东八区零点页面会自动切换新一天的条目。

**状态判定口径**（优先看用户在微信读书里建的书架分组名，未分组再辅助看活跃度）：
1. **书架分组名优先**（读 `shelf.json` 的 `archive` 分组，组名本身不公开）：
   - 组名含 `藏书 / 闲置 / 待读 / 想读 / 未读 / 未读完 / 囤` → `闲置`（哪怕翻过几页、有点进度也算闲置）；
   - 组名含 `已看完 / 看完 / 已读完 / 读完 / 已读`（且不含上述否定词）→ `已读完`；
   - 组名含 `在读 / 正在读 / 在看 / 阅读中` → `在读`（想自定义哪几本「在读」，在微信读书建个名字带「在读」的分组放进去即可）；
   - 同一本书在多个分组时，优先级 `已读完 > 在读 > 闲置`。
2. **未放进任何分组（或组名未命中关键词）的书**：
   - 官方读完标记（`shelf.finishReading == 1` / `finishTime` / 官方 `finishReadingBookIds`）→ `已读完`；
   - 出现在本周或本月阅读排行（`weekly.json` / `monthly.json` 的 `readLongest`）且有真实阅读时长 → `在读`；
   - 进度 `>= 10%` 且累计阅读 `>= 30 分钟` → `在读`；
   - 其余只加进书架、只翻了几分钟的 → `闲置`。

**公开主页准入规则（2026-12-25 起）**：主页只放「读完的和正在读 / 读了大半的书」。上面判定出的 `闲置` 状态仅供内部计算，会被 `is_public_shelf_book` 过滤掉——**不写入公开 `books.json`、不计入公开统计、不保留公开封面、不出现在 README**；但若一本书进度 `>= 50%`（读了大半），即使在藏书/闲置分组也保留并标为「在读」。累计阅读时长、阅读天数、年度热力图与分类偏好仍按微信读书全量阅读统计口径展示。

> 日期与热力图全部按**东八区（UTC+8）**计算（微信读书日统计时间戳是东八区零点，直接按 UTC 切日期会错一天）。
> **未来日期与主题（2026-12-30 起）**：微信读书 `dailyReadTimes` 会预填全年 365 天的键（未来日期补 `0`），构建时与前端渲染时双重剔除晚于东八区今天的日期——热力图只画到今天的周列，未到来的月份标签与月度柱弱化标注；全 0 阅读的年份不进入年份切换标签。主题默认「跟随系统」（`prefers-color-scheme`），监听系统深浅色实时切换，顶栏按钮按 `跟随系统 → 浅色 → 深色` 循环并持久化到 `localStorage`（键 `reading-theme-mode`），`<head>` 内联脚本负责首屏防闪烁。
> **读完日期手动校正**：微信读书的 `finishTime` 是「标记读完」的时间，可能晚于实际读完日期。需要校正时改 `scripts/finish_date_overrides.json`（公开文件，只含 bookId、书名、校正日期），构建时只覆盖 `finishDate` 与排序时间戳，不改源库 `weread_backup`，并同样纳入 `verify_provenance` 血缘校验（没在表里的日期一律拦截）。
> 少数已读完但已移出书架、且备份里只有 ID 没有书名详情的记录，不会单独出卡片；README 会注明官方读完口径与可展示数的差异。

**三道保险**
1. `ALLOWED_BOOK_KEYS` 与 `ALLOWED_DAILY_QUOTE_KEYS` 精确白名单序列化 + 字段名黑名单（`review` / `reviewId` / `highlights` / `markText` / `abstract` / `content` / `myRating` / `summary` 等键名出现即报错）；`publish_to_blog.py` 在复制进博客仓库前再做一次同样的白名单检查；
2. **数据血缘校验 `verify_provenance`**：书目文本字段必须与源文件 `info`/`shelf` 公开字段的清洗结果完全一致；`dailyQuotes` 必须与 `build_public_daily_quotes(src)` 按上述公开规则实时重算的候选池**逐条精确相等**，任何篡改、夹带或漏改都直接拒绝写盘；
3. **秘密子串扫描 `assert_no_leaks`**：`userVid`、`reviewId`、个人签名、私密书架书名与 ID 在最终 JSON 与 README 中出现任何一个字串，立即抛错，**先自检、后写盘**，且报错信息不打印私密原文。

---

## 本地运行与更新

### 本地预览网站
```bash
cd E:/project/Reading/web
npm start          # 默认 http://localhost:3000 （可用 PORT 环境变量改端口）
```
- 网站所有数据请求优先走 `/api/*`，失败时自动回退 `./data/books.json`。所以 `web/public/` 单独丢给任何静态服务器也能完整跑起来。
- 封面全部是本地文件 `/covers/<bookId>.jpg`，运行时不访问 GitHub，也不访问外部 CDN。

### 本机一键拉最新备份并刷新数据
```bash
python E:/project/Reading/scripts/update_local.py
```
它会：拉 `weread_backup`（直连失败自动用本机 Clash `127.0.0.1:7890` + openssl）→ 只做 `--ff-only` 安全快进合并（不动未提交改动）→ 重新下载有变化的封面、重建 `web/public/data/books.json` 和 `README.md` → 跑泄露自检。

手动单步构建（不拉远端）：
```bash
python E:/project/Reading/scripts/sync_weread.py --source E:/project/weread_backup
```

### 跑测试
```bash
python scripts/test_sync_weread.py
cd web && npm test
```

---

## 自动更新（默认方案：GitHub Actions 云端全自动，无需电脑开机）

2026-12-25 起默认迁移到 **GitHub Actions 云端全链路**（原 WorkBuddy 本机定时任务 `e3bd2c96-f7fd-43d8-829c-2ec7c2603900` 已暂停，仅留作手动兜底）。

### 云端链路

```
weread_backup 备份 Action（每天北京 02:23，UTC 18:23）
    │  备份并推送成功后，workflow_dispatch 立即通知（需在 weread_backup 配 SYNC_TOKEN）
    ▼
Reading 的 sync.yml（并发组串行；另有每天北京 04:00 / 10:30 两次 cron 兜底 + 手动 Run）
    1. checkout 三个仓库（Reading、weread_backup → source/、博客 → blog/）
    2. 先跑 python scripts/test_sync_weread.py 与 node --test web/tests/api.test.js web/tests/ui.test.js（含真实源隐私断言）
    3. python scripts/auto_sync_publish.py --source source --blog-root blog
       · sync_weread.run() 三道隐私防线（白名单 + 血缘校验 + 泄露扫描），自检不过退出码 2，绝不推送；
       · 幂等：内容无实质变化时不制造空提交；上次未推成功的提交自动补推；
       · Reading 只暂存 README.md、web/public/data/books.json、web/public/covers（推 main 用 GITHUB_TOKEN）；
       · 博客只把脱敏静态站写进 blog/reading 且只 `git add -- reading`（推 main 用 SYNC_TOKEN，触发 Pages 发布）。
```

### 首次配置（只需在网页配一次 Secret）

1. 创建 **fine-grained Personal Access Token**（GitHub → 右上角头像 → **Settings** → 最底部 **Developer settings** → **Personal access tokens** → **Fine-grained tokens** → **Generate new token**）：
   - **Token name**：随意，如 `reading-cloud-sync`
   - **Expiration**：建议 1 年（fine-grained PAT 最长 1 年，到期前 GitHub 会发邮件提醒，更新同名 Secret 即可）
   - **Repository access**：选 **Only select repositories**，同时勾选这三个仓库：
     `SayangChun/weread_backup`、`SayangChun/Reading`、`SayangChun/sayangchun.github.io`（**三个都要勾，漏勾博客仓库会导致推博客 403**）
   - **Permissions → Repository permissions**：
     - `Contents`：选 **Read and write**（读私有源库 + 推两个公开库）
     - `Actions`：选 **Read and write**（让上游 `weread_backup` 能调用 `workflow_dispatch` 即时触发本工作流）
2. 打开 `SayangChun/Reading` → **Settings → Secrets and variables → Actions → New repository secret**：
   - Name：`SYNC_TOKEN`
   - Secret：粘贴上面的 PAT → **Add secret**
3. （可选但推荐，实现「备份完立刻发布」）把**同一个 PAT** 也加到 `SayangChun/weread_backup` → **Settings → Secrets and variables → Actions**：
   - Name：`SYNC_TOKEN`（同名，值相同）
   - 不配也没关系：`weread_backup` 会跳过即时通知，`Reading` 每天北京时间 04:00 与 10:30 的两次定时兜底仍会更新。
4. 验证：打开 `https://github.com/SayangChun/Reading/actions/workflows/sync.yml` → **Run workflow** 手动跑一次，全绿即生效；也可看徽章确认。

### 失败与隐私行为

- **`SYNC_TOKEN` 未配置 / 过期 / 权限不足**：工作流直接失败（红色 + GitHub 邮件通知），不会推送任何文件（公开仓库日志里也不打印任何秘密内容）。
- **隐私自检 / 血缘校验不通过**：`auto_sync_publish.py` 退出码 2，工作流失败，两个公开仓库都不会收到任何提交。
- **PAT 过期时间**：fine-grained PAT 到期只会导致后续 Action 失败停更，**绝不会**因此泄露私有源数据；续期后更新两个仓库的 `SYNC_TOKEN` 即可。

### 本机脚本作为手动兜底（已不参与定时）

本机仍保留同样逻辑的脚本，电脑本地需要手动同步时可执行：

```bash
python E:/project/Reading/scripts/auto_sync_publish.py
```

- 只从私有库 `weread_backup` `fetch` + `merge --ff-only`（直连/沙箱代理失败自动切本机 Clash `127.0.0.1:7890` + openssl）；
- 同样强制三道隐私自检、幂等无变化不提交、博客只动 `reading/` 目录，不碰本地未提交文件；
- 平时不要与云端同时手动跑（云端有 `concurrency` 串行保护，本机没有），需要临时恢复本机定时任务时在 WorkBuddy 自动化面板把已暂停的任务重新启用即可。

---

## 发布到博客 `https://sayangchun.github.io/reading/`（主入口）

博客仓库 `SayangChun/sayangchun.github.io`（本地 `E:/project/blog`）是纯静态 GitHub Pages 站（`.nojekyll`，从 `main` 根目录直接发布）。
阅读网站以纯静态形式放在博客的 `reading/` 子目录：

```bash
# 1. 拉最新备份、重建脱敏数据（强制过隐私自检），并同步到 ../blog/reading/
python scripts/update_local.py --to-blog

# 2. 提交并推送博客仓库（GitHub Pages 自动上线）
cd ../blog
git add reading index.html assets/nav.js
git commit -m "update reading shelf"
git -c http.sslBackend=openssl push origin main
```

- 博客左侧导航 `assets/nav.js` 已有「阅读」入口，首页「我的项目」里的链接也指向 `/reading/`。
- 部署在 `*.github.io` 时前端直接读取 `./data/books.json`，不请求 `/api/*`；所有资源与封面均为相对路径，兼容 `/reading/` 子路径。
- 本机预览博客子路径效果：在 `E:/project/blog` 起任意静态服务器（如 `python -m http.server 8080`），访问 `http://localhost:8080/reading/`。

## 旧 WorkBuddy 托管入口（已废弃，不再更新）

旧应用「阅读记录书架」（`appId: wbapp_B6khW6Vc7ovWf6AD06S9nV`，`https://wbapp-b6khw6vc7ovwf6ad06s9nv.app.workbuddy.host/`）**已废弃不再更新**，主入口统一为博客 `https://sayangchun.github.io/reading/`。
若需让旧分享链接失效，在 WorkBuddy 桌面端「设置 → 数据管理 → 已发布应用」中找到「阅读记录书架」点击「下线 / 取消发布」即可（该入口按 `applicationId` 直接下线，不依赖已删除的旧会话）。
